#!/bin/sh
# Run from a source checkout with uv and the qualified local Ollama server.
set -eu
umask 077
cd "$(dirname "$0")/.."
mkdir -p .runs
demo=$(mktemp -d .runs/milestone-1-demo.XXXXXXXX)
printf 'Private demo directory: %s\n' "$demo"
uv run --locked python - "$demo" <<'PY'
import hashlib
import os
import subprocess
import sys
from contextlib import closing
from pathlib import Path

from long_horizon_agent_harness.ollama import MODEL, MODEL_DIGEST
from long_horizon_agent_harness.repository import Repository
from long_horizon_agent_harness.safety import Credentials
from long_horizon_agent_harness.state import RunStatus
from long_horizon_agent_harness.workspace import Workspace

root = Path(sys.argv[1]).resolve()
run = root / "proof"
payload = b"ORBIT-7"
digest = hashlib.sha256(payload).hexdigest()
env = {key: value for key, value in os.environ.items() if not key.startswith("HARNESS_")}
env.update(
    HARNESS_PROVIDER="ollama",
    HARNESS_MODEL=MODEL,
    HARNESS_MAX_STEPS="6",
    HARNESS_MAX_TOKENS="20000",
    HARNESS_MAX_OUTPUT_TOKENS="256",
    HARNESS_TIMEOUT_S="60",
    HARNESS_TIME_LIMIT_S="180",
    HARNESS_MAX_RETRIES="1",
)
cli = Path(sys.executable).with_name("harness")


def invoke(*args: str) -> str:
    result = subprocess.run(
        [cli, *args], cwd=root, env=env, capture_output=True, text=True, timeout=200
    )
    if result.returncode:
        raise SystemExit(f"{args[0]} failed (exit {result.returncode}). Inspect local status.")
    return result.stdout


invoke(
    "submit", str(run),
    "Create proof.txt containing exactly the seven ASCII characters ORBIT-7 with no newline. Use write_file once.",
    "proof.txt", digest,
)
invoke("execute", str(run))
with (
    closing(Repository(run / "state.db", Credentials(), readonly=True)) as repo,
    closing(Workspace(run / "blobs")) as workspace,
):
    state = repo.run()
    (artifact,) = repo.artifacts()
    if (
        state.status != RunStatus.SUCCEEDED
        or state.metadata.model_digest != MODEL_DIGEST
        or artifact.path != "proof.txt"
        or artifact.digest != digest
        or workspace.read(artifact) != payload
    ):
        raise SystemExit("Artifact, run status or model verification failed")
    print(
        f"Local Ollama succeeded. {state.budget.steps} steps, "
        f"{state.budget.tokens} charged tokens. Artifact SHA-256 {digest}."
    )
    revision = state.revision

output = invoke("replay", str(run)).strip()
if output != f"Replay matched {revision} committed events":
    raise SystemExit("Unexpected replay result")
print(output)
PY
printf 'Synthetic recovery after SIGKILL between publication and settlement\n'
uv run --locked pytest -q 'tests/test_recovery.py::test_sigkill_resume_and_offline_replay[after_publication-2-2-0]' --basetemp="$demo/crash"
