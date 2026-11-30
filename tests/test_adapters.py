import hashlib
import json
import time
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest
from pydantic import SecretStr
from typer.testing import CliRunner

from long_horizon_agent_harness.adapters import HTTPProvider
from long_horizon_agent_harness.cli import app
from long_horizon_agent_harness.config import OPENAI_BASE, RunConfig, load_config
from long_horizon_agent_harness.providers import (
    ErrorKind,
    Message,
    ProviderError,
    ProviderRequest,
    ToolDefinition,
)
from long_horizon_agent_harness.repository import Repository
from long_horizon_agent_harness.safety import Credentials

KEY = "synthetic-" + "adapter-canary"
CREDS = Credentials(SecretStr(KEY), SecretStr(KEY))
TOOL = ToolDefinition(
    name="write_file", description="Write", parameters={"type": "object"}
)
ARGS = {"path": "proof.txt", "text": "OK", "expected": None}


def request() -> ProviderRequest:
    return ProviderRequest(
        model="fixture",
        messages=(
            Message(role="system", content="policy"),
            Message(role="user", content="synthetic"),
        ),
        tools=(TOOL,),
        max_output_tokens=64,
        deadline_utc_us=time.time_ns() // 1000 + 10000000,
    )


def config(gemini: bool) -> RunConfig:
    return RunConfig(
        provider="gemini" if gemini else "openai_compatible",
        endpoint=None if gemini else OPENAI_BASE,
        model="fixture",
    )


def success(gemini: bool, usage: bool) -> dict[str, object]:
    if gemini:
        return {
            "candidates": [
                {
                    "finishReason": "STOP",
                    "content": {
                        "role": "model",
                        "parts": [
                            {"functionCall": {"name": "write_file", "args": ARGS}}
                        ],
                    },
                }
            ],
            **(
                {
                    "usageMetadata": {
                        "promptTokenCount": 3,
                        "candidatesTokenCount": 2,
                        "thoughtsTokenCount": 1,
                        "totalTokenCount": 6,
                    }
                }
                if usage
                else {}
            ),
        }
    return {
        "choices": [
            {
                "finish_reason": "tool_calls",
                "message": {
                    "role": "assistant",
                    "tool_calls": [
                        {
                            "type": "function",
                            "function": {
                                "name": "write_file",
                                "arguments": json.dumps(ARGS),
                            },
                        }
                    ],
                },
            }
        ],
        "model": "fixture",
        **({"usage": {"prompt_tokens": 3, "completion_tokens": 3}} if usage else {}),
    }


@pytest.mark.parametrize("gemini", [True, False])
@pytest.mark.parametrize("usage", [True, False])
def test_tool_trial_replays(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, gemini: bool, usage: bool
) -> None:
    cfg = config(gemini)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HARNESS_PROVIDER", cfg.provider)
    monkeypatch.setenv("HARNESS_MODEL", "fixture")
    monkeypatch.setenv("HARNESS_OPENAI_API_KEY", KEY)
    monkeypatch.setenv("HARNESS_GEMINI_API_KEY", KEY)
    if cfg.endpoint:
        monkeypatch.setenv("HARNESS_ENDPOINT", cfg.endpoint)
    calls = []

    def handler(r: httpx.Request) -> httpx.Response:
        calls.append(r)
        assert KEY not in str(r.url) and KEY.encode() not in r.content
        body = json.loads(r.content)
        if gemini:
            assert (
                r.headers["x-goog-api-key"] == KEY and "authorization" not in r.headers
            )
            assert r.url.path == "/v1beta/models/fixture:generateContent"
            assert (
                body["systemInstruction"]
                and body["tools"][0]["functionDeclarations"][0]["parametersJsonSchema"]
            )
        else:
            assert (
                r.headers["authorization"] == "Bearer " + KEY
                and "x-goog-api-key" not in r.headers
            )
            assert (
                r.url.path == "/v1/chat/completions"
                and body["tools"][0]["type"] == "function"
            )
        return httpx.Response(200, json=success(gemini, usage))

    runner = CliRunner()
    with patch(
        "long_horizon_agent_harness.cli.HTTPProvider",
        side_effect=lambda c, k: HTTPProvider(
            c, k, transport=httpx.MockTransport(handler)
        ),
    ):
        assert (
            runner.invoke(
                app,
                [
                    "submit",
                    "run",
                    "Write OK",
                    "proof.txt",
                    hashlib.sha256(b"OK").hexdigest(),
                ],
            ).exit_code
            == 0
        )
        result = runner.invoke(app, ["execute", "run"])
        assert result.exit_code == 0, result.output
        assert len(calls) == 1
    with closing(Repository(tmp_path / "run/state.db", CREDS, readonly=True)) as repo:
        run = repo.run()
        assert (
            run.status.value == "succeeded"
            and run.budget.steps == 2
            and run.budget.held == 0
        )
        assert run.budget.tokens == (6 if usage else 8192 + cfg.max_output_tokens)
    with patch("socket.socket", side_effect=AssertionError):
        assert runner.invoke(app, ["replay", "run"]).exit_code == 0
    assert all(
        KEY.encode() not in f.read_bytes()
        for f in (tmp_path / "run").rglob("*")
        if f.is_file()
    )


@pytest.mark.parametrize("gemini", [True, False])
@pytest.mark.parametrize(
    ("status", "kind"),
    [
        (401, ErrorKind.AUTHENTICATION),
        (429, ErrorKind.RATE_LIMIT),
        (504, ErrorKind.TIMEOUT),
        (503, ErrorKind.UNAVAILABLE),
        (400, ErrorKind.UNSUPPORTED),
        (200, ErrorKind.MALFORMED_RESPONSE),
    ],
)
def test_errors(gemini: bool, status: int, kind: ErrorKind) -> None:
    adapter = HTTPProvider(
        config(gemini),
        CREDS,
        transport=httpx.MockTransport(lambda _: httpx.Response(status, text=KEY)),
    )
    with pytest.raises(ProviderError) as caught:
        adapter.generate(request())
    assert caught.value.kind == kind and KEY not in str(caught.value)


@pytest.mark.parametrize("gemini", [True, False])
def test_structured_review(gemini: bool) -> None:
    decision = '{"action":"complete"}'

    def handle(r: httpx.Request) -> httpx.Response:
        body = json.loads(r.content)
        assert "tools" not in body
        if gemini:
            assert body["generationConfig"]["responseJsonSchema"]
            return httpx.Response(
                200,
                json={
                    "candidates": [
                        {
                            "finishReason": "STOP",
                            "content": {"role": "model", "parts": [{"text": decision}]},
                        }
                    ]
                },
            )
        assert body["response_format"]["type"] == "json_schema"
        return httpx.Response(
            200,
            json={
                "model": "fixture",
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"role": "assistant", "content": decision},
                    }
                ],
            },
        )

    result = HTTPProvider(
        config(gemini), CREDS, transport=httpx.MockTransport(handle)
    ).generate(request().model_copy(update={"submission_review": True}))
    assert (
        result.finish_reason == "stop"
        and result.content == decision
        and result.usage is None
    )


@pytest.mark.parametrize(
    "endpoint",
    [
        "http://localhost:8000/v1",
        "https://api.openai.com/v1?credential=x",
        "https://api.openai.com@elsewhere/v1",
        "http://127.0.0.1:70000/v1",
    ],
)
def test_endpoint_boundary(tmp_path: Path, endpoint: str) -> None:
    with pytest.raises(ValueError):
        load_config(
            tmp_path / "missing",
            environ={
                "HARNESS_PROVIDER": "openai_compatible",
                "HARNESS_MODEL": "fixture",
                "HARNESS_ENDPOINT": endpoint,
            },
        )


@pytest.mark.parametrize("gemini", [True, False])
def test_deadline_and_transport_failures(gemini: bool) -> None:
    seen = []

    def timeout(r: httpx.Request) -> httpx.Response:
        seen.append(r.url)
        raise httpx.ReadTimeout(KEY)

    adapter = HTTPProvider(
        config(gemini), CREDS, transport=httpx.MockTransport(timeout)
    )
    for req in (request().model_copy(update={"deadline_utc_us": 1}), request()):
        with pytest.raises(ProviderError) as caught:
            adapter.generate(req)
        assert caught.value.kind == ErrorKind.TIMEOUT and KEY not in str(caught.value)
    assert len(seen) == 1


@pytest.mark.parametrize("gemini", [True, False])
def test_secret_rejected_in_prompt_and_return(gemini: bool) -> None:
    def echo(_: httpx.Request) -> httpx.Response:
        reply = json.loads(json.dumps(success(gemini, True)).replace("proof.txt", KEY))
        return httpx.Response(200, json=reply)

    adapter = HTTPProvider(config(gemini), CREDS, transport=httpx.MockTransport(echo))
    with pytest.raises(ProviderError) as raw:
        adapter.generate(
            request().model_copy(
                update={"messages": (Message(role="user", content=KEY),)}
            )
        )
    assert raw.value.kind == ErrorKind.REDACTED_DECISION
    with pytest.raises(ProviderError) as reply:
        adapter.generate(request())
    assert (
        reply.value.kind == ErrorKind.REDACTED_ACTION
        and reply.value.usage
        and reply.value.usage.output_tokens == 3
    )
    assert KEY not in str(reply.value)


@pytest.mark.parametrize("gemini", [False, True])
def test_missing_credential_rejected_before_transport(gemini: bool) -> None:
    def unexpected(_: httpx.Request) -> httpx.Response:
        pytest.fail("Unexpected dispatch")

    adapter = HTTPProvider(
        config(gemini), Credentials(), transport=httpx.MockTransport(unexpected)
    )
    with pytest.raises(ProviderError) as caught:
        adapter.generate(request())
    assert caught.value.kind == ErrorKind.AUTHENTICATION


def test_compatible_accepts_local_model_tag() -> None:
    assert (
        RunConfig(
            provider="openai_compatible",
            endpoint="http://127.0.0.1:11439/v1",
            model="qwen3.8:latest",
        ).model
        == "qwen3.8:latest"
    )
    with pytest.raises(ValueError):
        RunConfig(provider="gemini", model="qwen3.8:latest")
