"""Load local settings explicitly, without mutating process environment."""

import os
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Final, Literal, Self, get_args

from dotenv.parser import parse_stream
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    ValidationError,
    model_validator,
)

from .safety import Credentials

OPENAI_BASE = "https://api.openai.com/v1"
GeminiModel = Literal[
    "gemini-3.1-flash-lite", "gemini-3.5-flash-lite", "gemini-3.6-flash"
]
GEMINI_MODEL: Final = "gemini-3.1-flash-lite"
GEMINI_MODELS: Final[tuple[GeminiModel, ...]] = get_args(GeminiModel)
GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta"


class RunConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)
    provider: Literal["mock", "ollama", "gemini", "openai_compatible"] = "mock"
    model: str = Field(
        default="mock-scripted",
        pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._:/-]{0,127}$",
        repr=False,
    )
    endpoint: str | None = Field(
        default=None, repr=False, exclude_if=lambda v: v is None
    )
    gemini_consent: Literal[True] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    fallback_order: Literal["native,compatible", "compatible,native"] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    stuck_threshold: int | None = Field(
        default=None, ge=2, le=100, exclude_if=lambda n: n is None
    )
    stuck_recoveries: int = Field(default=2, ge=0, le=8, exclude_if=lambda n: n == 2)
    compaction_percent: int | None = Field(
        default=None, ge=1, le=100, exclude_if=lambda value: value is None
    )
    max_steps: int = Field(default=100, gt=0)
    max_tokens: int = Field(default=16384, gt=0)
    max_output_tokens: int = Field(default=1024, gt=0)
    time_limit_s: int = Field(default=600, gt=0)
    timeout_s: int = Field(default=30, gt=0)
    max_retries: int = Field(default=1, ge=0)

    @model_validator(mode="after")
    def check_limits(self) -> Self:
        if (
            self.timeout_s > self.time_limit_s
            or self.max_output_tokens > self.max_tokens
        ):
            raise ValueError("Per-request limit exceeds run budget")
        if self.gemini_consent and (
            self.provider != "gemini" or self.model not in GEMINI_MODELS
        ):
            raise ValueError("Gemini consent requires the offered Gemini model")
        if self.fallback_order and (
            self.provider != "ollama"
            or self.model != "qwen3.8:latest"
            or self.max_retries < 1
        ):
            raise ValueError(
                "Fallback requires the qualified local model and a retry allowance"
            )
        if self.provider in {"gemini", "openai_compatible"}:
            if self.model == "mock-scripted" or not re.fullmatch(
                r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}"
                if self.provider == "openai_compatible"
                else r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}",
                self.model,
            ):
                raise ValueError("Explicit provider model required")
            if self.provider == "gemini" and self.endpoint not in {None, GEMINI_BASE}:
                raise ValueError("Invalid Gemini endpoint")
            if self.provider == "openai_compatible" and self.endpoint != OPENAI_BASE:
                match = re.fullmatch(
                    r"http://127[.]0[.]0[.]1:([1-9][0-9]{0,4})/v1", self.endpoint or ""
                )
                if not match or int(match[1]) > 65535:
                    raise ValueError("Invalid compatible endpoint")
        elif self.endpoint is not None:
            raise ValueError("Endpoint unsupported for this provider")
        return self

    def public_record(self) -> dict[str, object]:
        return self.model_dump(include=set(_PUBLIC_FIELDS))


_PUBLIC_FIELDS = (
    "fallback_order",
    "gemini_consent",
    "endpoint",
    "provider",
    "model",
    "stuck_threshold",
    "stuck_recoveries",
    "compaction_percent",
    "max_steps",
    "max_tokens",
    "max_output_tokens",
    "time_limit_s",
    "timeout_s",
    "max_retries",
)
_KEYS = {
    "HARNESS_" + name.upper(): name
    for name in _PUBLIC_FIELDS
    if name != "gemini_consent"
}
_CREDENTIAL = "HARNESS_GEMINI_API_KEY"


def container_mode() -> str | None:
    """Read the process launch setting separately from persisted task configuration."""
    mode = os.environ.get("HARNESS_CONTAINER_MODE")
    if mode is None or mode == "offline" or mode == "desktop":
        return mode
    raise ValueError("Invalid container mode")


def load_config(
    dotenv: Path = Path(".env"), *, environ: Mapping[str, str] | None = None
) -> tuple[RunConfig, Credentials]:
    values: dict[str, str] = {}
    if dotenv.exists():
        with dotenv.open(encoding="utf-8") as stream:
            for binding in parse_stream(stream):
                if binding.error:
                    raise ValueError(
                        f"Malformed .env entry at line {binding.original.line}"
                    )
                if binding.key:
                    values[binding.key] = binding.value or ""
    env = os.environ if environ is None else environ
    values.update(
        (k, v)
        for k, v in env.items()
        if k.startswith("HARNESS_") and k != "HARNESS_CONTAINER_MODE"
    )
    if any(
        k.startswith("HARNESS_")
        and k not in _KEYS
        and k not in {_CREDENTIAL, "HARNESS_OPENAI_API_KEY"}
        for k in values
    ):
        raise ValueError("Unknown HARNESS_ setting")
    secret = values.get(_CREDENTIAL)
    public = {name: values[k] for k, name in _KEYS.items() if k in values}
    openai_key = values.get("HARNESS_OPENAI_API_KEY")
    if any(
        key and key in value
        for key in (secret, openai_key)
        for value in public.values()
    ):
        raise ValueError("Credential in public configuration")
    public.setdefault("provider", "ollama")
    if public.get("provider") == "ollama":
        public.setdefault("model", "qwen3.8:latest")
    if public.get("provider") == "gemini" and "model" not in public:
        raise ValueError("Gemini selection requires an explicit model")
    try:
        config = RunConfig.model_validate(public)
    except ValidationError:
        pass
    else:
        return config, Credentials(
            SecretStr(secret) if secret else None,
            SecretStr(openai_key) if openai_key else None,
        )
    raise ValueError("Invalid provider or execution settings")
