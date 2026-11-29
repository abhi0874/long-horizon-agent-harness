"""Explicit local inference test. Start the dedicated server described in docs/agent-loop.md."""

import hashlib
from pathlib import Path

import pytest
from typer.testing import CliRunner

from long_horizon_agent_harness.cli import app
from long_horizon_agent_harness.ollama import MODEL, MODEL_DIGEST
from long_horizon_agent_harness.repository import Repository
from long_horizon_agent_harness.safety import Credentials
from long_horizon_agent_harness.state import RunStatus
from long_horizon_agent_harness.workspace import Workspace


def test_real_artifact(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    settings = {
        "PROVIDER": "ollama",
        "MODEL": MODEL,
        "MAX_STEPS": "6",
        "MAX_TOKENS": "20000",
        "MAX_OUTPUT_TOKENS": "256",
        "TIME_LIMIT_S": "180",
        "TIMEOUT_S": "60",
        "MAX_RETRIES": "1",
    }
    for key, value in settings.items():
        monkeypatch.setenv("HARNESS_" + key, value)
    run = tmp_path / "run"
    runner = CliRunner()
    goal = "Create proof.txt containing exactly the seven ASCII characters ORBIT-7 with no newline. Use write_file once."
    assert (
        runner.invoke(
            app,
            [
                "submit",
                str(run),
                goal,
                "proof.txt",
                hashlib.sha256(b"ORBIT-7").hexdigest(),
            ],
        ).exit_code
        == 0
    )
    result = runner.invoke(app, ["execute", str(run)])
    repo = Repository(run / "state.db", Credentials(), readonly=True)
    work = Workspace(run / "blobs")
    try:
        for a in repo.attempts():
            print(a.step, repo.operation(a.operation_id).name, a.status.value, a.result)
        assert result.exit_code == 0 and repo.run().status == RunStatus.SUCCEEDED
        assert repo.run().metadata.model_digest == MODEL_DIGEST
        assert any(
            repo.operation(a.operation_id).name == "write_file" for a in repo.attempts()
        )
        (artifact,) = repo.artifacts()
        assert artifact.path == "proof.txt" and work.read(artifact) == b"ORBIT-7"
    finally:
        work.close()
        repo.close()
