"""Score archived Step 20 measurements without contacting the model or submitting work."""

import hashlib
import json
import sys
from contextlib import closing
from pathlib import Path
from typing import TypedDict
from unittest.mock import patch

from context_ablation import ROOT, inputs

from long_horizon_agent_harness.memory import Memory
from long_horizon_agent_harness.providers import ProviderRequest
from long_horizon_agent_harness.replay import replay
from long_horizon_agent_harness.repository import Repository
from long_horizon_agent_harness.research import Corpus
from long_horizon_agent_harness.safety import Credentials
from long_horizon_agent_harness.state import Artifact, canonical, digest
from long_horizon_agent_harness.tools import Registry
from long_horizon_agent_harness.workspace import Workspace


class CallMeasurement(TypedDict):
    step: int
    kind: str
    bytes: int
    raw_equivalent_bytes: int | None
    input_tokens: int | None
    output_tokens: int | None
    elapsed_us: int | None
    status: str


class MemoryCheck(TypedDict):
    source_step: int
    summary_step: int
    tool: str


class RunMeasurement(TypedDict):
    calls: list[CallMeasurement]
    verified_memories: list[MemoryCheck]
    replayed_events: int
    context_exhausted: bool
    steps: int
    charged_tokens: int


def request_size(request: ProviderRequest) -> int:
    return len(request.model_dump_json().encode("utf-8"))


def raw_size(
    request: ProviderRequest, memories: dict[int, Memory], repo: Repository
) -> int | None:
    message = request.messages[-1]
    data = json.loads(message.content)
    observations = data.get("observations", [])
    changed = False
    for index, obs in enumerate(observations):
        if "steps" not in obs:
            continue
        memory = memories[obs["steps"][1]]
        assert obs == memory.active()
        parent = repo.attempt(memory.source.parent)
        assert parent.result
        observations[index] = {
            "attempt": parent.id,
            "step": parent.step,
            "tool": memory.source.tool,
            "task": memory.source.task,
            "trust": "untrusted",
            "result": {k: v for k, v in parent.result.items() if k != "progress_v1"},
        }
        changed = True
    if not changed:
        return None
    replacement = message.model_copy(update={"content": canonical(data)})
    return request_size(
        request.model_copy(update={"messages": (*request.messages[:-1], replacement)})
    )


def inspect(root: Path, sources: dict[str, str]) -> RunMeasurement:
    credentials = Credentials()
    with (
        closing(Repository(root / "state.db", credentials, readonly=True)) as repo,
        closing(Workspace(root / "blobs")) as blobs,
        patch("socket.socket", side_effect=AssertionError),
        patch.object(Registry, "dispatch", side_effect=AssertionError),
    ):
        memories = {m.origin_step: m for m in repo.memories()}
        checks: list[MemoryCheck] = []
        for memory in memories.values():
            src = memory.source
            parent = repo.attempt(src.parent)
            assert parent.result
            obs = parent.result["observation"]
            assert isinstance(obs, dict)
            assert src.step == parent.step and src.receipt_hash == digest(parent.result)
            assert memory.trust == "untrusted" and memory.origin_step > src.step
            assert repo.operation(parent.operation_id).name == src.tool
            if src.tool == "fetch_url":
                url = str(src.anchors["url"])
                text = "".join(p.text * p.copies for p in src.excerpts)
                assert all(p.field == "text" for p in src.excerpts)
                assert src.anchors["fetch_log_ref"] == obs["fetch_log_ref"] == parent.id
                assert url == obs["url"] and text == obs["text"] == sources[url]
                assert (
                    src.anchors["source_hash"]
                    == hashlib.sha256(text.encode()).hexdigest()
                )
            else:
                assert src.tool == "write_file"
                assert src.anchors["artifacts"] == obs["artifacts"]
                artifacts = obs["artifacts"]
                assert isinstance(artifacts, list)
                for item in artifacts:
                    artifact = Artifact.model_validate(item)
                    assert len(blobs.read(artifact)) == artifact.size
            checks.append(
                {
                    "source_step": src.step,
                    "summary_step": memory.origin_step,
                    "tool": src.tool,
                }
            )
        calls: list[CallMeasurement] = []
        for a in repo.attempts():
            op = repo.operation(a.operation_id)
            if op.kind != "model":
                continue
            req = ProviderRequest.model_validate_json(
                canonical(op.arguments["frozen_request"])
            )
            assert digest(req.model_dump(mode="json")) == op.prompt_hash
            calls.append(
                {
                    "step": a.step,
                    "kind": op.name,
                    "bytes": request_size(req),
                    "raw_equivalent_bytes": raw_size(req, memories, repo)
                    if op.name == "generate"
                    else None,
                    "input_tokens": a.input_tokens,
                    "output_tokens": a.output_tokens,
                    "elapsed_us": a.ended_us - a.started_us
                    if a.ended_us is not None
                    else None,
                    "status": a.status.value,
                }
            )
        run = repo.run()
        matched = replay(repo, blobs, credentials)
        assert matched == run.revision
        return {
            "calls": calls,
            "verified_memories": checks,
            "replayed_events": matched,
            "context_exhausted": "window" in (run.reason or ""),
            "steps": run.budget.steps,
            "charged_tokens": run.budget.tokens,
        }


def main(cohort: Path, out: Path) -> None:
    freeze = json.loads((cohort / "freeze.json").read_text())
    assert freeze["files"] == inputs() and freeze["freeze_hash"] == digest(inputs())
    sources = {
        r.hop.url: r.body
        for r in Corpus.model_validate_json(
            (ROOT / "fixtures/fieldnotes-v1.json").read_bytes()
        ).records
    }
    rows = [
        json.loads(line) for line in (cohort / "trials.jsonl").read_text().splitlines()
    ]
    assert [
        [row["repetition"], row["task"], row["setting"], row["event"]] for row in rows
    ] == [
        [*identity, event]
        for identity in freeze["schedule"]
        for event in ("started", "graded")
    ]
    trials = []
    controls: dict[str, tuple[object, ...]] = {}
    for row in rows[1::2]:
        rep, task, setting = row["repetition"], row["task"], row["setting"]
        result = row["result"]
        assert result["driver"] == "harness" and result["mode"] == "ollama"
        assert result["model_digest"] == freeze["digest"]
        budget = dict(result["budget"])
        assert budget.pop("compaction_percent", None) == (
            55 if setting == "on" else None
        )
        identity = (
            budget,
            *(
                result[key]
                for key in (
                    "model",
                    "prompt_hash",
                    "policy_hash",
                    "fixture_hash",
                    "corpus_hash",
                    "specification_hash",
                    "sandbox_image",
                    "validator_version",
                )
            ),
        )
        assert controls.setdefault(task, identity) == identity
        measured = inspect(cohort / setting / f"{rep}-harness-{task}", sources)
        assert (
            measured["steps"] == result["steps"]
            and measured["charged_tokens"] == result["tokens"]
        )
        assert (
            sum(c["input_tokens"] or 0 for c in measured["calls"])
            == result["input_tokens"]
            and sum(c["output_tokens"] or 0 for c in measured["calls"])
            == result["output_tokens"]
        )
        trials.append(
            {
                "setting": setting,
                **{
                    k: result[k]
                    for k in (
                        "task",
                        "repetition",
                        "passed",
                        "artifact_correct",
                        "failures",
                        "run_status",
                        "termination_reason",
                        "input_tokens",
                        "output_tokens",
                        "unknown_usage_attempts",
                        "duration_ms",
                        "budget",
                        "prompt_hash",
                        "fixture_hash",
                        "fixture_version",
                        "policy_hash",
                        "validator_version",
                        "specification_hash",
                        "state_hash",
                    )
                },
                **measured,
            }
        )
    with out.open("x") as stream:
        json.dump(
            {
                "model": freeze["model"],
                "model_digest": freeze["digest"],
                "ollama": freeze["ollama"],
                "context_tokens": freeze["context"],
                "git_commit": freeze["git_commit"],
                "freeze_hash": freeze["freeze_hash"],
                "local_trials": trials,
            },
            stream,
            indent=2,
        )
        stream.write("\n")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
