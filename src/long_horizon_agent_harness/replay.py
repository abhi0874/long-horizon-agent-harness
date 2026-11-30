"""Isolated execution against commit-scoped, ordered external inputs."""

import json
import os
import tempfile
from contextlib import ExitStack, closing
from pathlib import Path
from typing import NoReturn

from pydantic import JsonValue

from .config import RunConfig
from .engine import Clock, Engine
from .evaluation.baseline import NaiveLoop
from .providers import (
    ErrorKind,
    ProviderError,
    ProviderRequest,
    ProviderResponse,
    Usage,
)
from .repository import Conflict, Repository
from .research import Research
from .safety import Credentials
from .sandbox import ContainerEvidence
from .state import Artifact, Attempt, Run, RunStatus, TaskSpec, canonical, digest
from .tools import Registry, ToolResult
from .workspace import ToolFailure, Workspace


class Divergence(Conflict):
    """Safe public diagnostic. Never interpolate untrusted input values or keys."""


class Mismatch(BaseException):
    """Escape normal live error handling immediately on the first difference."""


class Boundary(BaseException):
    """Return control to the replay driver at a recorded owner boundary."""


class Tape:
    def __init__(self, events: list[dict[str, JsonValue]]) -> None:
        self.events = events
        self.index = 0

    def fail(
        self, field: str, expected: object = None, actual: object = None
    ) -> NoReturn:
        raise Mismatch(
            f"Replay divergence at sequence {self.index + 1} ({field}), expected {digest(expected)[:16]}, actual {digest(actual)[:16]}"
        )

    def batch(self) -> list[JsonValue]:
        if self.index >= len(self.events):
            self.fail("extra event")
        payload = self.events[self.index].get("payload")
        if not isinstance(payload, dict):
            self.fail("payload")
        rows = payload.get("inputs_v1")
        if not isinstance(rows, list) or digest(rows) != payload.get("input_digest"):
            self.fail("missing or damaged replay inputs")
        return rows

    def item(self, position: int) -> tuple[str, JsonValue]:
        rows = self.batch()
        if position >= len(rows):
            self.fail("missing input")
        item = rows[position]
        if not isinstance(item, dict) or not isinstance(item.get("kind"), str):
            self.fail("input record")
        kind = str(item["kind"])
        if kind == "unreplayable":
            self.fail("unreplayable redacted input")
        return kind, item.get("value")


class CheckedStore(Repository):
    def __init__(self, path: Path, credentials: Credentials, tape: Tape) -> None:
        self.tape = tape
        super().__init__(path, credentials)

    def committed(self) -> None:
        # Schema initialization has no run or event.
        latest = self._db.execute(
            "SELECT * FROM journal ORDER BY seq DESC LIMIT 1"
        ).fetchone()
        if latest is None:
            return

        event = dict(latest) | {"payload": json.loads(latest["payload"])}
        tape = self.tape
        if tape.index >= len(tape.events):
            tape.fail("extra commit")
        expected = tape.events[tape.index]
        for field in (
            "seq",
            "kind",
            "before_hash",
            "payload",
            "observed_us",
            "after_hash",
        ):
            if canonical(expected.get(field)) != canonical(event[field]):
                tape.fail(field, expected.get(field), event[field])
        tape.index += 1
        if tape.index == len(tape.events):
            if self.run().status in {
                RunStatus.SUCCEEDED,
                RunStatus.CANCELLED,
                RunStatus.FAILED,
                RunStatus.EXHAUSTED,
            }:
                return
            raise Boundary
        if tape.item(0)[0] == "session":
            raise Boundary

    def next_input(self, *kinds: str) -> tuple[str, JsonValue]:
        kind, value = self.tape.item(len(self.inputs))
        if kind not in kinds:
            self.tape.fail("input order", kinds, kind)
        return kind, value


class RecordedClock(Clock):
    def __init__(self, store: CheckedStore) -> None:
        self.store = store
        self.backwards = False

    def now(self) -> int:
        _, value = self.store.next_input("clock")
        if (
            not isinstance(value, dict)
            or type(value.get("time")) is not int
            or type(value.get("backwards")) is not bool
        ):
            self.store.tape.fail("clock")
        self.backwards = bool(value["backwards"])
        return int(str(value["time"]))


class RecordedProvider:
    def __init__(self, store: CheckedStore) -> None:
        self.store = store

    def generate(self, request: ProviderRequest) -> ProviderResponse:
        kind, value = self.store.next_input("model", "model_error", "interrupt")
        if kind == "interrupt":
            raise KeyboardInterrupt
        if kind == "model_error":
            if not isinstance(value, dict):
                self.store.tape.fail("model error")
            if value.get("typed"):
                usage = (
                    Usage.model_validate(value["usage"]) if "usage" in value else None
                )
                raise ProviderError(ErrorKind(str(value["error"])), usage=usage)
            raise RuntimeError("Recorded adapter failure")
        return ProviderResponse.model_validate_json(canonical(value))


class RecordedRegistry(Registry):
    def dispatch(
        self, attempt_id: str, *, remaining_s: float | None = None
    ) -> ToolResult:
        assert isinstance(self.repo, CheckedStore)
        kind, value = self.repo.next_input("tool", "tool_error", "interrupt")
        if kind == "interrupt":
            raise KeyboardInterrupt
        if kind == "tool_error":
            raise ToolFailure("Recorded tool failure")
        result = ToolResult.model_validate_json(canonical(value))
        for artifact in result.artifacts:
            self.workspace.read(artifact)
        return result


class ReplayEngine(Engine):
    def _verify_bytes(self, artifact: Artifact) -> None:
        assert isinstance(self.repo, CheckedStore)
        kind, value = self.repo.tape.item(len(self.repo.inputs))
        if kind == "artifact_read_error" and value == artifact.digest:
            self.repo.record(kind, value)
            raise ToolFailure("Artifact verification unavailable")
        super()._verify_bytes(artifact)

    def _dispatch_model(
        self, req: ProviderRequest, route: str | None
    ) -> ProviderResponse:
        return self.provider.generate(req)

    def _cleanup(self) -> int:
        assert isinstance(self.repo, CheckedStore)
        while True:
            kind, value = self.repo.next_input("inspection", "cleanup")
            if kind == "cleanup":
                break
            self._inspect(ContainerEvidence.model_validate_json(canonical(value)))
        if type(value) is not int or value < 0:
            self.repo.tape.fail("cleanup")
        return value

    def _present(self, attempt: Attempt, artifact: Artifact) -> bool:
        assert isinstance(self.repo, CheckedStore)
        kind, found = self.repo.next_input("published", "publication_error")
        if kind == "publication_error":
            raise ToolFailure("Recorded invalid publication proof")
        if type(found) is not bool:
            self.repo.tape.fail("publication evidence")
        if found:
            self.registry.workspace.read(artifact)
        return found


class ReplayNaiveLoop(ReplayEngine, NaiveLoop):
    """Use the baseline conversation builder with the recorded provider and registry."""


class Snapshot(Workspace):
    """Import immutable referenced bytes on demand, verifying both stores."""

    def __init__(self, path: Path, source: Workspace) -> None:
        super().__init__(path)
        self.source = source

    def read(self, artifact: Artifact) -> bytes:
        try:
            return super().read(artifact)
        except FileNotFoundError:
            data = self.source.read(artifact)
            # Copy only digest-verified bytes into the isolated snapshot.
            with self._temp() as (fd, name):
                with os.fdopen(fd, "wb", closefd=False) as stream:
                    stream.write(data)
                os.replace(
                    name, artifact.digest, src_dir_fd=self._fd, dst_dir_fd=self._fd
                )
            return super().read(artifact)


def replay(source: Repository, blobs: Workspace, credentials: Credentials) -> int:
    """Source must be a read-only SQLite snapshot. No live adapter is constructed."""
    tape = Tape(source.journal())
    # Both drivers historically recorded "start". Their model intents carry distinct
    # context descriptors. Recompute the entire request and verify it against the tape.
    operations = (source.operation(a.operation_id) for a in source.attempts())
    model_intent = next((op for op in operations if op.kind == "model"), None)
    engine_type = (
        ReplayNaiveLoop
        if model_intent and "history_turns" in model_intent.arguments
        else ReplayEngine
    )
    with tempfile.TemporaryDirectory() as directory, ExitStack() as stack:
        root = Path(directory)
        store = stack.enter_context(
            closing(CheckedStore(root / "copy.db", credentials, tape))
        )
        blob_dir = root / "blobs"
        blob_dir.mkdir(mode=0o700)
        workspace = stack.enter_context(closing(Snapshot(blob_dir, blobs)))
        try:
            if not tape.events:
                tape.fail("missing creation")
            while tape.index < len(tape.events):
                try:
                    if tape.index == 0:
                        first = tape.events[0].get("payload")
                        if not isinstance(first, dict):
                            tape.fail("initial snapshot")
                        run = Run.model_validate_json(canonical(first["run"]))
                        initial = TaskSpec.model_validate_json(
                            canonical(first["initial_task"])
                        )
                        store.create(
                            run.id,
                            run.goal,
                            initial,
                            RunConfig.model_validate(run.config),
                            run.metadata,
                            now=run.created_us,
                        )
                    else:
                        kind, command = tape.item(0)
                        if kind != "session" or not isinstance(command, dict):
                            tape.fail("owner session")
                        run = store.run()
                        action = command.get("command")
                        if action in {"cancel", "deny"}:
                            store.record("session", command)
                            operator_decision(
                                store,
                                str(action),
                                str(command["approval"]),
                                int(str(command["now"])),
                            )
                        else:
                            registry = RecordedRegistry(
                                store,
                                workspace,
                                credentials,
                                frozenset(run.metadata.allowed_tools),
                                research=Research(credentials, run.metadata.fetch_scope)
                                if command["research"]
                                else None,
                            )
                            engine = engine_type(
                                store,
                                registry,
                                RecordedProvider(store),
                                window=int(str(command["window"])),
                                allow_submission=command["submission"] is True,
                                clock=RecordedClock(store),
                            )
                            if action == "start":
                                engine.start()
                            elif action == "resume":
                                engine.resume()
                            elif action == "decide":
                                engine.decide(
                                    str(command["approval"]), command["grant"] is True
                                )
                            else:
                                tape.fail("unknown owner command")
                    if tape.index != len(tape.events):
                        tape.fail("missing commit")
                except Boundary:
                    continue
            if source.state_hash() != store.state_hash():
                tape.fail("final state", source.state_hash(), store.state_hash())
            return tape.index
        except Mismatch as exc:
            raise Divergence(str(exc)) from None
        except (ValueError, OSError, KeyError, IndexError, TypeError, StopIteration):
            raise Divergence(
                f"Replay divergence at sequence {tape.index + 1} (invalid or missing recorded evidence)"
            ) from None


def operator_decision(store: Repository, action: str, approval: str, now: int) -> None:

    run = store.run()
    if action == "cancel":
        store.transition(
            run.revision,
            RunStatus.EXHAUSTED
            if now >= run.budget.deadline_us
            else RunStatus.CANCELLED,
            now=now,
            evidence="operator cancelled",
        )
    elif now >= run.budget.deadline_us:
        store.transition(run.revision, RunStatus.EXHAUSTED, now=now)
    else:
        store.decide(run.revision, approval, grant=False, now=now)
