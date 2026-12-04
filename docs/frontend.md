# Horizon web interface

## Run locally

From the repository root, install the optional web dependencies and build the static dashboard. The verified build used Node 26.5.0, Python 3.12, uv and the checked-in npm lockfile.

```sh
uv sync --locked --extra web
(cd frontend && npm ci && npm run build)
uv run --locked --extra web python -m long_horizon_agent_harness.web \
  --root .runs/horizon --ui frontend/out --port 8765
```

Open the launcher's one-time link directly in a local browser. The app clears the ticket from the address bar before exchange. A reload needs another launch link. SIGUSR1 to the launcher issues one. The server snapshots the selected build at startup. Restart it after rebuilding. Node and the package registry are used during development and build. Runtime requests stay on the numeric loopback origin. Use only a trusted export directory. [Backend setup and session protocol](web-backend.md)

## Run with Gemini

Ollama is the default. To run a new task without Ollama, use a dedicated Google AI Studio project with billing disabled. Check its active quota for the model you plan to use. Put the project's key in the checkout's private `.env` as `HARNESS_GEMINI_API_KEY`, with permissions restricted to your account. The launcher flag records the operator's decision to enable this route. The application cannot infer a project's billing status from its key. [Google billing](https://aistudio.google.com/docs/billing) · [Active quota](https://aistudio.google.com/rate-limit)

Start the local launcher with the optional provider enabled.

```sh
uv run --locked --extra web python -m long_horizon_agent_harness.web \
  --root .runs/horizon --ui frontend/out --port 8765 --enable-gemini \
  --gemini-model gemini-3.5-flash-lite
```

The launcher offers one Gemini model at a time. It accepts `gemini-3.1-flash-lite` (the default), `gemini-3.5-flash-lite` and `gemini-3.6-flash`. A run keeps the model selected at creation. To continue it, launch with the same model. [Gemini model catalog](https://aistudio.google.com/docs/models)

Open the one-time link and choose **New run → Advanced settings → Provider & advanced budgets → Google Gemini**. Acknowledge cloud transmission, review the configuration, create the run and select **Start execution**. Google receives the task and the context the engine selects, which can include tool results and artifact excerpts. Use synthetic or public task inputs. Google may review unpaid traffic under its applicable terms. Settings shows that the route is configured without probing Google or verifying the key. Gemini remains optional on each new run. [Google data terms](https://aistudio.google.com/docs/terms)

Horizon keeps the key on the backend. The local engine still enforces per-attempt tool admission, approvals, deadlines and budgets. A Gemini rate-limit response stops that run after charging the attempt. Replay uses the stored responses and works with Gemini disabled. The offline browser fixture is `npm run browser:composer -- --gemini-fixture`. On December 4, 2026, the billing-disabled project completed a synthetic `gemini-3.5-flash-lite` run in 3.17 seconds under the same limits as a timed-out `gemini-3.1-flash-lite` run. The successful run used one model request and one workspace write, reported 523 input and 31 output tokens, verified the seven expected artifact bytes and replayed all seven events offline. The 3.1 attempt timed out at 20 seconds, charged its unknown-usage reservation locally and replayed all five events. Gemini 3.6 Flash has mocked verification. These observations cover one trial per tested live model.

## Dashboard behavior

- The time selector changes the four metrics and chart together. Intervals begin at UTC midnight, Monday or the first of the month. Success uses terminal runs as its denominator. An empty denominator displays an em dash. Active runs reflect persisted running state. Charged tokens exclude outstanding holds. The chart's data table exposes the same UTC buckets to keyboard and screen-reader users.
- Recent runs starts with the latest four records across the catalog, independently of the chart interval. Earlier runs pages through the session-bound catalog snapshot. Latest runs refreshes the first page. Health reads the backend's fixed Ollama, storage and Docker probes. Each read handles failure independently. Refresh requests the current snapshot. The overview preserves the last successful same-period observation on a failed refresh and identifies its time.
- Use the rail or keyboard command palette to move between implemented sections. The desktop rail collapses, tablet uses a labeled icon rail, and mobile navigation opens a modal drawer. New run opens the task composer. The connection label reports the local API separately from the Ollama health indicator.
- A fragment ticket, bearer and CSRF proof stay out of browser storage. Fetch uses same-origin credentials, rejects redirects and bounds read time. Logout requires the session cookie, bearer, exact Origin and CSRF proof. The loopback launcher serves the shell and enumerated compiled JS, CSS and fonts before session exchange. Its CSP authorizes bundled scripts and hashes of the trusted export's inline boot scripts. Inline styles support chart layout. API responses retain their separate restrictive policy.

## History, commands and compact inspection

History links preserve search, status, route, UTC date range, sort and direction. A fresh browser tab needs its own local session. The query can contain operator-entered search text. Cursor tokens, credentials and approval bindings stay out of these links.

Open Commands with ⌘K or Ctrl+K. For a selected run, the available actions follow the recorded revision, worker status, local provider availability and exact pending approval. Selecting an action opens its review. Confirm there to submit it. An expired session requires another launch link.

Below 768 CSS pixels, **Choose file** opens the committed manifest. Select a memory step to inspect its source, trust label, citation time and digest. An unavailable citation field is labeled explicitly. Event details open in a drawer. Escape dismisses the active dialog; Back to entries also closes memory detail. Focus returns to the opening control.

## Components and dependencies

The Next app in `frontend/app` owns the overview, local font face, layout and color tokens. The shell, modal, activity chart and customized shadcn Button are in `frontend/components`. The client in `frontend/lib` uses wire types generated from OpenAPI. Counts use integer-safe formatting. Rebuild the declarations with `npm run contracts` after an approved contract change. [Wire contracts](api-contracts.md) · [Design system](ui-design-system.md)

The Button was adapted from the shadcn new-york-v4 registry and reduced to the single native button used on the overview. Its source registry response SHA-256 was `4b8d7d848742727973c1b088af8d15f0b628272a1316f2d2fa344e73ddff9e9c`. The [shadcn MIT notice](../frontend/licenses/shadcn-MIT.txt) and [Geist license](../frontend/licenses/Geist-OFL.txt) are retained. The Latin variable font is bundled by webpack. Other scripts and styles are built from pinned local dependencies.

## Verify

```sh
cd frontend
npm ci
npm run contracts
npm run types
npm run lint
npm test
npm run build
npm run browser
npm run browser:composer
npm run browser:controls
npm run browser:inspection
npm run browser:settings
```

Browser QA uses the Playwright Chromium revision specified by the lockfile. The suites leave the checked-in review images alone by default. To deliberately refresh those images, run a Chromium suite with `HORIZON_CAPTURE_SCREENSHOTS=1` and review the resulting changes. If absent, install the matching Chromium with `npx playwright-core install chromium`. The test launches a temporary FastAPI catalog, exchanges its ticket through a private pipe and first verifies an empty dashboard. It then seeds eight synthetic runs through the V3 repository and deterministic engine. Five succeeded, two remained running and one was cancelled. The expected dashboard shows 83.3% success and 3,670 charged tokens. Provider availability in the screenshots is the actual local probe result. The five successful fixture runs each settled 734 tokens. The overview component reads the API totals from the selected catalog. The history fixture also runs a separate memory task with a fixed clock of 2,100,000,000,000,000 microseconds since the Unix epoch, producing the July 18, 2036 “Write OK” record. [Dashboard seed](../frontend/tests/backend.py) · [Inspection seed](../frontend/tests/inspection_fixture.py) · [Fixture clock](../tests/test_engine.py)

Chromium 159.0.8154.6 passed empty and populated views, all three time filters, chart/table agreement, compact navigation, keyboard command selection, modal dismissal, read failure and retry, logout and same-origin-only requests. Browser checks verified local Geist loading, reduced-motion mode and horizontal reflow at 1440, 1024, 390 and 320 CSS pixels. The sampled dashboard states had zero automated axe WCAG A/AA violations. Unit tests cover denominator handling, large counts, UTC boundaries and text/focus contrast.

The Slate & Ivory dashboard groups the four measured values above the activity chart. Muted accents distinguish the metrics, a white plotting surface keeps UTC data legible, and a dark action panel leads to the composer. On mobile, the new-run action comes before the chart. The gallery shows the current release candidate. [Overview gallery](ui-wireframes.md#overview-dashboard) · [Desktop screenshot](images/dashboard/overview-1440.png) · [Tablet screenshot](images/dashboard/overview-1024.png) · [Mobile screenshot](images/dashboard/overview-390.png)

## Task composer and execution workspace

Choose **New run**, enter the goal and supply the workspace-relative target path and expected SHA-256. Review tool access, approval requirements, local provider routes and budgets. Expand the advanced controls for compaction, read-only delegation and stuck detection. The confirmation dialog shows the artifact checks and full submitted policy. **Create run** persists the reviewed configuration. **Start execution** in the workspace starts the worker after a fresh status and provider check. Pending tool approvals open an exact-action review in the workspace.

After a lost creation response, **Check submission** repeats the reviewed request with the same identifier. A service rejection leaves the draft available for correction. An expired session requires a fresh local launch link.

The offline browser test uses the real API and a deterministic provider. It checks the saved artifact and independently reconciles the attempt ledger with the displayed budget. The separate local Ollama verification used `qwen3.8:latest`, produced the seven bytes `ORBIT-7` in `proof.txt`, and charged two steps and 740 tokens with no outstanding hold. The file matched the supplied SHA-256. To repeat with the qualified local model available, run `npm run browser:composer -- --live` from the frontend directory.

[Desktop composer](images/composer/composer-1440.png) · [Tablet composer](images/composer/composer-1024.png) · [Mobile composer](images/composer/composer-390.png)

## Live execution workspace

Open a recent run by its goal, or create one from the composer. The workspace shows the committed task state, approvals awaiting a decision, provider, token reservations, charged steps, elapsed time at the last observation and termination reason. Expand a task for evidence and dependencies. Budget totals come from the run snapshot. Child usage is included in its parent’s budget.

The timeline starts with the latest 100 committed events. **Earlier** pages back through history. **Follow latest** scrolls the timeline while enabled. Filters apply to the displayed window. Select an event for its bounded detail projection. The API exposes selected arguments, outcome metadata and recorded error categories. Private request bodies, raw commands and full model transcripts stay outside this view. Attempt information reflects its current persisted status. On mobile, details open in a keyboard-dismissable sheet.

The authenticated stream resumes after the last accepted sequence. Duplicate deliveries leave counters unchanged. A gap, reset or malformed frame triggers a fresh snapshot. Reads at different revisions are retried. On interruption the workspace keeps its last confirmed data, backs off and reconnects. Terminal runs finish after the final sequence has arrived. Expired sessions require a fresh launcher link.

The controlled browser fixture holds a real model-attempt reservation open for running-state screenshots, then releases its deterministic response. The separate local Ollama test compares every displayed sequence and both budget meters with SQLite, and checks the committed artifact bytes and hash. Run both browser workflows using the commands above. [Running](images/workspace/running-1440.png) · [Completed](images/workspace/completed-1440.png)

## Approvals, cancellation and recovery

**Review action** opens the persisted proposal, full projected arguments, operation identity, ordinal, policy, manifest and decision binding. Review the arguments and expand **Attempt identity and policy** to inspect the identifiers. The submitted revision and binding come from the opened proposal. A replacement, expiry, stale revision or ownership conflict requires a new review. **Inspect proposal** supports read-only inspection when a decision is unavailable. Earlier decisions and consumption appear under **Approval records**. Closing the browser leaves pending decisions in SQLite. A new launcher requires a new browser session.

**Cancel run** is available on eligible history rows and in the workspace. The confirmation names the run and revision. An active worker yields at a safe boundary. The workspace displays the committed outcome even if completion wins the race. **Review recovery** explains unresolved intents, preserved budgets and ownership checks. **Confirm resume** requests the existing reconciliation workflow. A running record without a registered web worker can also belong to the CLI. A conflict requires fresh inspection. Uncertain non-repeatable operations can remain paused. An unconfirmed response never causes an automatic command retry.

**Inspect replay status** links to the workspace’s offline verification control. Launching verification creates a revision-bound job; the status is read with the current local session. A lost job acknowledgement leaves its outcome unconfirmed. The Run history and Replay & trace screens also provide access to verification.

Run `npm run browser:controls` for deterministic browser checks or `npm run browser:controls -- --live` for the qualified local Ollama approval case. Both verify the resulting file through a separate repository/workspace read. Browser fixtures use temporary run roots. [Approval review](images/controls/approval-1440.png) · [Cancellation confirmation](images/controls/cancel-1440.png) · [Interrupted run](images/controls/recovery-1440.png)

On 1 December 2026, Chromium approved a pending `write_file` after restarting the backend and exchanging a fresh session. Local Ollama (`qwen3.8:latest`) produced the seven expected bytes in `proof.txt`. SQLite recorded one consumed approval, two charged steps, 734 tokens and zero held tokens. In the separate deterministic run, a killed worker left 9,216 tokens held. Explicit resume completed the artifact in three total steps and 9,950 charged tokens, released the hold and matched offline replay. The competing approval received HTTP 409 after denial. An expired browser session left the selected run unchanged. Automated accessibility checks covered the three control states at all three capture sizes. See the Step 37 review below for subsequent browser and assistive-technology checks.

## History and inspection

**Run history** filters the authorized catalog by goal or ID, status, configured local route and UTC date range. Sort by creation time, elapsed duration or charged steps. Expand a row to verify replay eligibility at the recorded revision or open its workspace, artifacts, memory or replay evidence. The launcher enforces the catalog ceiling. Historical configuration outside the web projection appears as unavailable.

**Artifact viewer** lists the selected run’s committed manifest. File reads and downloads use opaque identifiers. The backend rechecks the bytes and digest; the download client also checks length and SHA-256. Reports support headings, quotations and fenced code. Source text and highlighted tokens use escaped text nodes. HTML is available as source and as a download. The API supplies no passive static-site preview. An artifact digest verifies file identity. Independent grading is unavailable through this projection.

**Memory explorer** filters entries by task or recorded classification. Each derived passage retains its untrusted label, source tool, compaction and source steps, parent attempt and receipt. Expand the source attempt for its recorded outcome. Artifact references resolve against both path and digest in the same manifest. Opening an HTTP(S) citation is an explicit external navigation; viewing the memory makes no request to the source.

**Replay & trace** verifies a selected revision offline, reports job status and matches or divergence, and lets the operator inspect journal events. Export downloads the existing standalone HTML trace as an attachment. Open it locally. Sessions keep replay jobs private, and expired jobs can become unavailable.

Run `npm run browser:inspection` against deterministic local fixtures or append `-- --live` for the qualified Ollama workflow. The latter verifies the downloaded file against an independent repository read, then checks replay and trace export. The short live run produces no compaction entries. The offline workflow exercises persisted provenance from the existing compaction fixture, withheld content and cross-run artifact rejection. [Four screens at three sizes](images/inspection/)

## Settings and local sessions

Open **Settings** in the sidebar or command palette. The cards show the configured model, permitted local routes, timestamped health observations, storage and Docker status, frontend package version and last observed session expiry. Refresh repeats the checks. Only the local service can authorize an action. The session card displays the CSRF requirement without exposing its proof. **End local session** revokes the session. Request another one-time link from the launcher to reconnect. Reloading the page also requires a fresh link.

The default step, token and elapsed-time limits and eligible local fallback order apply to new runs. Saving checks the recorded settings revision. A conflicting save preserves the draft until the operator reloads the recorded defaults. The desktop sidebar width preference is scoped to the browser origin. Motion follows the operating system. Replay and export open the existing run picker. [Local launcher](web-backend.md) · [Operations](operations.md) · [Settings screenshots](images/settings/)

### Browser and accessibility verification

Chromium and Firefox ran the five offline browser suites against isolated local catalogs. The Settings suite covers keyboard navigation, labeled controls, bounded edits, concurrent edits, expiry, logout, three viewport sizes and automated WCAG 2.1 A/AA checks. API fetches explicitly limit the referrer to the loopback origin and reject redirects. This preserves Firefox's Origin proof for mutations without sending a run URL or ticket.

Run the five npm browser scripts (dashboard, composer, controls, inspection and settings) in the frontend directory. Select Firefox with `HORIZON_TEST_BROWSER=firefox`. On restricted macOS test accounts, point `CFFIXED_USER_HOME` at a disposable test directory containing `Library/Application Support/Firefox/Profiles` so Firefox can create its profile files.

Native Safari 27.3 ran DOM-driven checks on a temporary instrumented copy of the static export via `../.venv/bin/python tests/safari.py` from the frontend directory. Production components and the server's normal session, origin and approval checks handled each action. Test-only same-origin signals coordinated interruption and verified completion. Independent reads verified approval consumption, artifact content, cancellation and recovered execution. Native WebDriver session creation timed out after remote automation was enabled. The Safari DOM test does not assess native keyboard input or spoken feedback.

The separate local Ollama browser workflow submitted a goal, validated the seven-byte artifact, inspected its history, matched offline replay and ended its session. Routine CI uses deterministic fixtures.

Automated keyboard checks covered the skip link, command search, dialog dismissal, navigation, labels and reduced-motion mode. In the authenticated Chrome preview, the operator heard VoiceOver speak the displayed text when clicking the Task goal field. In Settings, the preview verified keyboard focus on the session control and the operator confirmed hearing “End local session.” The spoken role and the exact Task goal announcement remain unverified. [Milestone 4 verification and cleanup record](milestone-4-checkpoint.md)

The icon distribution includes ISC and MIT notices. [Lucide license](../frontend/licenses/Lucide-LICENSE.txt)
