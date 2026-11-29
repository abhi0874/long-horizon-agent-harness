"""Verify one local delegation, its returned evidence, parent budget and offline replay."""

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
from long_horizon_agent_harness.state import Delegation, Metadata, RunStatus, TaskSpec
from long_horizon_agent_harness.tools import Registry
from long_horizon_agent_harness.workspace import Workspace


def main(root: Path) -> None:
    root.mkdir(mode=0o700)
    (root / "blobs").mkdir(mode=0o700)
    creds = Credentials()
    job = Delegation(
        name="inspect",
        objective="Report the station code from the supplied observation as the summary, exactly. Return an empty artifacts object.",
        context_inputs=("Synthetic station reading: code ORBIT-7.",),
        max_steps=3,
        max_tokens=15000,
    )
    goal = "Call delegate with name inspect to obtain the station code. Then write exactly that code to proof.txt with no newline."
    target = Target(path="proof.txt", sha256=hashlib.sha256(b"ORBIT-7").hexdigest())
    with (
        closing(Repository(root / "state.db", creds)) as repo,
        closing(Workspace(root / "blobs")) as ws,
    ):
        repo.create(
            "delegation-smoke",
            goal,
            TaskSpec(
                id="deliver", description=goal, acceptance=target.model_dump_json()
            ),
            RunConfig(
                provider="ollama",
                model=MODEL,
                max_steps=10,
                max_tokens=50000,
                max_output_tokens=256,
                timeout_s=90,
                time_limit_s=300,
            ),
            Metadata(
                model_digest=MODEL_DIGEST,
                allowed_tools=("write_file",),
                delegations=(job,),
            ),
            now=wall_us(),
        )
        run = Engine(
            repo, Registry(repo, ws, creds, frozenset({"write_file"})), Ollama()
        ).start()
        print(run.status, run.reason, run.budget, flush=True)
        assert run.status == RunStatus.SUCCEEDED
        start, end = repo.transfers()
        assert (
            start["name"] == "inspect"
            and end["parent"] == start["attempt"]
            and end["result"] == {"summary": "ORBIT-7", "artifacts": {}}
        )
        assert ws.read(repo.artifacts()[0]) == b"ORBIT-7"
        attempts = repo.attempts()
        assert len(attempts) == run.budget.steps
        assert all(
            a.input_tokens is not None and a.output_tokens is not None
            for a in attempts
            if a.reserved
        )
        assert (
            sum((a.input_tokens or 0) + (a.output_tokens or 0) for a in attempts)
            == run.budget.tokens
        )
        print(
            "Child steps and tokens:",
            int(str(end["step"])) - int(str(start["step"])),
            int(str(end["tokens"])) - int(str(start["tokens"])),
        )
    with (
        closing(Repository(root / "state.db", creds, readonly=True)) as snapshot,
        closing(Workspace(root / "blobs")) as ws,
    ):
        print("Offline replay events:", replay(snapshot, ws, creds))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
