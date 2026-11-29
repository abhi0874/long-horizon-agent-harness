"""Monitor a deliberately quiet local workspace with the pinned Ollama model."""

import hashlib
import sys
from contextlib import closing
from pathlib import Path

from long_horizon_agent_harness.config import RunConfig
from long_horizon_agent_harness.engine import Engine, Target, wall_us
from long_horizon_agent_harness.ollama import MODEL, MODEL_DIGEST, Ollama
from long_horizon_agent_harness.replay import replay
from long_horizon_agent_harness.repository import Repository
from long_horizon_agent_harness.safety import Credentials
from long_horizon_agent_harness.state import Metadata, TaskSpec
from long_horizon_agent_harness.tools import Registry
from long_horizon_agent_harness.workspace import Workspace


def main(root: Path) -> None:
    root.mkdir(mode=0o700)
    (root / "blobs").mkdir(mode=0o700)
    creds = Credentials()
    goal = (
        "Poll the workspace root using list_directory with directory set to the empty string once per turn until ready.txt appears. "
        "Then write READY to proof.txt. If the harness reports repeated actions, pause for the operator."
    )
    with (
        closing(Repository(root / "state.db", creds)) as repo,
        closing(Workspace(root / "blobs")) as ws,
    ):
        repo.create(
            "quiet-workspace",
            goal,
            TaskSpec(
                id="monitor",
                description=goal,
                acceptance=Target(
                    path="proof.txt", sha256=hashlib.sha256(b"READY").hexdigest()
                ).model_dump_json(),
            ),
            RunConfig(
                provider="ollama",
                model=MODEL,
                max_steps=14,
                max_tokens=45000,
                max_output_tokens=256,
                timeout_s=60,
                time_limit_s=180,
                stuck_threshold=2,
                stuck_recoveries=1,
            ),
            Metadata(
                allowed_tools=("list_directory", "write_file"),
                model_digest=MODEL_DIGEST,
            ),
            now=wall_us(),
        )
        run = Engine(
            repo,
            Registry(repo, ws, creds, frozenset(repo.run().metadata.allowed_tools)),
            Ollama(),
        ).start()
        print(run.status, run.reason, run.budget.steps, run.budget.tokens)
        for a in repo.attempts():
            op = repo.operation(a.operation_id)
            print(a.step, op.name, a.status, op.arguments.get("stuck_v1"))
    with (
        closing(Repository(root / "state.db", creds, readonly=True)) as repo,
        closing(Workspace(root / "blobs")) as ws,
    ):
        print("Offline replay events", replay(repo, ws, creds))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
