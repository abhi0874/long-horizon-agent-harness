"""Execute the frozen Step 26 schedule. Raw journals stay in a new private directory."""

import hashlib
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

import httpx

from long_horizon_agent_harness.evaluation.catalog import benchmark_tasks
from long_horizon_agent_harness.evaluation.runner import trial
from long_horizon_agent_harness.ollama import ENDPOINT, MODEL, MODEL_DIGEST
from long_horizon_agent_harness.safety import Credentials
from long_horizon_agent_harness.sandbox import Sandbox
from long_horizon_agent_harness.state import Metadata, canonical, digest

TASKS = ("ledger-report", "ledger-code", "workshop-document")
ROOT = Path(__file__).resolve().parents[1]


def inputs() -> dict[str, str]:
    files = [
        *ROOT.glob("src/**/*.py"),
        *ROOT.glob("fixtures/*.json"),
        ROOT / "smoke/provider_evaluation.py",
        ROOT / "docs/provider-evaluation-protocol.md",
        ROOT / "uv.lock",
        ROOT / "pyproject.toml",
    ]
    return {
        str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in files
    }


def main(out: Path) -> None:
    os.umask(0o077)
    out.mkdir(mode=0o700)
    tasks = {s.public.id: s for s in benchmark_tasks(ROOT / "fixtures")}
    credentials = Credentials()
    sandbox = Sandbox(Path.home() / ".docker/run/docker.sock", credentials)
    checkout = Metadata.for_checkout(ROOT)
    schedule = [
        (rep, task, setting)
        for rep in range(1, 4)
        for index, task in enumerate(TASKS)
        for setting in (
            ("native", "compatible") if (index + rep) % 2 else ("compatible", "native")
        )
    ]
    with httpx.Client(base_url=ENDPOINT, trust_env=False, timeout=60) as client:
        tags = client.get("/api/tags").raise_for_status().json()["models"]
        assert any(m["name"] == MODEL and m["digest"] == MODEL_DIGEST for m in tags)
        client.post(
            "/api/generate", json={"model": MODEL, "stream": False}
        ).raise_for_status()
        resident = client.get("/api/ps").raise_for_status().json()["models"]
        assert any(
            m["digest"] == MODEL_DIGEST and m["context_length"] == 8192
            for m in resident
        )
        version = client.get("/api/version").raise_for_status().json()["version"]
    frozen = inputs()
    (out / "freeze.json").write_text(
        canonical(
            {
                "started_utc": datetime.now(UTC).isoformat(),
                "files": frozen,
                "freeze_hash": digest(frozen),
                "git_commit": checkout.git_commit,
                "model": MODEL,
                "digest": MODEL_DIGEST,
                "context": 8192,
                "ollama": version,
                "schedule": schedule,
            }
        )
    )
    for setting in ("compatible", "native"):
        (out / setting).mkdir()
    with (out / "trials.jsonl").open("x", buffering=1) as log:
        for rep, task, setting in schedule:
            identity = {"setting": setting, "task": task, "repetition": rep}
            print(canonical({**identity, "event": "started"}), file=log)
            result = trial(
                tasks[task],
                credentials,
                checkout,
                sandbox,
                repetition=rep,
                mode="ollama",
                archive=out / setting,
                local_path="native" if setting == "native" else "compatible",
            )
            print(
                canonical(
                    {
                        **identity,
                        "event": "graded",
                        "result": result.model_dump(mode="json"),
                    }
                ),
                file=log,
            )
            print(json.dumps({**identity, "passed": result.passed}), flush=True)
    if inputs() != frozen:
        raise RuntimeError("Frozen inputs changed")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
