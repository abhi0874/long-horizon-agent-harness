"""Loopback transport and session boundary, before routing and JSON decoding."""

import asyncio
import json
import re
import secrets
import time
import uuid
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from ..ollama import unique_json
from ..safety import Credentials
from .bundle import Bundle
from .contracts import Problem


class DisplayCredentials(Credentials):
    """Keep host filesystem references out of browser text and exported traces."""

    def scrub_text(self, text: str) -> str:
        value = super().scrub_text(text)
        return re.sub(
            r"""(?:^|(?<=[\s"'=(]))(?:/(?!/)|[A-Za-z]:[\\/])[^\s"'<>]+""",
            "[LOCAL PATH]",
            value,
        )


def display(creds: Credentials) -> DisplayCredentials:
    return DisplayCredentials(creds.gemini_api_key, creds.openai_api_key)


def failure(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        Problem(code=code, message=message, request_id=str(uuid.uuid4())).model_dump(),
        status,
        headers={
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'; sandbox",
            **({"Retry-After": "2"} if status in (429, 503) else {}),
        },
    )


@dataclass
class Session:
    bearer: str
    csrf: str
    created: float
    active: float

    def deadline(self) -> float:
        return min(self.created + 28800, self.active + 1800)


class Gate:
    def __init__(self, port: int, revoke: Callable[[str], None]) -> None:
        self.authority = f"127.0.0.1:{port}"
        self.origin = "http://" + self.authority
        self.cookie = "horizon_" + secrets.token_hex(8)
        self.sessions: dict[str, Session] = {}
        self.ticket = ""
        self.ticket_until = 0.0
        self.revoke = revoke
        self.rates: dict[str, deque[float]] = {}

    def issue(self) -> str:
        self.ticket = secrets.token_urlsafe(32)
        self.ticket_until = time.monotonic() + 60
        return self.ticket

    def exchange(self, value: str) -> tuple[str, Session] | None:
        if (
            not self.ticket
            or time.monotonic() >= self.ticket_until
            or not secrets.compare_digest(value.encode(), self.ticket.encode())
        ):
            return None
        self.ticket = ""
        self.prune()
        if len(self.sessions) >= 8:
            self.end(next(iter(self.sessions)))
        key = secrets.token_urlsafe(32)
        now = time.monotonic()
        s = Session(secrets.token_urlsafe(32), secrets.token_urlsafe(32), now, now)
        self.sessions[key] = s
        return key, s

    def end(self, key: str) -> None:
        self.sessions.pop(key, None)
        self.rates.pop(key, None)
        self.revoke(key)

    def prune(self) -> None:
        for k, s in list(self.sessions.items()):
            if s.deadline() <= time.monotonic():
                self.end(k)

    def rate(self, key: str, limit: int) -> bool:
        q = self.rates.setdefault(key, deque())
        now = time.monotonic()
        while q and q[0] < now - 10:
            q.popleft()
        if len(q) >= limit:
            return False
        q.append(now)
        return True


class Boundary:
    def __init__(self, app: ASGIApp, gate: Gate, bundle: Bundle | None = None) -> None:
        self.app = app
        self.bundle = bundle
        self.g = gate

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        g = self.g
        r = Request(scope, receive)
        h = r.headers

        async def reject(status: int, code: str) -> None:
            await failure(status, code, code.replace("_", " "))(scope, receive, send)

        if (
            not r.client
            or r.client.host not in ("127.0.0.1", "::1")
            or h.getlist("host") != [g.authority]
            or any(k == "forwarded" or k.startswith("x-forwarded-") for k in h)
            or any(
                len(h.getlist(k)) > 1
                for k in (
                    "authorization",
                    "cookie",
                    "origin",
                    "content-length",
                    "content-type",
                    "x-horizon-csrf",
                )
            )
        ):
            await reject(403, "invalid_origin")
            return
        if not g.rate("global", 240):
            await reject(429, "rate_limit")
            return
        if self.bundle and r.method == "GET" and scope["path"] in self.bundle.assets:
            if h.get("origin", g.origin) != g.origin:
                await reject(403, "invalid_origin")
                return
            sites = h.getlist("sec-fetch-site")
            if sites != ["same-origin"] and not (
                scope["path"] == "/" and sites == ["none"]
            ):
                await reject(403, "invalid_origin")
                return
            await self.bundle.response(scope["path"])(scope, receive, send)
            return
        if h.getlist("sec-fetch-site") != ["same-origin"]:
            await reject(403, "invalid_origin")
            return
        writes = r.method not in ("GET", "HEAD")
        if h.get("origin", g.origin) != g.origin or (
            writes
            and (
                h.get("origin") != g.origin
                or h.get("content-type", "").split(";")[0] != "application/json"
            )
        ):
            await reject(403, "invalid_origin")
            return
        g.prune()
        exchange = r.method == "POST" and scope["path"] == "/api/v1/session"
        key = r.cookies.get(g.cookie, "")
        session = g.sessions.get(key)
        if not exchange:
            if not session or not secrets.compare_digest(
                h.get("authorization", "").encode(),
                ("Bearer " + session.bearer).encode(),
            ):
                await reject(401, "session_required")
                return
            if writes and not secrets.compare_digest(
                h.get("x-horizon-csrf", "").encode(), session.csrf.encode()
            ):
                await reject(403, "csrf_required")
                return
            if not g.rate(key, 100):
                await reject(429, "rate_limit")
                return
        elif not g.rate("exchange", 12):
            await reject(429, "rate_limit")
            return
        scope.setdefault("state", {})["owner"] = key
        next_receive: Receive = receive
        if writes:
            buf = bytearray()
            try:
                async with asyncio.timeout(5):
                    async for part in r.stream():
                        if len(buf) + len(part) > 65536:
                            await reject(413, "body_too_large")
                            return
                        buf.extend(part)
            except TimeoutError:
                await reject(408, "body_timeout")
                return
            if buf:
                try:
                    value = unique_json(buf.decode())
                    normalized = json.dumps(
                        value, ensure_ascii=False, allow_nan=False
                    ).encode()
                except (ValueError, RecursionError):
                    await reject(422, "invalid_json")
                    return
                if session and any(
                    x.encode() in normalized
                    for x in (key, session.bearer, session.csrf)
                ):
                    await reject(422, "sensitive_input")
                    return
            if session:
                session.active = time.monotonic()
            consumed = False

            async def replay_body() -> Message:
                nonlocal consumed
                if consumed:
                    return await receive()
                consumed = True
                return {"type": "http.request", "body": bytes(buf), "more_body": False}

            next_receive = replay_body

        started = False

        async def output(m: Message) -> None:
            nonlocal started
            if m["type"] == "http.response.start":
                started = True
                m["headers"] = list(m["headers"]) + [
                    (b"cache-control", b"no-store"),
                    (b"x-content-type-options", b"nosniff"),
                    (b"referrer-policy", b"no-referrer"),
                    (
                        b"content-security-policy",
                        b"default-src 'none'; frame-ancestors 'none'; base-uri 'none'; sandbox",
                    ),
                ]
            await asyncio.wait_for(send(m), 5)

        try:
            await self.app(scope, next_receive, output)
        except (TimeoutError, OSError):
            if not started:
                await reject(503, "connection_unavailable")
        except Exception:
            # Prevent ASGI server error logs from exposing exception payloads.
            if not started:
                await reject(500, "internal_error")
            else:
                await output(
                    {"type": "http.response.body", "body": b"", "more_body": False}
                )
