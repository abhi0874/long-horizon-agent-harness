import json
import logging
import socket
from pathlib import Path

import pytest
from pydantic import ValidationError

from long_horizon_agent_harness.config import RunConfig, load_config
from long_horizon_agent_harness.providers import (
    ErrorKind,
    Exchange,
    FixtureError,
    Message,
    MockProvider,
    Provider,
    ProviderError,
    ProviderRequest,
    ProviderResponse,
    ToolCall,
    ToolDefinition,
    Usage,
    normalize_error,
)
from long_horizon_agent_harness.safety import log_record, trace_record


def request(text: str = "Check the fixture") -> ProviderRequest:
    return ProviderRequest(
        model="mock-scripted",
        messages=(Message(role="user", content=text),),
        tools=(
            ToolDefinition(
                name="lookup",
                description="Read a fixture",
                parameters={"type": "object"},
            ),
        ),
        max_output_tokens=64,
        deadline_utc_us=123456,
    )


def test_config_precedence(tmp_path: Path) -> None:
    file = tmp_path / ".env"
    config, credentials = load_config(file, environ={})
    assert config == RunConfig(provider="ollama", model="qwen3.8:latest")
    assert credentials.gemini_api_key is None
    file.write_text(
        "HARNESS_PROVIDER=ollama\nHARNESS_MAX_RETRIES=2\nHARNESS_MAX_STEPS=20\n"
    )
    config, _ = load_config(file, environ={"HARNESS_MAX_STEPS": "8"})
    assert (config.provider, config.model, config.max_retries, config.max_steps) == (
        "ollama",
        "qwen3.8:latest",
        2,
        8,
    )


@pytest.mark.parametrize(
    "setting",
    [
        "PROVIDER=other",
        "PROVIDER=gemini",
        "MAX_STEPS=-1",
        "MAX_TOKENS=1",
        "TIMEOUT_S=601",
        "TIME_LIMIT_S=0",
        "MAX_OUTPUT_TOKENS=0",
        "MAX_RETRIES=-1",
        "TIMEOUT_S=foo",
        "MODEL= ",
        "TYPO=5",
    ],
)
def test_invalid_config(setting: str, tmp_path: Path) -> None:
    key, value = setting.split("=")
    with pytest.raises(ValueError):
        load_config(tmp_path / ".env", environ={"HARNESS_" + key: value})


def test_invalid_dotenv(tmp_path: Path) -> None:
    file = tmp_path / ".env"
    file.write_text("broken assignment syntax")
    with pytest.raises(ValueError, match="line 1"):
        load_config(file, environ={})


def test_contract_validation() -> None:
    with pytest.raises(ValidationError):
        Message.model_validate({"role": "admin", "content": "text"})
    with pytest.raises(ValidationError):
        ProviderRequest.model_validate(
            request().model_dump() | {"credentials": "invalid"}
        )
    with pytest.raises(ValidationError):
        ProviderRequest.model_validate(
            request().model_dump() | {"tools": request().tools * 2}
        )
    with pytest.raises(ValidationError):
        ToolDefinition(name="invalid tool", description="x", parameters={})
    with pytest.raises(ValidationError):
        ProviderResponse(model="m", finish_reason="tool_calls")
    with pytest.raises(ValidationError):
        Usage(source="provider", input_tokens=-1)


def test_usage_absent_partial_and_zero() -> None:
    response = ProviderResponse(model="m", finish_reason="stop", content="done")
    assert response.usage is None
    assert Usage(source="fixture", input_tokens=0).output_tokens is None
    zero = Usage(source="fixture", input_tokens=0, output_tokens=0)
    assert zero.input_tokens == zero.output_tokens == 0


def test_script_is_deterministic_and_offline(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbid(*args: object, **kwargs: object) -> None:
        pytest.fail("network access")

    monkeypatch.setattr(socket, "socket", forbid)
    monkeypatch.setattr(socket, "getaddrinfo", forbid)
    req = request()
    call = ToolCall(name="lookup", arguments={"id": 7})
    result = ProviderResponse(
        model=req.model,
        finish_reason="tool_calls",
        tool_calls=(call,),
        usage=Usage(source="fixture", input_tokens=6, output_tokens=3),
    )
    script = (Exchange(req, result),)
    for _ in range(2):
        mock = MockProvider(script)
        provider: Provider = mock
        with pytest.raises(FixtureError, match="Unexpected"):
            provider.generate(request("another question"))
        first = provider.generate(req)
        assert first == result
        first.tool_calls[0].arguments["id"] = 9
        assert call.arguments["id"] == 7
        with pytest.raises(FixtureError, match="exhausted"):
            provider.generate(req)
        assert mock.requests == (request("another question"), req, req)


@pytest.mark.parametrize(
    ("exception", "status", "kind"),
    [
        (TimeoutError, None, ErrorKind.TIMEOUT),
        (ValueError, 429, ErrorKind.RATE_LIMIT),
        (ValueError, 401, ErrorKind.AUTHENTICATION),
        (ValueError, 200, ErrorKind.MALFORMED_RESPONSE),
        (ConnectionError, 503, ErrorKind.UNAVAILABLE),
    ],
)
def test_errors(
    exception: type[Exception], status: int | None, kind: ErrorKind
) -> None:
    error = normalize_error(exception("private diagnostic"), status=status)
    assert error.kind == kind
    assert "private diagnostic" not in str(error)
    req = request()
    mock = MockProvider([Exchange(req, kind)])
    with pytest.raises(ProviderError) as caught:
        mock.generate(req)
    assert caught.value.kind == kind
    assert mock.requests == (req,)
    with pytest.raises(FixtureError):
        mock.generate(req)


def test_secret_boundaries(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    canary = "synthetic-" + "credential-canary"
    header = "synthetic-" + "unregistered-header-value"
    config, creds = load_config(
        tmp_path / ".env", environ={"HARNESS_GEMINI_API_KEY": canary}
    )
    req = request("text " + canary)
    response = ProviderResponse(
        model="fixture",
        finish_reason="tool_calls",
        tool_calls=(
            ToolCall(
                name="lookup", arguments={"rows": [{"Authorization": header}, canary]}
            ),
        ),
    )
    fields = {
        "observation": {
            "items": [{"Proxy-Authorization": header}, {"key" + canary: canary}],
            "headers": {"Custom": header},
            "pairs": [("Authorization", header)],
            "named": {"name": "authorization", "value": header},
            "text": "Authorization: " + header,
        },
        "error": str(normalize_error(ValueError(canary))),
        "unlisted": canary,
    }
    with caplog.at_level(logging.INFO):
        log_record(logging.getLogger(__name__), fields, creds)
    record = trace_record(fields, creds)
    assert "unlisted" not in record
    with pytest.raises(ValueError) as caught:
        load_config(
            tmp_path / ".env",
            environ={"HARNESS_GEMINI_API_KEY": canary, "HARNESS_MODEL": canary},
        )
    with pytest.raises(FixtureError) as mismatch:
        MockProvider([Exchange(request(), response)]).generate(req)
    captured = [
        repr(config),
        repr(creds),
        repr(req),
        repr(response),
        str(caught.value),
        str(mismatch.value),
        caplog.text,
        json.dumps(record),
        json.dumps(config.public_record()),
        json.dumps(req.public_record(creds)),
        json.dumps(response.public_record(creds)),
    ]
    assert "[REDACTED]" in caplog.text
    for output in captured:
        assert canary not in output
        assert header not in output


def test_process_environment_overrides_local_credential(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    file = tmp_path / ".env"
    file.write_text(
        "HARNESS_GEMINI_API_KEY=file-canary\nHARNESS_PROVIDER=gemini\nHARNESS_MODEL=test-model\n"
    )
    monkeypatch.setenv("HARNESS_GEMINI_API_KEY", "process-canary")
    cfg, creds = load_config(file)
    assert cfg.provider == "gemini"
    assert creds.scrub_text("process-canary") == "[REDACTED]"
    assert "file-canary" not in json.dumps(cfg.public_record())
