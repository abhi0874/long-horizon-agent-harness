# Offline trace viewer

From the checkout, choose a private output location outside the selected run directory.

```sh
uv run --locked harness trace .runs/example .runs/example-trace.html
```

Open the resulting file directly in a browser. Each timeline row expands to show the recorded fields and referenced operation. Filter by category or search across event details. The run snapshot includes configuration, task and validation records, approval status, artifact references, and per-attempt usage. Timing fields use UTC or microseconds as labeled. Charged steps and tokens come from the persisted budget. Provider usage and token reservations appear separately, with missing usage shown as null.

The exporter reads one committed SQLite snapshot and creates a new file with owner-only permissions. It refuses an existing output or a path inside the source run. It reads journal sequence order and displays older event payloads using the fields present. Incomplete runs can contain unsettled attempts and held tokens. Artifact entries are inert path and digest references. Validation reflects the recorded run state and evidence, including in-run artifact checks. For independent evaluator grades, use the corresponding evaluation report.

The file uses inline CSS and vanilla JavaScript. Native details remain available with scripting disabled. Dynamic values render as escaped text. A content security policy permits only the hash-pinned filter script and inline styles. Export reapplies the harness redaction rules, omits frozen requests and general replay inputs, and retains selected recovery observations. Free-form observations can still contain sensitive project material or secrets unknown to the redactor. Review the file before sharing. A viewer export does not independently verify the journal or run replay.

## Verified examples · November 30, 2026 IST

| Source | Visible status | Timeline events | Charged steps | Charged tokens |
| --- | --- | ---: | ---: | ---: |
| Local Ollama stuck-detection smoke | Paused after repeated action | 23 | 10 | 6,422 |
| Synthetic recovery endurance run | Succeeded with verified artifact digests | 204 | 100 | 350 |

Both files opened offline in Chromium. Category and search filters, detail expansion and viewport width checks passed at 390 and 1,280 pixels with zero external requests or JavaScript errors. Regression fixtures checked escaped executable-looking markup, literal and JSON-escaped synthetic credentials, missing fields, journal order and original run file bytes.
