"""Run one private local compaction task with two synthetic offline source pages."""

import hashlib
import json
import sys
from contextlib import closing
from pathlib import Path

from long_horizon_agent_harness.config import RunConfig
from long_horizon_agent_harness.engine import Engine, Target, wall_us
from long_horizon_agent_harness.fetch import Hop
from long_horizon_agent_harness.ollama import MODEL, MODEL_DIGEST, Ollama
from long_horizon_agent_harness.providers import Message, ProviderRequest
from long_horizon_agent_harness.replay import replay
from long_horizon_agent_harness.repository import Repository
from long_horizon_agent_harness.research import Corpus, Recording, Research
from long_horizon_agent_harness.safety import Credentials
from long_horizon_agent_harness.state import (
    Metadata,
    RunStatus,
    TaskSpec,
    canonical,
    digest,
)
from long_horizon_agent_harness.tools import Registry
from long_horizon_agent_harness.workspace import Workspace


def main(root: Path) -> None:
    root.mkdir(mode=0o700)
    blobs = root / "blobs"
    blobs.mkdir(mode=0o700)
    urls = ("https://example.org/station/name", "https://example.org/station/count")
    texts = (
        "Station name is ORBIT.\n" + "Monitoring channel steady.\n" * 48,
        "Count is 7.",
    )
    corpus = Corpus(
        version=1,
        records=tuple(
            Recording.model_validate_json(
                canonical(
                    {
                        "hop": Hop(
                            url=url, params={}, types=("text/plain", "text/html")
                        ).model_dump(),
                        "media": "text/plain",
                        "body": body,
                        "retrieved_at": "2026-01-01T00:00:00Z",
                    }
                )
            )
            for url, body in zip(urls, texts, strict=True)
        ),
    )
    creds = Credentials()
    allowed = ("fetch_url", "write_file")
    goal = (
        f"Fetch {urls[0]} first, then fetch {urls[1]}. Use the two station readings to "
        "create proof.txt containing exactly NAME:COUNT with no spaces or newline. Use uppercase "
        "station name and decimal count. Make one native tool call per turn."
    )
    target = Target(path="proof.txt", sha256=hashlib.sha256(b"ORBIT:7").hexdigest())
    with (
        closing(Repository(root / "state.db", creds)) as repo,
        closing(Workspace(blobs)) as workspace,
    ):
        repo.create(
            "compaction-smoke",
            goal,
            TaskSpec(id="proof", description=goal, acceptance=target.model_dump_json()),
            RunConfig(
                provider="ollama",
                model=MODEL,
                compaction_percent=55,
                max_steps=12,
                max_tokens=50000,
                max_output_tokens=512,
                timeout_s=90,
                time_limit_s=300,
            ),
            Metadata(
                allowed_tools=allowed,
                fetch_scope=urls,
                model_digest=MODEL_DIGEST,
                fixture_version=digest(corpus.model_dump(mode="json")),
            ),
            now=wall_us(),
        )
        run = Engine(
            repo,
            Registry(
                repo,
                workspace,
                creds,
                frozenset(allowed),
                research=Research(creds, urls, corpus=corpus),
            ),
            Ollama(),
        ).start()
        print(
            f"Run {run.status.value}, {run.budget.steps} steps, {run.budget.tokens} charged tokens",
            flush=True,
        )
        (entry,) = repo.memories()
        attempts = repo.attempts()
        spec = repo.operation(attempts[entry.origin_step - 1].operation_id)
        later = attempts[entry.origin_step]
        following = repo.operation(later.operation_id)
        (artifact,) = repo.artifacts()
        assert (
            run.status == RunStatus.SUCCEEDED and workspace.read(artifact) == b"ORBIT:7"
        )
        assert (
            entry.source.anchors["url"] == urls[0]
            and entry.source.anchors["fetch_log_ref"] == entry.source.parent
        )
        assert (
            entry.source.anchors["source_hash"]
            == hashlib.sha256(texts[0].encode()).hexdigest()
        )
        assert "ORBIT" in canonical(entry.active())
        assert any(p.copies >= 47 for p in entry.source.excerpts)
        assert attempts[entry.origin_step - 1].input_tokens and later.input_tokens
        request = ProviderRequest.model_validate_json(
            canonical(following.arguments["frozen_request"])
        )
        user_data = json.loads(request.messages[-1].content)
        assert user_data["observations"][0] == entry.active()
        original = repo.attempt(entry.source.parent)
        user_data["observations"][0] = {
            "attempt": original.id,
            "step": original.step,
            "tool": entry.source.tool,
            "task": entry.source.task,
            "trust": "untrusted",
            "result": original.result,
        }
        raw_request = request.model_copy(
            update={
                "messages": (
                    *request.messages[:-1],
                    Message(role="user", content=canonical(user_data)),
                )
            }
        )
        before_bytes = len(raw_request.model_dump_json().encode())
        after_bytes = len(request.model_dump_json().encode())
        assert before_bytes > after_bytes
        print(
            canonical(
                {
                    "model": MODEL,
                    "digest": MODEL_DIGEST,
                    "same_snapshot_before_bytes": before_bytes,
                    "same_snapshot_after_bytes": after_bytes,
                    "before_bound": spec.arguments["context_bound"],
                    "same_snapshot_after_upper_bound": spec.arguments[
                        "after_bound_max"
                    ],
                    "next_action_bound": following.arguments["context_bound"],
                    "previous_action_input": spec.arguments["prior_input_tokens"],
                    "summary_input": attempts[entry.origin_step - 1].input_tokens,
                    "summary_output": attempts[entry.origin_step - 1].output_tokens,
                    "next_action_input": later.input_tokens,
                    "verified_bytes": artifact.size,
                }
            )
        )
    with (
        closing(Repository(root / "state.db", creds, readonly=True)) as snapshot,
        closing(Workspace(blobs)) as workspace,
    ):
        print(f"Offline replay matched {replay(snapshot, workspace, creds)} events")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
