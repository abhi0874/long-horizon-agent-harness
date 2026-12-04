"""Spawn-only IPC. The mutator owns both lock and SQLite connection throughout."""

import multiprocessing as mp
import os
import re
import secrets
import threading
import time
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
from multiprocessing.connection import Connection
from multiprocessing.process import BaseProcess
from pathlib import Path
from typing import Any

from ..command_service import execution_engine, operator_stop
from ..config import GeminiModel, RunConfig
from ..ollama import Ollama
from ..ownership import Conflict
from ..providers import Provider
from ..replay import Divergence, replay
from ..safety import Credentials
from ..trace import render
from . import contracts as c
from . import views
from .security import display
from .store import Catalog, Entry

GeminiFactory = Callable[[RunConfig, Credentials], Provider]


class YieldWorker(Exception):
    pass


def mutate(
    pipe: Connection,
    root: Path,
    creds: Credentials,
    e: Entry,
    action: c.Action,
    revision: int,
    approval_id: str,
    binding: str,
    tools: frozenset[str],
    provider: Callable[[], Provider],
    gemini_provider: GeminiFactory | None,
    gemini_model: GeminiModel | None,
) -> None:
    os.umask(0o077)
    stop = threading.Event()
    cancel = threading.Event()

    def listen(cat: Catalog) -> None:
        try:
            while True:
                msg = pipe.recv_bytes(32)
                with cat.opened(e) as (snapshot, _):
                    run = snapshot.run()
                    if (
                        msg != f"cancel:{run.revision}".encode()
                        or run.status in views.TERMINAL
                    ):
                        pipe.send_bytes(b"stale")
                        continue
                cancel.set()
                stop.set()
                pipe.send_bytes(b"received")
                return
        except (EOFError, OSError, ValueError):
            pass
        finally:
            stop.set()

    def boundary() -> None:
        if stop.is_set():
            raise YieldWorker

    try:
        with (
            closing(Catalog(root, creds)) as cat,
            cat.opened(e, writer=True) as (repo, work),
        ):
            r = repo.run()
            cfg = views.supported(repo, tools)
            if (
                r.revision != revision
                or cfg is None
                or not views.provider_enabled(cfg, gemini_model)
                or r.status in views.TERMINAL
            ):
                raise Conflict("Stale or restricted run")
            if action == "resume" and r.phase.value == "await_approval":
                raise Conflict("Approval required")
            if action == "approve":
                a = views.approval(repo, approval_id, display(creds))
                if not a.decidable or a.binding != binding:
                    raise Conflict("Approval changed")
            engine = execution_engine(
                repo,
                creds,
                work,
                provider(),
                recovering=action == "resume",
                approval=approval_id or None,
                gemini_provider=gemini_provider,
            )
            engine.before_admission = boundary
            pipe.send_bytes(b"ready")
            threading.Thread(target=listen, args=(cat,), daemon=True).start()
            try:
                if action == "execute":
                    engine.start()
                elif action == "approve":
                    engine.decide(approval_id, True)
                else:
                    engine.resume()
            except YieldWorker:
                pass
            if (
                cancel.is_set()
                and repo.run().status not in views.TERMINAL
                and repo.run().phase.value != "intent"
            ):
                operator_stop(repo, "cancel")
    except Exception:
        try:
            pipe.send_bytes(b"conflict")
        except OSError:
            pass
    finally:
        pipe.close()


def inspect_job(
    pipe: Connection,
    root: Path,
    creds: Credentials,
    e: Entry,
    revision: int,
    trace: bool,
) -> None:
    try:
        with closing(Catalog(root, creds)) as cat, cat.opened(e) as (repo, work):
            if repo.run().revision != revision:
                raise Conflict("Revision changed")
            views.preflight(repo)
            if trace:
                page = render(repo, display(creds)).encode()
                if len(page) > 8 << 20:
                    raise c.TooLarge
                pipe.send(("trace", page))
            else:
                pipe.send(("matched", replay(repo, work, creds)))
    except Divergence as exc:
        pipe.send(("diverged", str(exc)))
    except c.TooLarge:
        pipe.send(("large", None))
    except Exception:
        pipe.send(("error", None))
    finally:
        pipe.close()


@dataclass
class Child:
    process: BaseProcess
    pipe: Connection


@dataclass
class Job:
    owner: str
    result: c.JobView
    started: float
    child: Child


class Supervisor:
    def __init__(
        self,
        root: Path,
        creds: Credentials,
        tools: frozenset[str],
        provider: Callable[[], Provider] = Ollama,
        gemini_provider: GeminiFactory | None = None,
        gemini_model: GeminiModel | None = None,
    ) -> None:
        self.root = root
        self.creds = creds
        self.tools = tools
        self.provider = provider
        self.gemini_provider = gemini_provider
        self.gemini_model = gemini_model
        self.ctx = mp.get_context("spawn")
        self.lock = threading.RLock()
        self.workers: dict[str, Child] = {}
        self.jobs: dict[str, Job] = {}
        self.closed = False
        self.stopping = threading.Event()

    def reap(self) -> None:
        while not self.stopping.wait(1):
            self.busy("")
            with self.lock:
                self.expire()

    def spawn(self, target: Callable[..., None], *args: Any) -> Child:
        if self.closed:
            raise Conflict("Service closing")
        parent, child = self.ctx.Pipe()
        proc = self.ctx.Process(
            target=target, args=(child, self.root, self.creds, *args)
        )
        try:
            proc.start()
        except BaseException:
            parent.close()
            raise
        finally:
            child.close()
        return Child(proc, parent)

    def busy(self, key: str) -> bool:
        with self.lock:
            for k, ch in list(self.workers.items()):
                if not ch.process.is_alive():
                    ch.process.join()
                    ch.pipe.close()
                    ch.process.close()
                    del self.workers[k]
            return key in self.workers

    def start(
        self, e: Entry, action: c.Action, rev: int, aid: str = "", binding: str = ""
    ) -> c.Ack:
        with self.lock:
            busy = self.busy(e.key)
            if action == "cancel" and busy:
                ch = self.workers[e.key]
                try:
                    ch.pipe.send_bytes(f"cancel:{rev}".encode())
                    if not ch.pipe.poll(3) or ch.pipe.recv_bytes() != b"received":
                        raise Conflict("Refresh status")
                except (OSError, EOFError):
                    raise Conflict("Worker finished") from None
            else:
                if action == "cancel":
                    raise Conflict("Worker finished")
                if busy:
                    raise Conflict("Run is busy")
                if len(self.workers) >= 2:
                    raise c.Overloaded
                ch = self.spawn(
                    mutate,
                    e,
                    action,
                    rev,
                    aid,
                    binding,
                    self.tools,
                    self.provider,
                    self.gemini_provider,
                    self.gemini_model,
                )
                self.workers[e.key] = ch
                try:
                    ready = ch.pipe.poll(10) and ch.pipe.recv_bytes() == b"ready"
                except (OSError, EOFError):
                    ready = False
                if not ready:
                    ch.pipe.close()
                    ch.process.join(1)
                    self.busy(e.key)
                    raise Conflict("Worker admission failed")
            return c.Ack(run=e.key, accepted_revision=rev, action=action)

    def inspect(self, e: Entry, rev: int, owner: str, trace: bool) -> tuple[str, Job]:
        with self.lock:
            self.expire()
            if (
                sum(j.result.state == "running" for j in self.jobs.values()) >= 2
                or len(self.jobs) >= 128
            ):
                raise c.Overloaded
            ch = self.spawn(inspect_job, e, rev, trace)
            key = secrets.token_hex(16)
            job = Job(
                owner, c.JobView(state="running", revision=rev), time.monotonic(), ch
            )
            self.jobs[key] = job
            return key, job

    def finish(self, key: str, job: Job, trace: bool) -> bytes | None:
        """Drain/close even if the requesting browser disconnects."""
        result = c.JobView(
            state="error",
            revision=job.result.revision,
            diagnostic="Inspection unavailable",
        )
        data = None
        try:
            if job.child.pipe.poll(60):
                state, value = job.child.pipe.recv()
                if state == "matched":
                    result = c.JobView(
                        state=state, revision=result.revision, events=value
                    )
                elif state == "diverged":
                    match = re.search(r"sequence (\d+)", value)
                    result = c.JobView(
                        state=state,
                        revision=result.revision,
                        first_seq=int(match[1]) if match else None,
                        diagnostic=self.creds.scrub_text(value)[:512],
                    )
                elif state == "trace" and isinstance(value, bytes):
                    data = value
                elif state == "large":
                    raise c.TooLarge
        except (EOFError, OSError):
            pass
        finally:
            with self.lock:
                p = job.child.process
                p.join(0.2)
                if p.is_alive():
                    p.terminate()
                    p.join()
                job.child.pipe.close()
                p.close()
                job.result = result
                if trace:
                    self.jobs.pop(key, None)
        return data

    def expire(self) -> None:
        for key, j in list(self.jobs.items()):
            if j.result.state != "running" and time.monotonic() - j.started > 600:
                del self.jobs[key]

    def revoke(self, owner: str) -> None:
        with self.lock:
            for key, j in list(self.jobs.items()):
                if j.owner == owner:
                    if j.result.state == "running":
                        j.child.process.terminate()
                    del self.jobs[key]

    def close(self) -> None:
        self.stopping.set()
        with self.lock:
            self.closed = True
            for ch in self.workers.values():
                ch.pipe.close()
            for j in list(self.jobs.values()):
                self.revoke(j.owner)
        # EOF wakes every worker. Retain ownership until its bounded operation settles.
        for ch in list(self.workers.values()):
            ch.process.join()
            ch.process.close()
        self.workers.clear()
