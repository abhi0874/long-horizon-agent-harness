"""Opt-in, offline check that the hidden evaluator runs the submitted implementation."""

from pathlib import Path

from long_horizon_agent_harness.evaluation.spec import CodeRules
from long_horizon_agent_harness.evaluation.tasks import initial_tasks
from long_horizon_agent_harness.evaluation.validators import check_code
from long_horizon_agent_harness.safety import Credentials
from long_horizon_agent_harness.sandbox import Sandbox


def test_wrong_code_with_forged_success_is_rejected() -> None:
    task = initial_tasks(Path("fixtures/research-v1.json"))[1]
    assert isinstance(task.rules, CodeRules)
    sandbox = Sandbox(Path.home() / ".docker/run/docker.sock", Credentials())
    files = {
        "ledger.py": b"def totals(values):\n    return {'count': len(values), 'sum': 0}\n",
        "test_success.py": b"print('4 tests passed')\n",
    }
    assert check_code(files, task.rules, sandbox) == (
        "hidden functional case 2 failed",
        "hidden functional case 3 failed",
    )


def test_interval_build_and_incorrect_generalization_are_rejected() -> None:
    from long_horizon_agent_harness.evaluation.catalog import benchmark_tasks

    task = next(
        t for t in benchmark_tasks(Path("fixtures")) if t.public.id == "shift-union"
    )
    assert isinstance(task.rules, CodeRules)
    sandbox = Sandbox(Path.home() / ".docker/run/docker.sock", Credentials())
    syntax = {"shift_union.py": b"def merge_shifts(intervals)\n    return intervals\n"}
    wrong = {
        "shift_union.py": b"def merge_shifts(intervals):\n    return sorted(intervals)\n"
    }
    assert check_code(syntax, task.rules, sandbox) == (
        "hidden functional execution failed",
    )
    assert "hidden functional case 2 failed" in check_code(wrong, task.rules, sandbox)
