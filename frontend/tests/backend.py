"""Private browser-test launcher. Send its one-use link only through the test pipe."""

import hashlib
import json
import os
import socket
import sys
import tempfile
import threading
import time
from contextlib import ExitStack, closing
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from unittest.mock import patch

import uvicorn

from long_horizon_agent_harness.config import RunConfig
from long_horizon_agent_harness.engine import Clock, Engine, Target
from long_horizon_agent_harness.ollama import MODEL, MODEL_DIGEST, Ollama
from long_horizon_agent_harness.providers import (
    ProviderRequest,
    ProviderResponse,
    ToolCall,
    Usage,
)
from long_horizon_agent_harness.repository import Repository
from long_horizon_agent_harness.safety import Credentials
from long_horizon_agent_harness.state import Metadata, RunStatus, TaskSpec
from long_horizon_agent_harness.tools import Registry
from long_horizon_agent_harness.web.api import create_app
from long_horizon_agent_harness.workspace import Workspace


class Proof:
    def __init__(self, release: Path | None = None) -> None:
        self.release = release

    def generate(self, request: ProviderRequest) -> ProviderResponse:
        if self.release:
            deadline = time.monotonic() + 25
            while not self.release.exists():
                if time.monotonic() > deadline:
                    raise TimeoutError("Browser fixture release timed out")
                time.sleep(0.05)
        return ProviderResponse(
            model=request.model,
            finish_reason="tool_calls",
            tool_calls=(
                ToolCall(
                    name="write_file",
                    arguments={"path": "proof.txt", "text": "OK", "expected": None},
                ),
            ),
            usage=Usage(source="fixture", input_tokens=704, output_tokens=30),
        )


def gemini_proof(release: Path, config: RunConfig, creds: Credentials) -> Proof:
    assert config.provider == "gemini" and config.gemini_consent
    assert creds.gemini_api_key
    return Proof(release)


def seed(root: Path) -> None:
    now = datetime.now(UTC)
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    names = [
        "Archive index",
        "Citation audit",
        "Weekly research digest",
        "Validate project files",
        "Summarize field notes",
        "Review source citations",
        "Build the release notes",
        "Verify artifact hashes",
    ]
    for i, goal in enumerate(names):
        stamp = int(
            (
                midnight.timestamp()
                + (now - midnight).total_seconds()
                * (0.08, 0.23, 0.37, 0.38, 0.61, 0.62, 0.63, 0.92)[i]
            )
            * 1e6
        )
        folder = root / str(i)
        folder.mkdir(mode=0o700)
        blobs = folder / "blobs"
        blobs.mkdir(mode=0o700)
        creds = Credentials()
        with (
            closing(Repository(folder / "state.db", creds)) as repo,
            closing(Workspace(blobs)) as work,
        ):
            repo.create(
                "fixture-" + str(i),
                goal,
                TaskSpec(
                    id="proof",
                    description=goal,
                    acceptance=Target(
                        path="proof.txt", sha256=hashlib.sha256(b"OK").hexdigest()
                    ).model_dump_json(),
                ),
                RunConfig(),
                Metadata(allowed_tools=("write_file",)),
                now=stamp,
            )
            if i in (3, 6):
                repo.transition(
                    repo.run().revision,
                    RunStatus.RUNNING,
                    now=stamp,
                    evidence="fixture started",
                )
            elif i == 1:
                repo.transition(
                    repo.run().revision,
                    RunStatus.CANCELLED,
                    now=stamp,
                    evidence="fixture cancelled",
                )
            else:

                def fixture_time(value: int = stamp) -> int:
                    return value

                result = Engine(
                    repo,
                    Registry(
                        repo,
                        work,
                        creds,
                        frozenset({"write_file"}),
                        wall_us=fixture_time,
                    ),
                    Proof(),
                    clock=Clock(fixture_time, lambda: 0),
                ).start()
                assert result.status == RunStatus.SUCCEEDED, (
                    result.status,
                    result.reason,
                    [a.status for a in repo.attempts()],
                )


def seed_outcomes(root: Path) -> None:
    for status in (RunStatus.PAUSED, RunStatus.FAILED, RunStatus.EXHAUSTED):
        folder = root / status.value
        folder.mkdir(mode=0o700)
        (folder / "blobs").mkdir(mode=0o700)
        now = time.time_ns() // 1000
        with closing(Repository(folder / "state.db", Credentials())) as repo:
            repo.create(
                status.value,
                "Inspect " + status.value + " run",
                TaskSpec(
                    id="deliver",
                    description="Verify the artifact",
                    acceptance=Target(
                        path="proof.txt", sha256=hashlib.sha256(b"OK").hexdigest()
                    ).model_dump_json(),
                ),
                RunConfig(),
                Metadata(),
                now=now,
            )
            repo.transition(repo.run().revision, RunStatus.RUNNING, now=now)
            repo.transition(
                repo.run().revision,
                status,
                now=repo.run().budget.deadline_us
                if status == RunStatus.EXHAUSTED
                else now,
                evidence="Fixture " + status.value,
            )


def main() -> None:
    mock = "--mock-composer" in sys.argv
    gemini = mock and "--gemini-fixture" in sys.argv
    if gemini:
        os.environ["HARNESS_GEMINI_API_KEY"] = "synthetic-browser-" + "gemini"

    with (
        tempfile.TemporaryDirectory() as root,
        socket.socket() as sock,
        ExitStack() as stack,
    ):
        if mock:
            stack.enter_context(
                patch(
                    "long_horizon_agent_harness.web.api._local",
                    return_value={
                        "models": []
                        if gemini
                        else [{"name": MODEL, "digest": MODEL_DIGEST}]
                    },
                )
            )
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        app = create_app(
            Path(root),
            port,
            ui=Path("out"),
            provider=partial(Proof, Path(root) / "release") if mock else Ollama,
            enable_gemini=gemini,
            gemini_model="gemini-3.5-flash-lite",
            gemini_provider=partial(gemini_proof, Path(root) / "release")
            if gemini
            else None,
        )
        server = uvicorn.Server(
            uvicorn.Config(
                app, access_log=False, proxy_headers=False, log_level="warning"
            )
        )
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]})
        thread.start()
        try:
            print(
                f"http://127.0.0.1:{port}/#ticket={app.state.gate.issue()}", flush=True
            )
            command = sys.stdin.readline().strip()
            if mock and command == "release":
                (Path(root) / "release").touch()
                command = sys.stdin.readline().strip()
            if command == "seed":
                seed(Path(root))
                print("seeded", flush=True)
                if sys.stdin.readline().strip() == "outcomes":
                    seed_outcomes(Path(root))
                    print("outcomes committed", flush=True)
                    sys.stdin.readline()
            elif command == "verify":
                stores = list(Path(root).glob("*/state.db"))
                assert len(stores) == 1
                with (
                    closing(
                        Repository(stores[0], Credentials(), readonly=True)
                    ) as repo,
                    closing(Workspace(stores[0].parent / "blobs")) as work,
                ):
                    r = repo.run()
                    assert r.config["provider"] == ("gemini" if gemini else "ollama")
                    if gemini:
                        assert r.config["model"] == "gemini-3.5-flash-lite"
                    artifacts = repo.artifacts()
                    expected = b"OK" if mock else b"ORBIT-7"
                    assert r.status == RunStatus.SUCCEEDED and len(artifacts) == 1
                    artifact = artifacts[0]
                    assert (
                        artifact.path == "proof.txt" and work.read(artifact) == expected
                    )
                    assert artifact.digest == hashlib.sha256(expected).hexdigest()
                    attempts = repo.attempts()
                    assert len(attempts) == r.budget.steps == 2 and r.budget.held == 0
                    usage = sum(
                        (a.input_tokens or 0) + (a.output_tokens or 0) for a in attempts
                    )
                    token_limit = r.config["max_tokens"]
                    assert (
                        isinstance(token_limit, int)
                        and 0 < usage == r.budget.tokens <= token_limit
                    )
                    print(
                        json.dumps(
                            {
                                "steps": len(attempts),
                                "tokens": usage,
                                "events": [e["seq"] for e in repo.journal()],
                                "held": r.budget.held,
                                "bytes": len(expected),
                                "digest": artifact.digest,
                            }
                        ),
                        flush=True,
                    )
                    if sys.stdin.readline().strip() == "expire" and mock:
                        (session,) = app.state.gate.sessions.values()
                        session.active -= 1801
                        print("idle deadline elapsed", flush=True)
                        sys.stdin.readline()
        finally:
            server.should_exit = True
            thread.join()


if __name__ == "__main__":
    main()
