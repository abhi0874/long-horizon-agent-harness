"""Secret handling at local logging and trace boundaries."""

import logging
import re
from collections.abc import Mapping
from dataclasses import dataclass, field

from pydantic import JsonValue, SecretStr

_MASK = "[REDACTED]"
_PRIVATE = re.compile(
    r"authorization|credential|password|passwd|secret|apikey|accesskey|"
    r"privatekey|cookie|token$"
)
_HEADER = re.compile(
    r"(?:authorization|cookie|api[-_ ]?key|password)\s*[:=]|"
    r"\b(?:bearer|basic)\s+\S|://\S*[@?]",
    re.I,
)


def _private_key(key: str) -> bool:
    normalized = re.sub(r"[^a-z0-9]", "", key.lower())
    return bool(_PRIVATE.search(normalized)) or normalized.endswith("headers")


@dataclass(frozen=True, slots=True)
class Credentials:
    gemini_api_key: SecretStr | None = field(default=None, repr=False)

    openai_api_key: SecretStr | None = field(default=None, repr=False)

    def scrub_text(self, text: str) -> str:
        for secret in (self.gemini_api_key, self.openai_api_key):
            if secret and (value := secret.get_secret_value()):
                text = text.replace(value, _MASK)
        return _MASK if _HEADER.search(text) else text

    def redact(self, value: object, depth: int = 0) -> JsonValue:
        if depth >= 32:
            return _MASK
        if isinstance(value, str):
            return self.scrub_text(value)
        if isinstance(value, Mapping):
            header_name = value.get("name")
            if (
                isinstance(header_name, str)
                and _private_key(header_name)
                and "value" in value
            ):
                return _MASK
            result: dict[str, JsonValue] = {}
            for key, item in value.items():
                if isinstance(key, str):
                    result[self.scrub_text(key)] = (
                        _MASK if _private_key(key) else self.redact(item, depth + 1)
                    )
            return result
        if isinstance(value, (tuple, list)):
            if len(value) == 2 and isinstance(value[0], str) and _private_key(value[0]):
                return [self.scrub_text(value[0]), _MASK]
            return [self.redact(item, depth + 1) for item in value]
        if value is None or isinstance(value, (bool, int)):
            return value
        return _MASK


# Both sinks admit only these event fields. Unknown objects never get stringified.
_RECORD_FIELDS = (
    "next_provider",
    "provider",
    "model",
    "finish_reason",
    "usage",
    "error",
    "observation",
)


def trace_record(
    fields: Mapping[str, object], credentials: Credentials
) -> dict[str, JsonValue]:
    return {
        key: credentials.redact(fields[key]) for key in _RECORD_FIELDS if key in fields
    }


def log_record(
    logger: logging.Logger, fields: Mapping[str, object], credentials: Credentials
) -> None:
    logger.info("Provider event %s", trace_record(fields, credentials))
