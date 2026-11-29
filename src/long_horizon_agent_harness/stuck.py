"""Receipt-based progress signals and deterministic, scope-local stall detection."""

from collections.abc import Iterable
from dataclasses import dataclass

from pydantic import JsonValue

from .state import Operation, Outcome, digest


def signal(
    op: Operation,
    outcome: Outcome,
    result: dict[str, JsonValue],
    *,
    manifest: str,
    plan: str | None,
    task_result: str | None,
) -> dict[str, JsonValue] | None:
    if outcome == Outcome.UNKNOWN or op.name == "compact":
        return None
    kind = "action"
    novelty: str | None = None
    action = digest([op.name, op.arguments]) if op.kind == "tool" else digest(op.name)
    if outcome == Outcome.FAILED:
        kind = "failure"
        action = digest([op.name, result.get("error")])
    elif task_result or "delegation_v1" in result:
        kind = "transition"
    elif plan is not None:
        kind = "plan"
        novelty = plan
    elif op.kind != "tool":
        return None  # A proposed tool call is counted only at tool settlement.
    elif op.name in {"write_file", "edit_file"}:
        if manifest == op.manifest:
            kind = "redundant_write"
        else:
            kind, novelty = "artifact", manifest
    else:
        observation = result.get("observation")
        if isinstance(observation, dict):
            # Ignore receipt identity, retrieval clocks and transport metadata.
            data = {
                k: v
                for k, v in observation.items()
                if k
                not in {
                    "attempt_id",
                    "operation_id",
                    "retrieved_at",
                    "fetch_log_ref",
                    "source_hash",
                }
            }
            subject = op.arguments.get("path", op.arguments.get("directory"))
            novelty = digest([op.name, subject, data])
            kind = "evidence"
    return {"kind": kind, "action": action, "novelty": novelty}


@dataclass(frozen=True)
class Detection:
    reason: str
    step: int
    used: int


def detect(
    rows: Iterable[tuple[int, str, str, bool, dict[str, JsonValue] | None]],
    scope: str,
    task: str,
    threshold: int,
) -> Detection | None:
    seen: set[str] = set()
    trail: list[tuple[str, str]] = []
    used = step = 0
    for n, owner, task_id, recovery, record in rows:
        used += int(recovery)  # One shared allowance across all tasks and children.
        if owner != scope or task_id != task:
            continue
        if recovery:
            trail.clear()
        if record is None:
            continue
        kind, novelty = str(record["kind"]), record["novelty"]
        if kind == "transition" or isinstance(novelty, str) and novelty not in seen:
            if isinstance(novelty, str):
                seen.add(novelty)
            trail.clear()
            continue
        trail.append((kind, str(record["action"])))
        step = n
    if len(trail) < threshold:
        return None
    recent = trail[-threshold:]
    if all(k == "redundant_write" for k, _ in recent):
        reason = "redundant writes"
    elif all(k == "failure" for k, _ in recent):
        reason = "repeated failures"
    elif len(set(recent)) == 1:
        reason = "repeated action"
    elif any(
        len(trail) >= width * threshold
        and trail[-width * threshold :] == trail[-width:] * threshold
        for width in range(2, 5)
    ):
        reason = "cyclic actions"
    elif len(trail) >= threshold * 4:
        reason = "unchanged task and evidence"
    else:
        return None
    return Detection(reason, step, used)
