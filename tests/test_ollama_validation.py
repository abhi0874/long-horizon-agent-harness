"""Drive the real adapter and engine with synthetic, offline HTTP responses."""

import json
import logging
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest
from pydantic import SecretStr

from long_horizon_agent_harness.config import RunConfig
from long_horizon_agent_harness.engine import Clock, Engine, Target
from long_horizon_agent_harness.ollama import MODEL, MODEL_DIGEST, Ollama
from long_horizon_agent_harness.replay import CheckedStore, replay
from long_horizon_agent_harness.repository import Repository
from long_horizon_agent_harness.safety import Credentials
from long_horizon_agent_harness.state import Metadata, RunStatus, TaskSpec, canonical
from long_horizon_agent_harness.tools import Registry
from long_horizon_agent_harness.workspace import Workspace


@pytest.mark.parametrize(
    ("case", "status", "count"),
    [
        ("connection", RunStatus.FAILED, 2),
        ("timeout", RunStatus.FAILED, 1),
        ("504", RunStatus.FAILED, 1),
        ("429", RunStatus.FAILED, 2),
        ("unavailable_model", RunStatus.FAILED, 2),
        ("malformed", RunStatus.FAILED, 2),
        ("bad_content", RunStatus.FAILED, 2),
        ("bad_calls", RunStatus.FAILED, 2),
        ("verbose", RunStatus.FAILED, 2),
        ("unsupported_finish", RunStatus.FAILED, 2),
        ("too_large", RunStatus.FAILED, 2),
        ("length", RunStatus.FAILED, 2),
        ("missing_usage", RunStatus.PAUSED, 1),
        ("zero_usage", RunStatus.PAUSED, 1),
    ],
)
def test_offline_adapter_settlement(
    case: str,
    status: RunStatus,
    count: int,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    caplog.set_level(logging.DEBUG)
    secret = "synthetic-" + "adapter-canary"
    creds = Credentials(SecretStr(secret))
    monkeypatch.setenv("HARNESS_GEMINI_API_KEY", secret)
    tags = {"models": [{"name": MODEL, "digest": MODEL_DIGEST}]}
    contacts: list[str] = []

    def serve(req: httpx.Request) -> httpx.Response:
        contacts.append(req.url.path)
        assert req.url.host == "127.0.0.1" and req.url.port == 11439
        assert secret not in str(req.url) + str(req.headers.raw) + req.content.decode()
        assert "Authorization" not in req.headers
        if case == "connection":
            raise httpx.ConnectError(secret)
        if case == "timeout":
            raise httpx.ReadTimeout(secret)
        if case in {"504", "429"}:
            return httpx.Response(int(case), stream=httpx.ByteStream(secret.encode()))
        if req.url.path == "/api/tags":
            raw = json.dumps({"models": []} if case == "unavailable_model" else tags)
        elif case == "malformed":
            raw = secret
        else:
            message: dict[str, object] = {
                "content": False if case == "bad_content" else '{"action":"pause"}',
                "tool_calls": {} if case == "bad_calls" else None,
            }
            if case == "verbose":
                message["content"] = '{"action":"pause"}' + " " * 65536
            finish = {"unsupported_finish": "unknown", "length": "length"}.get(
                case, "stop"
            )
            reply: dict[str, object] = {
                "model": MODEL,
                "choices": [{"message": message, "finish_reason": finish}],
            }
            if case == "zero_usage":
                reply["usage"] = {"prompt_tokens": 0, "completion_tokens": 0}
            if case == "too_large":
                reply["padding"] = "x" * 131073
            raw = json.dumps(reply)
        return httpx.Response(200, stream=httpx.ByteStream(raw.encode()))

    client = httpx.AsyncClient
    now = 2_100_000_000_000_000
    blobs = tmp_path / "blobs"
    blobs.mkdir(mode=0o700)
    with (
        closing(Repository(tmp_path / "state.db", creds)) as repo,
        closing(Workspace(blobs)) as work,
    ):
        repo.create(
            "adapter",
            "Synthetic task " + secret,
            TaskSpec(
                id="t",
                description="Write",
                acceptance=Target(path="a", sha256="0" * 64).model_dump_json(),
            ),
            RunConfig(provider="ollama", model=MODEL, max_tokens=32000),
            Metadata(model_digest=MODEL_DIGEST),
            now=now,
        )
        engine = Engine(
            repo,
            Registry(repo, work, creds, frozenset()),
            Ollama(),
            clock=Clock(lambda: now, lambda: 0),
        )
        with patch(
            "httpx.AsyncClient",
            side_effect=lambda **kw: client(transport=httpx.MockTransport(serve), **kw),
        ):
            result = engine.start()
        assert result.status == status and result.budget.steps == count
        assert contacts.count("/api/tags") == count
        attempts = repo.attempts()
        assert result.budget.held == 0
        assert result.budget.tokens == (
            0 if case == "zero_usage" else sum(a.reserved for a in attempts)
        )
        if case in {"504", "timeout"}:
            assert result.reason == "timeout"
        committed = CheckedStore.committed

        def inspect_copy(store: CheckedStore) -> None:
            for path in store.owner.directory.glob("copy.db*"):
                assert secret.encode() not in path.read_bytes()
            committed(store)

        with (
            patch.object(CheckedStore, "committed", inspect_copy),
            patch("socket.socket", side_effect=AssertionError),
            patch.object(Ollama, "generate", side_effect=AssertionError),
        ):
            assert replay(repo, work, creds) == result.revision
        assert secret not in canonical(repo.journal()) + caplog.text
        for path in tmp_path.glob("state.db*"):
            assert secret.encode() not in path.read_bytes()


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        ('{"action":"complete"}', "stop"),
        ('{"action":"pause"}', "stop"),
        ('{"action":"fail"}', "stop"),
        (
            '{"action":"tool","name":"write_file","arguments":{"path":"file"}}',
            "tool_calls",
        ),
        ('{"action":"tool","name":"run_shell","arguments":{}}', "stop"),
        ('[{"action":"complete"}]', "stop"),
    ],
)
def test_submission_review_preserves_explicit_model_choice(
    content: str, expected: str
) -> None:
    import time

    from long_horizon_agent_harness.providers import (
        Message,
        ProviderRequest,
        ToolDefinition,
    )

    request = ProviderRequest(
        model=MODEL,
        messages=(Message(role="user", content="Review"),),
        tools=(
            ToolDefinition(
                name="write_file", description="Write", parameters={"type": "object"}
            ),
        ),
        deadline_utc_us=time.time_ns() // 1000 + 5_000_000,
        max_output_tokens=512,
        submission_review=True,
    )

    async def local(
        path: str, body: dict[str, object] | None, seconds: float
    ) -> object:
        if path == "/api/tags":
            return {"models": [{"name": MODEL, "digest": MODEL_DIGEST}]}
        assert body and "tools" not in body
        fmt = json.loads(json.dumps(body["response_format"]))
        choices = fmt["json_schema"]["schema"]["anyOf"]
        assert choices[0]["properties"]["action"]["enum"] == [
            "complete",
            "pause",
            "fail",
        ]
        assert [c["properties"]["name"]["const"] for c in choices[1:]] == ["write_file"]
        return {
            "model": MODEL,
            "choices": [
                {
                    "finish_reason": "stop",
                    "message": {"role": "assistant", "content": content},
                }
            ],
            "usage": {"prompt_tokens": 20, "completion_tokens": 10},
        }

    with patch("long_horizon_agent_harness.ollama._local", local):
        result = Ollama().generate(request)
    assert result.finish_reason == expected and result.content == content
    assert result.usage and result.usage.output_tokens == 10
    assert [call.name for call in result.tool_calls] == (
        ["write_file"] if expected == "tool_calls" else []
    )
