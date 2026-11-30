"""Restricted local OpenAI-compatible chat adapter for the qualified Qwen model."""

import asyncio
import json
import time
from typing import Any

import httpx

from .config import container_mode
from .providers import (
    ErrorKind,
    ProviderError,
    ProviderRequest,
    ProviderResponse,
    ToolCall,
    Usage,
    normalize_error,
)

MODEL = "qwen3.8:latest"
MODEL_DIGEST = "47951e4a666180bc2aedfc93c169472f2de783696fe196efbf063f5730ecf163"
ENDPOINT = "http://127.0.0.1:11439"


def unique_json(text: str) -> Any:
    def pairs(items: list[tuple[str, Any]]) -> dict[str, Any]:
        result = dict(items)
        if len(result) != len(items):
            raise ValueError("Duplicate JSON key")
        return result

    return json.loads(text, object_pairs_hook=pairs)


async def _local(path: str, body: dict[str, Any] | None, seconds: float) -> Any:
    try:
        mode = container_mode()
        if mode == "offline":
            raise ProviderError(ErrorKind.UNSUPPORTED)
        endpoint = (
            "http://host.docker.internal:11439" if mode == "desktop" else ENDPOINT
        )
        async with (
            asyncio.timeout(seconds),
            httpx.AsyncClient(
                base_url=endpoint,
                trust_env=False,
                follow_redirects=False,
                timeout=seconds,
            ) as client,
            client.stream(
                "GET" if body is None else "POST",
                path,
                json=body,
                headers={"Accept-Encoding": "identity"},
            ) as response,
        ):
            if response.status_code not in {
                200,
                401,
                403,
                408,
                429,
                500,
                502,
                503,
                504,
            }:
                raise ProviderError(ErrorKind.UNSUPPORTED)
            if response.status_code != 200:
                raise normalize_error(
                    httpx.HTTPError("Local service error"), status=response.status_code
                )
            data = bytearray()
            async for block in response.aiter_raw():
                if len(data) + len(block) > 131072:
                    raise ProviderError(ErrorKind.MALFORMED_RESPONSE)
                data.extend(block)
            return unique_json(data.decode())
    except (httpx.TimeoutException, TimeoutError):
        raise ProviderError(ErrorKind.TIMEOUT) from None
    except httpx.HTTPError:
        raise ProviderError(ErrorKind.UNAVAILABLE) from None
    except (ValueError, RecursionError):
        raise ProviderError(ErrorKind.MALFORMED_RESPONSE) from None


def _action_format(request: ProviderRequest) -> dict[str, Any]:
    if not request.submission_review:
        return {
            "tools": [
                {"type": "function", "function": t.model_dump()} for t in request.tools
            ]
        }
    choices = [
        {
            "type": "object",
            "properties": {"action": {"enum": ["complete", "pause", "fail"]}},
            "required": ["action"],
            "additionalProperties": False,
        },
        *[
            {
                "type": "object",
                "properties": {
                    "action": {"const": "tool"},
                    "name": {"const": t.name},
                    "arguments": t.parameters,
                },
                "required": ["action", "name", "arguments"],
                "additionalProperties": False,
            }
            for t in request.tools
        ],
    ]
    return {
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "submission_review", "schema": {"anyOf": choices}},
        }
    }


def _review_correction(content: str, request: ProviderRequest) -> ToolCall | None:
    # Leave all other stop content untouched for ordinary strict decision validation
    # and settlement with the provider's actual usage, including malformed proposals.
    try:
        decision = unique_json(content)
        if (
            isinstance(decision, dict)
            and set(decision) == {"action", "name", "arguments"}
            and decision["action"] == "tool"
            and isinstance(decision["name"], str)
            and decision["name"] in {t.name for t in request.tools}
        ):
            return ToolCall(name=decision["name"], arguments=decision["arguments"])
    except (ValueError, RecursionError):
        pass
    return None


def qualified_time(request: ProviderRequest, *, strict_identity: bool = True) -> float:
    if request.model != MODEL:
        raise ProviderError(ErrorKind.UNAVAILABLE)
    remaining = (request.deadline_utc_us - time.time_ns() // 1000) / 1e6
    if remaining <= 0:
        raise ProviderError(ErrorKind.TIMEOUT)
    stop = time.monotonic() + remaining
    tags = asyncio.run(_local("/api/tags", None, min(3, remaining)))
    if not isinstance(tags, dict) or not isinstance(tags.get("models"), list):
        raise ProviderError(ErrorKind.MALFORMED_RESPONSE)
    matches = [
        item
        for item in tags["models"]
        if isinstance(item, dict) and item.get("name") == MODEL
    ]
    if not matches:
        raise ProviderError(ErrorKind.UNAVAILABLE)
    if len(matches) != 1 or matches[0].get("digest") != MODEL_DIGEST:
        raise ProviderError(
            ErrorKind.UNSUPPORTED if strict_identity else ErrorKind.UNAVAILABLE
        )

    remaining = min(
        stop - time.monotonic(),
        (request.deadline_utc_us - time.time_ns() // 1000) / 1e6,
    )
    if remaining <= 0:
        raise ProviderError(ErrorKind.TIMEOUT)
    return remaining


class Ollama:
    def __init__(self, *, strict_identity: bool = False) -> None:
        self.strict_identity = strict_identity

    def generate(self, request: ProviderRequest) -> ProviderResponse:
        remaining = qualified_time(request, strict_identity=self.strict_identity)
        data = asyncio.run(
            _local(
                "/v1/chat/completions",
                {
                    "model": MODEL,
                    "messages": [m.model_dump() for m in request.messages],
                    **_action_format(request),
                    "max_tokens": request.max_output_tokens,
                    "temperature": 0,
                    "stream": False,
                    "reasoning_effort": "none",
                },
                remaining,
            )
        )
        return chat_response(data, request)


def chat_response(data: Any, request: ProviderRequest) -> ProviderResponse:
    try:
        (choice,) = data["choices"]
        message = choice["message"]
        content = message.get("content")
        raw_calls = message.get("tool_calls")
        if raw_calls is None:
            raw_calls = []
        if (
            not isinstance(raw_calls, list)
            or message.get("role", "assistant") != "assistant"
        ):
            raise ValueError("Malformed assistant message")
        if any(c.get("type", "function") != "function" for c in raw_calls):
            raise ValueError("Unsupported call type")
        calls = tuple(
            ToolCall(
                name=c["function"]["name"],
                arguments=unique_json(c["function"]["arguments"]),
            )
            for c in raw_calls
        )
        finish = choice["finish_reason"]
        if request.submission_review:
            if calls:
                raise ValueError("Unexpected native calls in structured review")
            if finish == "stop" and isinstance(content, str):
                correction = _review_correction(content, request)
                if correction is not None:
                    calls = (correction,)
                    finish = "tool_calls"
        usage = data.get("usage")
        return ProviderResponse(
            model=data["model"],
            finish_reason=finish,
            content="" if content is None else content,
            tool_calls=calls,
            usage=None
            if usage is None
            else Usage(
                source="provider",
                input_tokens=usage.get("prompt_tokens"),
                output_tokens=usage.get("completion_tokens"),
            ),
        )
    except (KeyError, ValueError, TypeError, AttributeError, RecursionError):
        raise ProviderError(ErrorKind.MALFORMED_RESPONSE) from None


class NativeOllama:
    """Pinned loopback /api/chat with the same action and submission contract."""

    def generate(self, request: ProviderRequest) -> ProviderResponse:
        seconds = qualified_time(request)
        body: dict[str, Any] = {
            "model": MODEL,
            "messages": [m.model_dump() for m in request.messages],
            "stream": False,
            "think": False,
            "options": {"temperature": 0, "num_predict": request.max_output_tokens},
        }
        fmt = _action_format(request)
        if request.submission_review:
            body["format"] = fmt["response_format"]["json_schema"]["schema"]
        elif request.tools:
            body.update(fmt)
        data = asyncio.run(_local("/api/chat", body, seconds))
        try:
            msg = data["message"]
            if (
                data["model"] != MODEL
                or data["done"] is not True
                or msg["role"] != "assistant"
            ):
                raise ValueError
            finish = data["done_reason"]
            raw = msg.get("tool_calls", [])
            if not isinstance(raw, list) or (request.submission_review and raw):
                raise ValueError
            calls = tuple(
                ToolCall(
                    name=c["function"]["name"], arguments=c["function"]["arguments"]
                )
                for c in raw
            )
            if request.submission_review and finish == "stop":
                correction = _review_correction(msg["content"], request)
                if correction:
                    calls = (correction,)
            return ProviderResponse(
                model=MODEL,
                content=msg["content"],
                tool_calls=calls,
                finish_reason="tool_calls" if calls and finish == "stop" else finish,
                usage=Usage(
                    source="provider",
                    input_tokens=data.get("prompt_eval_count"),
                    output_tokens=data.get("eval_count"),
                ),
            )
        except (TypeError, ValueError, KeyError, AttributeError, RecursionError):
            raise ProviderError(ErrorKind.MALFORMED_RESPONSE) from None
