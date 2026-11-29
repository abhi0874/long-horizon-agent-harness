"""Domain records for the local, single-run state repository."""

import hashlib
import json
import subprocess
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator

Id = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,159}$")]
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Text = Annotated[str, Field(min_length=1, max_length=4096)]
Count = Annotated[int, Field(ge=0, le=2**63 - 1)]


def canonical(value: object) -> str:
    """Canonical v1 uses integral JSON, Unicode code points and ordered arrays."""

    def validate(item: object) -> None:
        if isinstance(item, dict):
            for key, child in item.items():
                if not isinstance(key, str):
                    raise ValueError("Expected string key")
                validate(child)
        elif isinstance(item, (list, tuple)):
            for child in item:
                validate(child)
        elif item is not None and not isinstance(item, (bool, int, str)):
            raise ValueError("Expected integral JSON")

    validate(value)
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def digest(value: object) -> str:
    return hashlib.sha256(canonical(value).encode()).hexdigest()


class Record(BaseModel):
    model_config = ConfigDict(
        frozen=True, strict=True, extra="forbid", hide_input_in_errors=True
    )


class RunStatus(StrEnum):
    READY = "ready"
    RUNNING = "running"
    PAUSED = "paused"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"
    EXHAUSTED = "exhausted"


class Phase(StrEnum):
    SELECT = "select"
    APPROVAL = "await_approval"
    INTENT = "intent"
    RECONCILE = "reconcile"


class TaskStatus(StrEnum):
    PENDING = "pending"
    ACTIVE = "active"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    STOPPED = "stopped"


class Outcome(StrEnum):
    INTENT = "intent"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    UNKNOWN = "unknown"


class Delegation(Record):
    name: Id
    objective: Text
    context_inputs: tuple[Text, ...] = Field(default=(), max_length=16)
    permitted_tools: tuple[Literal["read_file", "fetch_url"], ...] = ()
    # Operator-selected committed artifacts and exact URLs.
    artifacts: dict[Text, Digest] = Field(default_factory=dict, max_length=16)
    urls: tuple[Text, ...] = Field(default=(), max_length=16)
    max_steps: int = Field(gt=0)
    max_tokens: int = Field(gt=0)
    summary_format: Literal["summary-artifacts-v1"] = "summary-artifacts-v1"


class Summary(Record):
    summary: Text
    artifacts: dict[Text, Digest] = Field(max_length=16)


class Metadata(Record):
    delegations: tuple[Delegation, ...] = Field(
        default=(), max_length=16, exclude_if=lambda values: not values
    )
    allowed_tools: tuple[Id, ...] = ()
    approval_tools: tuple[Id, ...] = ()
    subtask_targets: tuple[Text, ...] = ()
    fetch_scope: tuple[Text, ...] = ()
    git_commit: (
        Annotated[str, Field(pattern=r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")] | None
    ) = None
    fixture_version: Text | None = None
    model_digest: Text | None = None
    prompt_template_hash: Digest | None = None
    prompt_hash: Digest | None = None

    @classmethod
    def for_checkout(
        cls,
        directory: Path,
        *,
        fixture_version: str | None = None,
        prompt_hash: str | None = None,
        prompt_template_hash: str | None = None,
        model_digest: str | None = None,
    ) -> "Metadata":
        """Capture HEAD once, allowing an unborn or unavailable checkout."""
        try:
            head = subprocess.run(
                ["git", "-C", str(directory), "rev-parse", "--verify", "HEAD^{commit}"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            commit = head.stdout.strip() if head.returncode == 0 else None
        except (OSError, subprocess.TimeoutExpired):
            commit = None
        return cls(
            git_commit=commit,
            fixture_version=fixture_version,
            prompt_hash=prompt_hash,
            prompt_template_hash=prompt_template_hash,
            model_digest=model_digest,
        )


class Budget(Record):
    steps: Count
    tokens: Count
    held: Count
    deadline_us: Count
    observed_us: Count


class Run(Record):
    id: Id
    goal: Text
    status: RunStatus
    phase: Phase
    revision: Count
    list_version: Count
    created_us: Count
    reason: Text | None
    manifest: Digest
    metadata: Metadata
    config: dict[str, JsonValue]
    budget: Budget


class TaskSpec(Record):
    id: Id
    description: Text
    acceptance: Text
    dependencies: tuple[Id, ...] = ()


class Task(TaskSpec):
    status: TaskStatus
    evidence: Text | None
    verified_manifest: Digest | None


class Operation(Record):
    task_id: Id
    proposal_seq: Count
    element: Count = 0
    name: Id
    kind: Literal["model", "tool"]
    arguments: dict[str, JsonValue]
    manifest: Digest
    retry: Literal["idempotent", "safe", "never"]
    requires_approval: bool = False
    policy_version: Id
    prompt_hash: Digest | None = None

    def identifier(self, run_id: str) -> str:
        return digest([run_id, self.task_id, self.proposal_seq, self.element])


class Attempt(Record):
    id: Id
    operation_id: Id
    ordinal: Count
    step: Count
    status: Outcome
    reserved: Count
    started_us: Count
    ended_us: Count | None
    result: dict[str, JsonValue] | None
    input_tokens: Count | None
    output_tokens: Count | None


class Approval(Record):
    id: Id
    operation_id: Id
    status: Literal["pending", "granted", "denied", "consumed", "expired"]
    requested_us: Count
    decided_us: Count | None
    attempt_id: Id | None


class Artifact(Record):
    path: Text
    digest: Digest
    size: Count
    media_type: Text

    @field_validator("path")
    @classmethod
    def relative_path(cls, value: str) -> str:
        if (
            "\\" in value
            or "\x00" in value
            or any(p in ("", ".", "..") for p in value.split("/"))
        ):
            raise ValueError("Invalid artifact path")
        return value
