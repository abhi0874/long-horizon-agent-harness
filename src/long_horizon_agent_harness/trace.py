"""Render a private, inert view of a committed run snapshot."""

import base64
import hashlib
import json
import os
from datetime import UTC, datetime, timedelta
from html import escape
from pathlib import Path

from pydantic import JsonValue

from .repository import Repository
from .safety import Credentials

STYLE = """
/* Hallmark — editorial inspection surface, local typography, no motion */
/* Keep the event stream prominent and metadata collapsible. */
:root {
  color-scheme: light;
  --paper: #f7f4ee; --surface: #fffdf7; --ink: #252820; --muted: #56594f;
  --line: #cccbbf; --accent: #25604b; --wash: #e6eee7;
  --body: system-ui, sans-serif; --display: Georgia, serif; --mono: ui-monospace, monospace;
}
*, *::before, *::after { box-sizing: border-box; }
html, body { overflow-x: clip; }
body { margin: 0; background: var(--paper); color: var(--ink); font: 1rem/1.5 var(--body); }
main { max-width: 70rem; margin: auto; padding: clamp(1rem, 4vw, 3.25rem); }
header { border-top: .35rem solid var(--accent); padding-top: 1rem; }
h1 { font: 700 clamp(2.5rem, 7vw, 5rem)/1 var(--display); margin: .3em 0; }
h1, h2, dd, summary { min-width: 0; overflow-wrap: anywhere; }
h1, h2 { text-wrap: balance; }
h2 { margin: 2rem 0 .6rem; font: 700 1.65rem var(--display); }
p, dt, time { color: var(--muted); }
dl { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 12rem), 1fr));
     border-block: 1px solid var(--line); margin: 1.5rem 0; }
dl div { padding: .7rem .75rem .7rem 0; }
dt { font-size: .875rem; }
dd { margin: 0; font-weight: 650; font-variant-numeric: tabular-nums; }
details { border-bottom: 1px solid var(--line); }
summary { padding: .85rem .6rem; cursor: pointer; }
summary:hover, summary:active, summary:focus-visible { background: var(--wash); }
:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
pre { background: var(--surface); border: 1px solid var(--line); padding: 1rem;
      white-space: pre-wrap; overflow-wrap: anywhere; font: .875rem/1.5 var(--mono); }
ol { list-style: none; padding: 0; margin: 0; border-top: 1px solid var(--line); }
time { display: inline-block; font-size: .875rem; padding-inline-start: .5rem; }
.controls { display: flex; flex-wrap: wrap; align-items: end; gap: .8rem; margin: 1rem 0; }
.controls[hidden], [hidden] { display: none; }
label { display: grid; gap: .2rem; }
input, select { font: inherit; color: var(--ink); background: var(--surface);
                border: 1px solid var(--line); padding: .5rem; max-width: 100%; }
input:active, select:active { border-color: var(--accent); }
input:disabled, select:disabled { background: var(--wash); color: var(--muted); cursor: not-allowed; }
"""

SCRIPT = """
const controls = document.querySelector(".controls");
const category = document.getElementById("category");
const search = document.getElementById("search");
const count = document.getElementById("count");
const entries = [...document.querySelectorAll("#events > li")];
const indexed = entries.map(entry => entry.textContent.toLowerCase());
function filter() {
  const query = search.value.trim().toLowerCase();
  let visible = 0;
  entries.forEach((entry, i) => {
    entry.hidden = !!((category.value && !entry.dataset.groups.split(" ").includes(category.value))
      || (query && !indexed[i].includes(query)));
    if (!entry.hidden) visible++;
  });
  count.textContent = visible + " of " + entries.length + " events";
}
controls.hidden = false;
category.addEventListener("change", filter);
search.addEventListener("input", filter);
filter();
"""

GROUPS = {
    "model": "Model",
    "tool": "Tool",
    "task": "Task and validation",
    "approval": "Approval",
    "recovery": "Recovery",
    "compaction": "Compaction",
    "delegation": "Delegation",
    "stuck": "Stuck detection",
    "run": "Run",
}
_OMIT = {"frozen_request", "inputs_v1", "input_digest"}


def _display_data(
    value: JsonValue, credentials: Credentials, depth: int = 0
) -> JsonValue:
    if depth >= 32:
        return "[REDACTED]"
    if isinstance(value, dict):
        return {
            k: _display_data(v, credentials, depth + 1)
            for k, v in value.items()
            if k not in _OMIT
        }
    if isinstance(value, list):
        return [_display_data(v, credentials, depth + 1) for v in value]
    if isinstance(value, str) and value.lstrip().startswith(("{", "[")):
        # Model decisions and acceptance criteria can contain JSON encoded as text.
        try:
            decoded = json.loads(value)
            if credentials.redact(decoded) != decoded:
                return "[REDACTED]"
        except (ValueError, RecursionError):
            pass
    return value


def _json_block(value: JsonValue, credentials: Credentials) -> str:
    public = credentials.redact(_display_data(value, credentials))
    return "<pre>" + escape(json.dumps(public, indent=2, ensure_ascii=False)) + "</pre>"


def _utc(value: JsonValue) -> str:
    if type(value) is int:
        try:
            return (
                (datetime(1970, 1, 1, tzinfo=UTC) + timedelta(microseconds=value))
                .isoformat(timespec="microseconds")
                .replace("+00:00", "Z")
            )
        except OverflowError:
            pass
    return "Unavailable"


def _groups(
    kind: str, spec: dict[str, JsonValue], payload: dict[str, JsonValue]
) -> set[str]:
    groups = {str(spec["kind"])} if spec.get("kind") in ("model", "tool") else set()
    args = spec.get("arguments")
    result = payload.get("result")
    if (
        spec.get("name") == "compact"
        or isinstance(result, dict)
        and "memory_v1" in result
    ):
        groups.add("compaction")
    if isinstance(result, dict) and "delegation_v1" in result:
        groups.add("delegation")
    if (
        isinstance(args, dict)
        and "stuck_v1" in args
        or str(payload.get("evidence", "")).startswith("stuck: ")
    ):
        groups.add("stuck")
    if kind.startswith("approval_") or "expired_grants" in payload:
        groups.add("approval")
    if (
        kind.startswith("task_")
        or kind == "plan_edited"
        or payload.get("task_result")
        or "plan" in payload
    ):
        groups.add("task")
    if kind == "container_inspected" or payload.get("status") == "unknown":
        groups.add("recovery")
    return groups or {"run"}


def render(repo: Repository, credentials: Credentials) -> str:
    run = repo.run()
    attempts = {a.id: a for a in repo.attempts()}
    operations = {
        key: repo.operation(key).model_dump(mode="json")
        for key in {a.operation_id for a in attempts.values()}
    }
    # Journal sequence is authoritative even when multiple events share a clock reading.
    rows = []
    for event in repo.journal():
        payload = event.get("payload")
        data = payload if isinstance(payload, dict) else {}
        kind = str(event.get("kind", "Unavailable"))
        attempt = attempts.get(str(data.get("attempt")))
        raw_spec = data.get("spec")
        op_id = attempt.operation_id if attempt else str(data.get("operation"))
        spec = operations.get(op_id, raw_spec if isinstance(raw_spec, dict) else {})
        groups = _groups(kind, spec, data)
        details: dict[str, JsonValue] = dict(event)
        inputs = data.get("inputs_v1")
        if isinstance(inputs, list):
            recovery: list[JsonValue] = [
                i
                for i in inputs
                if isinstance(i, dict)
                and (
                    i.get("kind")
                    in (
                        "cleanup",
                        "published",
                        "publication_error",
                        "interrupt",
                        "unreplayable",
                    )
                    or i.get("kind") == "session"
                    and isinstance(session := i.get("value"), dict)
                    and session.get("command") == "resume"
                )
            ]
            if recovery:
                groups.add("recovery")
                details["recovery_inputs"] = recovery
        name = f" / {spec['name']}" if "name" in spec else ""
        label = f"#{event.get('seq', '?')} {kind.replace('_', ' ')}{name}"
        if attempt:
            label += f" / Step {attempt.step}"
            # An admission row describes what was known at that boundary.
            if kind == "settled":
                details["duration_us"] = (
                    None
                    if attempt.ended_us is None
                    else attempt.ended_us - attempt.started_us
                )
            details["operation"] = spec
        rows.append(
            f'<li data-groups="{escape(" ".join(sorted(groups)))}"><details><summary>'
            f"<strong>{escape(credentials.scrub_text(label))}</strong> "
            f"<time>{_utc(event.get('observed_us'))}</time></summary>"
            f"{_json_block(details, credentials)}</details></li>"
        )
    cards = {
        "Status": run.status.value,
        "Model": run.config.get("model"),
        "Charged steps": run.budget.steps,
        "Charged tokens": run.budget.tokens,
        "Held tokens": run.budget.held,
        "Recorded reason": run.reason,
    }
    stats = "".join(
        f"<div><dt>{label}</dt><dd>{escape(credentials.scrub_text(str(value))) if value is not None else 'Unavailable'}</dd></div>"
        for label, value in cards.items()
    )
    metadata: dict[str, JsonValue] = {
        "run": run.id,
        "revision": run.revision,
        "phase": run.phase.value,
        "created_utc": _utc(run.created_us),
        "last_observed_utc": _utc(run.budget.observed_us),
        "deadline_utc": _utc(run.budget.deadline_us),
        "config": run.config,
        "model_digest": run.metadata.model_digest,
        "fixture_version": run.metadata.fixture_version,
        "git_commit": run.metadata.git_commit,
        "manifest": run.manifest,
        "allowed_tools": list(run.metadata.allowed_tools),
    }
    snapshot = [
        ("Run configuration and metadata", _json_block(metadata, credentials)),
        (
            "Tasks and recorded validation",
            _json_block([t.model_dump(mode="json") for t in repo.tasks()], credentials),
        ),
        (
            "Approvals",
            _json_block(
                [a.model_dump(mode="json") for a in repo.approvals()], credentials
            ),
        ),
        (
            "Artifact references",
            _json_block(
                [a.model_dump(mode="json") for a in repo.artifacts()], credentials
            ),
        ),
        (
            "Attempts and token usage",
            _json_block(
                [
                    a.model_dump(mode="json", exclude={"result"})
                    for a in attempts.values()
                ],
                credentials,
            ),
        ),
    ]
    panels = "".join(
        f"<details><summary>{label}</summary>{block}</details>"
        for label, block in snapshot
    )
    options = "".join(
        f'<option value="{key}">{label}</option>' for key, label in GROUPS.items()
    )
    script_hash = base64.b64encode(hashlib.sha256(SCRIPT.encode()).digest()).decode()
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'sha256-{script_hash}'; base-uri 'none'; form-action 'none'">
<meta name="description" content="Inspect the committed state and timeline of a local harness run.">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Execution trace</title><style>{STYLE}</style></head>
<body><main><header><h1>Execution trace</h1>
<p>Committed run state and journal events in execution order.</p></header>
<dl aria-label="Run totals">{stats}</dl>
<section aria-labelledby="snapshot"><h2 id="snapshot">Run snapshot</h2>{panels}</section>
<section aria-labelledby="timeline"><h2 id="timeline">Timeline</h2>
<div class="controls" hidden><label>Category<select id="category"><option value="">All events</option>{options}</select></label>
<label>Search events<input id="search" type="search"></label><output id="count" aria-live="polite"></output></div>
<ol id="events">{"".join(rows)}</ol>
{"" if rows else "<p>No committed journal events recorded.</p>"}</section></main>
<script>{SCRIPT}</script></body></html>
"""


def export(
    directory: Path, output: Path, repo: Repository, credentials: Credentials
) -> None:
    destination = output.resolve()
    if destination.is_relative_to(directory.resolve()):
        raise ValueError("Export must be outside the selected run directory")
    page = render(repo, credentials)
    fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        stream.write(page)
