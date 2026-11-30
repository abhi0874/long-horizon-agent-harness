"""Run the frozen evaluation through the normal intent and tool path."""

import argparse
import hashlib
import json
import os
import subprocess
import time
from collections.abc import Callable, Sequence
from contextlib import ExitStack, nullcontext
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal, TextIO

from .. import __version__
from ..engine import SUBMISSION_POLICY, WINDOW, Clock, Engine, Submission, wall_us
from ..fetch import FetchError
from ..ollama import MODEL, MODEL_DIGEST, NativeOllama, Ollama
from ..providers import FixtureError, ProviderRequest, ProviderResponse
from ..repository import Repository
from ..research import Corpus, Research
from ..safety import Credentials
from ..sandbox import IMAGE, Sandbox
from ..state import Metadata, Outcome, Run, RunStatus, canonical, digest
from ..state import TaskSpec as RunTask
from ..tools import Registry
from ..workspace import Workspace
from .baseline import NaiveLoop
from .catalog import BUDGET, benchmark_tasks
from .spec import (
    Arm,
    CodeRules,
    DocumentRules,
    Fixture,
    PublicTask,
    ResearchRules,
    Result,
    SiteRules,
    TaskSpec,
)
from .validators import check_code, check_document, check_report, check_site

EPOCH_US = 1_767_225_600_000_000  # Frozen 2026-01-01 UTC for the offline tape.
MOCK_DIGEST = digest("ordered-offline-provider-v1")


class MockHarness:
    def __init__(self, fixture: Fixture, arm: Arm = "harness") -> None:
        self.arm = arm
        self.responses = iter(fixture.responses)
        self.unused = len(fixture.responses)

    def generate(self, request: ProviderRequest) -> ProviderResponse:
        if request.model != "mock-scripted":
            raise FixtureError("Unexpected evaluation model")
        reply = next(self.responses, None)
        if reply is None:
            raise FixtureError("Evaluation script exhausted")
        self.unused -= 1
        return reply.model_copy(deep=True)

    def __call__(
        self,
        task: PublicTask,
        repo: Repository,
        registry: Registry,
        clock_us: Callable[[], int],
    ) -> Run:
        engine = NaiveLoop if self.arm == "naive" else Engine
        return engine(
            repo,
            registry,
            self,
            clock=Clock(clock_us, lambda: 0),
            allow_submission=True,
        ).start()


def validate(
    spec: TaskSpec, repo: Repository, workspace: Workspace, sandbox: Sandbox | None
) -> tuple[str, ...]:
    expected = set(spec.public.artifacts)
    artifacts = {a.path: a for a in repo.artifacts()}
    if expected != artifacts.keys():
        return ("missing or unexpected committed artifact paths",)
    try:
        files = {path: workspace.read(a) for path, a in artifacts.items()}
        rules = spec.rules
        if isinstance(rules, ResearchRules):
            if spec.fixture.corpus is None:
                return ("research corpus unavailable",)
            with spec.fixture.corpus.open("rb") as stream:
                data = stream.read((1 << 20) + 1)
            if (
                len(data) > 1 << 20
                or hashlib.sha256(data).hexdigest() != spec.fixture.corpus_hash
            ):
                return ("research corpus digest differs",)
            corpus = Corpus.model_validate_json(data)
            source = {
                r.hop.url: r.body for r in corpus.records if r.media == "text/plain"
            }
            receipts = tuple(
                (repo.operation(a.operation_id).name, a.id, a.result.get("observation"))
                for a in repo.attempts()
                if a.status == Outcome.SUCCEEDED and a.result
            )
            return check_report(files["report.md"].decode(), rules, receipts, source)
        if isinstance(rules, DocumentRules):
            return check_document(files["handoff.json"].decode(), rules)
        if sandbox is None:
            return ("restricted Docker validation unavailable",)
        if isinstance(rules, CodeRules):
            if not files["README.md"].decode().strip():
                return ("coding README is empty",)
            return check_code(files, rules, sandbox)
        assert isinstance(rules, SiteRules)
        return check_site(files, rules, sandbox)
    except (OSError, ValueError, RecursionError):
        return ("artifact or fixture could not be verified",)


def trial(
    spec: TaskSpec,
    credentials: Credentials,
    checkout: Metadata,
    sandbox: Sandbox | None,
    *,
    arm: Arm = "harness",
    repetition: int = 1,
    mode: Literal["mock", "ollama"] = "mock",
    archive: Path | None = None,
    compaction_percent: int | None = None,
    local_path: Literal["native", "compatible"] = "compatible",
) -> Result:
    start = time.monotonic_ns()
    if local_path not in {"native", "compatible"} or (
        local_path == "native" and mode != "ollama"
    ):
        raise ValueError("Invalid local evaluation path")
    public = spec.public
    fixture = spec.fixture
    budget = (
        public.budget
        if mode == "mock"
        else BUDGET.model_copy(update={"provider": "ollama", "model": MODEL})
    )
    if compaction_percent is not None:
        if mode != "ollama" or arm != "harness":
            raise ValueError("Compaction experiments require the local harness arm")
        budget = type(budget).model_validate(
            {**budget.public_record(), "compaction_percent": compaction_percent}
        )
    model_digest = MOCK_DIGEST if mode == "mock" else MODEL_DIGEST
    raw = spec.model_dump(mode="json", exclude={"fixture": {"corpus"}})
    sensitive = credentials.redact(raw) != raw
    if credentials.redact(public.model_dump(mode="json")) != public.model_dump(
        mode="json"
    ):
        sensitive = True
    if (
        public.budget.provider != "mock"
        or public.budget.model != "mock-scripted"
        or not set(public.tools) <= {"write_file", "fetch_url"}
    ):
        raise ValueError("Invalid offline evaluation policy")
    if "fetch_url" in public.tools and (
        fixture.corpus is None or fixture.corpus_hash is None
    ):
        raise ValueError("Offline fetch requires a pinned corpus")
    fixture_hash = digest(
        credentials.redact(fixture.model_dump(mode="json", exclude={"corpus"}))
    )

    def clock_us() -> int:
        # Keep reproducibility across timely runs and still enforce a real deadline.
        if mode == "ollama":
            return wall_us()
        if time.monotonic_ns() - start >= public.budget.time_limit_s * 10**9:
            return EPOCH_US + public.budget.time_limit_s * 10**6
        return EPOCH_US

    retained = archive / f"{repetition}-{arm}-{public.id}" if archive else None
    if retained is not None:
        retained.mkdir(mode=0o700)
    with (
        nullcontext(str(retained))
        if retained
        else TemporaryDirectory(prefix="harness-evaluation-")
    ) as directory:
        root = Path(directory)
        blobs = root / "blobs"
        blobs.mkdir(mode=0o700)
        repo = Repository(root / "state.db", credentials)
        work = Workspace(blobs)
        try:
            meta = checkout.model_copy(
                update={
                    "fixture_version": fixture.version,
                    "model_digest": model_digest,
                    "prompt_template_hash": digest(SUBMISSION_POLICY),
                    "prompt_hash": digest(public.prompt),
                    "allowed_tools": public.tools,
                    "fetch_scope": public.fetch_scope,
                }
            )
            repo.create(
                public.id,
                public.prompt,
                RunTask(
                    id="deliver",
                    description=public.prompt,
                    acceptance=Submission(paths=public.artifacts).model_dump_json(),
                ),
                budget,
                meta,
                now=clock_us(),
            )
            mock = MockHarness(fixture, arm) if mode == "mock" else None
            artifact_correct = False
            failures: tuple[str, ...]
            try:
                if sensitive:
                    failures = (
                        "evaluation fixture or validator contains sensitive data",
                    )
                else:
                    research = None
                    if fixture.corpus is not None and fixture.corpus_hash is not None:
                        research = Research.frozen(
                            fixture.corpus,
                            fixture.corpus_hash,
                            credentials,
                            public.fetch_scope,
                        )
                    registry = Registry(
                        repo,
                        work,
                        credentials,
                        frozenset(public.tools),
                        research=research,
                        wall_us=clock_us,
                    )
                    if mock is not None:
                        run = mock(public, repo, registry, clock_us)
                    else:
                        engine = NaiveLoop if arm == "naive" else Engine
                        run = engine(
                            repo,
                            registry,
                            NativeOllama() if local_path == "native" else Ollama(),
                            allow_submission=True,
                        ).start()
                    failures = validate(spec, repo, work, sandbox)
                    artifact_correct = not failures
                    if run.status != RunStatus.SUCCEEDED:
                        failures = (
                            f"engine {run.status.value}: {run.reason}",
                            *failures,
                        )
                    if mock is not None and mock.unused:
                        failures = (*failures, "scripted responses left unused")
            except (OSError, ValueError, FetchError):
                failures = ("evaluation setup or execution failed",)
            run = repo.run()
            attempts = repo.attempts()
            models = [(a, repo.operation(a.operation_id)) for a in attempts]
            return Result(
                task=public.id,
                category=public.category,
                model=budget.model,
                model_digest=model_digest
                if mode == "mock"
                or any(
                    op.kind == "model" and a.result and "response" in a.result
                    for a, op in models
                )
                else None,
                mode=mode,
                driver=arm,
                repetition=repetition,
                difficulty=public.difficulty,
                artifact_correct=artifact_correct,
                termination_reason=run.reason,
                prompt_hash=digest(public.prompt),
                policy_hash=digest(SUBMISSION_POLICY),
                request_hashes=tuple(
                    op.prompt_hash for _, op in models if op.prompt_hash
                ),
                budget=budget,
                fixture_version=fixture.version,
                fixture_hash=fixture_hash,
                corpus_hash=fixture.corpus_hash,
                specification_hash=digest(credentials.redact(raw)),
                sandbox_image=IMAGE
                if public.category in {"coding", "website"}
                else None,
                artifacts={a.path: a.digest for a in repo.artifacts()},
                steps=run.budget.steps,
                tokens=run.budget.tokens,
                input_tokens=sum(a.input_tokens or 0 for a, _ in models),
                output_tokens=sum(a.output_tokens or 0 for a, _ in models),
                unknown_usage_attempts=sum(
                    op.kind == "model"
                    and (a.input_tokens is None or a.output_tokens is None)
                    for a, op in models
                ),
                duration_ms=(time.monotonic_ns() - start) // 10**6,
                run_status=run.status.value,
                state_hash=repo.state_hash(),
                passed=not failures,
                failures=failures,
            )
        finally:
            work.close()
            repo.close()


def evaluate(
    tasks: Sequence[TaskSpec],
    root: Path,
    credentials: Credentials,
    sandbox: Sandbox | None,
    *,
    arms: Sequence[Arm] = ("harness",),
    repetitions: int = 1,
    mode: Literal["mock", "ollama"] = "mock",
    trial_log: TextIO | None = None,
    archive: Path | None = None,
) -> str:
    checkout = Metadata.for_checkout(root)
    try:
        status = subprocess.run(
            [
                "git",
                "-C",
                str(root),
                "status",
                "--porcelain",
                "--untracked-files=normal",
            ],
            capture_output=True,
            check=True,
            timeout=5,
        )
        dirty: bool | None = bool(status.stdout)
        git_state = "unborn" if checkout.git_commit is None else "committed"
    except (OSError, subprocess.SubprocessError):
        dirty = None
        git_state = "unavailable"
    if (
        repetitions < 1
        or not arms
        or len(set(arms)) != len(arms)
        or not set(arms) <= {"naive", "harness"}
        or mode not in {"mock", "ollama"}
    ):
        raise ValueError("Invalid experiment configuration")
    schedule = [
        (task, arm, rep)
        for rep in range(1, repetitions + 1)
        for i, task in enumerate(tasks)
        for arm in (arms if (i + rep) % 2 else tuple(reversed(arms)))
    ]

    def record(event: object) -> None:
        if trial_log is not None:
            trial_log.write(canonical(credentials.redact(event)) + "\n")
            trial_log.flush()

    record(
        {
            "event": "schedule",
            "mode": mode,
            "git_commit": checkout.git_commit,
            "git_dirty": dirty,
            "date_utc": datetime.now(UTC).date().isoformat(),
            "trials": [[task.public.id, arm, rep] for task, arm, rep in schedule],
        }
    )
    results = []
    for task, arm, rep in schedule:
        record(
            {
                "event": "started",
                "task": task.public.id,
                "driver": arm,
                "repetition": rep,
            }
        )
        result = trial(
            task,
            credentials,
            checkout,
            sandbox,
            arm=arm,
            repetition=rep,
            mode=mode,
            archive=archive,
        )
        record({"event": "finished", "result": result.model_dump(mode="json")})
        results.append(result)

    return canonical(
        credentials.redact(
            {
                "schema_version": 2,
                "engine_version": __version__,
                "repository_schema_version": 1,
                "date_utc": datetime.now(UTC).date().isoformat(),
                "mode": mode,
                "repetitions": repetitions,
                "arms": list(arms),
                "by_arm": {
                    arm: {
                        "passed": sum(r.passed for r in results if r.driver == arm),
                        "failed": sum(not r.passed for r in results if r.driver == arm),
                        "artifact_correct": sum(
                            r.artifact_correct for r in results if r.driver == arm
                        ),
                    }
                    for arm in arms
                },
                "artifact_correct": sum(r.artifact_correct for r in results),
                "generation": {
                    "source": "versioned scripted responses"
                    if mode == "mock"
                    else "local Ollama",
                    "settings": {
                        "temperature": 0,
                        "reasoning_effort": "none",
                        "submission_review_format": "json_schema",
                        "stream": False,
                        "required_digest": MODEL_DIGEST,
                        "context_window": WINDOW,
                    }
                    if mode == "ollama"
                    else {},
                },
                "git_commit": checkout.git_commit,
                "git_state": git_state,
                "git_dirty": dirty,
                "passed": sum(r.passed for r in results),
                "failed": sum(not r.passed for r in results),
                "results": [r.model_dump(mode="json") for r in results],
            }
        )
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run the versioned evaluation suite (offline mock by default)."
    )
    parser.add_argument("--checkout", type=Path, default=Path.cwd())
    parser.add_argument(
        "--docker-socket", type=Path, default=Path.home() / ".docker/run/docker.sock"
    )
    parser.add_argument("--arm", choices=("both", "naive", "harness"), default="both")
    parser.add_argument("--mode", choices=("mock", "ollama"), default="mock")
    parser.add_argument("--repetitions", type=int, default=1)
    parser.add_argument(
        "--tasks", nargs="+", help="Ordered task IDs (default: complete suite)"
    )
    parser.add_argument(
        "--trial-log",
        type=Path,
        help="New private JSONL file for scheduled, started and completed trials",
    )
    parser.add_argument(
        "--archive",
        type=Path,
        help="New private directory for trial journals and committed blobs",
    )
    options = parser.parse_args()
    if options.repetitions < 1:
        parser.error("repetitions must be positive")
    root = options.checkout.resolve()
    credentials = Credentials()
    try:
        sandbox = Sandbox(options.docker_socket, credentials)
    except ValueError:
        sandbox = None

    tasks = benchmark_tasks(root / "fixtures")
    if options.tasks:
        by_id = {t.public.id: t for t in tasks}
        if (
            len(set(options.tasks)) != len(options.tasks)
            or not set(options.tasks) <= by_id.keys()
        ):
            parser.error("unknown or duplicate task ID")
        tasks = tuple(by_id[key] for key in options.tasks)
    with ExitStack() as stack:
        log = None
        if options.trial_log:
            fd = os.open(options.trial_log, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            log = stack.enter_context(os.fdopen(fd, "w", encoding="utf-8"))
        if options.archive:
            options.archive.mkdir(mode=0o700)
        result = evaluate(
            tasks,
            root,
            credentials,
            sandbox,
            arms=("harness", "naive") if options.arm == "both" else (options.arm,),
            repetitions=options.repetitions,
            mode=options.mode,
            trial_log=log,
            archive=options.archive,
        )
    print(result)
    raise SystemExit(bool(json.loads(result)["failed"]))


if __name__ == "__main__":
    main()
