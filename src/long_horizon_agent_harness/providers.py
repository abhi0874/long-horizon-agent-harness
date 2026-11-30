"""Data exchanged at the provider boundary and an in-memory scripted implementation."""

import json
from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated, Literal, Protocol, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    StringConstraints,
    model_validator,
)

from .safety import Credentials

Name = Annotated[str, StringConstraints(pattern=r"^[A-Za-z_][A-Za-z0-9_-]{0,63}$")]
Text = Annotated[str, StringConstraints(min_length=1, strip_whitespace=False)]
Count = Annotated[int, Field(ge=0, le=2**60)]


class Contract(BaseModel):
    model_config = ConfigDict(
        strict=True,
        frozen=True,
        extra="forbid",
        hide_input_in_errors=True,
        allow_inf_nan=False,
    )

    def __repr_args__(self) -> Iterable[tuple[str | None, object]]:
        return ()


class Message(Contract):
    role: Literal["system", "user", "assistant", "tool"]
    content: Text


class ToolDefinition(Contract):
    name: Name
    description: Text
    parameters: dict[str, JsonValue]

    @model_validator(mode="after")
    def object_schema(self) -> Self:
        if self.parameters.get("type") != "object":
            raise ValueError("Tool parameters require an object schema")
        return self


class ToolCall(Contract):
    name: Name
    arguments: dict[str, JsonValue]


class ProviderRequest(Contract):
    submission_review: bool = Field(
        default=False, exclude_if=lambda enabled: not enabled
    )
    model: Text
    messages: tuple[Message, ...] = Field(min_length=1)
    tools: tuple[ToolDefinition, ...] = ()
    max_output_tokens: int = Field(gt=0)
    deadline_utc_us: int = Field(gt=0)

    @model_validator(mode="after")
    def unique_tools(self) -> Self:
        if len({tool.name for tool in self.tools}) != len(self.tools):
            raise ValueError("Duplicate tool definition")
        return self

    def public_record(self, credentials: Credentials) -> JsonValue:
        fields = {
            "model",
            "messages",
            "tools",
            "max_output_tokens",
            "deadline_utc_us",
            "submission_review",
        }
        return credentials.redact(self.model_dump(mode="json", include=fields))


class Usage(Contract):
    source: Literal["provider", "fixture"]
    input_tokens: Count | None = None
    output_tokens: Count | None = None


class ProviderResponse(Contract):
    model: Text
    finish_reason: Literal["stop", "tool_calls", "length"]
    content: str = ""
    tool_calls: tuple[ToolCall, ...] = ()
    usage: Usage | None = None

    @model_validator(mode="after")
    def consistent_finish(self) -> Self:
        if bool(self.tool_calls) != (self.finish_reason == "tool_calls"):
            raise ValueError("Tool calls and finish reason disagree")
        return self

    def public_record(self, credentials: Credentials) -> JsonValue:
        fields = {"model", "finish_reason", "content", "tool_calls", "usage"}
        return credentials.redact(self.model_dump(mode="json", include=fields))


class ErrorKind(StrEnum):
    UNSUPPORTED = "unsupported_capability"
    TIMEOUT = "timeout"
    RATE_LIMIT = "rate_limit"
    AUTHENTICATION = "authentication"
    MALFORMED_RESPONSE = "malformed_response"
    REDACTED_DECISION = "redacted_decision"
    REDACTED_ACTION = "redacted_action"
    UNAVAILABLE = "unavailable"


class ProviderError(Exception):
    def __init__(self, kind: ErrorKind, *, usage: Usage | None = None) -> None:
        self.usage = usage
        self.kind = ErrorKind(kind)
        super().__init__(self.kind.value)


def normalize_error(error: Exception, *, status: int | None = None) -> ProviderError:
    """Classify at the adapter boundary without retaining exception payloads."""
    if status in (401, 403):
        kind = ErrorKind.AUTHENTICATION
    elif status == 429:
        kind = ErrorKind.RATE_LIMIT
    elif isinstance(error, TimeoutError) or status in (408, 504):
        kind = ErrorKind.TIMEOUT
    elif (status is None or 200 <= status < 300) and isinstance(error, ValueError):
        kind = ErrorKind.MALFORMED_RESPONSE
    else:
        kind = ErrorKind.UNAVAILABLE
    return ProviderError(kind)


class Provider(Protocol):
    def generate(self, request: ProviderRequest) -> ProviderResponse: ...


@dataclass(frozen=True, repr=False)
class Exchange:
    expected: ProviderRequest
    outcome: ProviderResponse | ErrorKind


class FixtureError(Exception):
    """The script cannot satisfy this request."""


class MockProvider:
    def __init__(self, script: Iterable[Exchange]) -> None:
        self._script = tuple(
            Exchange(
                step.expected.model_copy(deep=True),
                step.outcome.model_copy(deep=True)
                if isinstance(step.outcome, ProviderResponse)
                else step.outcome,
            )
            for step in script
        )
        self._cursor = 0
        self._requests: list[ProviderRequest] = []

    @property
    def requests(self) -> tuple[ProviderRequest, ...]:
        return tuple(request.model_copy(deep=True) for request in self._requests)

    def generate(self, request: ProviderRequest) -> ProviderResponse:
        self._requests.append(request.model_copy(deep=True))
        if self._cursor == len(self._script):
            raise FixtureError("Mock script exhausted")
        exchange = self._script[self._cursor]
        # JSON booleans and numbers are distinct even when Python compares them equal.
        if json.dumps(request.model_dump(mode="json"), sort_keys=True) != json.dumps(
            exchange.expected.model_dump(mode="json"), sort_keys=True
        ):
            raise FixtureError(f"Unexpected request at script index {self._cursor}")
        self._cursor += 1
        if isinstance(exchange.outcome, ErrorKind):
            raise ProviderError(exchange.outcome)
        return exchange.outcome.model_copy(deep=True)
