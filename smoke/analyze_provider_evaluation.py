"""Verify a frozen Step 26 archive and write publication-safe per-trial measurements."""

import json
import sys
from collections import Counter
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from provider_evaluation import ROOT, inputs

from long_horizon_agent_harness.evaluation.catalog import benchmark_tasks
from long_horizon_agent_harness.evaluation.runner import validate
from long_horizon_agent_harness.evaluation.spec import Result
from long_horizon_agent_harness.ollama import NativeOllama, Ollama
from long_horizon_agent_harness.replay import replay
from long_horizon_agent_harness.repository import Repository
from long_horizon_agent_harness.safety import Credentials
from long_horizon_agent_harness.sandbox import Sandbox
from long_horizon_agent_harness.state import digest
from long_horizon_agent_harness.tools import Registry
from long_horizon_agent_harness.workspace import Workspace


def main(root: Path, output: Path) -> None:
    freeze = json.loads((root / "freeze.json").read_text())
    assert inputs() == freeze["files"] and digest(inputs()) == freeze["freeze_hash"]
    rows = [
        json.loads(line) for line in (root / "trials.jsonl").read_text().splitlines()
    ]
    schedule = freeze["schedule"]
    assert len(rows) == 2 * len(schedule) == 36
    tasks = {t.public.id: t for t in benchmark_tasks(ROOT / "fixtures")}
    creds = Credentials()
    sandbox = Sandbox(Path.home() / ".docker/run/docker.sock", creds)
    common: dict[str, tuple[object, ...]] = {}
    trials = []
    for index, (rep, task, route) in enumerate(schedule):
        started, graded = rows[index * 2 : index * 2 + 2]
        assert started["event"] == "started" and graded["event"] == "graded"
        assert all(
            [r["repetition"], r["task"], r["setting"]] == [rep, task, route]
            for r in (started, graded)
        )
        result = Result.model_validate_json(json.dumps(graded["result"]))
        conditions = (
            result.prompt_hash,
            result.specification_hash,
            result.fixture_hash,
            result.corpus_hash,
            result.policy_hash,
            result.budget,
            result.model_digest,
            result.sandbox_image,
        )
        assert conditions == common.setdefault(task, conditions)
        directory = root / route / f"{rep}-harness-{task}"
        with (
            closing(Repository(directory / "state.db", creds, readonly=True)) as repo,
            closing(Workspace(directory / "blobs")) as work,
        ):
            run = repo.run()
            repo.verify_checkpoint()
            assert (
                result.state_hash == repo.state_hash()
                and result.model_digest == freeze["digest"]
            )
            assert (
                run.config == result.budget.public_record()
                and result.budget.fallback_order is None
            )
            failures = validate(tasks[task], repo, work, sandbox)
            assert result.artifact_correct == (not failures)
            assert result.passed == (not failures and run.status.value == "succeeded")
            counts: Counter[str] = Counter()
            charged = 0
            attempts = repo.attempts()
            for a in attempts:
                op = repo.operation(a.operation_id)
                assert a.ended_us is not None
                if op.kind == "model":
                    counts["model_attempts"] += 1
                    err = (a.result or {}).get("error")
                    if isinstance(err, str):
                        counts[err] += 1
                    inp, out = a.input_tokens, a.output_tokens
                    cost = (
                        max(a.reserved, inp or 0, out or 0)
                        if inp is None or out is None
                        else inp + out
                    )
                    if a.ended_us >= min(
                        run.budget.deadline_us,
                        int(str(op.arguments["request_deadline"])),
                    ):
                        cost = max(cost, a.reserved)
                    charged += cost
            assert (
                charged == result.tokens == run.budget.tokens and run.budget.held == 0
            )
            assert len(attempts) == result.steps == run.budget.steps
            assert sum(a.input_tokens or 0 for a in attempts) == result.input_tokens
            assert sum(a.output_tokens or 0 for a in attempts) == result.output_tokens
            with (
                patch("socket.socket", side_effect=AssertionError),
                patch.object(Registry, "dispatch", side_effect=AssertionError),
                patch.object(NativeOllama, "generate", side_effect=AssertionError),
                patch.object(Ollama, "generate", side_effect=AssertionError),
            ):
                events = replay(repo, work, creds)
            assert events == run.revision
            trials.append(
                {
                    **result.model_dump(mode="json"),
                    "route": route,
                    "position": index + 1,
                    "artifact_validation_failures": failures,
                    "model_attempts": counts["model_attempts"],
                    "malformed_responses": counts["malformed_response"],
                    "invalid_or_late_responses": counts["late or invalid response"],
                    "reconciled_tokens": charged,
                    "replayed_events": events,
                }
            )
    output.write_text(json.dumps({"freeze": freeze, "trials": trials}, indent=2) + "\n")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
