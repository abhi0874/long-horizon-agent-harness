# Persistence, recovery and replay

Consider an edit that finishes just before the host process dies. The next owner must distinguish the accepted workspace version, bytes left in staging, and what the outside world might already have observed. These are three separate facts.

## Decision 1 · SQLite holds current state

Use one private local run directory and one sqlite3 database per run, with WAL, foreign keys enabled and synchronous FULL on every writer connection. Keep transactions short. A reader can inspect a consistent snapshot while the owner works. An append-only journal records decisions for audit and replay comparison. Recovery reads authoritative rows. Event sourcing was rejected because every resume would depend on historical reducer behavior. A journal-only log or independent JSON snapshots would also make cross-record budget and task updates harder to commit atomically. The invariant is one consistent committed revision across the affected tables and its journal entry. Disk failure and broken filesystem flush semantics remain outside the process-crash guarantee. Test rollback at each statement in both admission and settlement, then reopen and check constraints, counters and revision. [SQLite WAL](https://www.sqlite.org/wal.html)

| Logical table | Key and required fields or constraints |
| --- | --- |
| schema_version, runs | Singleton schema version with migration checksum. Single run ID, state, pause reason, goal, revision, list version, phase, active task, pending action, initial/current manifest, effective config and reproducibility manifest. Reject unsupported versions before mutation. Apply supported migrations transactionally under lock. |
| tasks, dependencies | PK task ID, unique order within list, goal, acceptance spec, status, evidence. Dependency edges unique by pair with both ends referencing tasks. Validate acyclicity before commit. Partial unique index allows one Active task. |
| operations, attempts | PK operation ID, stable task and proposal reference, canonical args and hash, precondition manifest, class, retry lineage. PK attempt ID, unique (operation ID, ordinal), unique charged step number. Store status, request, owner container label, result or error, usage and timing. Partial unique index on a constant permits at most one unsettled attempt per run. |
| budgets, approvals | Singleton limits, charged steps/tokens, token hold, deadline and clock snapshot. Nonnegative counters. Approval ID, operation and payload digest, policy version, precondition digest, status, decision and operator time. At most one outstanding request per exact action. Record grant consumption with its attempt. |
| blobs, manifests, observations | Unique content SHA-256, size and type. Manifest digest maps unique normalized relative paths to blob digests. Observation ID, producing attempt or decision, trust class, source and bounded payload/reference. Every published artifact points to verified durable bytes. |
| journal, replay_inputs | Unique contiguous sequence per run, revision, event kind, stable references, before/after semantic state hashes and redacted delta. Prohibit journal update/delete through the store and SQLite triggers. Versioned initial snapshot plus indexed, ordered exogenous inputs (model/tool results, operator decisions, crash dispositions and clocks). Store references in the transaction consuming each input. Private local files do not protect against a malicious host owner. |

## Decision 2 · Retry depends on effects

Assign an operation ID from run ID, task ID and a committed proposal sequence/element index. Persist normalized arguments and expected input manifest; retry uses the same operation ID with a new attempt ordinal. Changed arguments or preconditions need a new proposal and policy decision. Stable identity detects duplicate delivery, but arbitrary programs and remote endpoints need not honor it. Unconditional retry and blanket prohibition were rejected because they respectively duplicate uncertain effects and abandon recoverable reads. Every retry goes through admission again. The following table records the design’s retry classes. The [implemented registry](tools-and-sandbox.md) specifies the available tool names and rules.

| Tool or action | Class | Preconditions and unknown-outcome rule |
| --- | --- | --- |
| List workspace, read file, inspect artifact, read stored source | Idempotent | Read a bounded path/range against a specific committed manifest or blob digest. Verify digest on resume. |
| Update task list | Idempotent by operation | Compare expected list version, commit mutation, applied operation and success together. Return recorded result for an already applied ID. Stale versions require a new plan. |
| Create/replace file, apply exact patch, publish document/site/report | Idempotent under compare-and-swap | Require expected old digest or absence and declared new digest from staged bytes. Check committed operation and manifest. Publish only verified desired bytes against matching old state. Conflicting, partial or ambiguous edits pause. Never reapply an uncertain edit. |
| Fetch URL, search allowed GitHub/research metadata | Safe to retry | Read-only approved endpoint. Revalidate URL and policy each time. A retry may yield different content or cost quota. Preserve each response as a distinct observation. Semantic Scholar stays disabled pending access and licensing. |
| Run predefined tests or process-based validator | Safe to retry | Immutable input, fresh isolated scratch, fixed image/command, no network or host writes. Reconcile and remove prior container first. Old output cannot become a new success. |
| Run arbitrary shell command in sandbox | Never auto-retry | Exact command and input snapshot need approval. Inspect owned container and staged artifacts. If success cannot be proven, pause. A fresh execution requires explicit operator authorization acknowledging possible duplicate effects. |
| Model generation (provider attempt) | Safe to retry within limits | Same frozen request, another charged attempt, possible different answer and duplicate provider usage. Charge unknown usage conservatively. Route neither response to a tool without independent validation. |

Test duplicate delivery for each idempotent family, stale digest/version, changing fetch responses, missing shell receipt, expired approval and fresh-sandbox test retry. Exactly-once publication of a particular accepted operation in SQLite does not imply exactly-once external execution.

## Decision 3 · One owner from inspection through cleanup

On the qualified Mac, open a stable regular lock file in a private run directory and acquire a nonblocking exclusive OS advisory flock before reading mutable state for execution, approval, cancellation, migration or recovery. Validate directory identity and refuse symlinks. Hold the descriptor until settlement, cleanup and close. Keep the inode across runs/resumes, never unlink or replace it to break a lock. Prevent descriptor inheritance by child processes. OS-scoped lifetime prevents a crashed owner from blocking future recovery. A PID file, timeout-based lease, or SQLite transaction held over inference was rejected. PID text is diagnostic only. A failed lock attempt returns busy with zero mutations. All mutators must cooperate; this contract is local and requires equivalent verified OS locking on any future platform. Test two simultaneous resumes, process death, stale metadata and surviving child processes.

## Commit and recovery protocol

1. Under lock validate task, normalized action, policy, preconditions, remaining time and any approval. Use BEGIN IMMEDIATE to recheck revision, reserve budgets, charge step, consume action grant, insert intent, set phase and append audit in **one commit**. If commit acknowledgment fails, reopen under lock and query stable attempt ID before deciding anything.
2. Dispatch only the committed intent. Use deterministic container names and labels derived from run and attempt. Keep side effects isolated in per-attempt staging. Never hold a SQLite transaction while waiting on a model, program or human.
3. Stream bounded bytes into private temporary files on the artifact filesystem. Verify length, hash and expected paths. Flush and fsync, publish to immutable content-addressed paths with atomic same-filesystem rename or exclusive link, verify any pre-existing content, and fsync affected directories. Write a verified manifest the same way. Expose the committed manifest as the workspace. An exported directory is a replaceable projection, never authoritative.
4. In one settlement transaction match the unsettled ID and expected revision, insert bounded result/evidence, update manifest, task list, counters, run and cursor, release/settle holds, and append the journal entry and replay input. A second settlement for that ID returns the existing receipt. Clean staging and owned containers after persisting needed evidence. Fail closed on a missing referenced blob or inconsistent database.

| Termination boundary | What next owner can trust | Recovery action |
| --- | --- | --- |
| Before admission or during uncommitted reservation | Old revision, zero charge for proposed attempt | Roll back incomplete transaction, revalidate and admit normally. |
| Intent committed, before dispatch | Charged unsettled row; dispatch status ambiguous to recovering owner | Inspect matching resources and receipts. Apply class-specific rule even if no container exists. |
| During call, timeout, or after execution before result captured | Effect may have occurred, including remote token use | Stop surviving owned sandbox, inspect bounded evidence, record unknown if proof unavailable. Charge unknown usage. Never infer success from absence. |
| During file write or after bytes become durable before DB commit | Old committed manifest, possible temporary or unreferenced bytes | Discard partial bytes. A matching verified manifest plus complete required result evidence may settle the original attempt under its preconditions. A hash alone cannot prove command success. |
| During settlement or acknowledgment loss | SQLite shows either intent or entire settlement | Reopen, check ID and current revision. Use recorded result if settled, otherwise reconcile as above. |
| After settlement before cleanup | Final state, receipt and manifest committed | Remove only matching owned resources. Preserve all referenced blobs. Continue from committed cursor. |

On recovery list containers by exact managed run label, verify attempt identity and image against persisted records, retain bounded inspect/exit evidence before removal when available. Stop, kill if necessary, wait and confirm absence. For an unrecognized or unverifiable resource, pause for operator inspection. Sweep unreferenced staging under lock after reconciliation. If cleanup cannot confirm termination, block further dispatch. An operator may record evidence to accept a proven effect, abandon the action, or explicitly authorize another shell execution as a new operation. Persist reasons and prior unknown outcome. Approvals survive pause and restart, bind one attempt, and cannot authorize changed args, workspace, policy or a second execution.

## Decision 4 · Replay checks each transition

Resume continues real work from the last authoritative revision. Replay starts a new isolated store from the versioned initial snapshot and copied, digest-checked blobs. It re-runs deterministic decision logic and consumes recorded external inputs at the exact point an adapter, clock or approval gate requests them. It never opens the original workspace for writing. Disable live adapters, Docker, network and host tools in replay, including when a fixture is missing. Blindly playing journal deltas would hide changes in policy, context order and budget decisions. Comparing only final artifacts would miss an unsafe intermediate action.

Use one canonical representation for all comparisons: versioned UTF-8 JSON, sorted object keys by Unicode code point, compact separators, array order preserved, no duplicate keys, no floats or non-finite values. Store integral units (bytes, tokens, microseconds UTC or elapsed); use schema-defined decimal strings where needed. Preserve exact string code points. Hash stored bytes with SHA-256. Actions include name, validated arguments, stable IDs and preconditions. IDs use the recorded run namespace and deterministic sequence numbers. Semantic state hash covers run/task/phase, ordered dependencies and plan, operations and attempts, approvals, budgets/clock observations, context and artifact digests and policy/config versions. Exclude journal hashes themselves, physical paths, host PIDs and database page layout. Redact before canonicalization consistently in live and replay. If an indispensable input cannot be captured safely, mark the trace unreplayable.

Compare expected versus computed event sequence, kind, action/args, consumed input reference, pre-state and post-state hashes at each boundary. Use recorded results, including errors, uncertainty, usage, clock readings, chosen waits and approvals. Replay recovery decisions from recorded evidence without inspecting a real container. At end require both complete input consumption and matching final state. At first mismatch stop with sequence, field, IDs and bounded redacted expected/actual values or hashes, including missing/extra events. Equality establishes behavior under recorded observations only. Proposed tests mutate arguments, swap equal-looking events with distinct IDs, reorder JSON keys, alter a budget charge, truncate the tape and add an extra input. Assert exact first divergent sequence, stable equality for equivalent key order, zero live adapter calls and identical original workspace digest.

## Using recovery and replay

Run these commands from the checkout, substituting the private directory created by `harness submit`.

```sh
uv run --locked harness status .runs/proof
uv run --locked harness resume .runs/proof
uv run --locked harness replay .runs/proof
```

**Resume.** The owner acquires a nonblocking flock on the stable `.run.lock` inode. A competing mutation reports “Run is busy”. Readers use a SQLite snapshot. All writers must use this protocol on the same local filesystem, under trusted ancestors. Preserve the lock file when an owner dies. The kernel releases ownership. Subprocess exec closes the descriptor and forked Python children release their inherited copy.

The database and committed content-addressed manifest are the checkpoint. Resume verifies the last committed revision and semantic hash, outstanding reservation, manifest and referenced bytes. For sandbox work it matches container image, name, run and persisted attempt identity. It records bounded inspection evidence for a nonterminal run before removal and confirms removal before further dispatch. Cleanup failure blocks continuation. The staging sweep removes only private temporary publication files.

| Durable observation | Resume decision |
| --- | --- |
| Frozen model request with unknown usage | Close the old attempt as unknown, charging its full hold. If the original request, deadline, policy and retry allowance still permit it, admit the same operation with a fresh ordinal, step and token hold. |
| Published write or exact edit | Recompute the desired bytes under the original manifest and scope. Verify the durable per-attempt receipt, before/after manifest digests and blob bytes. Settle the admitted attempt once. |
| Missing publication proof | An eligible creation or replacement can retry after a new admission. An ambiguous edit, missing consumed grant or conflicting proof requires inspection. |
| Unknown arbitrary shell or Python outcome | Keep the consumed approval and charged attempt. Pause. The operator can inspect the run and cancel it. |
| Committed result | Continue from its task and approval state. Validate completed artifacts. A failure interrupted before its disposition can pause for operator review. |
| Expired run deadline or backward clock | Elapsed downtime counts. Deadline expiry exhausts the run. A backward observation blocks dispatch and an outstanding model attempt consumes its hold. |

**Replay.** The command opens a read-only source snapshot, creates a temporary store, and copies digest-verified referenced blobs on demand. It reruns the engine with recorded owner commands, clock readings, model replies, tool results and recovery observations. Each commit is compared on sequence, kind, normalized payload, observation time and both state hashes. Replay also compares the final authoritative state. A divergence reports the first sequence and field with bounded diagnostics. The temporary database is removed on exit. A trace ending at a crash can verify its committed prefix.

**Limits.** Source blobs and the corresponding engine and policy must be available. Pre-Step-9 histories without ordered inputs, and indispensable inputs changed by redaction or exceeding the recording bound, cannot be fully replayed. Earlier model intents without a frozen request stay paused. Private SQLite files and hashes assume an honest local host. OS or storage failures that lose fsync durability are outside the process-kill tests. Exactly-once external execution is unproven. The CLI resumes submitted local Ollama tasks. The Python API also accepts a supplied offline provider.

**Process evidence.** The Step 9 regression suite kills workers with SIGKILL before and after admission commit, after durable publication, inside the settlement transaction and after settlement commit. Additional cases interrupt model admission, approval and exact edits. The tests reopen SQLite, check charges and retry ordinals, count publication calls and receipts, then replay twice with live dispatch disabled. A competing resume is rejected and the successor reuses the same lock inode. Tampered actions, event order, input batches, state hashes and missing or extra events stop replay. Synthetic canaries are checked in the original checkpoint, WAL/SHM, publication receipts, isolated replay files and diagnostics.


**Local verification, November 28, 2026.** All 199 routine tests passed, including 22 recovery and replay tests. Package coverage was 83% with branch measurement enabled. All 11 Docker integrations and all four offline mock evaluation tasks passed. The orphan integration rejected cleanup with an unrelated attempt set, then inspected and removed the container using its original attempt ID.
