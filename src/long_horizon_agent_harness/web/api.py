"""Local REST application. No network listeners or provider calls at import time."""

import asyncio
import json
import os
import sqlite3
import tempfile
import threading
import time
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager, contextmanager
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import quote

from fastapi import APIRouter, FastAPI, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException

from .. import __version__
from ..adapters import HTTPProvider
from ..command_service import operator_stop
from ..config import (
    GEMINI_MODEL,
    GEMINI_MODELS,
    GeminiModel,
    container_mode,
    load_config,
)
from ..engine import wall_us
from ..ollama import MODEL, MODEL_DIGEST, Ollama, _local
from ..providers import Provider, ProviderError
from ..repository import Conflict, Repository
from ..safety import Credentials
from ..state import RunStatus
from ..tools import Registry
from ..workspace import ToolFailure, Workspace
from . import contracts as c
from . import views
from .bundle import Bundle
from .paging import Pages
from .security import Boundary, Gate, display, failure
from .store import Catalog, Entry, regular
from .workers import GeminiFactory, Supervisor

Limit = Annotated[int, Query(ge=1, le=100)]
Cursor = Annotated[str | None, Query(max_length=128)]
RESTRICTIONS = ["Host loopback only", "Qualified local Ollama model only"]


def safe[T: BaseModel](v: T, creds: Credentials) -> T:
    return type(v).model_validate_json(
        json.dumps(creds.redact(v.model_dump(mode="json")))
    )


def create_app(
    root: Path,
    port: int,
    *,
    provider: Callable[[], Provider] = Ollama,
    allowed: frozenset[str] | None = None,
    max_runs: int = 500,
    ui: Path | None = None,
    enable_gemini: bool = False,
    gemini_model: GeminiModel = GEMINI_MODEL,
    gemini_provider: GeminiFactory | None = None,
) -> FastAPI:
    if container_mode() is not None:
        raise ValueError("Host service required")
    config, creds = load_config()
    if gemini_model not in GEMINI_MODELS:
        raise ValueError("Invalid Gemini launch model")
    offered_gemini = gemini_model if enable_gemini else None
    if enable_gemini and not creds.gemini_api_key:
        raise ValueError("Gemini requires HARNESS_GEMINI_API_KEY")
    public = display(creds)
    restrictions = (
        [
            "Host loopback only",
            "Ollama by default. Gemini requires consent for each run.",
        ]
        if enable_gemini
        else RESTRICTIONS
    )
    defaults = c.LocalConfig.model_validate(config.public_record())
    tools = frozenset(Registry.specs) if allowed is None else allowed
    if not tools <= Registry.specs.keys() or not 1 <= port <= 65535:
        raise ValueError("Invalid launcher configuration")
    cat = Catalog(root.absolute(), creds, ceiling=max_runs)
    workers = Supervisor(
        root.absolute(),
        creds,
        tools,
        provider,
        (gemini_provider or partial(HTTPProvider, allow_gemini=True))
        if enable_gemini
        else None,
        offered_gemini,
    )
    gate = Gate(port, workers.revoke)
    pages = Pages()

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        reaper = threading.Thread(target=workers.reap, daemon=True)
        reaper.start()
        try:
            yield
        finally:
            workers.stopping.set()
            reaper.join()
            workers.close()
            cat.close()

    app = FastAPI(
        title="Horizon local API",
        version=__version__,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    app.state.catalog = cat
    app.state.gate = gate
    app.state.workers = workers
    app.add_middleware(Boundary, gate=gate, bundle=Bundle(ui) if ui else None)
    api = APIRouter(
        prefix="/api/v1",
        responses={
            i: {"model": c.Problem}
            for i in (401, 403, 404, 409, 413, 422, 429, 500, 503)
        },
    )
    for cls, error_status, code in [
        (c.Overloaded, 429, "capacity"),
        (c.Missing, 404, "unknown_resource"),
        (c.Forbidden, 403, "restricted"),
        (c.TooLarge, 413, "size_limit"),
        (Conflict, 409, "conflict"),
        (ValueError, 422, "invalid_input"),
        (RequestValidationError, 422, "invalid_input"),
        (OSError, 503, "storage_unavailable"),
        (sqlite3.Error, 503, "store_unavailable"),
        (Exception, 500, "internal_error"),
    ]:

        def handler(s: int, k: str) -> Callable[[Request, Exception], JSONResponse]:
            def respond(_: Request, exc: Exception) -> JSONResponse:
                return failure(s, k, k.replace("_", " "))

            return respond

        app.add_exception_handler(cls, handler(error_status, code))

    @app.exception_handler(HTTPException)
    async def http_error(_: Request, exc: HTTPException) -> JSONResponse:
        return failure(exc.status_code, "http_error", "Resource or method unavailable")

    @api.post("/session")
    async def exchange(body: c.Exchange, response: Response) -> c.SessionGrant:
        pair = gate.exchange(body.ticket)
        if not pair:
            raise HTTPException(401)
        key, s = pair
        response.set_cookie(
            gate.cookie, key, httponly=True, samesite="strict", path="/"
        )
        return c.SessionGrant(
            bearer=s.bearer,
            csrf=s.csrf,
            expires_us=str(wall_us() + int((s.deadline() - time.monotonic()) * 1e6)),
        )

    @api.get("/session")
    async def session(request: Request) -> c.SessionInfo:
        s = gate.sessions[request.state.owner]
        return c.SessionInfo(
            expires_us=str(wall_us() + int((s.deadline() - time.monotonic()) * 1e6))
        )

    @api.delete("/session", status_code=204)
    async def logout(request: Request) -> Response:
        gate.end(request.state.owner)
        r = Response(status_code=204)
        r.delete_cookie(gate.cookie)
        return r

    settings_lock = threading.RLock()

    def settings() -> c.Settings:
        try:
            regular(cat.fd, ".web-settings")
        except FileNotFoundError:
            return c.Settings(
                generation=0, defaults=defaults, restrictions=restrictions
            )
        fd = os.open(".web-settings", os.O_NOFOLLOW | os.O_RDONLY, dir_fd=cat.fd)
        with os.fdopen(fd, "rb") as f:
            return c.Settings.model_validate_json(f.read(65537)).model_copy(
                update={"restrictions": restrictions}
            )

    @api.get("/settings")
    def get_settings() -> c.Settings:
        return settings()

    @api.patch("/settings")
    def change(body: c.ChangeSettings) -> c.Settings:
        from ..ownership import Owner

        with settings_lock, Owner(cat.root, directory_fd=cat.fd).hold():
            current = settings()
            if current.generation != body.expected_generation:
                raise Conflict()
            updated = c.Settings(
                generation=current.generation + 1,
                defaults=body.defaults,
                restrictions=restrictions,
            )
            with tempfile.NamedTemporaryFile(
                dir=cat.root, prefix=".settings-", delete=False
            ) as f:
                f.write(updated.model_dump_json().encode())
                f.flush()
                os.fsync(f.fileno())
            os.replace(f.name, cat.root / ".web-settings")
            os.fsync(cat.fd)
            return updated

    @api.get("/capabilities")
    def capabilities() -> c.Capabilities:
        return c.Capabilities(
            tools=sorted(tools),
            default_config=settings().defaults,
            ceilings=c.LIMITS
            | {
                "catalog_runs": max_runs,
                "execution_workers": 2,
                "inspection_workers": 2,
                "stream_session": 2,
                "stream_server": 8,
                "page_size": 100,
            },
            routes=["compatible", "native"],
            gemini_model=offered_gemini,
            approval_required=sorted(tools & views.SENSITIVE),
            restrictions=restrictions,
        )

    async def docker_health() -> c.Health:
        # Fixed, read-only Docker Engine metadata probe. No client-selected path.
        try:
            async with asyncio.timeout(2):
                reader, writer = await asyncio.open_unix_connection(
                    Path.home() / ".docker/run/docker.sock"
                )
                try:
                    writer.write(b"GET /_ping HTTP/1.0\r\nHost: localhost\r\n\r\n")
                    await writer.drain()
                    line = await reader.readline()
                    return (
                        "available" if line.split()[1:2] == [b"200"] else "unavailable"
                    )
                finally:
                    writer.close()
                    await writer.wait_closed()
        except (OSError, TimeoutError, ValueError):
            return "unavailable"

    @api.get("/health")
    async def health() -> c.HealthView:
        state: c.Health = "unavailable"
        digest = None
        try:
            tags = await _local("/api/tags", None, 2)
            if any(
                t.get("name") == MODEL and t.get("digest") == MODEL_DIGEST
                for t in tags["models"]
                if isinstance(t, dict)
            ):
                state = "available"
                digest = MODEL_DIGEST
        except (ProviderError, ValueError, KeyError, TypeError):
            pass
        return c.HealthView(
            observed_us=str(wall_us()),
            storage="available" if cat.root.is_dir() else "unavailable",
            ollama=state,
            model=MODEL if digest else None,
            digest=digest,
            docker=await docker_health(),
        )

    def status(e: Entry) -> c.RunView:
        with cat.opened(e) as (repo, _):
            return safe(
                views.summary(repo, e.key, workers.busy(e.key), tools, offered_gemini),
                public,
            )

    @contextmanager
    def read(key: str) -> Iterator[tuple[Repository, Workspace]]:
        with cat.opened(cat.lookup(key)) as pair:
            yield pair

    def window[T: BaseModel](
        request: Request,
        rows: list[T] | Callable[[int, int], list[T]],
        rev: int | None,
        limit: int,
        cursor: str | None,
    ) -> c.Page[T]:
        binding = request.url.path + str(
            sorted(
                (k, v) for k, v in request.query_params.multi_items() if k != "cursor"
            )
        )
        page = pages.read(rows, rev, request.state.owner, binding, limit, cursor)
        page.items = [safe(x, public) for x in page.items]
        return page

    @api.post("/runs", status_code=201, responses={200: {"model": c.RunView}})
    def submit(body: c.Create, response: Response) -> c.RunView:
        if not views.provider_enabled(body.config, offered_gemini):
            raise c.Forbidden
        allow = set(body.policy.allow)
        if not allow <= tools or not allow.intersection(views.SENSITIVE) <= set(
            body.policy.require_approval
        ):
            raise c.Forbidden
        if public.redact(body.model_dump(mode="json")) != body.model_dump(mode="json"):
            raise ValueError("Private submission data")
        e, new = cat.submit(body)
        response.status_code = 201 if new else 200
        response.headers["Location"] = "/api/v1/runs/" + e.key
        return status(e)

    @api.get("/runs")
    def history(
        request: Request,
        q: Annotated[str, Query(max_length=128)] = "",
        status_filter: Annotated[RunStatus | None, Query(alias="status")] = None,
        route: Literal["native", "compatible", "gemini"] | None = None,
        created_from: int | None = None,
        created_to: int | None = None,
        sort: Literal["created", "duration", "steps"] = "created",
        order: Literal["asc", "desc"] = "desc",
        limit: Limit = 25,
        cursor: Cursor = None,
    ) -> c.Page[c.RunView]:
        rows = []
        if not cursor:
            for e in cat.discover()[0]:
                r = status(e)
                if (
                    q.casefold() not in (r.goal + " " + r.id).casefold()
                    or status_filter
                    and status_filter != r.status
                ):
                    continue
                if route and (
                    not r.config
                    or route
                    not in (
                        ["gemini"]
                        if r.config.provider == "gemini"
                        else (r.config.fallback_order or "compatible").split(",")
                    )
                ):
                    continue
                if (
                    created_from is not None
                    and int(r.created_us) < created_from
                    or created_to is not None
                    and int(r.created_us) > created_to
                ):
                    continue
                rows.append(r)
            rows.sort(
                key=lambda r: (
                    int(
                        {
                            "created": r.created_us,
                            "duration": r.elapsed_us or "0",
                            "steps": r.budget.charged_steps,
                        }[sort]
                    ),
                    r.key,
                ),
                reverse=order == "desc",
            )
        return window(request, rows, None, limit, cursor)

    @api.get("/overview")
    def overview(period: Literal["day", "week", "month"] = "week") -> c.Overview:
        now = datetime.now(UTC)
        day = now.replace(hour=0, minute=0, second=0, microsecond=0)
        start = (
            day
            if period == "day"
            else day - timedelta(days=day.weekday())
            if period == "week"
            else day.replace(day=1)
        )
        unit = 3600 if period == "day" else 86400
        bins = [
            c.Bin(start_us=str(int(start.timestamp() + i * unit) * 1000000), starts=0)
            for i in range(1 + int((now - start).total_seconds()) // unit)
        ]
        rows = []
        entries, excluded = cat.discover(overview=True)
        for e in entries:
            r = status(e)
            i = (int(r.created_us) - int(bins[0].start_us)) // (unit * 1000000)
            if 0 <= i < len(bins) and int(r.created_us) <= int(now.timestamp() * 1e6):
                bins[i].starts += 1
                rows.append(r)
        return c.Overview(
            as_of_us=str(int(now.timestamp() * 1e6)),
            total=len(rows),
            succeeded=sum(r.status == RunStatus.SUCCEEDED for r in rows),
            terminal=sum(r.status in views.TERMINAL for r in rows),
            running=sum(r.status == RunStatus.RUNNING for r in rows),
            charged_tokens=views.integer(
                sum(int(r.budget.charged_tokens) for r in rows)
            ),
            bins=bins,
            excluded=excluded,
        )

    @api.get("/runs/{key}")
    def run(key: str) -> c.RunView:
        return status(cat.lookup(key))

    @api.get("/runs/{key}/budget")
    def budget(key: str) -> c.BudgetResponse:
        with read(key) as (repo, _):
            return c.BudgetResponse(
                revision=repo.run().revision, budget=views.budget(repo)
            )

    @api.post("/runs/{key}/execute", status_code=202)
    def execute(key: str, body: c.Command) -> c.Ack:
        return workers.start(cat.lookup(key), "execute", body.expected_revision)

    @api.post("/runs/{key}/resume", status_code=202)
    def resume(key: str, body: c.Command) -> c.Ack:
        return workers.start(cat.lookup(key), "resume", body.expected_revision)

    @api.post("/runs/{key}/cancel", responses={202: {"model": c.Ack}})
    def cancel(key: str, body: c.Command, response: Response) -> c.RunView | c.Ack:
        e = cat.lookup(key)
        if workers.busy(key):
            r = status(e)
            if r.revision != body.expected_revision or r.status in views.TERMINAL:
                raise Conflict()
            response.status_code = 202
            return workers.start(e, "cancel", r.revision)
        with cat.opened(e, writer=True) as (repo, _):
            r0 = repo.run()
            if (
                views.supported(repo, tools) is None
                or r0.revision != body.expected_revision
                or r0.status in views.TERMINAL
                or r0.phase.value == "intent"
            ):
                raise Conflict()
            operator_stop(repo, "cancel")
        return status(e)

    @api.get("/runs/{key}/approvals")
    def approvals(
        key: str, request: Request, limit: Limit = 25, cursor: Cursor = None
    ) -> c.Page[c.ApprovalView]:
        with read(key) as (repo, _):
            cfg = views.supported(repo, tools)
            eligible = bool(
                cfg
                and views.provider_enabled(cfg, offered_gemini)
                and not workers.busy(key)
            )
            return window(
                request,
                lambda offset, n: [
                    views.approval(repo, row[0], public, eligible=eligible)
                    for row in repo._db.execute(
                        "SELECT id FROM approvals ORDER BY requested_us,id LIMIT ? OFFSET ?",
                        (n, offset),
                    )
                ],
                repo.run().revision,
                limit,
                cursor,
            )

    @api.post("/runs/{key}/approvals/{aid}/decision", responses={202: {"model": c.Ack}})
    def decide(
        key: str, aid: str, body: c.Decision, response: Response
    ) -> c.RunView | c.Ack:
        e = cat.lookup(key)
        if body.decision == "approve":
            response.status_code = 202
            return workers.start(
                e, "approve", body.expected_revision, aid, body.binding
            )
        with cat.opened(e, writer=True) as (repo, _):
            a = views.approval(repo, aid, public)
            if (
                views.supported(repo, tools) is None
                or a.binding != body.binding
                or not a.decidable
                or repo.run().revision != body.expected_revision
            ):
                raise Conflict()
            operator_stop(repo, "deny", aid)
        return status(e)

    @api.get("/runs/{key}/tasks")
    def tasks(
        key: str, request: Request, limit: Limit = 25, cursor: Cursor = None
    ) -> c.Page[c.TaskView]:
        with read(key) as (repo, _):
            return window(
                request, views.tasks(repo), repo.run().revision, limit, cursor
            )

    @api.get("/runs/{key}/attempts")
    def attempts(
        key: str,
        request: Request,
        kind: Literal["model", "tool"] | None = None,
        task: str | None = None,
        limit: Limit = 25,
        cursor: Cursor = None,
    ) -> c.Page[c.AttemptView]:
        with read(key) as (repo, _):
            return window(
                request,
                lambda offset, n: views.attempts(repo, kind, task, offset, n),
                repo.run().revision,
                limit,
                cursor,
            )

    @api.get("/runs/{key}/memories")
    def memories(
        key: str,
        request: Request,
        task: str | None = None,
        label: str | None = None,
        limit: Limit = 25,
        cursor: Cursor = None,
    ) -> c.Page[c.MemoryView]:
        with read(key) as (repo, _):
            return window(
                request,
                lambda offset, n: views.memories(repo, task, label, offset, n),
                repo.run().revision,
                limit,
                cursor,
            )

    @api.get("/runs/{key}/delegations")
    def children(
        key: str, request: Request, limit: Limit = 25, cursor: Cursor = None
    ) -> c.Page[c.ChildView]:
        with read(key) as (repo, _):
            return window(
                request, views.children(repo), repo.run().revision, limit, cursor
            )

    @api.get("/runs/{key}/artifacts")
    def artifacts(
        key: str, request: Request, limit: Limit = 25, cursor: Cursor = None
    ) -> c.Page[c.ArtifactView]:
        with read(key) as (repo, _):
            return window(
                request,
                [views.artifact(repo, key, a) for a in repo.artifacts()],
                repo.run().revision,
                limit,
                cursor,
            )

    def content(key: str, aid: str) -> tuple[c.ArtifactView, bytes, str]:
        with read(key) as (repo, work):
            for a in repo.artifacts():
                item = views.artifact(repo, key, a)
                if item.id == aid:
                    try:
                        raw = work.read(a)
                    except (OSError, ToolFailure):
                        raise Conflict("Artifact changed") from None
                    if public.scrub_text(a.path) != a.path:
                        raise c.Forbidden
                    text = raw.decode("utf-8", errors="replace")
                    if public.scrub_text(text) != text:
                        raise c.Forbidden
                    item.validation = "digest_verified"
                    return item, raw, text
        raise c.Missing

    @api.get("/runs/{key}/artifacts/{aid}")
    def artifact(key: str, aid: str) -> c.ArtifactDetail:
        a, raw, text = content(key, aid)
        fmt: Literal["markdown", "code", "html", "text", "binary"] = "text"
        if raw != text.encode():
            fmt = "binary"
        elif a.path.endswith((".md", ".markdown")):
            fmt = "markdown"
        elif a.path.endswith((".html", ".htm")):
            fmt = "html"
        elif a.path.endswith((".py", ".css", ".js", ".json")):
            fmt = "code"
        return c.ArtifactDetail(
            artifact=a,
            format=fmt,
            excerpt=None if fmt == "binary" else text[:16384],
            truncated=len(text) > 16384,
        )

    @api.get(
        "/runs/{key}/artifacts/{aid}/download",
        response_class=Response,
        responses={200: {"content": {"application/octet-stream": {}}}},
    )
    def download(key: str, aid: str) -> Response:
        a, raw, _ = content(key, aid)
        return Response(
            raw,
            media_type="application/octet-stream",
            headers={
                "Content-Disposition": f"attachment; filename*=UTF-8''{quote(Path(a.path).name)}"
            },
        )

    @api.get("/runs/{key}/events")
    def events(
        key: str,
        request: Request,
        after: Annotated[int, Query(ge=0, le=2**53 - 1)] = 0,
        limit: Limit = 25,
        cursor: Cursor = None,
    ) -> c.Page[c.Event]:
        with read(key) as (repo, _):
            return window(
                request,
                lambda offset, n: [
                    r.event for r in views.events(repo, key, after + offset, n)
                ],
                repo.run().revision,
                limit,
                cursor,
            )

    @api.get("/runs/{key}/events/{seq}")
    def detail(key: str, seq: int) -> c.EventDetail:
        with read(key) as (repo, _):
            rows = views.events(repo, key, seq - 1, 1)
            if not rows or rows[0].event.seq != seq:
                raise c.Missing
            return safe(rows[0], public)

    streams: dict[str, int] = {}

    @api.get(
        "/runs/{key}/stream",
        response_class=StreamingResponse,
        responses={200: {"content": {"text/event-stream": {}}}},
    )
    async def stream(request: Request, key: str, after: str = "0") -> StreamingResponse:
        owner = request.state.owner
        if sum(streams.values()) >= 8 or streams.get(owner, 0) >= 2:
            raise c.Overloaded
        e = await asyncio.to_thread(cat.lookup, key)
        # Recheck after yielding while resolving the selected entry.
        if sum(streams.values()) >= 8 or streams.get(owner, 0) >= 2:
            raise c.Overloaded

        def batch_after(pos: int) -> tuple[bool, int, bool, list[c.EventDetail]]:
            with cat.opened(e) as (repo, _):
                r = repo.run()
                reset = not 0 <= pos <= r.revision or r.revision - pos > 1024
                batch = [] if reset else views.events(repo, key, pos, 64)
                return reset, r.revision, r.status in views.TERMINAL, batch

        async def frames() -> AsyncIterator[str]:
            try:
                value = request.headers.get("last-event-id", after)
                pos = (
                    int(value)
                    if value.isascii() and value.isdigit() and len(value) <= 16
                    else -1
                )
                heartbeat = time.monotonic()
                while (
                    owner in gate.sessions
                    and gate.sessions[owner].deadline() > time.monotonic()
                ):
                    reset, revision, terminal, batch = await asyncio.to_thread(
                        batch_after, pos
                    )
                    if reset:
                        yield "event: reset\ndata: {}\n\n"
                        return
                    for d in batch:
                        if (
                            owner not in gate.sessions
                            or gate.sessions[owner].deadline() <= time.monotonic()
                        ):
                            return
                        event = safe(d.event, public)
                        if event.seq != pos + 1:
                            yield "event: reset\ndata: {}\n\n"
                            return
                        if len(event.model_dump_json().encode()) > 8000:
                            event = event.model_copy(
                                update={
                                    "kind": "other",
                                    "group": "run",
                                    "summary": "Event details omitted",
                                    "task": None,
                                    "attempt": None,
                                    "truncated": True,
                                }
                            )
                        yield f"id: {event.seq}\nevent: commit\ndata: {event.model_dump_json()}\n\n"
                        pos = event.seq
                    if pos == revision and terminal:
                        return
                    if pos < revision:
                        continue
                    if time.monotonic() - heartbeat >= 15:
                        yield ": heartbeat\n\n"
                        heartbeat = time.monotonic()
                    await asyncio.sleep(0.25)
            except (ValueError, OSError, sqlite3.Error):
                yield "event: reset\ndata: {}\n\n"
            finally:
                streams[owner] -= 1
                if not streams[owner]:
                    del streams[owner]

        streams[owner] = streams.get(owner, 0) + 1
        return StreamingResponse(frames(), media_type="text/event-stream")

    def inspect_run(
        key: str, body: c.Command, request: Request, trace: bool
    ) -> tuple[str, Any]:
        e = cat.lookup(key)
        with cat.opened(e) as (repo, _):
            if repo.run().revision != body.expected_revision:
                raise Conflict()
            views.preflight(repo)
        return workers.inspect(e, body.expected_revision, request.state.owner, trace)

    @api.post("/runs/{key}/replay", status_code=202)
    def replay(key: str, body: c.Command, request: Request) -> c.JobRef:
        jid, j = inspect_run(key, body, request, False)
        threading.Thread(
            target=workers.finish, args=(jid, j, False), daemon=True
        ).start()
        return c.JobRef(job=jid, revision=body.expected_revision)

    @api.get("/jobs/{jid}")
    def job(jid: str, request: Request) -> c.JobView:
        with workers.lock:
            workers.expire()
            j = workers.jobs.get(jid)
            if not j or j.owner != request.state.owner:
                raise c.Missing
            return j.result

    @api.post(
        "/runs/{key}/trace",
        response_class=Response,
        responses={200: {"content": {"text/html": {}}}},
    )
    def trace(key: str, body: c.Command, request: Request) -> Response:
        jid, j = inspect_run(key, body, request, True)
        data = workers.finish(jid, j, True)
        if data is None:
            raise Conflict()
        return Response(
            data,
            media_type="text/html",
            headers={
                "Content-Disposition": 'attachment; filename="horizon-trace.html"'
            },
        )

    @api.get("/openapi.json", include_in_schema=False)
    def schema_document() -> dict[str, Any]:
        return app.openapi()

    app.include_router(api)
    from .schema import describe

    describe(app)
    return app
