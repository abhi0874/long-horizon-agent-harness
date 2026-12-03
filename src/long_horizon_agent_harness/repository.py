"""Transactional storage. Every public mutation owns one short SQLite transaction."""

import json
import os
import sqlite3
import unicodedata
from collections.abc import Iterator, Sequence
from contextlib import contextmanager, nullcontext
from graphlib import CycleError, TopologicalSorter
from pathlib import Path
from typing import Literal

from pydantic import JsonValue

from .config import RunConfig
from .memory import Memory, classify, source_for
from .ownership import Conflict as Conflict
from .ownership import Owner
from .providers import ProviderResponse, Usage
from .safety import Credentials, trace_record
from .schema import DDL
from .state import (
    Approval,
    Artifact,
    Attempt,
    Budget,
    Metadata,
    Operation,
    Outcome,
    Phase,
    Run,
    RunStatus,
    Task,
    TaskSpec,
    TaskStatus,
    canonical,
    digest,
)
from .stuck import Detection, detect, signal

_TERMINAL = {
    RunStatus.CANCELLED,
    RunStatus.EXHAUSTED,
    RunStatus.FAILED,
    RunStatus.SUCCEEDED,
}
_TABLES = (
    "runs",
    "budgets",
    "tasks",
    "dependencies",
    "operations",
    "attempts",
    "approvals",
    "blobs",
    "manifests",
)


class Repository:
    def __init__(
        self,
        path: Path,
        credentials: Credentials,
        *,
        readonly: bool = False,
        owner: Owner | None = None,
    ) -> None:
        self.owner = owner or Owner(path.parent)
        self._fresh_tool: tuple[int, str] | None = None
        self.inputs: list[JsonValue] = []
        self._credentials = credentials
        with self.owner.hold() if not readonly else nullcontext():
            self._db = sqlite3.connect(
                path.absolute().as_uri() + "?mode=ro" if readonly else path,
                uri=readonly,
                isolation_level=None,
            )
            self._db.row_factory = sqlite3.Row
            try:
                self._db.execute("PRAGMA foreign_keys=ON")
                if readonly:
                    self._version(digest(DDL))
                    self._db.execute("BEGIN")
                    return
                tables = self._db.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
                checksum = digest(DDL)
                if tables:
                    self._version(checksum)
                if self._db.execute("PRAGMA journal_mode=WAL").fetchone()[0] != "wal":
                    raise Conflict("WAL unavailable")
                self._db.execute("PRAGMA synchronous=FULL")
                with self._transaction():
                    if not self._db.execute(
                        "SELECT 1 FROM sqlite_master WHERE type='table'"
                    ).fetchone():
                        for statement in DDL:
                            self._db.execute(statement)
                        self._db.execute(
                            "INSERT INTO schema_version VALUES(1,1,?)", (checksum,)
                        )
                    self._version(checksum)
            except BaseException:
                self.close()
                raise

    def _version(self, checksum: str) -> None:
        try:
            rows = self._db.execute(
                "SELECT version,checksum FROM schema_version WHERE singleton=1"
            ).fetchall()
        except sqlite3.DatabaseError as error:
            raise Conflict("Unsupported database schema") from error
        if len(rows) != 1 or tuple(rows[0]) != (1, checksum):
            raise Conflict("Unsupported database schema")

    def close(self) -> None:
        self._db.close()

    @contextmanager
    def _transaction(self, *, write: bool = True) -> Iterator[None]:
        with self.owner.hold() if write else nullcontext():
            self._db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            changes = self._db.total_changes
            try:
                yield
                self._db.commit()
            except BaseException:
                self._db.rollback()
                raise
            if write and changes != self._db.total_changes:
                self.inputs.clear()
                self.committed()

    def committed(self) -> None:
        """Replay observers compare the isolated commit before the next dispatch."""

    def record(self, kind: str, value: object) -> None:
        safe = self._credentials.redact(value)
        if safe != value or len(canonical(safe).encode()) > 2**18:
            self.inputs.append({"kind": "unreplayable"})
        else:
            self.inputs.append({"kind": kind, "value": safe})

    def state_hash(self) -> str:
        if not self._db.in_transaction:
            with self._transaction(write=False):
                return self.state_hash()
        snapshot = {
            table: [
                dict(row)
                for row in self._db.execute(
                    f"SELECT * FROM {table} ORDER BY 1"
                    + (",2" if table == "dependencies" else "")
                )
            ]
            for table in _TABLES
        }
        return digest({"schema": 1, "state": snapshot})

    def verify_checkpoint(self) -> None:
        run = self.run()
        attempts = self.attempts()
        intents = [a for a in attempts if a.status == Outcome.INTENT]
        row = self._db.execute(
            "SELECT seq,after_hash FROM journal ORDER BY seq DESC LIMIT 1"
        ).fetchone()
        if (
            row is None
            or row["seq"] != run.revision
            or row["after_hash"] != self.state_hash()
            or len(attempts) != run.budget.steps
            or len(intents) != int(run.phase == Phase.INTENT)
            or (intents and intents[0] != attempts[-1])
            or run.budget.held != sum(a.reserved for a in intents)
        ):
            raise Conflict("Checkpoint integrity mismatch")

    def inspect_container(
        self, attempt: str, evidence: dict[str, JsonValue], *, now: int
    ) -> None:
        run = self.run()
        if run.status in _TERMINAL:
            return
        spec = self.operation(self.attempt(attempt).operation_id)
        if spec.kind != "tool" or spec.name not in {
            "run_shell",
            "run_tests",
            "run_python",
        }:
            raise Conflict("Unrecognized container attempt")
        with self._change(run.revision, now, "container_inspected") as (_, event):
            event.update(evidence)

    def journal(self) -> list[dict[str, JsonValue]]:
        return [
            dict(row) | {"payload": json.loads(row["payload"])}
            for row in self._db.execute("SELECT * FROM journal ORDER BY seq")
        ]

    def run(self) -> Run:
        row = self._db.execute(
            "SELECT * FROM runs JOIN budgets USING(singleton)"
        ).fetchone()
        if row is None:
            raise Conflict("Run absent")
        data = dict(row)
        del data["singleton"]
        data["budget"] = Budget(
            **{k: data.pop(k) for k in Budget.model_fields}
        ).model_dump()
        for key in ("config", "metadata"):
            data[key] = json.loads(data[key])
        return Run.model_validate_json(canonical(data))

    def tasks(self) -> list[Task]:
        if not self._db.in_transaction:
            with self._transaction(write=False):
                return self.tasks()
        result = []
        for row in self._db.execute("SELECT * FROM tasks ORDER BY position"):
            data = dict(row)
            del data["position"]
            data["dependencies"] = [
                r[0]
                for r in self._db.execute(
                    "SELECT needs FROM dependencies WHERE task_id=? ORDER BY needs",
                    (row["id"],),
                )
            ]
            result.append(Task.model_validate_json(canonical(data)))
        return result

    @staticmethod
    def _attempt(row: sqlite3.Row) -> Attempt:
        data = dict(row)
        if data["result"] is not None:
            data["result"] = json.loads(data["result"])
        return Attempt.model_validate_json(canonical(data))

    def attempt(self, key: str) -> Attempt:
        row = self._db.execute("SELECT * FROM attempts WHERE id=?", (key,)).fetchone()
        if row is None:
            raise Conflict("Unknown attempt")
        return self._attempt(row)

    def attempts(self) -> list[Attempt]:
        return [
            self._attempt(row)
            for row in self._db.execute("SELECT * FROM attempts ORDER BY step")
        ]

    def transfers(self) -> list[dict[str, JsonValue]]:
        return [
            json.loads(row[0])
            for row in self._db.execute(
                "SELECT json_extract(result,'$.delegation_v1') FROM attempts "
                "WHERE json_type(result,'$.delegation_v1')='object' ORDER BY step"
            )
        ]

    def memories(self) -> list[Memory]:
        """Validated summaries live inside atomic attempt receipts in schema v1."""
        return [
            Memory.model_validate_json(row[0])
            for row in self._db.execute(
                "SELECT json_extract(result,'$.memory_v1') FROM attempts "
                "WHERE status='succeeded' AND json_type(result,'$.memory_v1')='object' ORDER BY step"
            )
        ]

    def stuck(self, scope: str, task: str, threshold: int) -> Detection | None:
        rows = self._db.execute("""
            SELECT a.step,json_extract(o.spec,'$.policy_version'),o.task_id,
                   json_type(o.spec,'$.arguments.stuck_v1') IS NOT NULL,
                   json_extract(a.result,'$.progress_v1')
            FROM attempts a JOIN operations o ON o.id=a.operation_id ORDER BY a.step
        """)
        return detect(
            (
                (n, owner, tid, marked, json.loads(value) if value else None)
                for n, owner, tid, marked, value in rows
            ),
            scope,
            task,
            threshold,
        )

    def approvals(self) -> list[Approval]:
        return [
            Approval.model_validate(dict(r))
            for r in self._db.execute(
                "SELECT * FROM approvals ORDER BY requested_us,id"
            )
        ]

    def artifacts(self) -> list[Artifact]:
        row = self._db.execute(
            "SELECT entries FROM runs JOIN manifests ON runs.manifest=manifests.digest"
        ).fetchone()
        return (
            [Artifact.model_validate(item) for item in json.loads(row[0])]
            if row
            else []
        )

    def _safe_id(self, value: str) -> str:
        if self._credentials.scrub_text(value) != value:
            raise Conflict("Sensitive identifier")
        return value

    def _event(self, kind: str, payload: object, before: str, now: int) -> None:
        # A grant survives a restart, but a different committed decision closes
        # its admission opportunity. The intended admission has already consumed it.
        if kind not in {"approval_decided", "container_inspected"}:
            expired = self._db.execute(
                "UPDATE approvals SET status='expired' WHERE status='granted' RETURNING id"
            ).fetchall()
            if expired:
                assert isinstance(payload, dict)
                payload = {
                    **payload,
                    "expired_grants": sorted(row[0] for row in expired),
                }
        self.run()  # Validate the complete run before committing a new revision.
        if self.inputs:
            assert isinstance(payload, dict)
            payload = {
                **payload,
                "inputs_v1": self.inputs,
                "input_digest": digest(self.inputs),
            }
        self._db.execute("UPDATE runs SET revision=revision+1")
        self._db.execute(
            "INSERT INTO journal SELECT revision,?,?,?,?,? FROM runs",
            (
                kind,
                canonical(self._credentials.redact(payload)),
                before,
                self.state_hash(),
                now,
            ),
        )

    def create(
        self,
        run_id: str,
        goal: str,
        initial: TaskSpec,
        config: RunConfig,
        metadata: Metadata,
        *,
        now: int,
    ) -> None:
        with self._transaction():
            before = self.state_hash()
            manifest = digest([])
            self._db.execute(
                "INSERT OR IGNORE INTO manifests VALUES(?,?)", (manifest, "[]")
            )
            self._db.execute(
                "INSERT INTO runs VALUES(1,?,?,'ready','select',0,1,?,NULL,?,?,?)",
                (
                    self._safe_id(run_id),
                    self._credentials.scrub_text(goal),
                    now,
                    manifest,
                    canonical(self._credentials.redact(metadata.model_dump())),
                    canonical(self._credentials.redact(config.public_record())),
                ),
            )
            self._db.execute(
                "INSERT INTO budgets VALUES(1,0,0,0,?,?)",
                (now + config.time_limit_s * 1_000_000, now),
            )
            self.run()  # Validate persisted shape before commit.
            if initial.dependencies:
                raise Conflict("Initial task has unresolved dependencies")
            self._insert_task(initial, 0)
            self._event(
                "created",
                {
                    "run": self.run().model_dump(mode="json"),
                    "initial_task": initial.model_dump(mode="json"),
                },
                before,
                now,
            )

    def operation(self, key: str) -> Operation:
        row = self._db.execute(
            "SELECT spec FROM operations WHERE id=?", (key,)
        ).fetchone()
        if not row:
            raise Conflict("Unknown operation")
        return Operation.model_validate_json(row[0])

    def _insert_task(self, task: TaskSpec, position: int) -> None:
        self._db.execute(
            "INSERT INTO tasks VALUES(?,?,?,?,'pending',NULL,NULL)",
            (
                self._safe_id(task.id),
                position,
                self._credentials.scrub_text(task.description),
                self._credentials.scrub_text(task.acceptance),
            ),
        )

    @contextmanager
    def _change(
        self, revision: int, now: int, kind: str
    ) -> Iterator[tuple[Run, dict[str, JsonValue]]]:
        with self._transaction():
            run = self.run()
            if revision != run.revision or run.status in _TERMINAL:
                raise Conflict("Stale revision or terminal run")
            if now < run.budget.observed_us:
                raise Conflict("Clock moved backwards")
            before = self.state_hash()
            event: dict[str, JsonValue] = {}
            self._db.execute("UPDATE budgets SET observed_us=?", (now,))
            yield run, event
            self._event(kind, event, before, now)

    def _idle(self, run: Run, now: int) -> None:
        if (
            run.status != RunStatus.RUNNING
            or run.phase != Phase.SELECT
            or now >= run.budget.deadline_us
        ):
            raise Conflict("Requires idle running cursor before deadline")

    def _activate(self) -> None:
        self._db.execute("""UPDATE tasks SET status='active' WHERE id=(
            SELECT t.id FROM tasks t WHERE status='pending' AND NOT EXISTS(
            SELECT 1 FROM dependencies d JOIN tasks p ON p.id=d.needs
            WHERE d.task_id=t.id AND p.status!='succeeded') ORDER BY position LIMIT 1)
            AND NOT EXISTS(SELECT 1 FROM tasks WHERE status='active')""")

    def edit_plan(
        self, revision: int, version: int, plan: Sequence[TaskSpec], *, now: int
    ) -> None:
        with self._change(revision, now, "plan_edited") as (run, event):
            if run.status != RunStatus.READY:
                self._idle(run, now)
            self._apply_plan(run, version, plan, now, event)

    def _apply_plan(
        self,
        run: Run,
        version: int,
        plan: Sequence[TaskSpec],
        now: int,
        event: dict[str, JsonValue],
    ) -> None:
        previous = self.tasks()
        old = {t.id: t for t in previous}
        ids = [t.id for t in plan]
        if (
            now >= run.budget.deadline_us
            or version != run.list_version
            or not old.keys() <= set(ids)
            or any(len(set(t.dependencies)) != len(t.dependencies) for t in plan)
            or len(set(ids)) != len(ids)
        ):
            raise Conflict("Invalid plan revision or membership")
        graph = {t.id: t.dependencies for t in plan}
        if any(dep not in graph for deps in graph.values() for dep in deps):
            raise Conflict("Unknown dependency")
        try:
            tuple(TopologicalSorter(graph).static_order())
        except CycleError:
            raise Conflict("Cyclic dependency") from None
        self._db.execute("UPDATE tasks SET position=-position-1")
        for pos, spec in enumerate(plan):
            if spec.id in old:
                prior = old[spec.id]
                desc = self._credentials.scrub_text(spec.description)
                if self._credentials.scrub_text(
                    spec.acceptance
                ) != prior.acceptance or (
                    prior.status != TaskStatus.PENDING
                    and (
                        desc != prior.description
                        or set(spec.dependencies) != set(prior.dependencies)
                        or pos >= len(previous)
                        or previous[pos].id != prior.id
                    )
                ):
                    raise Conflict("Protected task or acceptance criteria")
                self._db.execute(
                    "UPDATE tasks SET position=?, description=? WHERE id=?",
                    (pos, desc, spec.id),
                )
            else:
                self._insert_task(spec, pos)
        self._db.execute("DELETE FROM dependencies")
        self._db.executemany(
            "INSERT INTO dependencies VALUES(?,?)",
            ((t.id, dep) for t in plan for dep in t.dependencies),
        )
        self._db.execute("UPDATE runs SET list_version=list_version+1")
        if run.status == RunStatus.RUNNING:
            self._activate()
        event["plan"] = [t.model_dump(mode="json") for t in plan]

    def clarify(
        self, revision: int, version: int, description: str, *, now: int
    ) -> None:
        """Revise only the active description while paused for context."""
        with self._change(revision, now, "task_clarified") as (run, event):
            if (
                run.status != RunStatus.PAUSED
                or run.phase != Phase.SELECT
                or version != run.list_version
                or now >= run.budget.deadline_us
            ):
                raise Conflict(
                    "Clarification requires a paused task at the current version"
                )
            active = next(
                (t for t in self.tasks() if t.status == TaskStatus.ACTIVE), None
            )
            if active is None:
                raise Conflict("No active task")
            spec = TaskSpec(
                id=active.id,
                description=self._credentials.scrub_text(description),
                acceptance=active.acceptance,
                dependencies=active.dependencies,
            )
            self._db.execute(
                "UPDATE tasks SET description=? WHERE id=?", (spec.description, spec.id)
            )
            self._db.execute("UPDATE runs SET list_version=list_version+1")
            event.update(task=spec.id, description=spec.description)

    def finish_task(
        self,
        revision: int,
        task_id: str,
        *,
        passed: bool,
        evidence: str,
        manifest: str,
        now: int,
    ) -> None:
        """Commit evidence from an internal validator without charging an external attempt."""
        with self._change(revision, now, "task_validated") as (run, event):
            self._idle(run, now)
            if manifest != run.manifest or not evidence.strip():
                raise Conflict("Validation requires evidence for the current manifest")
            safe = self._credentials.scrub_text(evidence)
            if len(safe) > 4096:
                raise Conflict("Evidence too long")
            status = TaskStatus.SUCCEEDED if passed else TaskStatus.FAILED
            updated = self._db.execute(
                "UPDATE tasks SET status=?,evidence=?,verified_manifest=? WHERE id=? AND status='active'",
                (status, safe, manifest, task_id),
            )
            if not updated.rowcount:
                raise Conflict("Expected active task")
            if passed:
                self._activate()
            else:
                self._stop(RunStatus.FAILED, safe, now)
            event.update(task=task_id, status=status, evidence=safe, manifest=manifest)

    def _stop(self, status: RunStatus, reason: str, now: int) -> None:
        reason = self._credentials.scrub_text(reason)
        self._db.execute(
            "UPDATE attempts SET status='unknown',ended_us=? WHERE status='intent'",
            (now,),
        )
        self._db.execute("UPDATE budgets SET tokens=tokens+held,held=0")
        self._db.execute(
            "UPDATE approvals SET status='expired' WHERE status IN ('pending','granted')"
        )
        self._db.execute(
            "UPDATE tasks SET status='stopped',evidence=? WHERE status IN ('pending','active')",
            (reason,),
        )
        self._db.execute(
            "UPDATE runs SET status=?,phase='select',reason=?", (status, reason)
        )

    def transition(
        self, revision: int, target: RunStatus, *, now: int, evidence: str = ""
    ) -> None:
        with self._change(revision, now, "transition") as (run, event):
            evidence = self._credentials.scrub_text(evidence)
            event.update(target=target, evidence=evidence)
            if now >= run.budget.deadline_us:
                if target != RunStatus.EXHAUSTED:
                    raise Conflict("Deadline reached")
                self._stop(target, "deadline", now)
            elif (
                target == RunStatus.EXHAUSTED
                and run.status == RunStatus.RUNNING
                and run.phase == Phase.SELECT
                and run.budget.steps >= RunConfig.model_validate(run.config).max_steps
            ):
                self._stop(target, "step limit", now)
            elif target == RunStatus.CANCELLED or (
                target == RunStatus.FAILED and run.status == RunStatus.RUNNING
            ):
                if not evidence.strip():
                    raise Conflict("Disposition required")
                self._stop(target, evidence, now)
            elif target == RunStatus.RUNNING and run.status in (
                RunStatus.READY,
                RunStatus.PAUSED,
            ):
                if run.phase == Phase.APPROVAL or (
                    run.status == RunStatus.PAUSED and not evidence.strip()
                ):
                    raise Conflict("Pause requires resolution")
                self._db.execute(
                    "UPDATE runs SET status='running',phase='select',reason=NULL"
                )
                self._activate()
            elif target == RunStatus.PAUSED:
                self._idle(run, now)
                if not evidence.strip():
                    raise Conflict("Pause reason required")
                self._db.execute(
                    "UPDATE runs SET status='paused',reason=?", (evidence,)
                )
            elif target == RunStatus.SUCCEEDED:
                self._idle(run, now)
                if (
                    not evidence.strip()
                    or not self.artifacts()
                    or any(t.status != TaskStatus.SUCCEEDED for t in self.tasks())
                ):
                    raise Conflict("Incomplete run validation")
                self._db.execute(
                    "UPDATE runs SET status='succeeded',reason=?", (evidence,)
                )
            else:
                raise Conflict("Invalid run transition")
            self.run()

    def _operation(self, run: Run, spec: Operation) -> str:
        if (
            spec.manifest != run.manifest
            or not self._db.execute(
                "SELECT 1 FROM tasks WHERE id=? AND status='active'", (spec.task_id,)
            ).fetchone()
        ):
            raise Conflict("Operation precondition failed")
        body = spec.model_dump(mode="json")
        canonical(body)
        if self._credentials.redact(body) != body:
            raise Conflict("Operation contains sensitive material")
        op = spec.identifier(run.id)
        encoded = canonical(body)
        row = self._db.execute(
            "SELECT spec FROM operations WHERE id=?", (op,)
        ).fetchone()
        if row is None:
            self._db.execute(
                "INSERT INTO operations VALUES(?,?,?,?)",
                (op, spec.task_id, encoded, digest(body)),
            )
        elif row[0] != encoded:
            raise Conflict("Operation identity conflict")
        return op

    def request_approval(self, revision: int, spec: Operation, *, now: int) -> str:
        with self._change(revision, now, "approval_requested") as (run, event):
            self._idle(run, now)
            if not spec.requires_approval:
                raise Conflict("Unexpected approval")
            op = self._operation(run, spec)
            key = digest([op, revision])
            self._db.execute(
                "INSERT INTO approvals VALUES(?,?,'pending',?,NULL,NULL)",
                (key, op, now),
            )
            self._db.execute(
                "UPDATE runs SET status='paused',phase='await_approval',reason='approval required'"
            )
            event["approval"] = key
        return key

    def decide(self, revision: int, key: str, *, grant: bool, now: int) -> None:
        with self._change(revision, now, "approval_decided") as (run, event):
            if (
                type(grant) is not bool
                or run.phase != Phase.APPROVAL
                or now >= run.budget.deadline_us
            ):
                raise Conflict("No eligible approval")
            updated = self._db.execute(
                "UPDATE approvals SET status=?,decided_us=? WHERE id=? AND status='pending'",
                ("granted" if grant else "denied", now, key),
            )
            if not updated.rowcount:
                raise Conflict("Missing pending approval")
            if grant:
                self._db.execute(
                    "UPDATE runs SET status='running',phase='select',reason=NULL"
                )
            else:
                self._stop(RunStatus.CANCELLED, "approval denied", now)
            event.update(approval=key, granted=grant)

    def reserve(
        self, revision: int, spec: Operation, *, tokens: int, now: int
    ) -> Attempt | None:
        """Return None when an otherwise eligible intent exhausts its run."""
        with self._change(revision, now, "admission") as (run, event):
            if (
                run.status == RunStatus.RUNNING
                and run.phase == Phase.SELECT
                and now >= run.budget.deadline_us
            ):
                self._stop(RunStatus.EXHAUSTED, "deadline", now)
                return None
            self._idle(run, now)
            if (
                type(tokens) is not int
                or tokens < 0
                or (spec.kind == "model") != (tokens > 0)
            ):
                raise Conflict("Invalid reservation")
            op = self._operation(run, spec)
            prior = self._db.execute(
                "SELECT ordinal,status FROM attempts WHERE operation_id=? ORDER BY ordinal DESC LIMIT 1",
                (op,),
            ).fetchone()
            limits = run.config
            max_steps, max_tokens, max_retries = (
                limits[k] for k in ("max_steps", "max_tokens", "max_retries")
            )
            assert (
                isinstance(max_steps, int)
                and isinstance(max_tokens, int)
                and isinstance(max_retries, int)
            )
            ordinal = 1 if prior is None else prior["ordinal"] + 1
            if prior and (
                prior["status"] not in ("failed", "unknown")
                or spec.retry == "never"
                or ordinal > 1 + max_retries
            ):
                raise Conflict("Retry prohibited")
            approval = self._db.execute(
                "SELECT id FROM approvals WHERE operation_id=? AND status='granted'",
                (op,),
            ).fetchone()
            needs_grant = spec.requires_approval or (
                spec.kind == "tool" and spec.name in run.metadata.approval_tools
            )
            if needs_grant and approval is None:
                raise Conflict("Approval required")
            event["operation"] = op
            if run.budget.steps >= max_steps or run.budget.tokens + tokens > max_tokens:
                self._stop(
                    RunStatus.EXHAUSTED,
                    "step limit" if run.budget.steps >= max_steps else "token limit",
                    now,
                )
                return None
            step = run.budget.steps + 1
            key = digest([op, ordinal])
            self._db.execute(
                "INSERT INTO attempts VALUES(?,?,?,?,'intent',?,?,NULL,NULL,NULL,NULL)",
                (key, op, ordinal, step, tokens, now),
            )
            if approval:
                self._db.execute(
                    "UPDATE approvals SET status='consumed',attempt_id=? WHERE id=?",
                    (key, approval[0]),
                )
            self._db.execute("UPDATE budgets SET steps=?,held=?", (step, tokens))
            self._db.execute("UPDATE runs SET phase='intent'")
            event.update(
                attempt=key,
                reserved=tokens,
                ordinal=ordinal,
                spec=spec.model_dump(mode="json"),
            )
            if spec.kind == "model" and isinstance(
                order := run.config.get("fallback_order"), str
            ):
                start = spec.arguments.get("route_start")
                if (
                    type(start) is not int
                    or start < 0
                    or start + ordinal > len(order.split(","))
                ):
                    raise Conflict("Invalid provider route ordinal")
                event["provider_route"] = order.split(",")[start + ordinal - 1]
            admitted = self.attempt(key)
        # Only a successfully returned commit grants this process one dispatch.
        self._fresh_tool = (os.getpid(), key) if spec.kind == "tool" else None
        return admitted

    def claim_tool(self, attempt_id: str) -> bool:
        if self._fresh_tool != (os.getpid(), attempt_id):
            return False
        self._fresh_tool = None
        return True

    def _publish(self, artifacts: Sequence[Artifact]) -> str:
        current = {a.path: a for a in self.artifacts()}
        if len({a.path for a in artifacts}) != len(artifacts):
            raise Conflict("Duplicate artifact path")
        for artifact in artifacts:
            if self._credentials.redact(artifact.model_dump()) != artifact.model_dump():
                raise Conflict("Sensitive artifact metadata")
            self._db.execute(
                "INSERT OR IGNORE INTO blobs VALUES(?,?)",
                (artifact.digest, artifact.size),
            )
            if (
                self._db.execute(
                    "SELECT size FROM blobs WHERE digest=?", (artifact.digest,)
                ).fetchone()[0]
                != artifact.size
            ):
                raise Conflict("Blob size conflict")
            current[artifact.path] = artifact
        normalized = {unicodedata.normalize("NFC", p).casefold() for p in current}
        if len(normalized) != len(current) or any(
            "/".join(p.split("/")[:i]) in normalized
            for p in normalized
            for i in range(1, len(p.split("/")))
        ):
            raise Conflict("Artifact path collision")
        entries = [current[p].model_dump() for p in sorted(current)]
        key = digest(entries)
        self._db.execute(
            "INSERT OR IGNORE INTO manifests VALUES(?,?)", (key, canonical(entries))
        )
        self._db.execute("UPDATE runs SET manifest=?", (key,))
        return key

    def settle(
        self,
        revision: int,
        key: str,
        outcome: Outcome,
        *,
        now: int,
        fields: dict[str, JsonValue],
        usage: Usage | None = None,
        response: ProviderResponse | None = None,
        artifacts: Sequence[Artifact] = (),
        transfer: dict[str, JsonValue] | None = None,
        plan_update: tuple[int, Sequence[TaskSpec]] | None = None,
        task_result: Literal["succeeded", "failed"] | None = None,
        evidence: str = "",
    ) -> Attempt:
        # Check for an existing receipt inside the same write transaction as settlement.
        with self._transaction():
            row = self._db.execute(
                "SELECT * FROM attempts WHERE id=?", (key,)
            ).fetchone()
            if row is None:
                raise Conflict("Unknown attempt")
            if row["status"] != "intent":
                return self.attempt(key)
            run = self.run()
            if (
                revision != run.revision
                or run.phase != Phase.INTENT
                or now < run.budget.observed_us
                or outcome == Outcome.INTENT
            ):
                raise Conflict("Invalid settlement")
            before = self.state_hash()
            safe = trace_record(fields, self._credentials)
            if response is not None:
                if not run.budget.held or (
                    usage is not None and usage != response.usage
                ):
                    raise Conflict("Inconsistent model response")
                safe["response"] = response.public_record(self._credentials)
                usage = response.usage
            inp = usage.input_tokens if usage else None
            out = usage.output_tokens if usage else None
            held = run.budget.held
            if usage and not held:
                raise Conflict("Tool cannot report model usage")
            charged = (
                max(held, inp or 0, out or 0)
                if inp is None or out is None
                else inp + out
            )
            if held:
                request_deadline = self.operation(row["operation_id"]).arguments.get(
                    "request_deadline"
                )
                if now >= run.budget.deadline_us or (
                    type(request_deadline) is int and now >= request_deadline
                ):
                    charged = max(held, charged)
            exhausted = charged > held or now >= run.budget.deadline_us
            if (
                artifacts or plan_update or task_result == "succeeded"
            ) and outcome != Outcome.SUCCEEDED:
                raise Conflict("Publication needs timely success")
            if task_result and (
                not evidence.strip()
                or len(self._credentials.scrub_text(evidence)) > 4096
                or outcome == Outcome.UNKNOWN
            ):
                raise Conflict("Task disposition requires evidence")
            if transfer is not None and not exhausted:
                if (
                    outcome != Outcome.SUCCEEDED
                    or not response
                    or self._credentials.redact(transfer) != transfer
                ):
                    raise Conflict("Invalid delegation settlement")
                safe["delegation_v1"] = {
                    **transfer,
                    "attempt": key,
                    "step": row["step"],
                    "tokens": run.budget.tokens + charged,
                }
            op = self.operation(row["operation_id"])
            if (
                op.kind == "model"
                and op.name == "compact"
                and outcome == Outcome.SUCCEEDED
                and not exhausted
            ):
                parent = op.arguments.get("parent")
                if not isinstance(parent, str) or response is None:
                    raise Conflict("Missing compaction evidence")
                prior = self.attempt(parent)
                source = source_for(prior, self.operation(prior.operation_id))
                if (
                    prior.step >= row["step"]
                    or digest(source.model_dump()) != op.arguments.get("source_hash")
                    or any(entry.source.parent == parent for entry in self.memories())
                ):
                    raise Conflict("Compaction provenance mismatch")
                memory = classify(source, response, row["step"])
                value = memory.model_dump(mode="json")
                if self._credentials.redact(value) != value:
                    raise Conflict("Sensitive memory")
                safe["memory_v1"] = value
            self._db.execute(
                "UPDATE budgets SET observed_us=?,tokens=tokens+?,held=0",
                (now, charged),
            )
            self._db.execute("UPDATE runs SET phase='select'")
            delta: dict[str, JsonValue] = {}
            if plan_update and not exhausted:
                version, plan = plan_update
                self._apply_plan(run, version, plan, now, delta)
            manifest = (
                self._publish(artifacts)
                if artifacts and not exhausted
                else run.manifest
            )
            if task_result and not exhausted:
                self._db.execute(
                    "UPDATE tasks SET status=?,evidence=?,verified_manifest=? WHERE status='active'",
                    (task_result, self._credentials.scrub_text(evidence), manifest),
                )
            if run.config.get("stuck_threshold") is not None and not exhausted:
                plan_hash = None
                if plan_update:
                    plan_hash = digest(
                        sorted(
                            (t.id, t.status.value, sorted(t.dependencies), t.acceptance)
                            for t in self.tasks()
                        )
                    )
                progress = signal(
                    op,
                    outcome,
                    safe,
                    manifest=manifest,
                    plan=plan_hash,
                    task_result=task_result,
                )
                if progress is not None:
                    safe["progress_v1"] = progress
            self._db.execute(
                "UPDATE attempts SET status=?,ended_us=?,result=?,input_tokens=?,output_tokens=? WHERE id=?",
                (outcome, now, canonical(safe), inp, out, key),
            )
            if exhausted:
                self._stop(
                    RunStatus.EXHAUSTED, "deadline or token reservation exceeded", now
                )
            elif task_result == "failed":
                self._stop(RunStatus.FAILED, evidence, now)
            elif outcome == Outcome.UNKNOWN:
                self._db.execute(
                    "UPDATE runs SET status='paused',phase='reconcile',reason='unknown outcome'"
                )
            else:
                self._activate()
            self._event(
                "settled",
                {
                    **delta,
                    "manifest": manifest,
                    "task_result": task_result if not exhausted else None,
                    "attempt": key,
                    "status": outcome,
                    "result": safe,
                    "usage": usage.model_dump() if usage else None,
                },
                before,
                now,
            )
            return self.attempt(key)
