"""Versioned evaluation inputs and trial output interface."""

from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Literal, Protocol

from pydantic import Field, JsonValue

from ..config import RunConfig
from ..providers import ProviderResponse
from ..repository import Repository
from ..state import Digest, Id, Record, Run
from ..tools import Registry

Arm = Literal["harness", "naive"]
Difficulty = Literal["standard", "intermediate", "advanced"]


class PublicTask(Record):
    difficulty: Difficulty = "standard"
    id: Id
    category: Literal["research", "coding", "document", "website"]
    prompt: str
    budget: RunConfig
    artifacts: tuple[str, ...]
    tools: tuple[str, ...] = ("write_file",)
    fetch_scope: tuple[str, ...] = ()


class Fixture(Record):
    version: Id
    responses: tuple[ProviderResponse, ...]
    corpus: Path | None = None
    corpus_hash: Digest | None = None


class ResearchRules(Record):
    kind: Literal["research"] = "research"
    sections: tuple[str, ...]
    url: str
    required_quote: str
    additional_quotes: dict[str, str] = Field(default_factory=dict)
    summary_patterns: tuple[str, ...] = ()


class CodeCase(Record):
    arguments: tuple[JsonValue, ...]
    expected: JsonValue


class CodeRules(Record):
    module: str = Field(default="ledger", pattern=r"^[a-z][a-z0-9_]*$")
    function: str = Field(default="totals", pattern=r"^[a-z][a-z0-9_]*$")
    kind: Literal["coding"] = "coding"
    cases: tuple[CodeCase, ...]


class DocumentRules(Record):
    kind: Literal["document"] = "document"
    title: str
    sections: tuple[str, ...]
    required_fields: dict[str, JsonValue]


class SiteRules(Record):
    kind: Literal["website"] = "website"
    pages: dict[str, str]
    stylesheet: str
    fragments: dict[str, str] = Field(default_factory=dict)
    body_text: dict[str, str] = Field(default_factory=dict)


Rules = Annotated[
    ResearchRules | CodeRules | DocumentRules | SiteRules, Field(discriminator="kind")
]


class TaskSpec(Record):
    public: PublicTask
    fixture: Fixture
    rules: Rules


class TrialDriver(Protocol):
    """Execution arms share this committed-output interface."""

    def __call__(
        self,
        task: PublicTask,
        repo: Repository,
        registry: Registry,
        clock_us: Callable[[], int],
    ) -> Run: ...


class Result(Record):
    task: Id
    category: str
    mode: Literal["mock", "ollama"] = "mock"
    driver: Arm = "harness"
    repetition: int = 1
    difficulty: Difficulty
    artifact_correct: bool
    termination_reason: str | None
    model: str
    model_digest: Digest | None
    prompt_hash: Digest
    policy_hash: Digest
    request_hashes: tuple[Digest, ...]
    budget: RunConfig
    fixture_version: Id
    fixture_hash: Digest
    corpus_hash: Digest | None
    specification_hash: Digest
    validator_version: Id = "2"
    sandbox_image: str | None
    artifacts: dict[str, Digest]
    steps: int
    tokens: int
    input_tokens: int
    output_tokens: int
    unknown_usage_attempts: int
    duration_ms: int
    run_status: str
    state_hash: Digest
    passed: bool
    failures: tuple[str, ...]
