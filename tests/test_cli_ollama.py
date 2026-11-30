import asyncio
import hashlib
import json
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from typer.testing import CliRunner

from long_horizon_agent_harness.cli import app, opened
from long_horizon_agent_harness.ollama import MODEL, MODEL_DIGEST, Ollama, _local
from long_horizon_agent_harness.providers import (
    ErrorKind,
    Message,
    ProviderError,
    ProviderRequest,
    ProviderResponse,
    ToolCall,
)
from long_horizon_agent_harness.safety import Credentials


def test_local_completion_contract() -> None:
    req = ProviderRequest(
        model=MODEL,
        messages=(Message(role="user", content="fixture"),),
        max_output_tokens=64,
        deadline_utc_us=2100000000000000,
    )
    response = {
        "model": MODEL,
        "choices": [
            {
                "finish_reason": "tool_calls",
                "message": {
                    "content": "",
                    "tool_calls": [
                        {
                            "type": "function",
                            "function": {
                                "name": "read_file",
                                "arguments": '{"path":"a"}',
                            },
                        }
                    ],
                },
            }
        ],
        "usage": {"prompt_tokens": 3},
    }
    with patch(
        "long_horizon_agent_harness.ollama._local", new_callable=AsyncMock
    ) as network:
        network.side_effect = [
            {"models": [{"name": MODEL, "digest": MODEL_DIGEST}]},
            response,
        ]
        adapter = Ollama()
        network.assert_not_called()
        actual = adapter.generate(req)
        assert (
            actual.tool_calls[0].arguments == {"path": "a"}
            and actual.usage
            and actual.usage.output_tokens is None
        )
        path, payload, _ = network.call_args.args
        assert path == "/v1/chat/completions" and payload["max_tokens"] == 64


@pytest.mark.parametrize("error", ["missing_digest", "duplicate_keys"])
def test_adapter_rejects_invalid_service_output(error: str) -> None:
    with patch(
        "long_horizon_agent_harness.ollama._local", new_callable=AsyncMock
    ) as network:
        tags = {
            "models": [
                {
                    "name": MODEL,
                    "digest": "other" if error == "missing_digest" else MODEL_DIGEST,
                }
            ]
        }
        with pytest.raises(ProviderError) as exc:
            adapter = Ollama()
            network.side_effect = [
                tags,
                {
                    "choices": [
                        {
                            "message": {
                                "tool_calls": [
                                    {
                                        "function": {
                                            "name": "read_file",
                                            "arguments": '{"path":"a","path":"b"}',
                                        }
                                    }
                                ]
                            }
                        }
                    ]
                },
            ]
            adapter.generate(
                ProviderRequest(
                    model=MODEL,
                    messages=(Message(role="user", content="fixture"),),
                    max_output_tokens=10,
                    deadline_utc_us=2100000000000000,
                )
            )
        assert exc.value.kind == (
            ErrorKind.UNAVAILABLE
            if error == "missing_digest"
            else ErrorKind.MALFORMED_RESPONSE
        )


@pytest.mark.parametrize("decision", ["approve", "deny", "cancel"])
def test_cli_ownership_status_and_decisions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, decision: str
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HARNESS_PROVIDER", "ollama")
    runner = CliRunner()
    where = tmp_path / "run"
    with patch("long_horizon_agent_harness.cli.Ollama") as adapter:
        adapter.return_value.generate.return_value = ProviderResponse(
            model=MODEL,
            finish_reason="tool_calls",
            tool_calls=(
                ToolCall(
                    name="write_file",
                    arguments={"path": "p", "text": "OK", "expected": None},
                ),
            ),
        )
        assert (
            runner.invoke(
                app,
                [
                    "submit",
                    str(where),
                    "Write OK",
                    "p",
                    hashlib.sha256(b"OK").hexdigest(),
                    "--require-approval",
                    "write_file",
                ],
            ).exit_code
            == 0
        )
        adapter.assert_not_called()
        with opened(where, Credentials(), writer=True) as repo:
            before = repo.state_hash()
            assert runner.invoke(app, ["cancel", str(where)]).exit_code != 0
            assert (
                json.loads(runner.invoke(app, ["status", str(where)]).stdout)["state"]
                == "ready"
            )
            assert repo.state_hash() == before
        paused = runner.invoke(app, ["execute", str(where)])
        data = json.loads(paused.stdout)
        assert data["state"] == "paused"
        args = [decision, str(where)]
        if decision != "cancel":
            args.append(data["pending"][0]["id"])
        final = runner.invoke(app, args)
        assert final.exit_code == 0
        assert json.loads(final.stdout)["state"] == (
            "succeeded" if decision == "approve" else "cancelled"
        )
        assert runner.invoke(app, ["execute", str(where)]).exit_code != 0
        with patch("long_horizon_agent_harness.cli.Ollama", side_effect=AssertionError):
            assert runner.invoke(app, ["resume", str(where)]).exit_code == 0
            matched = runner.invoke(app, ["replay", str(where)])
            assert matched.exit_code == 0 and "Replay matched" in matched.stdout


def test_digest_check_shares_generation_deadline() -> None:
    request = ProviderRequest(
        model=MODEL,
        messages=(Message(role="user", content="fixture"),),
        max_output_tokens=10,
        deadline_utc_us=1_000_000,
    )
    with (
        patch(
            "long_horizon_agent_harness.ollama._local", new_callable=AsyncMock
        ) as network,
        patch("time.time_ns", side_effect=[900_000_000, 1_000_000_000]),
    ):
        network.return_value = {"models": [{"name": MODEL, "digest": MODEL_DIGEST}]}
        with pytest.raises(ProviderError) as exc:
            Ollama().generate(request)
        assert exc.value.kind == ErrorKind.TIMEOUT
        network.assert_awaited_once_with("/api/tags", None, 0.1)


@pytest.mark.parametrize(
    ("mode", "base"),
    [
        (None, "http://127.0.0.1:11439"),
        ("desktop", "http://host.docker.internal:11439"),
    ],
)
def test_local_transport_endpoints(
    mode: str | None, base: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    if mode:
        monkeypatch.setenv("HARNESS_CONTAINER_MODE", mode)
    else:
        monkeypatch.delenv("HARNESS_CONTAINER_MODE", raising=False)
    with patch("httpx.AsyncClient", side_effect=OSError("synthetic")) as client:
        with pytest.raises(OSError):
            asyncio.run(_local("/api/tags", None, 1))
    assert client.call_args.kwargs["base_url"] == base
    assert client.call_args.kwargs["trust_env"] is False
    assert client.call_args.kwargs["follow_redirects"] is False


@pytest.mark.parametrize("mode", ["offline", "https://example.invalid"])
def test_container_transport_fails_closed(
    mode: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HARNESS_CONTAINER_MODE", mode)
    with (
        patch("httpx.AsyncClient", side_effect=AssertionError),
        pytest.raises(ProviderError),
    ):
        asyncio.run(_local("/api/tags", None, 1))


@pytest.mark.parametrize("tool", ["run_shell", "fetch_url", "search_github"])
def test_container_rejects_non_workspace_tools_before_submission(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, tool: str
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HARNESS_CONTAINER_MODE", "desktop")
    run = CliRunner().invoke(
        app,
        [
            "submit",
            "run",
            "task",
            "out",
            "0" * 64,
            "--allow",
            tool,
            "--fetch-prefix",
            "https://example.org/",
        ],
    )
    assert (
        run.exit_code == 2 and "requires local Ollama and workspace tools" in run.output
    )
    assert not (tmp_path / "run").exists()
