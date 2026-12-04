"""Horizon API v1 wire types. Configuration crosses into V3 through RunConfig."""

import json
from typing import Annotated, Any, Literal

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from ..config import GEMINI_MODELS, GeminiModel, RunConfig
from ..engine import Target
from ..ownership import Conflict
from ..state import Delegation, Digest, Id, Outcome, Phase, RunStatus, TaskStatus, Text
from ..tools import Registry
from ..workspace import parts

Action = Literal["execute", "cancel", "resume", "approve", "deny"]
Number = int | str
LIMITS = {
    "max_steps": 1000,
    "max_tokens": 1000000,
    "max_output_tokens": 8192,
    "time_limit_s": 86400,
    "timeout_s": 300,
    "max_retries": 8,
}


class DTO(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", hide_input_in_errors=True)


class ExecutionConfig(DTO):
    provider: Literal["ollama", "gemini"] = "ollama"
    model: Literal["qwen3.8:latest"] | GeminiModel = "qwen3.8:latest"
    gemini_consent: Literal[True] | None = None
    fallback_order: Literal["native,compatible", "compatible,native"] | None = None
    max_steps: int = Field(default=100, ge=1, le=LIMITS["max_steps"])
    max_tokens: int = Field(default=16384, ge=1, le=LIMITS["max_tokens"])
    max_output_tokens: int = Field(default=1024, ge=1, le=LIMITS["max_output_tokens"])
    time_limit_s: int = Field(default=600, ge=1, le=LIMITS["time_limit_s"])
    timeout_s: int = Field(default=30, ge=1, le=LIMITS["timeout_s"])
    max_retries: int = Field(default=1, ge=0, le=LIMITS["max_retries"])
    stuck_threshold: int | None = None
    stuck_recoveries: int = 2
    compaction_percent: int | None = None

    @field_validator("gemini_consent", mode="before")
    @classmethod
    def explicit_consent(cls, value: object) -> object:
        if value is not None and value is not True:
            raise ValueError("Consent must be explicitly true")
        return value

    @model_validator(mode="after")
    def validate_config(self) -> "ExecutionConfig":
        if self.provider == "ollama":
            if self.model != "qwen3.8:latest":
                raise ValueError("Invalid local model")
        elif self.model not in GEMINI_MODELS or self.gemini_consent is not True:
            raise ValueError("Gemini requires explicit run consent")
        self.domain()
        return self

    def domain(self) -> RunConfig:
        return RunConfig.model_validate(self.model_dump())


class LocalConfig(ExecutionConfig):
    provider: Literal["ollama"] = "ollama"
    model: Literal["qwen3.8:latest"] = "qwen3.8:latest"
    gemini_consent: None = None


class SelectedConfig(ExecutionConfig):
    """Complete operator selection captured at submission, including nullable policies."""

    provider: Literal["ollama", "gemini"]
    model: Literal["qwen3.8:latest"] | GeminiModel
    fallback_order: Literal["native,compatible", "compatible,native"] | None
    max_steps: int = Field(ge=1, le=LIMITS["max_steps"])
    max_tokens: int = Field(ge=1, le=LIMITS["max_tokens"])
    max_output_tokens: int = Field(ge=1, le=LIMITS["max_output_tokens"])
    time_limit_s: int = Field(ge=1, le=LIMITS["time_limit_s"])
    timeout_s: int = Field(ge=1, le=LIMITS["timeout_s"])
    max_retries: int = Field(ge=0, le=LIMITS["max_retries"])
    stuck_threshold: int | None
    stuck_recoveries: int
    compaction_percent: int | None


class Policy(DTO):
    allow: list[Id] = Field(max_length=32)
    require_approval: list[Id] = Field(max_length=32)
    fetch_prefix: list[Text] = Field(max_length=16)
    delegations: list[Delegation] = Field(max_length=16)

    @field_validator("delegations", mode="before")
    @classmethod
    def parse_contracts(cls, values: Any) -> Any:
        # The HTTP parser supplies lists. Strict V3 tuple fields accept JSON arrays.
        if isinstance(values, list) and len(values) <= 16:
            return [
                Delegation.model_validate_json(json.dumps(value)) for value in values
            ]
        return values


class Create(DTO):
    request_id: str = Field(
        pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
    )
    goal: Text
    target: Target
    subtasks: list[Target] = Field(max_length=31)
    policy: Policy
    config: SelectedConfig

    @model_validator(mode="after")
    def validate_scope(self) -> "Create":
        names = [parts(t.path) for t in [self.target, *self.subtasks]]
        if (
            len(set(names)) != len(names)
            or not set(self.policy.allow) <= Registry.specs.keys()
        ):
            raise ValueError("Invalid target or policy")
        for child in self.policy.delegations:
            if (
                child.max_steps > self.config.max_steps
                or child.max_tokens > self.config.max_tokens
            ):
                raise ValueError("Child exceeds allocation")
        return self


class Exchange(DTO):
    ticket: str = Field(min_length=32, max_length=128)


class SessionInfo(DTO):
    expires_us: str


class SessionGrant(SessionInfo):
    bearer: str
    csrf: str


class Command(DTO):
    expected_revision: Annotated[int, Field(ge=1, le=2**53 - 1)]


class Decision(Command):
    binding: Digest
    decision: Literal["approve", "deny"]


class Ack(DTO):
    run: str
    accepted_revision: int
    action: Action
    state: Literal["accepted"] = "accepted"


class Problem(DTO):
    code: str
    message: str
    request_id: str


class BudgetView(DTO):
    charged_steps: Number
    charged_tokens: Number
    held_tokens: Number
    reported_input: Number | None
    reported_output: Number | None
    unknown_usage_attempts: Number
    max_steps: Number
    max_tokens: Number
    observed_us: str
    deadline_us: str


class BudgetResponse(DTO):
    revision: int
    budget: BudgetView


class RunView(DTO):
    key: str
    id: str
    goal: str
    revision: int
    status: RunStatus
    phase: Phase
    reason: str | None
    created_us: str
    elapsed_us: str | None
    manifest: Digest
    config: ExecutionConfig | None
    budget: BudgetView
    selectable_actions: list[Action]
    owner: Literal["web", "unknown"]
    inspect_only: bool


class Event(DTO):
    run: str
    seq: int
    at_us: str
    kind: str
    group: str
    summary: str
    task: str | None
    attempt: str | None
    truncated: bool


class EventDetail(DTO):
    event: Event
    details: dict[str, Any]


class ApprovalView(DTO):
    id: Digest
    operation_id: Digest
    task_id: Id
    ordinal: int
    arguments: dict[str, Any]
    tool: str
    manifest: Digest
    policy_version: str
    status: str
    requested_us: str
    binding: Digest
    decidable: bool


class ArtifactRef(DTO):
    path: str
    digest: Digest


class ArtifactView(ArtifactRef):
    id: str
    size: int
    media_type: str
    manifest: Digest
    validation: Literal["digest_verified", "recorded_pass", "recorded_fail", "unknown"]


class ArtifactDetail(DTO):
    artifact: ArtifactView
    format: Literal["markdown", "code", "html", "text", "binary"]
    excerpt: str | None
    truncated: bool


class AttemptView(DTO):
    id: str
    operation_id: str
    ordinal: int
    step: int
    kind: str
    name: str
    status: Outcome
    reserved: int
    input_tokens: int | None
    output_tokens: int | None
    started_us: str
    ended_us: str | None
    route: str | None
    result_summary: str | None


class TaskView(DTO):
    id: str
    description: str
    dependencies: list[str]
    status: TaskStatus
    evidence: str | None
    verified_manifest: str | None
    acceptance: Target | None


class PassageView(DTO):
    field: str
    label: str
    text: str
    copies: int


class MemoryView(DTO):
    origin_step: int
    trust: Literal["untrusted"]
    task: str
    source_step: int
    parent: Digest
    receipt_hash: Digest
    tool: str
    passages: list[PassageView]
    citations: list[str]
    retrieved_at: AwareDatetime | None = None
    source_hash: Digest | None = None
    artifacts: list[ArtifactRef]


class ChildView(DTO):
    name: str
    objective: str
    permitted_tools: list[str]
    allocated_steps: int
    allocated_tokens: int
    charged_steps: int | None = None
    charged_tokens: int | None = None
    state: str
    summary: str | None = None
    artifacts: list[ArtifactRef]
    source_seq: int | None = None


class Page[T](DTO):
    items: list[T]
    next: str | None
    revision: int | None


class JobRef(DTO):
    job: str
    revision: int


class JobView(DTO):
    state: Literal["queued", "running", "matched", "diverged", "error"]
    revision: int
    events: int | None = None
    first_seq: int | None = None
    diagnostic: str | None = None


class Settings(DTO):
    generation: int
    defaults: LocalConfig
    restrictions: list[str]


class ChangeSettings(DTO):
    expected_generation: int = Field(ge=0)
    defaults: LocalConfig


class Capabilities(DTO):
    tools: list[str]
    default_config: LocalConfig
    ceilings: dict[str, int]
    routes: list[str]
    gemini_model: GeminiModel | None = None
    approval_required: list[str]
    restrictions: list[str]


Health = Literal["available", "unavailable", "unchecked"]


class HealthView(DTO):
    observed_us: str
    storage: Health
    docker: Health
    ollama: Health
    model: str | None
    digest: str | None


class Bin(DTO):
    start_us: str
    starts: int


class Overview(DTO):
    as_of_us: str
    total: int
    succeeded: int
    terminal: int
    running: int
    charged_tokens: Number
    bins: list[Bin]
    excluded: int


class Missing(ValueError):
    pass


class Overloaded(Conflict):
    pass


class TooLarge(ValueError):
    pass


class Forbidden(ValueError):
    pass
