import signal
import subprocess
import sys
from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from unittest.mock import create_autospec, patch

import pytest
from crash_worker import CANARY, CREDS, NOW, Driver

from long_horizon_agent_harness.engine import Clock, Engine
from long_horizon_agent_harness.replay import Divergence, replay
from long_horizon_agent_harness.repository import Conflict, Repository
from long_horizon_agent_harness.sandbox import ContainerEvidence, Sandbox
from long_horizon_agent_harness.state import Outcome, RunStatus, canonical, digest
from long_horizon_agent_harness.tools import Registry
from long_horizon_agent_harness.workspace import Workspace


def command(root: Path, boundary: str) -> list[str]:
    return [
        sys.executable,
        str(Path(__file__).with_name("crash_worker.py")),
        str(root),
        boundary,
    ]


def terminate(root: Path, boundary: str) -> None:
    child = subprocess.run(command(root, boundary), capture_output=True, timeout=15)
    assert child.returncode == -signal.SIGKILL, child.stderr


def owner(
    repo: Repository,
    blobs: Workspace,
    *,
    now: int = NOW,
    sandbox: Sandbox | None = None,
) -> Engine:
    return Engine(
        repo,
        Registry(
            repo,
            blobs,
            CREDS,
            frozenset(repo.run().metadata.allowed_tools),
            sandbox=sandbox,
            wall_us=lambda: now,
        ),
        Driver(),
        clock=Clock(lambda: now, lambda: 0),
    )


def offline(root: Path, blobs: Workspace) -> int:
    with (
        closing(Repository(root / "state.db", CREDS, readonly=True)) as source,
        patch.object(Registry, "dispatch", side_effect=AssertionError),
        patch.object(Driver, "generate", side_effect=AssertionError),
        patch("socket.socket", side_effect=AssertionError),
        patch.object(Sandbox, "execute", side_effect=AssertionError),
        patch.object(Sandbox, "cleanup", side_effect=AssertionError),
        patch.object(Workspace, "publish", side_effect=AssertionError),
    ):
        return replay(source, blobs, CREDS)


@pytest.mark.parametrize(
    ("boundary", "steps_before", "steps_after", "publications"),
    [
        ("before_intent_commit", 1, 2, 1),
        ("after_intent_commit", 2, 3, 1),
        ("after_publication", 2, 2, 0),
        ("during_settlement", 2, 2, 0),
        ("after_settlement", 2, 2, 0),
        ("model_intent", 1, 3, 1),
        ("granted", 1, 2, 1),
    ],
)
def test_sigkill_resume_and_offline_replay(
    tmp_path: Path,
    boundary: str,
    steps_before: int,
    steps_after: int,
    publications: int,
) -> None:
    terminate(tmp_path, boundary)
    with (
        closing(Repository(tmp_path / "state.db", CREDS)) as repo,
        closing(Workspace(tmp_path / "blobs")) as blobs,
    ):
        before = repo.run()
        assert before.budget.steps == steps_before
        assert (
            before.budget.held > 0
            if boundary == "model_intent"
            else before.budget.held == 0
        )
        assert len(repo.artifacts()) == (boundary == "after_settlement")
        assert repo.journal()[-1]["after_hash"] == repo.state_hash()
        with patch.object(blobs, "publish", wraps=blobs.publish) as publish:
            assert owner(repo, blobs).resume().status == RunStatus.SUCCEEDED
            assert owner(repo, blobs).resume().status == RunStatus.SUCCEEDED
            assert publish.call_count == publications
        after = repo.run()
        assert after.budget.steps == steps_after
        assert after.budget.tokens == before.budget.held + 7
        assert after.budget.deadline_us == before.budget.deadline_us
        assert after.budget.held == 0
        receipts = list((tmp_path / "blobs").glob(".receipt-*"))
        assert len(receipts) == 1
        assert blobs.read(repo.artifacts()[0]) == b"OK"
        attempts = repo.attempts()
        if boundary in {"model_intent", "after_intent_commit"}:
            old = next(a for a in attempts if a.status == Outcome.UNKNOWN)
            assert any(
                a.operation_id == old.operation_id and a.ordinal == 2 for a in attempts
            )
        if boundary == "granted":
            assert repo.approvals()[0].attempt_id == attempts[-1].id
        snapshot = {
            p.name: (p.read_bytes(), p.stat().st_mtime_ns)
            for p in (tmp_path / "blobs").iterdir()
        }
        assert offline(tmp_path, blobs) == offline(tmp_path, blobs) == after.revision
        assert repo.state_hash() == repo.journal()[-1]["after_hash"]
        assert snapshot == {
            p.name: (p.read_bytes(), p.stat().st_mtime_ns)
            for p in (tmp_path / "blobs").iterdir()
        }
        assert CANARY not in canonical(repo.journal())
        for path in list(tmp_path.glob("state.db*")) + receipts:
            assert CANARY.encode() not in path.read_bytes()


def test_uncertain_shell_is_never_repeated(tmp_path: Path) -> None:
    terminate(tmp_path, "shell_intent")
    with (
        closing(Repository(tmp_path / "state.db", CREDS)) as repo,
        closing(Workspace(tmp_path / "blobs")) as blobs,
        patch.object(Registry, "dispatch", side_effect=AssertionError),
    ):
        sandbox = create_autospec(Sandbox, instance=True)
        inspected = False

        def cleanup(
            run_id: str,
            attempts: set[str],
            *,
            inspect: Callable[[ContainerEvidence], None],
        ) -> int:
            nonlocal inspected
            if inspected:
                return 0
            assert run_id == repo.run().id and len(attempts) == 1
            inspect(
                ContainerEvidence(
                    attempt=next(iter(attempts)), running=False, exit_code=0, oom=False
                )
            )
            inspected = True
            return 1

        sandbox.cleanup.side_effect = cleanup
        engine = owner(repo, blobs, sandbox=sandbox)
        assert engine.resume().status == RunStatus.PAUSED
        assert engine.resume().reason == "unknown outcome"
        attempt = repo.attempts()[-1]
        assert [e["kind"] for e in repo.journal()].count("container_inspected") == 1
        assert sandbox.cleanup.call_args.args == (repo.run().id, {attempt.id})
        assert attempt.status == Outcome.UNKNOWN and repo.run().budget.steps == 2
        assert repo.approvals()[0].attempt_id == attempt.id
        assert offline(tmp_path, blobs) == repo.run().revision


def test_competing_resume_rejected_until_owner_dies(tmp_path: Path) -> None:
    with subprocess.Popen(command(tmp_path, "busy"), stdout=subprocess.PIPE) as child:
        try:
            assert child.stdout and child.stdout.readline() == b"locked\n"
            inode = (tmp_path / ".run.lock").stat().st_ino
            with (
                pytest.raises(Conflict, match="busy"),
                closing(Repository(tmp_path / "state.db", CREDS)) as repo,
                closing(Workspace(tmp_path / "blobs")) as blobs,
            ):
                owner(repo, blobs).resume()
        finally:
            child.kill()
            assert child.wait(timeout=5) == -signal.SIGKILL
    with (
        closing(Repository(tmp_path / "state.db", CREDS)) as repo,
        closing(Workspace(tmp_path / "blobs")) as blobs,
    ):
        assert repo.run().revision == 3 and repo.run().budget.held > 0
        assert owner(repo, blobs).resume().status == RunStatus.SUCCEEDED
        assert (tmp_path / ".run.lock").stat().st_ino == inode


@pytest.mark.parametrize(
    "mutation", ["arguments", "hash", "order", "truncated", "extra", "clock"]
)
def test_replay_first_difference_is_sanitized(tmp_path: Path, mutation: str) -> None:
    terminate(tmp_path, "after_publication")
    with (
        closing(Repository(tmp_path / "state.db", CREDS)) as repo,
        closing(Workspace(tmp_path / "blobs")) as blobs,
    ):
        owner(repo, blobs).resume()
        events = repo.journal()
        seq = 5
        if mutation == "arguments":
            payload = events[seq - 1]["payload"]
            assert isinstance(payload, dict) and isinstance(payload["spec"], dict)
            payload["spec"]["arguments"] = CANARY
        elif mutation == "hash":
            events[seq - 1]["after_hash"] = CANARY
        elif mutation == "order":
            events[seq - 1], events[seq] = events[seq], events[seq - 1]
        elif mutation == "truncated":
            seq = len(events)
            events.pop()
        elif mutation == "extra":
            seq = len(events) + 1
            events.append(events[-1])
        else:
            payload = events[seq - 1]["payload"]
            assert isinstance(payload, dict) and isinstance(payload["inputs_v1"], list)
            payload["inputs_v1"].append(CANARY)
        with (
            patch.object(repo, "journal", return_value=events),
            pytest.raises(Divergence) as exc,
        ):
            replay(repo, blobs, CREDS)
        assert f"sequence {seq} " in str(exc.value)
        assert CANARY not in str(exc.value)


@pytest.mark.parametrize(
    "clock, expected",
    [(NOW - 1, RunStatus.PAUSED), (NOW + 900_000_000, RunStatus.EXHAUSTED)],
)
def test_restart_clock_preserves_full_unknown_charge(
    tmp_path: Path, clock: int, expected: RunStatus
) -> None:
    terminate(tmp_path, "model_intent")
    with (
        closing(Repository(tmp_path / "state.db", CREDS)) as repo,
        closing(Workspace(tmp_path / "blobs")) as blobs,
        patch.object(Driver, "generate", side_effect=AssertionError),
    ):
        before = repo.run().budget
        after = owner(repo, blobs, now=clock).resume()
        assert after.status == expected
        assert after.budget.tokens == before.held and after.budget.held == 0
        assert (
            after.budget.steps == 1 and after.budget.deadline_us == before.deadline_us
        )
        assert offline(tmp_path, blobs) == after.revision


def test_damaged_attempt_receipt_pauses_without_publication(tmp_path: Path) -> None:
    terminate(tmp_path, "after_publication")
    next((tmp_path / "blobs").glob(".receipt-*")).write_bytes(b"x" * 64)
    with (
        closing(Repository(tmp_path / "state.db", CREDS)) as repo,
        closing(Workspace(tmp_path / "blobs")) as blobs,
        patch.object(Registry, "dispatch", side_effect=AssertionError),
    ):
        after = owner(repo, blobs).resume()
        assert after.status == RunStatus.PAUSED
        assert not repo.artifacts() and repo.attempts()[-1].status == Outcome.UNKNOWN
        assert offline(tmp_path, blobs) == after.revision


def test_sanitized_rejection_replays_and_missing_sensitive_input_stops_replay(
    tmp_path: Path,
) -> None:
    from test_engine import SECRET, setup, write

    from long_horizon_agent_harness.replay import CheckedStore

    observed: set[str] = set()
    committed = CheckedStore.committed

    def inspect(store: CheckedStore) -> None:
        for path in store.owner.directory.glob("copy.db*"):
            assert SECRET.encode() not in path.read_bytes()
            observed.add(path.name)
        committed(store)

    with (
        setup(tmp_path / "secret", [write(text=SECRET)]) as (engine, repo, _),
        patch.object(CheckedStore, "committed", inspect),
    ):
        assert engine.start().status == RunStatus.FAILED
        assert (
            replay(repo, engine.registry.workspace, engine.registry.credentials)
            == repo.run().revision
        )
        # A legacy tape may contain only the marker for an indispensable redacted input.
        events = repo.journal()
        payload = events[3]["payload"]
        assert isinstance(payload, dict) and isinstance(payload["inputs_v1"], list)
        for i, item in enumerate(payload["inputs_v1"]):
            if isinstance(item, dict) and item["kind"] == "model_error":
                payload["inputs_v1"][i] = {"kind": "unreplayable"}
                break
        payload["input_digest"] = digest(payload["inputs_v1"])
        with (
            patch.object(repo, "journal", return_value=events),
            pytest.raises(Divergence, match="sequence 4 .*unreplayable") as caught,
        ):
            replay(repo, engine.registry.workspace, engine.registry.credentials)
        assert SECRET not in str(caught.value)
        assert {"copy.db", "copy.db-wal", "copy.db-shm"} <= observed
        for path in (tmp_path / "secret").glob("state.db*"):
            assert SECRET.encode() not in path.read_bytes()


def test_cleanup_failure_blocks_dispatch_and_leaves_checkpoint(tmp_path: Path) -> None:
    from long_horizon_agent_harness.workspace import ToolFailure

    terminate(tmp_path, "shell_intent")
    with (
        closing(Repository(tmp_path / "state.db", CREDS)) as repo,
        closing(Workspace(tmp_path / "blobs")) as blobs,
    ):
        before = repo.state_hash()
        sandbox = create_autospec(Sandbox, instance=True)
        sandbox.cleanup.side_effect = ToolFailure(CANARY)
        with pytest.raises(Conflict, match="cleanup unconfirmed") as caught:
            owner(repo, blobs, sandbox=sandbox).resume()
        assert repo.state_hash() == before and CANARY not in str(caught.value)


@pytest.mark.parametrize(
    ("boundary", "status", "content"),
    [
        ("edit_intent", RunStatus.PAUSED, b"pending"),
        ("edit_proof", RunStatus.SUCCEEDED, b"OK"),
    ],
)
def test_interrupted_edit_requires_complete_proof(
    tmp_path: Path, boundary: str, status: RunStatus, content: bytes
) -> None:
    terminate(tmp_path, boundary)
    with (
        closing(Repository(tmp_path / "state.db", CREDS)) as repo,
        closing(Workspace(tmp_path / "blobs")) as blobs,
        patch.object(Registry, "dispatch", side_effect=AssertionError),
    ):
        after = owner(repo, blobs).resume()
        assert after.status == status and after.budget.steps == 4
        assert blobs.read(repo.artifacts()[0]) == content
        assert offline(tmp_path, blobs) == after.revision
