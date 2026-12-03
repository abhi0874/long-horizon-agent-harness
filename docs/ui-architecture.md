# Horizon · local web architecture

**Step 30 design freeze.** Horizon is a single-operator desktop web interface to V3 at tag `v1.0.0` (commit `73bdffbd37f6897ed2fdccc26117dc0175078cb9`). Decisions and limits here describe planned behavior. The [implementation gates](milestone-4-plan.md) distinguish design review from runtime evidence.

```mermaid
flowchart LR
  Browser["Browser · Next static export"] -->|same origin REST and SSE| API["Loopback FastAPI"]
  API -->|short snapshots| Read["Catalog and read projections"]
  API -->|authenticated command| Sup["Bounded worker supervisor"]
  Sup -->|private IPC| Worker["Local child process"]
  CLI["Existing Typer CLI"] --> Service["Shared command service"]
  Worker --> Service
  Service -->|Owner.hold| Engine["Engine, approvals and recovery"]
  Engine --> Store["Per-run SQLite WAL and blob manifest"]
  Read --> Store
  Engine --> Tools["Existing registry, Docker sandbox and fetch broker"]
  Engine --> Ollama["Pinned local Ollama routes"]
  API --> Inspect["Offline replay and trace adapters"]
  Inspect --> Store
```

## Boundaries and authority

Ship a static Next.js export with client routes at fixed paths (selected run in the URL query). FastAPI serves the reviewed bundle and the versioned API on one numeric loopback origin. No Node runtime, server actions, browser telemetry or remote font requests during use. Next/TypeScript components depend on a small typed fetch client, generated from reviewed FastAPI OpenAPI. No rendering module imports filesystem, provider or worker clients. The Python web adapter depends inward on V3. CLI-only installations retain the existing dependency footprint. [HTTP contracts](api-contracts.md)

| Planned module | Owns | Existing integration point |
| --- | --- | --- |
| HTTP handlers and session middleware | Origin checks, authentication, strict input, response projections | Pydantic and credential redaction |
| Catalog and reads | Shallow registry of owner-approved run directories, short read-only snapshots and bounded journal pages | Repository.run/tasks/attempts/approvals/memories/transfers/artifacts; one SQLite database per run |
| Command service | Typed submission and provider wiring shared with Typer, plus decisions on stored policy | Extract logic from cli.submit, opened, session, drive, cancel and deny. Keep CLI signatures, output and exit behavior |
| Worker supervisor | One local service process, two worker slots total, one mutator per run, bounded IPC and lifecycle | Worker opens its own repository and holds the same Owner as CLI. A process table provides status only |
| Artifact and inspection service | Verified manifest reads, temporary replay, bounded trace streaming | Workspace.read, replay.replay, trace.render against a pinned source revision |

Configure one private, operator-selected root at launch. Discover only direct child directories of the correct owner and permissions. Accept qualifying CLI runs here regardless of their directory names. Bind opaque catalog handles to database run ID and filesystem identity. Refuse duplicate IDs, replaced paths and unsupported schemas. Never allow a client path to select or create a directory. Use descriptor-relative no-follow traversal and validate the database, lock, WAL/SHM and blobs below a stable trusted parent. Exclude symlinks, nested mounts and untrusted writers. Existing CLI runs elsewhere stay accessible through the CLI. Build dashboard totals from independent committed snapshots, include an observation time and count of unreadable runs. Cross-run totals need no distributed transaction.

## Commands, ownership and failure

1. Submission takes a client-generated UUID and validated policy. Under the private root, serialize creation for that UUID. Initialize in a private staging directory, sync, then publish by same-filesystem rename with no-overwrite semantics. Store the canonical submission digest as private service metadata alongside the DB for idempotent lookup. A retry with the same digest returns the existing run; a changed payload conflicts. Ignore incomplete staging directories during discovery.
2. For execute, resume and approval, reserve a worker slot and spawn a fixed internal entry point. No shell. Inside the child, acquire the existing nonblocking per-run flock, validate expected revision, prerequisites and policy, then acknowledge admission through IPC. The API waits for the handshake before replying 202. A busy CLI owner yields 409. Admission acknowledges a worker, while authoritative success requires a journal commit. Never acquire the lock in the API and pass a descriptor to a child.
3. A busy or CLI-owned lock always produces a conflict for an attempted competing mutation. A brief monitor of worker IPC can distinguish a known web worker from an unknown owner; never infer lock freedom from missing IPC. The worker holds ownership through reconciliation, provider/tool dispatch, admission and settlement. Every attempt follows the existing charged intent protocol. An approval resumes only its frozen operation and permitted ordinal. A deadline, denied approval or unknown tool result follows the existing V3 disposition.
4. An active web worker accepts a cancellation request over private IPC. Its thread polls only between committed decisions, before collecting the next engine clock/input for the journal, after any in-flight effect has settled and before another admission. Return from the engine session at that boundary, retain the outer owner, then use the CLI's recorded cancel session and operator_decision. A cancellation request can lose a race with terminal completion; display the committed outcome. Never kill a worker to simulate a successful cancel. Without an active worker, cancel under the ordinary owner lock. A CLI-owned run returns busy. This cooperative yield is the small engine integration that must pass replay tests before release.
5. Worker exit closes SQLite and the OS releases its lock. Reap only children spawned by this supervisor. Stop accepting commands during shutdown, finish the current bounded operation and request a safe yield. An unexpected exit, lost acknowledgement or service restart requires fresh status and explicit operator reconciliation. No automatic resume, repeated dispatch or inferred cancellation. Resume reuses persisted deadlines, reservations, approval state, publication receipts and run-labeled cleanup. A still-live orphan retains ownership until it exits; use a parent-death IPC EOF to request a safe yield. Never unlink an active lock.

## Reads, live updates and UI state

A read-only Repository starts a SQLite read transaction. Open and close one per bounded page or status response. A long-lived SSE connection must release its snapshot **before** sleeping or writing to a slow socket. Introduce an indexed read projection over journal.seq with limit and cursor; V3's journal() materializes the whole journal. Derive initial revision and all snapshot fields under one transaction. Following committed seq also observes CLI writes. [SSE wire protocol](api-contracts.md)

In React, URL state holds the run, tab and filters, component state holds the composer draft and dialog focus, and an in-memory reducer owns the last confirmed snapshot/revision. Fetch requests and the fetch-based SSE reader use the same local session. Merge by run and sequence, invalidate dependent views after changes, and ignore late responses for a previous selection. Reconnect with backoff. Revalidate on tab focus. Preserve drafts in memory through recoverable errors. Never optimistically grant approval, spend tokens or mark a task complete. Close streams on route change/logout. Persist only theme and collapsed-navigation preferences in the browser.

The API version and OpenAPI compatibility tests are independent of SQLite schema and journal version. Additive response fields can extend v1. Changed command semantics require a new API version. Unsupported journals are inspectable only where their schema has a verified reader. [V3 architecture](architecture.md) · [Durability](durability-and-replay.md) · [Security boundaries](ui-security.md)
