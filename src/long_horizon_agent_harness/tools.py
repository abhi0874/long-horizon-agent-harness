"""Admission and dispatch for a caller-owned, committed repository intent."""

import hashlib
import time
from collections.abc import Callable
from typing import Annotated, ClassVar, Literal

from pydantic import Field, JsonValue

from .fetch import FetchError
from .providers import ToolDefinition
from .repository import Repository
from .research import SOURCES, Evidence, Fetch, Problem, Research, Search
from .safety import Credentials
from .sandbox import Execution, Sandbox
from .state import Artifact, Digest, Outcome, Phase, Record
from .workspace import FILE_LIMIT, ToolFailure, Workspace, parts

Body = Annotated[str, Field(max_length=FILE_LIMIT)]
Retry = Literal["idempotent", "safe", "never"]


class Read(Record):
    path: str


class Listing(Record):
    directory: str = ""


class Write(Read):
    text: Body
    expected: Digest | None


class Edit(Read):
    old: Annotated[str, Field(min_length=1, max_length=FILE_LIMIT)]
    new: Body
    expected: Digest
    desired: Digest


class Inputs(Record):
    inputs: list[str] = Field(default_factory=list, max_length=256)


class Program(Inputs):
    program: Annotated[str, Field(min_length=1, max_length=65536)]


class ToolResult(Record):
    operation_id: Digest
    attempt_id: Digest
    status: Literal["ok", "failed", "timeout", "output_limit", "oom"]
    content: str = ""
    entries: tuple[str, ...] = ()
    artifacts: tuple[Artifact, ...] = ()
    execution: Execution | None = None
    observation: Evidence | None = None
    problem: Problem | None = None

    def research_record(self) -> dict[str, JsonValue]:
        """Fields for Repository.settle, including a JSON UTC retrieval timestamp."""
        if self.observation is not None:
            return {"observation": self.observation.model_dump(mode="json")}
        if self.problem is not None:
            return {"error": self.problem.model_dump(mode="json")}
        raise ValueError("No research result")


class Registry:
    specs: ClassVar[dict[str, tuple[type[Record], Retry, str]]] = {
        **{
            name: (Search, "safe", f"Search public {source} metadata.")
            for name, source in SOURCES.items()
        },
        "fetch_url": (
            Fetch,
            "safe",
            "Retrieve a permitted public page as untrusted text.",
        ),
        "read_file": (Read, "idempotent", "Read one committed UTF-8 text file."),
        "list_directory": (
            Listing,
            "idempotent",
            "List immediate entries in a committed directory.",
        ),
        "write_file": (
            Write,
            "idempotent",
            "Publish UTF-8 text with an expected prior digest or null for creation.",
        ),
        "edit_file": (
            Edit,
            "idempotent",
            "Replace one exact match under old and desired digest preconditions.",
        ),
        "run_shell": (
            Program,
            "never",
            "Execute approved shell source on selected inputs.",
        ),
        "run_python": (
            Program,
            "never",
            "Execute approved Python source on selected inputs.",
        ),
        "run_tests": (Inputs, "safe", "Run unittest discovery on selected inputs."),
    }

    def __init__(
        self,
        repo: Repository,
        workspace: Workspace,
        credentials: Credentials,
        allowed: frozenset[str],
        sandbox: Sandbox | None = None,
        research: Research | None = None,
        *,
        wall_us: Callable[[], int] | None = None,
    ) -> None:
        self.repo = repo
        self.workspace = workspace
        self.credentials = credentials
        self.allowed = allowed
        self.sandbox = sandbox
        if research and research.credentials != credentials:
            raise ValueError("Inconsistent research credential policy")
        self.research = research
        self.wall_us = wall_us or (lambda: time.time_ns() // 1000)

    def definitions(self) -> tuple[ToolDefinition, ...]:
        return tuple(
            ToolDefinition(
                name=name, description=desc, parameters=schema.model_json_schema()
            )
            for name, (schema, _, desc) in self.specs.items()
            if name in self.allowed
            and (self.research is not None or schema not in (Fetch, Search))
        )

    def validate(self, name: str, arguments: dict[str, JsonValue]) -> Record:
        if name not in self.allowed or name not in self.specs:
            raise ToolFailure("Tool unavailable")
        args = self.specs[name][0].model_validate(arguments)
        if self.credentials.redact(arguments) != arguments:
            raise ToolFailure("Sensitive tool arguments")
        if isinstance(args, (Fetch, Search)):
            if self.research is None:
                raise ToolFailure("Research unavailable")
            try:
                self.research.validate(name, args)
            except FetchError:
                raise ToolFailure("Research policy denied") from None
        if isinstance(args, Read):
            parts(args.path)
        if isinstance(args, Listing) and args.directory:
            parts(args.directory)
        if isinstance(args, Inputs):
            for path in args.inputs:
                parts(path)
        return args

    def dispatch(
        self, attempt_id: str, *, remaining_s: float | None = None
    ) -> ToolResult:
        with self.repo.owner.hold():
            return self._dispatch(attempt_id, remaining_s)

    def _dispatch(self, attempt_id: str, remaining_s: float | None) -> ToolResult:
        attempt = self.repo.attempt(attempt_id)
        op = self.repo.operation(attempt.operation_id)
        run = self.repo.run()
        args = self.validate(op.name, op.arguments)
        if (
            attempt.status != Outcome.INTENT
            or run.phase != Phase.INTENT
            or op.kind != "tool"
            or op.manifest != run.manifest
            or op.retry != self.specs[op.name][1]
        ):
            raise ToolFailure("Invalid tool intent")
        if (
            isinstance(args, Program)
            or op.requires_approval
            or op.name in run.metadata.approval_tools
        ) and not any(
            a.status == "consumed"
            and a.attempt_id == attempt_id
            and a.operation_id == attempt.operation_id
            for a in self.repo.approvals()
        ):
            raise ToolFailure("Exact approval required")
        remaining = (run.budget.deadline_us - self.wall_us()) / 1_000_000
        if remaining_s is not None:
            remaining = min(remaining, remaining_s)
        if remaining <= 0:
            raise ToolFailure("Run deadline reached")

        def result(**values: object) -> ToolResult:
            return ToolResult.model_validate(
                {
                    "operation_id": attempt.operation_id,
                    "attempt_id": attempt_id,
                    "status": "ok",
                    **values,
                }
            )

        if not self.repo.claim_tool(attempt_id):
            raise ToolFailure("Attempt already dispatched or belongs to another owner")
        try:
            if isinstance(args, (Fetch, Search)) and self.research is not None:
                timeout = run.config["timeout_s"]
                assert isinstance(timeout, int)
                try:
                    evidence = self.research.run(
                        op.name,
                        args,
                        attempt_id,
                        min(remaining, timeout),
                        delegation_scope=op.policy_version
                        if op.policy_version.startswith("child-")
                        else None,
                    )
                except FetchError as exc:
                    return result(
                        status="timeout" if exc.code == "timeout" else "failed",
                        problem=Problem(code=exc.code, http_status=exc.status),
                    )
                return result(observation=evidence)
            manifest = {a.path: a for a in self.repo.artifacts()}
            if isinstance(args, Listing):
                prefix = args.directory + "/" if args.directory else ""
                entries = sorted(
                    {
                        p[len(prefix) :].split("/")[0]
                        for p in manifest
                        if p.startswith(prefix)
                    }
                )
                if prefix and not entries:
                    raise ToolFailure("Directory unavailable")
                return result(
                    entries=tuple(self.credentials.scrub_text(e) for e in entries)
                )
            if isinstance(args, Read):
                if isinstance(args, Write):
                    data = args.text.encode()
                else:
                    data = self.workspace.read(manifest[args.path])
                    text = data.decode()
                    if not isinstance(args, Edit):
                        if len(data) > 65536:
                            raise ToolFailure("Read output limit exceeded")
                        return result(content=self.credentials.scrub_text(text))
                    if manifest[args.path].digest != args.desired:
                        if (
                            manifest[args.path].digest != args.expected
                            or text.count(args.old) != 1
                        ):
                            raise ToolFailure("Edit precondition failed")
                        data = text.replace(args.old, args.new, 1).encode()
                        if hashlib.sha256(data).hexdigest() != args.desired:
                            raise ToolFailure("Edit output digest mismatch")
                if self.credentials.scrub_text(data.decode()) != data.decode():
                    raise ToolFailure("Sensitive artifact content")
                artifact = self.workspace.publish(
                    args.path, data, args.expected, list(manifest.values())
                )
                self.workspace.receipt(
                    attempt_id,
                    attempt.operation_id,
                    artifact,
                    list(manifest.values()),
                    create=True,
                )
                return result(artifacts=(artifact,))
            if not isinstance(args, Inputs) or self.sandbox is None:
                raise ToolFailure("Sandbox unavailable")
            selection = {}
            size = 0
            for path in args.inputs:
                size += manifest[path].size
                if size > 16 << 20:
                    raise ToolFailure("Snapshot too large")
                selection[path] = self.workspace.read(manifest[path])
            timeout = run.config["timeout_s"]
            assert isinstance(timeout, int)
            execution = self.sandbox.execute(
                run.id,
                attempt_id,
                selection,
                args.program
                if isinstance(args, Program)
                else "import sys, unittest\nsys.path.insert(0,'/input')\nsuite=unittest.defaultTestLoader.discover('/input')\nsys.exit(not (suite.countTestCases() and unittest.TextTestRunner().run(suite).wasSuccessful()))",
                "shell" if op.name == "run_shell" else "python",
                min(remaining, timeout, 30),
            )
            return result(status=execution.status, execution=execution)
        except (OSError, KeyError, UnicodeError):
            raise ToolFailure("Workspace or sandbox I/O failed") from None
