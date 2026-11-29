import os
import signal as os_signal
from pathlib import Path
from unittest.mock import patch

import pytest
from pydantic import JsonValue
from test_delegation import FETCH, GO, HASH, SUMMARY, session
from test_engine import SECRET, call, say, write
from test_memory import offline

from long_horizon_agent_harness.config import RunConfig
from long_horizon_agent_harness.providers import ErrorKind
from long_horizon_agent_harness.repository import Repository
from long_horizon_agent_harness.state import RunStatus, canonical
from long_horizon_agent_harness.stuck import detect

CONFIG = RunConfig(stuck_threshold=2, max_tokens=150000, max_output_tokens=256)
READ = call("read_file", {"path": "proof.txt"})
FINISH = call("write_file", {"path": "proof.txt", "text": "OK", "expected": HASH})


def recoveries(repo: Repository) -> list[JsonValue]:
    return [
        op.arguments["stuck_v1"]
        for a in repo.attempts()
        if "stuck_v1" in (op := repo.operation(a.operation_id)).arguments
    ]


def test_cycle_recovery_and_secret_safe_diagnostics(tmp_path: Path) -> None:
    with session(
        tmp_path, [write(text="pending"), *([READ, FETCH] * 3), FINISH], config=CONFIG
    ) as (repo, engine, driver):
        run = engine.start()
        assert run.status == RunStatus.SUCCEEDED and run.budget.steps == 16
        assert recoveries(repo) == [
            {"reason": "cyclic actions", "trigger_step": 14, "number": 1}
        ]
        assert "Change approach" in driver.script[-1].expected.messages[-1].content
        assert SECRET not in canonical(repo.journal())
        assert offline(tmp_path, engine.registry.workspace) == run.revision


def test_feedback_and_replan_then_pause(tmp_path: Path) -> None:
    with session(tmp_path, [FETCH] * 7, config=CONFIG) as (repo, engine, driver):
        run = engine.start()
        assert run.status == RunStatus.PAUSED and run.reason == "stuck: repeated action"
        assert run.budget.steps == 14 and len(recoveries(repo)) == 2
        assert "Replan" in driver.script[5].expected.messages[-1].content
        assert engine.resume().budget == run.budget
        assert offline(tmp_path, engine.registry.workspace) == run.revision


def test_redundant_writes_pause_without_changing_manifest(tmp_path: Path) -> None:
    again = call(
        "write_file", {"path": "proof.txt", "text": "pending", "expected": HASH}
    )
    with session(
        tmp_path,
        [write(text="pending"), again, again],
        config=CONFIG.model_copy(update={"stuck_recoveries": 0}),
    ) as (repo, engine, _):
        run = engine.start()
        assert run.reason == "stuck: redundant writes" and not recoveries(repo)
        assert repo.artifacts()[0].digest == HASH
        assert offline(tmp_path, engine.registry.workspace) == run.revision


def test_repeated_failures_use_budgeted_correction(tmp_path: Path) -> None:
    with session(
        tmp_path, [say("invalid"), say("invalid"), write()], config=CONFIG
    ) as (repo, engine, _):
        run = engine.start()
        assert run.status == RunStatus.SUCCEEDED and run.budget.steps == 4
        assert recoveries(repo) == [
            {"reason": "repeated failures", "trigger_step": 2, "number": 1}
        ]
        assert offline(tmp_path, engine.registry.workspace) == run.revision


def test_transport_failures_conservatively_charged(tmp_path: Path) -> None:
    with session(
        tmp_path,
        [ErrorKind.UNAVAILABLE] * 2 + [write()],
        config=CONFIG.model_copy(update={"max_retries": 3}),
    ) as (repo, engine, _):
        run = engine.start()
        assert run.status == RunStatus.SUCCEEDED and len(recoveries(repo)) == 1
        assert run.budget.tokens == sum(a.reserved for a in repo.attempts()[:2]) + 7
        assert offline(tmp_path, engine.registry.workspace) == run.revision


def test_recovery_allocation_shared_across_scopes(tmp_path: Path) -> None:
    with session(
        tmp_path,
        [GO, FETCH, FETCH, FETCH, SUMMARY, FETCH, FETCH, FETCH],
        config=CONFIG.model_copy(update={"stuck_recoveries": 1}),
    ) as (repo, engine, driver):
        run = engine.start()
        assert run.reason == "stuck: repeated action" and run.budget.steps == 14
        assert len(recoveries(repo)) == 1 and len(repo.transfers()) == 2
        assert "Change approach" in driver.script[4].expected.messages[-1].content
        assert (
            "parent-only assignment"
            not in driver.script[4].expected.messages[-1].content
        )
        assert offline(tmp_path, engine.registry.workspace) == run.revision


def test_corrective_tool_still_needs_approval(tmp_path: Path) -> None:
    with session(
        tmp_path,
        [write(text="pending"), READ, READ, READ, FETCH],
        approve=True,
        config=CONFIG,
    ) as (repo, engine, _):
        run = engine.start()
        assert run.reason == "approval required" and run.budget.steps == 9
        assert repo.approvals()[0].attempt_id is None and len(recoveries(repo)) == 1
        assert offline(tmp_path, engine.registry.workspace) == run.revision


def test_progress_and_stagnation_rules() -> None:
    rows: list[tuple[int, str, str, bool, dict[str, JsonValue] | None]] = []
    for n in range(12):
        rows.append(
            (
                n,
                "parent",
                "task",
                False,
                {"kind": "evidence", "action": "same-read", "novelty": str(n)},
            )
        )
        assert detect(rows, "parent", "task", 2) is None
    for n in range(8):
        rows.append(
            (
                12 + n,
                "parent",
                "task",
                False,
                {"kind": "evidence", "action": str(n), "novelty": "0"},
            )
        )
    found = detect(rows, "parent", "task", 2)
    assert found and found.reason == "unchanged task and evidence"
    rows.append(
        (
            20,
            "parent",
            "task",
            False,
            {"kind": "transition", "action": "task advanced", "novelty": None},
        )
    )
    assert detect(rows, "parent", "task", 2) is None


@pytest.mark.parametrize(
    "boundary", ["trigger", "corrective_intent", "settled_correction"]
)
def test_killed_recovery_is_bounded_and_replayable(
    tmp_path: Path, boundary: str
) -> None:
    child = os.fork()
    if child == 0:
        try:
            with session(tmp_path, [FETCH, FETCH, FETCH, write()], config=CONFIG) as (
                repo,
                engine,
                _,
            ):

                def kill() -> None:
                    attempts = repo.attempts()
                    if attempts:
                        a = attempts[-1]
                        if (a.step, a.status.value, boundary) in {
                            (6, "succeeded", "trigger"),
                            (7, "intent", "corrective_intent"),
                            (7, "succeeded", "settled_correction"),
                        }:
                            os.kill(os.getpid(), os_signal.SIGKILL)

                with patch.object(repo, "committed", kill):
                    engine.start()
        finally:
            os._exit(2)
    assert os.waitstatus_to_exitcode(os.waitpid(child, 0)[1]) == -os_signal.SIGKILL
    with session(tmp_path, [write()] if boundary == "trigger" else [], fresh=False) as (
        repo,
        engine,
        _,
    ):
        held = repo.run().budget.held
        run = engine.resume()
        assert len(recoveries(repo)) == 1
        if boundary == "corrective_intent":
            assert (
                run.status == RunStatus.PAUSED
                and run.budget.tokens == 21 + held
                and not repo.artifacts()
            )
        else:
            assert run.status == RunStatus.SUCCEEDED and run.budget.steps == 8
        assert offline(tmp_path, engine.registry.workspace) == run.revision


def test_second_correction_applies_only_an_authorized_plan(tmp_path: Path) -> None:
    from test_engine import setup, task

    plan = say(
        canonical(
            {
                "action": "plan",
                "version": 1,
                "tasks": [
                    task("main", "proof.txt").model_dump(mode="json"),
                    task("extra", "extra.txt").model_dump(mode="json"),
                ],
            }
        )
    )
    root = tmp_path / "run"
    with setup(
        root,
        [write(text="pending"), *([READ] * 5), plan, FINISH, write("extra.txt")],
        config=CONFIG,
    ) as (engine, repo, driver):
        run = engine.start()
        assert (
            run.status == RunStatus.SUCCEEDED
            and run.list_version == 2
            and len(recoveries(repo)) == 2
        )
        assert "Replan" in driver.script[6].expected.messages[-1].content
        assert [t.status.value for t in repo.tasks()] == ["succeeded", "succeeded"]
        assert offline(root, engine.registry.workspace) == run.revision


def test_detector_cannot_add_steps_past_parent_limit(tmp_path: Path) -> None:
    with session(
        tmp_path, [FETCH] * 3, config=CONFIG.model_copy(update={"max_steps": 6})
    ) as (repo, engine, _):
        run = engine.start()
        assert run.status == RunStatus.EXHAUSTED and run.budget.steps == 6
        assert (
            recoveries(repo) == []
            and offline(tmp_path, engine.registry.workspace) == run.revision
        )


def test_repeated_fetch_with_changing_evidence_is_productive(tmp_path: Path) -> None:
    from test_memory import URL

    from long_horizon_agent_harness.research import Evidence

    with session(
        tmp_path,
        [FETCH] * 5 + [write()],
        config=CONFIG.model_copy(update={"stuck_recoveries": 0}),
    ) as (repo, engine, _):
        research = engine.registry.research
        assert research
        # Controlled polling results share their URL and action but change content.
        pages = [
            Evidence.model_validate_json(
                canonical(
                    {
                        "source": "page",
                        "url": URL,
                        "retrieved_at": "2026-01-01T00:00:00Z",
                        "source_hash": "f" * 64,
                        "fetch_log_ref": "a" * 64,
                        "text": f"Station has {n} readings.",
                    }
                )
            )
            for n in range(5)
        ]
        with patch.object(research, "run", side_effect=pages):
            run = engine.start()
        assert run.status == RunStatus.SUCCEEDED and run.budget.steps == 12
        assert (
            not recoveries(repo)
            and offline(tmp_path, engine.registry.workspace) == run.revision
        )
