"""Opt-in budget checks against the dedicated, cached local model."""

import json
from contextlib import closing
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from long_horizon_agent_harness.config import RunConfig
from long_horizon_agent_harness.engine import Engine, Target, wall_us
from long_horizon_agent_harness.ollama import MODEL, MODEL_DIGEST, Ollama, _local
from long_horizon_agent_harness.repository import Repository
from long_horizon_agent_harness.safety import Credentials
from long_horizon_agent_harness.state import Metadata, RunStatus, TaskSpec
from long_horizon_agent_harness.tools import Registry
from long_horizon_agent_harness.workspace import Workspace


@pytest.mark.parametrize(
    "case", ["admission", "context", "output", "deadline", "strip_usage"]
)
def test_local_budget(case: str, tmp_path: Path) -> None:
    creds = Credentials()
    cap = 1 if case == "output" else 512
    hold = 8192 + cap
    config = RunConfig(
        provider="ollama",
        model=MODEL,
        max_steps=1,
        max_retries=0,
        max_output_tokens=cap,
        max_tokens=hold - int(case == "admission"),
        timeout_s=1 if case == "deadline" else 30,
        time_limit_s=60,
    )
    paths: list[str] = []
    counters: dict[str, object] = {}

    async def observe(path: str, body: dict[str, Any] | None, seconds: float) -> Any:
        paths.append(path)
        data = await _local(path, body, seconds)
        if path.endswith("completions"):
            counters.update(
                finish=data["choices"][0]["finish_reason"], usage=data.get("usage")
            )
            if case == "strip_usage":
                data.pop("usage", None)
        return data

    root = tmp_path / "blobs"
    root.mkdir(mode=0o700)
    task = "Write a detailed 400-word description of the four seasons into seasons.txt."
    with (
        closing(Repository(tmp_path / "state.db", creds)) as repo,
        closing(Workspace(root)) as workspace,
    ):
        repo.create(
            case,
            task,
            TaskSpec(
                id="deliver",
                description=task,
                acceptance=Target(
                    path="seasons.txt", sha256="0" * 64
                ).model_dump_json(),
            ),
            config,
            Metadata(model_digest=MODEL_DIGEST, allowed_tools=("write_file",)),
            now=wall_us(),
        )
        engine = Engine(
            repo,
            Registry(repo, workspace, creds, frozenset({"write_file"})),
            Ollama(),
            window=128 if case == "context" else 8192,
        )
        with patch("long_horizon_agent_harness.ollama._local", side_effect=observe):
            run = engine.start()
        print(
            json.dumps(
                {
                    "case": case,
                    "state": run.status.value,
                    "reason": run.reason,
                    "steps": run.budget.steps,
                    "charged": run.budget.tokens,
                    "hold": hold,
                    "requests": paths,
                    **counters,
                }
            )
        )
        if case in ("admission", "context"):
            assert not paths and run.budget.steps == run.budget.tokens == 0
            assert run.status == (
                RunStatus.PAUSED if case == "context" else RunStatus.EXHAUSTED
            )
        else:
            assert (
                paths == ["/api/tags", "/v1/chat/completions"] and run.budget.steps == 1
            )
            (attempt,) = repo.attempts()
            assert (
                attempt.reserved == hold
                and run.budget.held == 0
                and not repo.artifacts()
            )
            if case == "output":
                assert counters["finish"] == "length" and attempt.output_tokens == cap
            elif case == "deadline":
                assert run.reason == "timeout" and run.budget.tokens == hold
            else:
                assert (
                    counters["usage"]
                    and attempt.input_tokens is attempt.output_tokens is None
                    and run.budget.tokens == hold
                )
