"""Text and function-calling adapters for explicitly configured provider endpoints."""

import asyncio
import time
from typing import Any

import httpx

from .config import GEMINI_BASE, GEMINI_MODELS, OPENAI_BASE, RunConfig
from .ollama import (
    ENDPOINT,
    MODEL,
    _action_format,
    _review_correction,
    chat_response,
    qualified_time,
    unique_json,
)
from .providers import (
    ErrorKind,
    ProviderError,
    ProviderRequest,
    ProviderResponse,
    ToolCall,
    Usage,
    normalize_error,
)
from .safety import Credentials


def gemini_body(req: ProviderRequest) -> dict[str, Any]:
    settings: dict[str, Any] = {
        "maxOutputTokens": req.max_output_tokens,
        "temperature": 0,
    }
    if req.model in GEMINI_MODELS:
        settings["thinkingConfig"] = {"thinkingLevel": "MINIMAL"}
    body: dict[str, Any] = {"generationConfig": settings, "contents": []}
    for index, m in enumerate(req.messages):
        parts = [{"text": m.content}]
        if m.role == "system" and index == 0:
            body["systemInstruction"] = {"parts": parts}
        elif m.role in {"assistant", "user"}:
            body["contents"].append(
                {"role": "model" if m.role == "assistant" else "user", "parts": parts}
            )
        else:
            raise ProviderError(ErrorKind.UNSUPPORTED)
    if req.submission_review:
        settings.update(
            responseMimeType="application/json",
            responseJsonSchema=_action_format(req)["response_format"]["json_schema"][
                "schema"
            ],
        )
    elif req.tools:
        body["tools"] = [
            {
                "functionDeclarations": [
                    {
                        "name": t.name,
                        "description": t.description,
                        "parametersJsonSchema": t.parameters,
                    }
                    for t in req.tools
                ]
            }
        ]
    return body


def gemini_response(data: Any, req: ProviderRequest) -> ProviderResponse:
    (candidate,) = data["candidates"]
    reason = candidate["finishReason"]
    if reason not in {"STOP", "MAX_TOKENS"}:
        raise ProviderError(ErrorKind.UNSUPPORTED)
    content = candidate["content"]
    if (
        content.get("role") != "model"
        or not isinstance(content["parts"], list)
        or not content["parts"]
    ):
        raise ValueError("Invalid candidate")
    text = []
    calls = []
    for part in content["parts"]:
        if part.get("thought") is True:
            continue
        if "text" in part and "functionCall" not in part:
            text.append(part["text"])
        elif (
            "functionCall" in part and "text" not in part and not req.submission_review
        ):
            fn = part["functionCall"]
            calls.append(ToolCall(name=fn["name"], arguments=fn.get("args", {})))
        else:
            raise ProviderError(ErrorKind.UNSUPPORTED)
    joined = "".join(text)
    if (
        req.submission_review
        and reason == "STOP"
        and (corrected := _review_correction(joined, req))
    ):
        calls.append(corrected)
    usage = None
    if (meta := data.get("usageMetadata")) is not None:
        usage = Usage(
            source="provider",
            input_tokens=meta.get("promptTokenCount"),
            output_tokens=meta.get("candidatesTokenCount"),
        )
        extra = Usage(
            source="provider",
            input_tokens=meta.get("toolUsePromptTokenCount", 0),
            output_tokens=meta.get("thoughtsTokenCount", 0),
        )
        inp = (
            None
            if usage.input_tokens is None
            else usage.input_tokens + (extra.input_tokens or 0)
        )
        out = (
            None
            if usage.output_tokens is None
            else usage.output_tokens + (extra.output_tokens or 0)
        )
        if "totalTokenCount" in meta:
            total = Usage(
                source="provider", output_tokens=meta["totalTokenCount"]
            ).output_tokens
            if total is None or (
                inp is not None and out is not None and total != inp + out
            ):
                raise ValueError("Inconsistent usage")
        usage = Usage(source="provider", input_tokens=inp, output_tokens=out)
    return ProviderResponse(
        model=req.model,
        finish_reason="length"
        if reason == "MAX_TOKENS"
        else "tool_calls"
        if calls
        else "stop",
        content=joined,
        tool_calls=tuple(calls),
        usage=usage,
    )


class HTTPProvider:
    def __init__(
        self,
        config: RunConfig,
        credentials: Credentials,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        allow_gemini: bool = False,
    ) -> None:
        if config.provider not in {"gemini", "openai_compatible"}:
            raise ValueError("Unsupported adapter configuration")
        self.config = config
        self.credentials = credentials
        self.transport = transport
        self.allow_gemini = allow_gemini

    def generate(self, request: ProviderRequest) -> ProviderResponse:
        if request.model != self.config.model:
            raise ProviderError(ErrorKind.UNAVAILABLE)
        if not isinstance(self.transport, httpx.MockTransport):
            if self.config.provider == "gemini":
                if not self.allow_gemini or not self.config.gemini_consent:
                    raise ProviderError(ErrorKind.UNSUPPORTED)
            elif (self.config.endpoint, request.model) == (ENDPOINT + "/v1", MODEL):
                qualified_time(request)
            else:
                raise ProviderError(ErrorKind.UNSUPPORTED)
        raw = request.model_dump(mode="json")
        if self.credentials.redact(raw) != raw:
            raise ProviderError(ErrorKind.REDACTED_DECISION)
        try:
            return asyncio.run(self._generate(request))
        except (TimeoutError, httpx.TimeoutException):
            kind = ErrorKind.TIMEOUT
        except httpx.HTTPError:
            kind = ErrorKind.UNAVAILABLE
        except (
            TypeError,
            ValueError,
            AttributeError,
            KeyError,
            RecursionError,
            IndexError,
        ):
            kind = ErrorKind.MALFORMED_RESPONSE
        raise ProviderError(kind)

    async def _generate(self, req: ProviderRequest) -> ProviderResponse:
        seconds = min(
            self.config.timeout_s, (req.deadline_utc_us - time.time_ns() // 1000) / 1e6
        )
        if seconds <= 0:
            raise ProviderError(ErrorKind.TIMEOUT)
        headers = {"Accept-Encoding": "identity"}
        gemini = self.config.provider == "gemini"
        if gemini:
            key = self.credentials.gemini_api_key
            if not key:
                raise ProviderError(ErrorKind.AUTHENTICATION)
            headers["x-goog-api-key"] = key.get_secret_value()
            url = f"{GEMINI_BASE}/models/{req.model}:generateContent"
            body = gemini_body(req)
        else:
            if any(m.role == "tool" for m in req.messages):
                raise ProviderError(ErrorKind.UNSUPPORTED)
            if self.config.endpoint == OPENAI_BASE:
                key = self.credentials.openai_api_key
                if not key:
                    raise ProviderError(ErrorKind.AUTHENTICATION)
                headers["Authorization"] = "Bearer " + key.get_secret_value()
            url = f"{self.config.endpoint}/chat/completions"
            body = {
                "model": req.model,
                "messages": [m.model_dump() for m in req.messages],
                "max_completion_tokens": req.max_output_tokens,
                "temperature": 0,
                "stream": False,
            }
            if req.tools or req.submission_review:
                body.update(_action_format(req))
        async with (
            asyncio.timeout(seconds),
            httpx.AsyncClient(
                transport=self.transport,
                trust_env=False,
                follow_redirects=False,
                timeout=seconds,
            ) as client,
            client.stream("POST", url, json=body, headers=headers) as response,
        ):
            if response.status_code in (400, 422):
                raise ProviderError(ErrorKind.UNSUPPORTED)
            if response.status_code != 200:
                raise normalize_error(RuntimeError(), status=response.status_code)
            wire = bytearray()
            async for block in (
                response.aiter_bytes()
                if response.is_stream_consumed
                else response.aiter_raw()
            ):
                if (
                    response.headers.get("content-encoding", "identity") != "identity"
                    or len(wire) + len(block) > 131072
                ):
                    raise ProviderError(ErrorKind.MALFORMED_RESPONSE)
                wire.extend(block)
        data = unique_json(wire.decode())
        if not gemini and isinstance(data, dict):
            choices = data.get("choices")
            if (
                isinstance(choices, list)
                and len(choices) == 1
                and choices[0].get("finish_reason")
                in {"content_filter", "function_call"}
            ):
                raise ProviderError(ErrorKind.UNSUPPORTED)
        if (
            gemini
            and isinstance(data, dict)
            and data.get("promptFeedback", {}).get("blockReason")
        ):
            raise ProviderError(ErrorKind.UNSUPPORTED)
        result = gemini_response(data, req) if gemini else chat_response(data, req)
        if not gemini and result.model != req.model:
            raise ProviderError(ErrorKind.UNAVAILABLE, usage=result.usage)
        public = result.model_dump(mode="json")
        if self.credentials.redact(public) != public:
            kind = (
                ErrorKind.REDACTED_DECISION
                if result.finish_reason == "stop"
                else ErrorKind.REDACTED_ACTION
            )
            raise ProviderError(kind, usage=result.usage)
        return result
