"""Run the established offline compaction fixture and a small publication task."""

import hashlib
import json
import sys
import time
from contextlib import closing
from pathlib import Path

from long_horizon_agent_harness.config import RunConfig
from long_horizon_agent_harness.engine import Engine, Target
from long_horizon_agent_harness.repository import Repository
from long_horizon_agent_harness.safety import Credentials
from long_horizon_agent_harness.state import Metadata, RunStatus, TaskSpec
from long_horizon_agent_harness.tools import Registry
from long_horizon_agent_harness.workspace import Workspace


def inspection_runs(root: Path) -> None:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tests"))
    from test_engine import Script, say, write
    from test_memory import Driver, engine, opened

    memory = root / "memory"
    memory.mkdir(mode=0o700)
    with opened(memory) as (repo, blobs):
        assert engine(repo, blobs, Driver(repo)).start().status == RunStatus.SUCCEEDED
        assert repo.memories()
    folder = root / "report"
    folder.mkdir(mode=0o700)
    (folder / "blobs").mkdir(mode=0o700)
    files = {
        "withheld.txt": "Synthetic host reference: /private/fixture-only/note",
        "check.py": "def verified():\n    return True\n",
        "index.html": "<h1>Field notes</h1><img src='https://example.invalid/image'>",
        "report.md": "# Field observations\n\n## Findings\n\nThe local review recorded two samples.\n\n> The source records remain available for inspection.",
    }
    creds = Credentials()
    with (
        closing(Repository(folder / "state.db", creds)) as repo,
        closing(Workspace(folder / "blobs")) as blobs,
    ):
        tasks = [
            TaskSpec(
                id=f"file{i}",
                description="Publish " + path,
                acceptance=Target(
                    path=path, sha256=hashlib.sha256(value.encode()).hexdigest()
                ).model_dump_json(),
                dependencies=(f"file{i - 1}",) if i else (),
            )
            for i, (path, value) in enumerate(files.items())
        ]
        repo.create(
            "field-review",
            "Publish field observations",
            tasks[0],
            RunConfig(max_tokens=80000),
            Metadata(
                allowed_tools=("write_file",),
                subtask_targets=tuple(t.acceptance for t in tasks[1:]),
            ),
            now=time.time_ns() // 1000,
        )
        plan = say(
            json.dumps(
                {
                    "action": "plan",
                    "version": 1,
                    "tasks": [t.model_dump(mode="json") for t in tasks],
                }
            )
        )
        provider = Script(
            repo, [plan, *[write(path, value) for path, value in files.items()]]
        )
        assert (
            Engine(
                repo, Registry(repo, blobs, creds, frozenset({"write_file"})), provider
            )
            .start()
            .status
            == RunStatus.SUCCEEDED
        )
        assert len(repo.artifacts()) == len(files)
