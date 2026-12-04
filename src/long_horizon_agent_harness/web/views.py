"""Allowlisted projections from a single repository snapshot."""

import json
import re
from datetime import datetime
from typing import Any

from pydantic import ValidationError

from ..config import GeminiModel
from ..engine import Target, wall_us
from ..memory import Memory
from ..ollama import MODEL_DIGEST
from ..repository import Repository
from ..safety import Credentials
from ..state import Approval, Artifact, Outcome, RunStatus, digest
from ..tools import Registry
from ..trace import _groups
from ..workspace import ToolFailure, parts
from . import contracts as c

TERMINAL = {
    RunStatus.SUCCEEDED,
    RunStatus.FAILED,
    RunStatus.CANCELLED,
    RunStatus.EXHAUSTED,
}
SENSITIVE = {"run_shell", "run_python", "run_tests"}


def supported(repo: Repository, tools: frozenset[str]) -> c.ExecutionConfig | None:
    run = repo.run()
    try:
        cfg = c.ExecutionConfig.model_validate(run.config)
    except ValueError:
        return None
    if (
        cfg.provider == "ollama" and run.metadata.model_digest != MODEL_DIGEST
    ) or not set(run.metadata.allowed_tools) <= tools:
        return None
    if not SENSITIVE.intersection(run.metadata.allowed_tools) <= set(
        run.metadata.approval_tools
    ):
        return None
    return cfg


def integer(n: int) -> int | str:
    return str(n) if n > 2**53 - 1 else n


def budget(repo: Repository) -> c.BudgetView:
    r = repo.run()
    b = r.budget
    row = repo._db.execute("""SELECT sum(input_tokens),sum(output_tokens),
        count(*) FILTER (WHERE input_tokens IS NULL OR output_tokens IS NULL)
        FROM attempts WHERE reserved>0 AND status!='intent'""").fetchone()
    return c.BudgetView(
        charged_steps=integer(b.steps),
        charged_tokens=integer(b.tokens),
        held_tokens=integer(b.held),
        reported_input=integer(row[0]) if row[0] is not None else None,
        reported_output=integer(row[1]) if row[1] is not None else None,
        unknown_usage_attempts=integer(row[2]),
        max_steps=integer(int(str(r.config["max_steps"]))),
        max_tokens=integer(int(str(r.config["max_tokens"]))),
        observed_us=str(b.observed_us),
        deadline_us=str(b.deadline_us),
    )


def provider_enabled(cfg: c.ExecutionConfig, gemini_model: GeminiModel | None) -> bool:
    return cfg.provider == "ollama" or cfg.model == gemini_model


def summary(
    repo: Repository,
    key: str,
    web: bool,
    tools: frozenset[str],
    gemini_model: GeminiModel | None,
) -> c.RunView:
    r = repo.run()
    cfg = supported(repo, tools)
    actions: list[c.Action] = []
    if cfg and r.status not in TERMINAL:
        if web or r.phase.value != "intent":
            actions.append("cancel")
        if not web and provider_enabled(cfg, gemini_model):
            if r.status == RunStatus.READY:
                actions.append("execute")
            elif r.phase.value == "await_approval":
                actions.extend(["approve", "deny"])
            else:
                actions.append("resume")
    return c.RunView(
        key=key,
        id=r.id,
        goal=r.goal,
        revision=r.revision,
        status=r.status,
        phase=r.phase,
        reason=r.reason,
        created_us=str(r.created_us),
        elapsed_us=str(max(0, r.budget.observed_us - r.created_us)),
        manifest=r.manifest,
        config=cfg,
        budget=budget(repo),
        selectable_actions=actions,
        owner="web" if web else "unknown",
        inspect_only=cfg is None,
    )


def approval(
    repo: Repository, key: str, creds: Credentials, *, eligible: bool = True
) -> c.ApprovalView:
    row = repo._db.execute("SELECT * FROM approvals WHERE id=?", (key,)).fetchone()
    if row is None:
        raise c.Missing
    a = Approval.model_validate(dict(row))
    r = repo.run()
    op = repo.operation(a.operation_id)
    ordinal = (
        repo.attempt(a.attempt_id).ordinal
        if a.attempt_id
        else repo._db.execute(
            "SELECT coalesce(max(ordinal),0)+1 FROM attempts WHERE operation_id=?",
            (a.operation_id,),
        ).fetchone()[0]
    )
    schema = Registry.specs.get(op.name)
    safe = creds.redact(op.arguments)
    args = safe if isinstance(safe, dict) else {}
    visible = bool(
        schema
        and set(args) <= schema[0].model_fields.keys()
        and safe == op.arguments
        and len(json.dumps(args).encode()) <= 16384
    )
    return c.ApprovalView(
        id=a.id,
        operation_id=a.operation_id,
        task_id=op.task_id,
        ordinal=ordinal,
        arguments=args if visible else {},
        tool=op.name,
        manifest=op.manifest,
        policy_version=op.policy_version,
        status=a.status,
        requested_us=str(a.requested_us),
        binding=digest(
            [
                r.id,
                a.id,
                a.operation_id,
                op.arguments,
                op.manifest,
                ordinal,
                op.policy_version,
            ]
        ),
        decidable=eligible
        and visible
        and a.status == "pending"
        and op.manifest == r.manifest
        and r.phase.value == "await_approval"
        and wall_us() < r.budget.deadline_us,
    )


def artifact(repo: Repository, key: str, a: Artifact) -> c.ArtifactView:
    manifest = repo.run().manifest
    return c.ArtifactView(
        **a.model_dump(),
        id=digest([key, manifest, a.path, a.digest]),
        manifest=manifest,
        validation="unknown",
    )


def call_fields(payload: dict[str, Any]) -> dict[str, Any]:
    """Project bounded call metadata without replay inputs, headers or raw output."""
    fields: dict[str, Any] = {}
    spec = payload.get("spec")
    if isinstance(spec, dict):
        args = spec.get("arguments")
        if isinstance(args, dict):
            public: dict[str, int | str] = {
                k: v
                for k, v in args.items()
                if k in {"output_cap", "window", "offset", "limit"} and type(v) is int
            }
            path = args.get("path")
            if isinstance(path, str):
                try:
                    parts(path)
                except ToolFailure:
                    pass
                else:
                    public["path"] = path
            fields["arguments"] = public
    result = payload.get("result")
    if isinstance(result, dict):
        outcome: dict[str, str | int] = {}
        for key in ("observation", "response"):
            value = result.get(key)
            if isinstance(value, dict):
                for name in ("status", "finish_reason"):
                    item = value.get(name)
                    if isinstance(item, str) and re.fullmatch(r"[a-z_]{1,64}", item):
                        outcome[name] = item
                if isinstance(value.get("tool_calls"), list):
                    outcome["tool_calls"] = len(value["tool_calls"])
        for key in ("error", "next_provider"):
            value = result.get(key)
            if isinstance(value, str) and re.fullmatch(r"[a-z_]{1,64}", value):
                outcome[key] = value
        fields["result"] = outcome
    return fields


def events(repo: Repository, key: str, after: int, limit: int) -> list[c.EventDetail]:
    result = []
    for row in repo._db.execute(
        """SELECT seq,kind,observed_us,
        CASE WHEN length(CAST(payload AS BLOB))<=32768 THEN payload
        ELSE json_object('attempt',json_extract(payload,'$.attempt'),'status',json_extract(payload,'$.status'),
             'spec',json_object('kind',json_extract(payload,'$.spec.kind'),'name',json_extract(payload,'$.spec.name'),
             'task_id',json_extract(payload,'$.spec.task_id'))) END AS payload,
        length(CAST(payload AS BLOB))>32768 AS shortened
        FROM journal WHERE seq>? ORDER BY seq LIMIT ?""",
        (after, limit),
    ):
        p = json.loads(row["payload"])
        spec = p.get("spec", {})
        groups = _groups(row["kind"], spec, p)
        if isinstance(p.get("result"), dict) and p["result"].get("next_provider"):
            groups = {"fallback"}
        group = next(
            (
                g
                for g in (
                    "fallback",
                    "stuck",
                    "recovery",
                    "delegation",
                    "compaction",
                    "approval",
                    "task",
                )
                if g in groups
            ),
            sorted(groups)[0],
        )
        summary = row["kind"].replace("_", " ")
        if row["kind"] == "created":
            summary = "Run created"
        elif (
            row["kind"] == "transition"
            and isinstance(p.get("target"), str)
            and p["target"] in RunStatus
        ):
            summary = "Run " + p["target"]
        event = c.Event(
            run=key,
            seq=row["seq"],
            at_us=str(row["observed_us"]),
            kind=row["kind"],
            group=group,
            summary=summary,
            task=spec.get("task_id"),
            attempt=p.get("attempt"),
            truncated=bool(row["shortened"]),
        )
        details = {
            k: v
            for k, v in p.items()
            if k
            in {
                "approval",
                "operation",
                "attempt",
                "ordinal",
                "reserved",
                "provider_route",
                "status",
                "target",
                "granted",
            }
            and isinstance(v, (int, str, bool))
        }
        result.append(c.EventDetail(event=event, details={**details, **call_fields(p)}))
    return result


def tasks(repo: Repository) -> list[c.TaskView]:
    result = []
    for t in repo.tasks():
        try:
            target = Target.model_validate_json(t.acceptance)
        except ValidationError:
            target = None
        result.append(
            c.TaskView(
                id=t.id,
                description=t.description,
                dependencies=list(t.dependencies),
                status=t.status,
                evidence=t.evidence,
                verified_manifest=t.verified_manifest,
                acceptance=target,
            )
        )
    return result


def attempts(
    repo: Repository, kind: str | None, task: str | None, offset: int, limit: int
) -> list[c.AttemptView]:
    rows = repo._db.execute(
        """SELECT a.id,a.operation_id,a.ordinal,a.step,a.status,a.reserved,a.input_tokens,a.output_tokens,a.started_us,a.ended_us,o.task_id,
        json_extract(o.spec,'$.kind') AS kind,json_extract(o.spec,'$.name') AS name,
        json_extract(o.spec,'$.arguments.route_start') AS route_start,
        substr(json_extract(a.result,'$.error'),1,256) AS error_summary
        FROM attempts a JOIN operations o ON a.operation_id=o.id
        WHERE (? IS NULL OR json_extract(o.spec,'$.kind')=?) AND (? IS NULL OR o.task_id=?)
        ORDER BY a.step LIMIT ? OFFSET ?""",
        (kind, kind, task, task, limit, offset),
    )
    order = repo.run().config.get("fallback_order")
    result = []
    for r in rows:
        route = None
        if (
            r["kind"] == "model"
            and isinstance(order, str)
            and isinstance(r["route_start"], int)
        ):
            index = r["route_start"] + r["ordinal"] - 1
            if 0 <= index < len(order.split(",")):
                route = order.split(",")[index]
        result.append(
            c.AttemptView(
                **{
                    k: r[k]
                    for k in (
                        "id",
                        "operation_id",
                        "ordinal",
                        "step",
                        "reserved",
                        "input_tokens",
                        "output_tokens",
                        "kind",
                        "name",
                    )
                },
                status=Outcome(r["status"]),
                started_us=str(r["started_us"]),
                ended_us=str(r["ended_us"]) if r["ended_us"] is not None else None,
                route=route,
                result_summary=r["error_summary"]
                if isinstance(r["error_summary"], str)
                else None,
            )
        )
    return result


def memories(
    repo: Repository, task: str | None, label: str | None, offset: int, limit: int
) -> list[c.MemoryView]:
    result = []
    rows = repo._db.execute(
        """SELECT json_extract(result,'$.memory_v1') FROM attempts
        WHERE status='succeeded' AND json_type(result,'$.memory_v1')='object'
        AND (? IS NULL OR json_extract(result,'$.memory_v1.source.task')=?)
        AND (? IS NULL OR EXISTS (SELECT 1 FROM json_each(result,'$.memory_v1.classification.labels') WHERE value=?))
        ORDER BY step LIMIT ? OFFSET ?""",
        (task, task, label, label, limit, offset),
    )
    for row in rows:
        m = Memory.model_validate_json(row[0])
        source = m.source
        anchors = source.anchors
        url = anchors.get("url")
        refs = anchors.get("artifacts", {})
        timestamp = anchors.get("retrieved_at")
        recorded_at = None
        if isinstance(timestamp, str) and len(timestamp) <= 64:
            try:
                parsed = datetime.fromisoformat(timestamp)
                if parsed.utcoffset() is not None:
                    recorded_at = parsed
            except ValueError:
                pass
        source_hash = anchors.get("source_hash")
        result.append(
            c.MemoryView(
                origin_step=m.origin_step,
                trust=m.trust,
                task=source.task,
                source_step=source.step,
                parent=source.parent,
                receipt_hash=source.receipt_hash,
                tool=source.tool,
                passages=[
                    c.PassageView(**p.model_dump(), label=category)
                    for p, category in zip(
                        source.excerpts, m.classification.labels, strict=True
                    )
                ],
                retrieved_at=recorded_at,
                source_hash=source_hash
                if isinstance(source_hash, str)
                and re.fullmatch("[0-9a-f]{64}", source_hash)
                else None,
                citations=[url] if isinstance(url, str) else [],
                artifacts=[
                    c.ArtifactRef(path=k, digest=v)
                    for k, v in refs.items()
                    if isinstance(v, str) and re.fullmatch("[0-9a-f]{64}", v)
                ]
                if isinstance(refs, dict)
                else [],
            )
        )
    return result


def children(repo: Repository) -> list[c.ChildView]:
    transfers = repo.transfers()
    latest = {t["name"]: t for t in transfers if isinstance(t.get("name"), str)}
    starts = {t["name"]: t for t in transfers if t.get("event") == "delegated"}
    run = repo.run()
    result = []
    for child in repo.run().metadata.delegations:
        t: dict[str, Any] = latest.get(child.name, {})
        summary = t.get("result", {})
        start = starts.get(child.name)
        steps = tokens = seq = None
        if start:
            end_step = t["step"] if t["event"] == "returned" else run.budget.steps
            end_tokens = t["tokens"] if t["event"] == "returned" else run.budget.tokens
            steps = int(str(end_step)) - int(str(start["step"]))
            tokens = int(str(end_tokens)) - int(str(start["tokens"]))
            row = repo._db.execute(
                "SELECT seq FROM journal WHERE kind='settled' AND json_extract(payload,'$.attempt')=? LIMIT 1",
                (t["attempt"],),
            ).fetchone()
            seq = row[0] if row else None
        result.append(
            c.ChildView(
                charged_steps=steps,
                charged_tokens=tokens,
                source_seq=seq,
                name=child.name,
                objective=child.objective,
                permitted_tools=list(child.permitted_tools),
                allocated_steps=child.max_steps,
                allocated_tokens=child.max_tokens,
                state=str(t.get("event", "configured")),
                summary=summary.get("summary"),
                artifacts=[
                    c.ArtifactRef(path=k, digest=v)
                    for k, v in summary.get("artifacts", {}).items()
                ],
            )
        )
    return result


def preflight(repo: Repository) -> None:
    n, size = repo._db.execute(
        "SELECT count(*),coalesce(sum(length(CAST(payload AS BLOB))),0) FROM journal"
    ).fetchone()
    if n > 10000 or size > 16 << 20:
        raise c.TooLarge
