"""Subprocess fixture. SIGKILL at a precise SQLite or publication boundary."""

import hashlib
import os
import signal
import sys
from contextlib import closing
from pathlib import Path

from pydantic import SecretStr

from long_horizon_agent_harness.config import RunConfig
from long_horizon_agent_harness.engine import Clock, Engine, Target
from long_horizon_agent_harness.providers import (
    ProviderRequest,
    ProviderResponse,
    ToolCall,
    Usage,
)
from long_horizon_agent_harness.repository import Repository
from long_horizon_agent_harness.safety import Credentials
from long_horizon_agent_harness.state import Metadata, RunStatus, TaskSpec
from long_horizon_agent_harness.tools import Registry, ToolResult
from long_horizon_agent_harness.workspace import Workspace

NOW = 2100000000000000
CANARY = "synthetic-" + "recovery-private"
CREDS = Credentials(SecretStr(CANARY))


def kill() -> None:
    os.kill(os.getpid(), signal.SIGKILL)


class Driver:
    def __init__(self, shell: bool = False) -> None:
        self.shell = shell

    def generate(self, request: ProviderRequest) -> ProviderResponse:
        call = (
            ToolCall(name="run_shell", arguments={"program": "true"})
            if self.shell
            else ToolCall(
                name="write_file",
                arguments={"path": "proof", "text": "OK", "expected": None},
            )
        )
        return ProviderResponse(
            model=request.model,
            finish_reason="tool_calls",
            tool_calls=(call,),
            usage=Usage(source="fixture", input_tokens=4, output_tokens=3),
        )


class EditDriver(Driver):
    first = True

    def generate(self, request: ProviderRequest) -> ProviderResponse:
        response = super().generate(request)
        if self.first:
            proposal = ToolCall(
                name="write_file",
                arguments={"path": "proof", "text": "pending", "expected": None},
            )
            self.first = False
        else:
            proposal = ToolCall(
                name="edit_file",
                arguments={
                    "path": "proof",
                    "old": "pending",
                    "new": "OK",
                    "expected": hashlib.sha256(b"pending").hexdigest(),
                    "desired": hashlib.sha256(b"OK").hexdigest(),
                },
            )
        return response.model_copy(update={"tool_calls": (proposal,)})


class KillStore(Repository):
    boundary = ""

    def _event(self, kind: str, payload: object, before: str, now: int) -> None:
        super()._event(kind, payload, before, now)
        attempts = self.attempts()
        if attempts and self.operation(attempts[-1].operation_id).kind == "tool":
            if (kind, self.boundary) in {
                ("admission", "before_intent_commit"),
                ("settled", "during_settlement"),
            }:
                kill()

    def committed(self) -> None:
        if not self.boundary:
            return
        latest = self.journal()[-1]
        attempts = self.attempts()
        if self.boundary == "granted" and latest["kind"] == "approval_decided":
            kill()
        if attempts:
            op = self.operation(attempts[-1].operation_id)
            if self.boundary == "busy" and latest["kind"] == "admission":
                print("locked", flush=True)
                signal.pause()
            if (
                self.boundary == "edit_intent"
                and op.name == "edit_file"
                and latest["kind"] == "admission"
            ):
                kill()
            if (op.kind, latest["kind"], self.boundary) in {
                ("model", "admission", "model_intent"),
                ("tool", "admission", "after_intent_commit"),
                ("tool", "admission", "shell_intent"),
                ("tool", "settled", "after_settlement"),
            }:
                kill()


class KillRegistry(Registry):
    def dispatch(
        self, attempt_id: str, *, remaining_s: float | None = None
    ) -> ToolResult:
        result = super().dispatch(attempt_id, remaining_s=remaining_s)
        if isinstance(self.repo, KillStore) and (
            self.repo.boundary == "after_publication"
            or self.repo.boundary == "edit_proof"
            and self.repo.operation(result.operation_id).name == "edit_file"
        ):
            kill()
        return result


def worker(root: Path, boundary: str) -> None:
    (root / "blobs").mkdir(mode=0o700)
    with (
        closing(KillStore(root / "state.db", CREDS)) as repo,
        closing(Workspace(root / "blobs")) as workspace,
    ):
        shell = boundary == "shell_intent"
        allowed: tuple[str, ...] = ("run_shell",) if shell else ("write_file",)
        if boundary.startswith("edit_"):
            allowed = ("write_file", "edit_file")
        target = Target(path="proof", sha256=hashlib.sha256(b"OK").hexdigest())
        repo.create(
            "killed",
            "Write OK " + CANARY,
            TaskSpec(
                id="task", description="Write OK", acceptance=target.model_dump_json()
            ),
            RunConfig(),
            Metadata(
                allowed_tools=allowed,
                approval_tools=allowed if boundary == "granted" else (),
            ),
            now=NOW,
        )
        repo.boundary = boundary
        engine = Engine(
            repo,
            KillRegistry(repo, workspace, CREDS, frozenset(allowed)),
            EditDriver() if boundary.startswith("edit_") else Driver(shell),
            clock=Clock(lambda: NOW, lambda: 0),
        )
        if boundary == "busy":
            engine.resume()
            return
        if engine.start().status == RunStatus.PAUSED:
            engine.decide(repo.approvals()[0].id, True)


if __name__ == "__main__":
    worker(Path(sys.argv[1]), sys.argv[2])
