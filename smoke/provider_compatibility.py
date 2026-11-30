"""Exercise the two local Ollama wire protocols using one synthetic task."""

import asyncio
import json
import sys
from contextlib import closing, nullcontext
from pathlib import Path
from typing import Any
from unittest.mock import patch

from long_horizon_agent_harness.adapters import HTTPProvider
from long_horizon_agent_harness.config import RunConfig
from long_horizon_agent_harness.engine import (
    SUBMISSION_POLICY,
    Engine,
    Submission,
    wall_us,
)
from long_horizon_agent_harness.ollama import (
    ENDPOINT,
    MODEL,
    MODEL_DIGEST,
    NativeOllama,
    _local,
)
from long_horizon_agent_harness.providers import (
    ErrorKind,
    ProviderError,
)
from long_horizon_agent_harness.replay import replay
from long_horizon_agent_harness.repository import Repository
from long_horizon_agent_harness.safety import Credentials
from long_horizon_agent_harness.state import Metadata, RunStatus, TaskSpec, digest
from long_horizon_agent_harness.tools import Registry
from long_horizon_agent_harness.workspace import Workspace


def main(root: Path, mode: str) -> None:
    native = mode == "native"
    fallback = mode == "fallback"
    chats = 0

    async def controlled(path: str, body: dict[str, Any] | None, seconds: float) -> Any:
        nonlocal chats
        if path == "/api/chat":
            chats += 1
            if chats == 2:
                # Inject a classified failure at the transport boundary on review.
                raise ProviderError(ErrorKind.UNAVAILABLE)
        return await _local(path, body, seconds)

    tags = asyncio.run(_local("/api/tags", None, 5))
    assert any(
        x["name"] == MODEL and x["digest"] == MODEL_DIGEST for x in tags["models"]
    )
    root.mkdir(mode=0o700)
    (root / "blobs").mkdir(mode=0o700)
    cfg = RunConfig(
        provider="ollama" if native or fallback else "openai_compatible",
        endpoint=None if native or fallback else ENDPOINT + "/v1",
        fallback_order="native,compatible" if fallback else None,
        model=MODEL,
        max_steps=8,
        max_tokens=32000,
        max_output_tokens=512,
        timeout_s=60,
        time_limit_s=150,
    )
    goal = "Write exactly ORBIT-7 to proof.txt with no newline using write_file. Then submit the committed artifact."
    creds = Credentials()
    with (
        patch("long_horizon_agent_harness.ollama._local", side_effect=controlled)
        if fallback
        else nullcontext(),
        closing(Repository(root / "state.db", creds)) as repo,
        closing(Workspace(root / "blobs")) as work,
    ):
        repo.create(
            "compatibility",
            goal,
            TaskSpec(
                id="deliver",
                description=goal,
                acceptance=Submission(paths=("proof.txt",)).model_dump_json(),
            ),
            cfg,
            Metadata(
                allowed_tools=("write_file",),
                model_digest=MODEL_DIGEST,
                prompt_template_hash=digest(SUBMISSION_POLICY),
            ),
            now=wall_us(),
        )
        run = Engine(
            repo,
            Registry(repo, work, creds, frozenset({"write_file"})),
            NativeOllama() if native or fallback else HTTPProvider(cfg, creds),
            allow_submission=True,
        ).start()
        print(run.status, run.reason, run.budget.steps, run.budget.tokens, flush=True)
        assert (
            run.status == RunStatus.SUCCEEDED
            and work.read(repo.artifacts()[0]) == b"ORBIT-7"
        )
        attempts = repo.attempts()
        model = [a for a in attempts if a.reserved]
        unknown = sum(
            a.reserved
            for a in model
            if a.input_tokens is None or a.output_tokens is None
        )
        if fallback:
            routes = [
                p["provider_route"]
                for e in repo.journal()
                if isinstance(p := e["payload"], dict) and "provider_route" in p
            ]
            assert routes == ["native", "native", "compatible"] and chats == 2
            assert model[1].result == {
                "error": "unavailable",
                "next_provider": "compatible",
            }
            assert unknown == model[1].reserved and unknown > 0
        assert all(
            a.input_tokens is not None and a.output_tokens is not None
            for a in model
            if not fallback or a != model[1]
        )
        inputs = sum(a.input_tokens or 0 for a in model)
        outputs = sum(a.output_tokens or 0 for a in model)
        assert (
            inputs + outputs + unknown == run.budget.tokens
            and not run.budget.held
            and len(attempts) == run.budget.steps
        )
        assert any(
            repo.operation(a.operation_id).name == "write_file" for a in attempts
        )
        final = model[-1]
        frozen = repo.operation(final.operation_id).arguments["frozen_request"]
        assert isinstance(frozen, dict) and frozen.get("submission_review") is True
        assert final.result
        response = final.result["response"]
        assert isinstance(response, dict) and isinstance(response["content"], str)
        assert json.loads(response["content"]) == {"action": "complete"}
        with (
            patch("socket.socket", side_effect=AssertionError),
            patch.object(Registry, "dispatch", side_effect=AssertionError),
        ):
            assert replay(repo, work, creds) == run.revision
        print("input/output/events", inputs, outputs, run.revision)


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[2] not in {"native", "compatible", "fallback"}:
        raise SystemExit("Supply a fresh directory and native, compatible or fallback")
    main(Path(sys.argv[1]), sys.argv[2])
