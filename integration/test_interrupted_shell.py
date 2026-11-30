"""Kill the owner of an approved running container, then recover its private run."""

import os
import signal
import subprocess
import sys
import tempfile
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from long_horizon_agent_harness.config import RunConfig
from long_horizon_agent_harness.engine import Engine, Target, wall_us
from long_horizon_agent_harness.providers import (
    ProviderRequest,
    ProviderResponse,
    ToolCall,
)
from long_horizon_agent_harness.replay import replay
from long_horizon_agent_harness.repository import Repository
from long_horizon_agent_harness.safety import Credentials
from long_horizon_agent_harness.sandbox import Sandbox
from long_horizon_agent_harness.state import Metadata, Outcome, RunStatus, TaskSpec
from long_horizon_agent_harness.tools import Registry
from long_horizon_agent_harness.workspace import Workspace


class ProposeShell:
    def generate(self, req: ProviderRequest) -> ProviderResponse:
        return ProviderResponse(
            model=req.model,
            finish_reason="tool_calls",
            tool_calls=(ToolCall(name="run_shell", arguments={"program": "sleep 25"}),),
        )


def engine(repo: Repository, work: Workspace, box: Sandbox) -> Engine:
    return Engine(
        repo,
        Registry(repo, work, Credentials(), frozenset({"run_shell"}), sandbox=box),
        ProposeShell(),
    )


def worker(root: Path, box: Sandbox, run_id: str) -> None:
    tempfile.tempdir = str(root)
    (root / "blobs").mkdir(mode=0o700)
    with (
        closing(Repository(root / "state.db", Credentials())) as repo,
        closing(Workspace(root / "blobs")) as work,
    ):
        repo.create(
            run_id,
            "Synthetic interruption",
            TaskSpec(
                id="job",
                description="Wait",
                acceptance=Target(path="proof", sha256="0" * 64).model_dump_json(),
            ),
            RunConfig(),
            Metadata(allowed_tools=("run_shell",), approval_tools=("run_shell",)),
            now=wall_us(),
        )
        driver = engine(repo, work, box)
        assert driver.start().status == RunStatus.PAUSED and len(repo.attempts()) == 1

        def kill_after_start(
            config: str, container: str, run: str, timeout: float
        ) -> None:
            box._control(config, "start", container)
            assert box._owned(config, container, run)["Running"] is True
            assert repo.approvals()[0].attempt_id == repo.attempts()[-1].id
            os.kill(os.getpid(), signal.SIGKILL)

        with patch.object(box, "_attached", side_effect=kill_after_start):
            driver.decide(repo.approvals()[0].id, True)


def test_owner_dies_during_approved_shell(tmp_path: Path) -> None:
    import uuid

    run_id = uuid.uuid4().hex
    sock = Path(
        os.environ.get(
            "HARNESS_DOCKER_SOCKET", str(Path.home() / ".docker/run/docker.sock")
        )
    )
    box = Sandbox(sock, Credentials())
    try:
        child = subprocess.run(
            [sys.executable, __file__, str(tmp_path), str(sock), run_id],
            capture_output=True,
            timeout=25,
        )
        assert child.returncode == -signal.SIGKILL, child.stderr
        with (
            closing(Repository(tmp_path / "state.db", Credentials())) as repo,
            closing(Workspace(tmp_path / "blobs")) as work,
        ):
            intent = repo.attempts()[-1]
            approval = repo.approvals()[0]
            before = repo.run()
            assert intent.status == Outcome.INTENT and approval.status == "consumed"
            with (
                patch.object(box, "execute", side_effect=AssertionError),
                patch.object(ProposeShell, "generate", side_effect=AssertionError),
            ):
                driver = engine(repo, work, box)
                run = driver.resume()
                assert run.status == RunStatus.PAUSED and driver.resume() == run
            assert (
                repo.attempt(intent.id).status == Outcome.UNKNOWN
                and approval.attempt_id == intent.id
            )
            assert repo.approvals() == [approval] and not repo.artifacts()
            assert (
                before.budget.steps == run.budget.steps == 2
                and before.budget.tokens == run.budget.tokens
            )
            inspected = [
                e["payload"]
                for e in repo.journal()
                if e["kind"] == "container_inspected"
            ]
            assert (
                len(inspected) == 1
                and isinstance(inspected[0], dict)
                and inspected[0]["running"] is True
                and inspected[0]["attempt"] == intent.id
            )
            assert box.cleanup(run_id) == 0
            with (
                patch("socket.socket", side_effect=AssertionError),
                patch.object(Sandbox, "cleanup", side_effect=AssertionError),
                patch.object(Registry, "dispatch", side_effect=AssertionError),
            ):
                assert replay(repo, work, Credentials()) == run.revision
    finally:
        box.cleanup(run_id)


if __name__ == "__main__":
    worker(Path(sys.argv[1]), Sandbox(Path(sys.argv[2]), Credentials()), sys.argv[3])
