# Horizon local API

Horizon exposes V3 runs to one operator on the host. The Python server and its inspection tools are available in this branch. The Horizon web interface uses the same-origin API. [Frontend setup and browser workflow](frontend.md) The existing CLI still operates on the same run directories. [Frozen contract](api-contracts.md) · [Generated OpenAPI](openapi-v1.json) · [Security model](ui-security.md)

## Start a local service

From the checkout, with Python 3.12 and uv installed, run the following in an interactive terminal.

```sh
uv sync --locked --no-dev --extra web
uv run --locked --no-dev --extra web python -m long_horizon_agent_harness.web \
  --root .runs/horizon --port 8765 --allow-tool write_file --allow-tool read_file
```

The launcher creates a private catalog directory or opens an existing owner-only directory. Choose a dedicated root with trusted ancestors. Direct children can be qualifying CLI runs or API-created runs. The example limits new executions to the two named tools. Omit the flags to expose the installed V3 registry subject to each run's policy. Shell, Python and tests require exact operator approval in the restricted Docker workflow. HTTP has no command-console, arbitrary path or container-management endpoint.

Only the numeric IPv4 loopback address is bound. Use the local Ollama setup in the operations guide for live work. Startup validates the selected operator configuration. External inference is disabled by default. The local launcher can offer Gemini with an explicit launch flag and per-run consent. The capability reports configuration only. [Gemini setup](frontend.md#run-with-gemini) A health request checks the qualified model on port 11439 and the fixed local Docker socket. An unavailable Docker service affects Docker tasks. Storage health reports catalog accessibility. [Local model setup](operations.md)

## Authenticate and submit

1. Read the one-time ticket from the launcher's controlling terminal. Exchange the fragment value in a JSON body at `POST /api/v1/session` within 60 seconds. All requests use the exact launch authority and same-origin Fetch Metadata. All writes, including exchange and logout, require the exact Origin and JSON content type.
2. Keep the returned bearer and CSRF proof in client memory. The client also retains the launch-specific HttpOnly, SameSite=Strict cookie. Send the bearer on all reads, downloads and streams. Send the CSRF header on subsequent writes. A terminal-local SIGUSR1 to the launcher mints another ticket. Logout or restart revokes the session. Avoid putting these values in command-line arguments, logs, history or URLs sent to the server.
3. Read `GET /api/v1/settings` for the complete default configuration and `GET /api/v1/capabilities` for the launch ceiling. Supply the full chosen configuration on submission. This preserves an explicit, repeatable budget and policy selection across settings changes. Supply a fresh UUID per distinct submission, a goal, target path and SHA-256, subtasks, allowed tools, required approvals, fetch scope and child contracts. The tool policy may narrow the launch ceiling.
4. Follow the returned Location. Send its revision with an explicit execute command. A 202 confirms that the child acquired the same run lock used by the CLI and accepted admission. Refresh status, follow the journal and read the authoritative budget. A grant requires the current revision, approval ID and server-computed binding after full proposal review. Wait for the grant action to appear in `selectable_actions`. Stale decisions and competing owners yield 409.
5. Verify artifacts by their manifest-bound IDs. Downloads are verified attachments. Preview responses are JSON containing text or metadata. The trace endpoint returns an HTML attachment with a restrictive content policy. Inspect replay through the session-scoped job handle. A replay match and successful run termination are separate observations.

The smoke script below demonstrates the full HTTP exchange. It holds the ticket in memory, uses only synthetic task data and removes its temporary store on exit. It opens a real loopback listener and requires the qualified local Ollama model.

```sh
uv run --locked --extra web python smoke/web_api.py
```

## Execution, interruption and event delivery

The launcher accepts two mutating workers and two inspection workers. Each mutator opens its own database under the V3 OS lock. Revision checks occur inside that lock. Submission stages a complete private run and uses an exclusive same-filesystem rename. An identical creation retry returns the original run. A conflicting request UUID returns 409.

An active cancellation acknowledges IPC receipt for the selected worker and revision. The current operation may finish. At an admission boundary the engine yields, then records the same cancellation as the CLI. Terminal completion or deadline exhaustion can win the race. If the process dies before committing a cancellation, inspect the stored state and issue a fresh decision. Closing a tab leaves the worker alone. Shutdown signals workers by closing their IPC channels and waits for bounded work. After service interruption, explicitly resume using the latest revision. V3 accounts for unsettled usage and reconciles publication and approvals.

Fetch `/api/v1/runs/{key}/stream?after=<revision>` with the session headers. Committed frames have monotonically increasing sequence IDs. A reconnect's `Last-Event-ID` takes precedence. The client discards duplicates, refreshes its snapshot on a gap or reset, and closes on terminal state. Heartbeats carry no ID. Snapshots close before socket writes and sleeps. Two streams per session and eight per service are permitted. Oversized journal details retain a bounded envelope. Fetch older events using revision-bound page cursors.

The catalog defaults to 500 entries and can be narrowed with `--max-runs`. Overview counts entries it cannot inspect. Handle selection fails closed above the catalog ceiling because the service cannot verify run-ID uniqueness across omitted stores. Narrow the launch root to continue. Read-only inspection input is capped at 10,000 events and 16 MiB of journal payload. Replay and trace jobs have a 60-second deadline. Trace output is capped at 8 MiB. Session expiry or service restart invalidates ephemeral inspection handles. A revision change before the inspection snapshot opens requires a fresh request.

## Verification and operating limits

```sh
uv sync --locked
uv run --locked pytest -q tests/test_web_api.py
uv run --locked python -m long_horizon_agent_harness.web.schema > docs/openapi-v1.json
```

The schema generator uses a temporary catalog. Authenticated clients can also read `GET /api/v1/openapi.json`. The schema names the dynamic launch cookie symbolically. The session exchange sets its actual name. Generated routes, methods, wire schemas and compound authorization requirements are compared in the offline test suite.

The local acceptance smoke on Apple Silicon used `qwen3.8:latest` with digest `47951e4a666180bc2aedfc93c169472f2de783696fe196efbf063f5730ecf163`. An exact approval published seven bytes to `proof.txt`. A separate HTTP download matched SHA-256 `d8982cb287e5106dab981c09e681d9d58febce97d5e8eea812c857c1f78f6887`. The persisted budget recorded two steps, 688 input tokens, 52 output tokens and zero held tokens. Offline replay matched all nine commits.

Regression cases include an actual killed mutator with a held model reservation, recovery under a fresh launcher, CLI lock contention, in-flight cancellation, stale decisions, identical submission retries, concurrent subscribers, CLI-originated commits, secret-bearing historical artifacts and path substitution between lookup and read. Root and blob directories are pinned by descriptor. The account, private storage ancestors and installed process remain trusted. A malicious process with the operator's OS privileges exceeds this isolation boundary.

Use the host launcher for this milestone. It requires POSIX file locks and stable directory identity support. macOS uses inode paths and exclusive rename. The Linux path requires procfs and a filesystem with exclusive rename support. The backend was qualified locally on macOS. Chromium and Firefox exercised the frontend against the local backend. Native Safari covered core flows using an instrumented local export. Hosted CI for this candidate and the full Safari automation suite remain unverified. [Final verification](milestone-4-checkpoint.md)
