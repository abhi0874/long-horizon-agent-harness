import json
import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest
from pydantic import SecretStr

from long_horizon_agent_harness.config import RunConfig
from long_horizon_agent_harness.providers import Usage
from long_horizon_agent_harness.repository import Conflict, Repository
from long_horizon_agent_harness.safety import Credentials
from long_horizon_agent_harness.state import (
    Artifact,
    Metadata,
    Operation,
    Outcome,
    Phase,
    RunStatus,
    TaskSpec,
    TaskStatus,
    canonical,
    digest,
)

START = 1_800_000_000_000_000
FIRST = TaskSpec(id="first", description="Write the document", acceptance="Has a title")
FILE = Artifact(
    path="doc/title.md", digest=digest("fixture"), size=4, media_type="text/markdown"
)


def create(db: Repository, config: RunConfig | None = None) -> None:
    db.create(
        "run", "Produce a document", FIRST, config or RunConfig(), Metadata(), now=START
    )


@pytest.fixture
def repo(tmp_path: Path) -> Iterator[Repository]:
    db = Repository(tmp_path / "run.db", Credentials())
    create(db)
    yield db
    db.close()


def operation(repo: Repository, *, approval: bool = False, seq: int = 1) -> Operation:
    return Operation(
        task_id="first",
        proposal_seq=seq,
        kind="model",
        name="generate",
        arguments={"query": "synthetic"},
        manifest=repo.run().manifest,
        retry="safe",
        requires_approval=approval,
        policy_version="v1",
    )


def start(db: Repository) -> None:
    db.transition(db.run().revision, RunStatus.RUNNING, now=START)


def test_commit_reopen_and_order(tmp_path: Path) -> None:
    path = tmp_path / "run.db"
    db = Repository(path, Credentials())
    create(db)
    second = TaskSpec(
        id="second",
        description="Check",
        acceptance="Has a citation",
        dependencies=("first",),
    )
    db.edit_plan(1, 1, [second, FIRST], now=START)
    start(db)
    assert [t.status for t in db.tasks()] == [TaskStatus.PENDING, TaskStatus.ACTIVE]
    initial = db.state_hash()
    db.close()
    db = Repository(path, Credentials())
    assert db.state_hash() == initial
    assert db.run().list_version == 2
    assert [t.id for t in db.tasks()] == ["second", "first"]
    events = db.journal()
    assert [e["seq"] for e in events] == [1, 2, 3]
    assert events[-1]["after_hash"] == initial == db.state_hash()
    assert events[-2]["after_hash"] == events[-1]["before_hash"]
    assert db.run().metadata.git_commit is None
    assert db.run().config["model"] == "mock-scripted"
    db.close()


def test_schema_rejects_unknown_version(repo: Repository, tmp_path: Path) -> None:
    with sqlite3.connect(tmp_path / "run.db") as conn:
        assert conn.execute("PRAGMA journal_mode").fetchone() == ("wal",)
        conn.execute("UPDATE schema_version SET version=900")
    with pytest.raises(Conflict, match="Unsupported"):
        Repository(tmp_path / "run.db", Credentials())


def test_illegal_edits_and_transitions_leave_no_trace(repo: Repository) -> None:
    with pytest.raises(Conflict):
        repo.transition(1, RunStatus.SUCCEEDED, now=START, evidence="claimed")
    for bad in (
        [FIRST, FIRST],
        [],
        [FIRST.model_copy(update={"dependencies": ("absent",)})],
        [FIRST.model_copy(update={"acceptance": "anything"})],
        [FIRST.model_copy(update={"dependencies": ("first",)})],
    ):
        with pytest.raises(Conflict):
            repo.edit_plan(1, 1, bad, now=START)
    with pytest.raises(sqlite3.IntegrityError):
        create(repo)
    assert repo.run().revision == repo.run().list_version == len(repo.journal()) == 1
    start(repo)
    with pytest.raises(Conflict):
        repo.edit_plan(1, 1, [FIRST], now=START)
    with pytest.raises(Conflict):
        repo.edit_plan(
            2,
            1,
            [FIRST.model_copy(update={"description": "replace active"})],
            now=START,
        )
    repo.transition(2, RunStatus.PAUSED, now=START, evidence="insufficient context")
    with pytest.raises(Conflict):
        repo.transition(3, RunStatus.RUNNING, now=START)
    repo.transition(3, RunStatus.RUNNING, now=START, evidence="scope clarified")
    repo.transition(4, RunStatus.CANCELLED, now=START, evidence="operator cancelled")
    with pytest.raises(Conflict):
        start(repo)
    assert repo.tasks()[0].status == TaskStatus.STOPPED


def test_approval_settlement_and_completion(repo: Repository) -> None:
    start(repo)
    spec = operation(repo, approval=True)
    with pytest.raises(Conflict):
        repo.reserve(2, spec, tokens=9, now=START)
    approval = repo.request_approval(2, spec, now=START)
    assert repo.run().phase == Phase.APPROVAL
    repo.decide(3, approval, grant=True, now=START)
    with pytest.raises(Conflict):
        repo.reserve(
            4, spec.model_copy(update={"name": "changed"}), tokens=9, now=START
        )
    attempt = repo.reserve(4, spec, tokens=9, now=START)
    assert attempt and repo.operation(attempt.operation_id) == spec
    assert repo.approvals()[0].attempt_id == attempt.id
    assert repo.run().budget.held == 9
    with pytest.raises(Conflict):
        repo.reserve(5, spec, tokens=9, now=START)
    receipt = repo.settle(
        5,
        attempt.id,
        Outcome.SUCCEEDED,
        now=START,
        fields={"observation": "done"},
        artifacts=[FILE],
        task_result="succeeded",
        evidence="validator passed",
        usage=Usage(source="fixture", input_tokens=2, output_tokens=3),
    )
    assert (
        repo.settle(5, attempt.id, Outcome.SUCCEEDED, now=START, fields={}) == receipt
    )
    run = repo.run()
    assert (run.revision, run.budget.steps, run.budget.tokens, run.budget.held) == (
        6,
        1,
        5,
        0,
    )
    assert repo.artifacts() == [FILE]
    assert repo.tasks()[0].verified_manifest == run.manifest
    repo.transition(6, RunStatus.SUCCEEDED, now=START, evidence="Final manifest passed")
    assert repo.run().status == RunStatus.SUCCEEDED


def test_unknown_and_budget_exhaustion(tmp_path: Path) -> None:
    repo = Repository(tmp_path / "run.db", Credentials())
    create(repo, RunConfig(max_steps=1))
    start(repo)
    spec = operation(repo)
    a = repo.reserve(2, spec, tokens=10, now=START)
    assert a
    repo.settle(
        3,
        a.id,
        Outcome.UNKNOWN,
        now=START,
        fields={},
        usage=Usage(source="fixture", input_tokens=2),
    )
    assert repo.run().budget.tokens == 10 and repo.run().phase == Phase.RECONCILE
    repo.transition(
        4, RunStatus.RUNNING, now=START, evidence="Operator recorded missing response"
    )
    assert repo.reserve(5, spec, tokens=10, now=START) is None
    assert repo.run().status == RunStatus.EXHAUSTED and len(repo.attempts()) == 1
    repo.close()


def test_atomic_failure_in_admission_and_settlement(
    repo: Repository, tmp_path: Path
) -> None:
    start(repo)
    spec = operation(repo)
    for kind in ("admission", "settled"):
        a = None
        if kind == "settled":
            a = repo.reserve(2, spec, tokens=8, now=START)
        baseline = repo.state_hash()
        previous_events = repo.journal()
        with sqlite3.connect(tmp_path / "run.db") as conn:
            conn.execute(
                "CREATE TRIGGER fail_journal BEFORE INSERT ON journal BEGIN SELECT RAISE(ABORT,'injected'); END"
            )
        with pytest.raises(sqlite3.IntegrityError, match="injected"):
            if a is None:
                repo.reserve(2, spec, tokens=8, now=START)
            else:
                repo.settle(
                    3,
                    a.id,
                    Outcome.SUCCEEDED,
                    now=START,
                    fields={"observation": "ok"},
                    artifacts=[FILE],
                    task_result="succeeded",
                    evidence="passed",
                    plan_update=(
                        1,
                        [
                            FIRST,
                            TaskSpec(
                                id="extra", description="Review", acceptance="Verified"
                            ),
                        ],
                    ),
                )
        reader = Repository(tmp_path / "run.db", Credentials())
        assert reader.state_hash() == baseline and reader.journal() == previous_events
        assert reader.artifacts() == [] and reader.run().list_version == 1
        reader.close()
        with sqlite3.connect(tmp_path / "run.db") as conn:
            conn.execute("DROP TRIGGER fail_journal")


@pytest.mark.parametrize(
    "sql", ["DELETE FROM journal", "UPDATE journal SET kind='other'"]
)
def test_journal_immutable(repo: Repository, tmp_path: Path, sql: str) -> None:
    with (
        sqlite3.connect(tmp_path / "run.db") as conn,
        pytest.raises(sqlite3.IntegrityError),
    ):
        conn.execute(sql)


def test_canonical_hash() -> None:
    assert canonical({"b": [2, 1], "a": "é"}) == '{"a":"é","b":[2,1]}'
    assert digest({"a": 1, "b": 2}) == digest({"b": 2, "a": 1})
    assert digest([1, 2]) != digest([2, 1])
    with pytest.raises(ValueError):
        canonical({"floating": 1.0})


def test_persistent_redaction(tmp_path: Path) -> None:
    key = "synthetic-" + "secret-marker"
    header = "synthetic-" + "auth-marker"
    repo = Repository(tmp_path / "secret-test.db", Credentials(SecretStr(key)))
    repo.create(
        "run",
        key,
        FIRST,
        RunConfig(model=key),
        Metadata(fixture_version=key),
        now=START,
    )
    start(repo)
    a = repo.reserve(2, operation(repo), tokens=12, now=START)
    assert a
    repo.settle(
        3,
        a.id,
        Outcome.SUCCEEDED,
        now=START,
        fields={
            "observation": {"headers": {"Authorization": header}, "nested": [key]},
            "unlisted": header,
        },
        task_result="succeeded",
        artifacts=[FILE],
        evidence=key,
    )
    assert repo.run().goal == repo.run().metadata.fixture_version == "[REDACTED]"
    assert repo.run().config["model"] == "[REDACTED]"
    assert key not in json.dumps(repo.journal()) and header not in json.dumps(
        repo.journal()
    )
    live = list(tmp_path.glob("secret-test.db*"))
    assert {p.name for p in live} == {
        "secret-test.db",
        "secret-test.db-wal",
        "secret-test.db-shm",
    }
    for p in live:
        assert (
            key.encode() not in p.read_bytes() and header.encode() not in p.read_bytes()
        )
    repo.close()
    data = (tmp_path / "secret-test.db").read_bytes()
    assert key.encode() not in data and header.encode() not in data


def test_two_tasks_atomic_plan_and_validation(repo: Repository) -> None:
    start(repo)
    spec = operation(repo)
    attempt = repo.reserve(2, spec, tokens=5, now=START)
    assert attempt
    extra = TaskSpec(
        id="verify",
        description="Verify text",
        acceptance="Expected text",
        dependencies=(FIRST.id,),
    )
    repo.settle(
        3,
        attempt.id,
        Outcome.SUCCEEDED,
        now=START,
        fields={},
        artifacts=[FILE],
        task_result="succeeded",
        evidence="Title found",
        plan_update=(1, [FIRST, extra]),
    )
    assert [t.status for t in repo.tasks()] == [TaskStatus.SUCCEEDED, TaskStatus.ACTIVE]
    assert repo.run().list_version == 2
    with pytest.raises(Conflict):
        repo.transition(4, RunStatus.SUCCEEDED, now=START, evidence="Premature claim")


def test_denied_approval_and_interrupted_cancellation(tmp_path: Path) -> None:
    for mode in ("denied", "cancelled"):
        repo = Repository(tmp_path / f"{mode}.db", Credentials())
        create(repo)
        start(repo)
        if mode == "denied":
            key = repo.request_approval(2, operation(repo, approval=True), now=START)
            repo.decide(3, key, grant=False, now=START)
            assert repo.approvals()[0].status == "denied"
        else:
            repo.reserve(2, operation(repo), now=START, tokens=7)
            repo.transition(
                3, RunStatus.CANCELLED, now=START, evidence="operator request"
            )
            assert repo.attempts()[0].status == Outcome.UNKNOWN
            assert repo.run().budget.tokens == 7 and repo.run().budget.held == 0
        assert repo.run().status == RunStatus.CANCELLED
        repo.close()


def test_reservation_retries_and_overage(repo: Repository) -> None:
    start(repo)
    spec = operation(repo)
    first = repo.reserve(2, spec, tokens=4, now=START)
    assert first
    repo.settle(3, first.id, Outcome.FAILED, now=START, fields={})
    second = repo.reserve(4, spec, tokens=4, now=START)
    assert second and second.ordinal == 2 and second.operation_id == first.operation_id
    repo.settle(
        5,
        second.id,
        Outcome.SUCCEEDED,
        now=START,
        fields={},
        artifacts=[FILE],
        usage=Usage(source="fixture", input_tokens=5, output_tokens=2),
    )
    assert repo.run().status == RunStatus.EXHAUSTED and repo.run().budget.tokens == 11
    assert repo.artifacts() == []


def test_deadline_and_duplicate_blob_conflict(repo: Repository) -> None:
    start(repo)
    a = repo.reserve(2, operation(repo), tokens=3, now=START)
    assert a
    with pytest.raises(Conflict):
        repo.settle(
            3,
            a.id,
            Outcome.SUCCEEDED,
            now=START,
            fields={},
            artifacts=[FILE, FILE.model_copy(update={"path": "other.md", "size": 100})],
        )
    assert repo.run().budget.held == 3
    repo.settle(
        3,
        a.id,
        Outcome.SUCCEEDED,
        now=repo.run().budget.deadline_us,
        fields={},
        artifacts=[FILE],
        task_result="succeeded",
        evidence="late",
    )
    assert repo.run().status == RunStatus.EXHAUSTED
    assert repo.tasks()[0].status == TaskStatus.STOPPED and repo.artifacts() == []


def test_clarify_and_fail_internal_validator(repo: Repository) -> None:
    start(repo)
    repo.transition(2, RunStatus.PAUSED, now=START, evidence="context limit")
    repo.clarify(3, 1, "Narrower description", now=START)
    task = repo.tasks()[0]
    assert task.acceptance == FIRST.acceptance and task.status == TaskStatus.ACTIVE
    repo.transition(4, RunStatus.RUNNING, now=START, evidence="clarified")
    repo.finish_task(
        5,
        task.id,
        passed=False,
        evidence="Missing required title",
        manifest=repo.run().manifest,
        now=START,
    )
    assert repo.run().status == RunStatus.FAILED
    assert repo.run().budget.steps == 0
    assert repo.tasks()[0].status == TaskStatus.FAILED


def test_ddl_constraints(repo: Repository, tmp_path: Path) -> None:
    start(repo)
    a = repo.reserve(2, operation(repo), tokens=8, now=START)
    assert a
    with sqlite3.connect(tmp_path / "run.db") as conn:
        conn.execute("PRAGMA foreign_keys=ON")
        for sql in (
            "INSERT INTO tasks VALUES('new',1,'new','check','active',NULL,NULL)",
            "INSERT INTO dependencies VALUES('first','absent')",
            "INSERT INTO attempts SELECT 'new',operation_id,2,2,status,reserved,started_us,NULL,NULL,NULL,NULL FROM attempts",
            "INSERT OR REPLACE INTO journal SELECT * FROM journal WHERE seq=1",
        ):
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute(sql)
    assert repo.attempt(a.id) == a
