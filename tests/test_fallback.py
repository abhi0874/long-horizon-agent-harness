import hashlib
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import pytest

from long_horizon_agent_harness.adapters import HTTPProvider
from long_horizon_agent_harness.config import GEMINI_BASE, OPENAI_BASE, RunConfig
from long_horizon_agent_harness.engine import Clock, Engine, Target
from long_horizon_agent_harness.ollama import MODEL, MODEL_DIGEST, NativeOllama, Ollama
from long_horizon_agent_harness.providers import (
    ErrorKind,
    Message,
    ProviderError,
    ProviderRequest,
    ProviderResponse,
    ToolCall,
    Usage,
)
from long_horizon_agent_harness.replay import replay
from long_horizon_agent_harness.repository import Repository
from long_horizon_agent_harness.safety import Credentials
from long_horizon_agent_harness.state import Metadata, RunStatus, TaskSpec
from long_horizon_agent_harness.tools import Registry
from long_horizon_agent_harness.workspace import Workspace


@pytest.mark.parametrize(
    "order",
    [
        "native,native",
        "compatible,native,compatible",
        "native,gemini",
        "",
        "native,openrouter",
    ],
)
def test_reject_route_lists(order: str) -> None:
    with pytest.raises(ValueError):
        RunConfig.model_validate(
            dict(provider="ollama", model=MODEL, fallback_order=order)
        )


@pytest.mark.parametrize(
    "endpoint", [OPENAI_BASE, GEMINI_BASE, "http://127.0.0.1:1234/v1"]
)
def test_no_free_entitlement_no_dispatch(endpoint: str) -> None:
    cfg = RunConfig(
        provider="gemini" if endpoint == GEMINI_BASE else "openai_compatible",
        endpoint=endpoint,
        model="free",
    )
    req = ProviderRequest(
        model="free",
        messages=(Message(role="user", content="test"),),
        deadline_utc_us=2**60,
        max_output_tokens=1,
    )
    with (
        patch("httpx.AsyncClient", side_effect=AssertionError),
        pytest.raises(ProviderError) as exc,
    ):
        HTTPProvider(cfg, Credentials()).generate(req)
    assert exc.value.kind == ErrorKind.UNSUPPORTED


@pytest.mark.parametrize(
    ("failure", "case"),
    [
        (ErrorKind.UNAVAILABLE, "resume"),
        (ErrorKind.TIMEOUT, "approval"),
        (ErrorKind.RATE_LIMIT, "success"),
        (ErrorKind.RATE_LIMIT, "sticky"),
        (ErrorKind.RATE_LIMIT, "steps"),
        (ErrorKind.RATE_LIMIT, "tokens"),
        (ErrorKind.TIMEOUT, "deadline"),
        (ErrorKind.AUTHENTICATION, "reject"),
        (ErrorKind.UNSUPPORTED, "reject"),
        (ErrorKind.UNAVAILABLE, "uncertain"),
        (ErrorKind.UNAVAILABLE, "both_failed"),
    ],
)
def test_charged_local_routes(tmp_path: Path, failure: ErrorKind, case: str) -> None:
    now = 2_100_000_000_000_000
    clock = Clock(lambda: now, lambda: 0)
    creds = Credentials()
    store = tmp_path / "blobs"
    store.mkdir(mode=0o700)
    cfg = RunConfig(
        provider="ollama",
        model=MODEL,
        fallback_order="compatible,native",
        max_retries=5,
        max_steps=1 if case == "steps" else 8,
        max_tokens=12000 if case == "tokens" else 40000,
    )
    with (
        closing(Workspace(store)) as work,
        closing(Repository(tmp_path / "state.db", creds)) as repo,
    ):
        repo.create(
            "run",
            "Write OK",
            TaskSpec(
                id="t",
                description="Write OK",
                acceptance=Target(
                    path="a", sha256=hashlib.sha256(b"OK").hexdigest()
                ).model_dump_json(),
            ),
            cfg,
            Metadata(
                model_digest=MODEL_DIGEST,
                allowed_tools=("write_file",),
                approval_tools=("write_file",) if case == "approval" else (),
            ),
            now=now,
        )
        registry = Registry(repo, work, creds, frozenset({"write_file"}))
        engine = Engine(repo, registry, Ollama(), clock=clock)
        seen = []

        def first(req: ProviderRequest) -> ProviderResponse:
            nonlocal now
            seen.append(req)
            if case == "deadline":
                now = req.deadline_utc_us
            raise ProviderError(failure)

        def second(req: ProviderRequest) -> ProviderResponse:
            if case == "sticky" and req != seen[0]:
                return ProviderResponse(
                    model=MODEL, finish_reason="stop", content='{"action":"pause"}'
                )
            assert req == seen[0]
            if case == "both_failed":
                raise ProviderError(ErrorKind.UNAVAILABLE)
            return ProviderResponse(
                model=MODEL,
                finish_reason="tool_calls",
                tool_calls=(
                    ToolCall(
                        name="write_file",
                        arguments={
                            "path": "a",
                            "text": "more" if case == "sticky" else "OK",
                            "expected": None,
                        },
                    ),
                ),
                usage=Usage(source="fixture", input_tokens=5, output_tokens=3),
            )

        class Interrupted(BaseException):
            pass

        def interrupt() -> None:
            attempts = repo.attempts()
            if attempts and (
                (case == "resume" and attempts[0].result) or case == "uncertain"
            ):
                raise Interrupted

        with (
            patch.object(Ollama, "generate", side_effect=first) as primary,
            patch.object(NativeOllama, "generate", side_effect=second) as alternate,
        ):
            if case in {"resume", "uncertain"}:
                with (
                    patch.object(repo, "committed", side_effect=interrupt),
                    pytest.raises(Interrupted),
                ):
                    engine.start()
                with closing(Repository(tmp_path / "state.db", creds)) as reopened:
                    run = Engine(
                        reopened,
                        Registry(reopened, work, creds, registry.allowed),
                        Ollama(),
                        clock=clock,
                    ).resume()
            else:
                run = engine.start()
            if case == "approval":
                assert not repo.artifacts() and repo.approvals()[0].status == "pending"
                run = engine.decide(repo.approvals()[0].id, True)
            succeeds = case in {"resume", "success", "approval"}
            assert alternate.call_count == (
                2 if case == "sticky" else int(succeeds or case == "both_failed")
            )
            assert primary.call_count == int(case != "uncertain")
            assert (run.status == RunStatus.SUCCEEDED) == succeeds
            assert (run.status == RunStatus.EXHAUSTED) == (case in {"steps", "tokens"})
            if case in {"uncertain", "sticky"}:
                assert run.status == RunStatus.PAUSED
            if succeeds:
                assert work.read(repo.artifacts()[0]) == b"OK"
            assert run.budget.steps == len(repo.attempts()) and run.budget.held == 0
            total = sum(
                a.reserved
                if a.input_tokens is None
                else a.input_tokens + (a.output_tokens or 0)
                for a in repo.attempts()
            )
            assert run.budget.tokens == total
        with patch("socket.socket", side_effect=AssertionError):
            assert replay(repo, work, creds) == run.revision


@pytest.mark.parametrize("native", [True, False])
def test_wrong_digest_blocks_both_routed_transports(native: bool) -> None:
    adapter = NativeOllama() if native else Ollama(strict_identity=True)
    req = ProviderRequest(
        model=MODEL,
        messages=(Message(role="user", content="test"),),
        deadline_utc_us=2**60,
        max_output_tokens=1,
    )
    with (
        patch(
            "long_horizon_agent_harness.ollama._local",
            return_value={"models": [{"name": MODEL, "digest": "other"}]},
        ) as wire,
        pytest.raises(ProviderError) as exc,
    ):
        adapter.generate(req)
    assert exc.value.kind == ErrorKind.UNSUPPORTED
    assert wire.call_count == 1 and wire.call_args.args[0] == "/api/tags"
