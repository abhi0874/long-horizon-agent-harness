"""Explicit local validation. Each invocation requires a fresh private output directory."""

import argparse
import json
import time
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from long_horizon_agent_harness.config import RunConfig
from long_horizon_agent_harness.engine import POLICY, Engine, Submission, wall_us
from long_horizon_agent_harness.evaluation.runner import validate
from long_horizon_agent_harness.evaluation.tasks import initial_tasks
from long_horizon_agent_harness.ollama import MODEL, MODEL_DIGEST, Ollama
from long_horizon_agent_harness.replay import replay
from long_horizon_agent_harness.repository import Repository
from long_horizon_agent_harness.research import Research
from long_horizon_agent_harness.safety import Credentials
from long_horizon_agent_harness.sandbox import Sandbox
from long_horizon_agent_harness.state import Metadata, RunStatus, TaskSpec, digest
from long_horizon_agent_harness.tools import Registry
from long_horizon_agent_harness.workspace import Workspace


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    output = parser.parse_args().output
    output.mkdir(mode=0o700)
    root = Path(__file__).resolve().parents[1]
    creds = Credentials()
    sandbox = Sandbox(Path.home() / ".docker/run/docker.sock", creds)
    failures = 0
    for spec in initial_tasks(root / "fixtures/research-v1.json")[:3]:
        public = spec.public
        config = RunConfig(
            provider="ollama",
            model=MODEL,
            max_steps=16,
            max_tokens=24000,
            max_output_tokens=512,
            time_limit_s=180,
            timeout_s=60,
            max_retries=1,
        )
        task_dir = output / public.id
        task_dir.mkdir(mode=0o700)
        blobs = task_dir / "blobs"
        blobs.mkdir(mode=0o700)
        db = task_dir / "state.db"
        started = time.monotonic()
        with closing(Repository(db, creds)) as repo, closing(Workspace(blobs)) as work:
            meta = Metadata(
                allowed_tools=public.tools,
                fetch_scope=public.fetch_scope,
                model_digest=MODEL_DIGEST,
                prompt_hash=digest(public.prompt),
                prompt_template_hash=digest(POLICY),
                fixture_version=spec.fixture.version,
            )
            repo.create(
                public.id,
                public.prompt,
                TaskSpec(
                    id="deliver",
                    description=public.prompt,
                    acceptance=Submission(paths=public.artifacts).model_dump_json(),
                ),
                config,
                meta,
                now=wall_us(),
            )
            research = None
            if "fetch_url" in public.tools:
                assert spec.fixture.corpus and spec.fixture.corpus_hash
                research = Research.frozen(
                    spec.fixture.corpus,
                    spec.fixture.corpus_hash,
                    creds,
                    public.fetch_scope,
                )
            registry = Registry(
                repo, work, creds, frozenset(public.tools), research=research
            )
            run = Engine(repo, registry, Ollama(), allow_submission=True).start()
            errors = validate(spec, repo, work, sandbox)
            duration = time.monotonic() - started
            attempts = repo.attempts()
            summary = {
                "task": public.id,
                "passed": run.status == RunStatus.SUCCEEDED and not errors,
                "state": run.status.value,
                "reason": run.reason,
                "validation": errors,
                "seconds": round(duration, 3),
                "steps": run.budget.steps,
                "charged": run.budget.tokens,
                "digest": MODEL_DIGEST,
                "artifacts": {a.path: a.digest for a in repo.artifacts()},
                "attempts": [
                    {
                        "action": repo.operation(a.operation_id).name,
                        "status": a.status.value,
                        "input": a.input_tokens,
                        "output": a.output_tokens,
                        "reserved": a.reserved,
                    }
                    for a in attempts
                ],
            }
            path = task_dir / "result.json"
            path.write_text(json.dumps(summary, indent=2))
            with (
                closing(Repository(db, creds, readonly=True)) as source,
                patch("socket.socket", side_effect=AssertionError),
                patch.object(Registry, "dispatch", side_effect=AssertionError),
                patch.object(Ollama, "generate", side_effect=AssertionError),
            ):
                summary["replay_events"] = replay(source, work, creds)
            path.write_text(json.dumps(summary, indent=2))
            print(json.dumps(summary), flush=True)
            failures += int(not summary["passed"])
    raise SystemExit(int(failures > 0))


if __name__ == "__main__":
    main()
