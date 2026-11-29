"""Load local settings explicitly, without mutating process environment."""

import os
from collections.abc import Mapping
from pathlib import Path
from typing import Literal, Self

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


class RunConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)
    provider: Literal["mock", "ollama", "gemini"] = "mock"
    model: str = Field(
        default="mock-scripted",
        pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._:/-]{0,127}$",
        repr=False,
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
        return self

    def public_record(self) -> dict[str, object]:
        return self.model_dump(include=set(_PUBLIC_FIELDS))


_PUBLIC_FIELDS = (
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
_KEYS = {"HARNESS_" + name.upper(): name for name in _PUBLIC_FIELDS}
_CREDENTIAL = "HARNESS_GEMINI_API_KEY"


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
    values.update((k, v) for k, v in env.items() if k.startswith("HARNESS_"))
    if any(
        k.startswith("HARNESS_") and k not in _KEYS and k != _CREDENTIAL for k in values
    ):
        raise ValueError("Unknown HARNESS_ setting")
    secret = values.get(_CREDENTIAL)
    public = {name: values[k] for k, name in _KEYS.items() if k in values}
    if secret and any(secret in value for value in public.values()):
        raise ValueError("Credential in public configuration")
    if public.get("provider") == "ollama":
        public.setdefault("model", "qwen3.8:latest")
    if public.get("provider") == "gemini" and "model" not in public:
        raise ValueError("Gemini selection requires an explicit model")
    try:
        config = RunConfig.model_validate(public)
    except ValidationError:
        pass
    else:
        return config, Credentials(SecretStr(secret) if secret else None)
    raise ValueError("Invalid provider or execution settings")
