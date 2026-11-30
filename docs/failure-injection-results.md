# Step 25 failure-injection results

Local verification on November 30, 2026 used disposable run directories, synthetic provider responses and the cached Docker grading image. The existing suite already killed owners around tool admission, publication, settlement, approval and memory creation. The gaps selected here were interactions between those boundaries, writer contention inside SQLite, transient filesystem errors after successful tool execution, and owner death while an approved process was still running.

| Injected failure | Required invariant | Observed result |
| --- | --- | --- |
| A delegated fetch produced evidence for compaction. The native summarization request timed out. SIGKILL followed the committed decision to switch providers. | Reuse the frozen request, recheck the child allocation and preserve its tool scope. | Reopening used the alternate route, retained one untrusted memory and committed one untrusted summary return. The parent published the independently verified bytes `OK`. |
| Same kill and timeout with a 16,000-token child allocation. | The failed summarization consumes its reservation. A restart cannot replenish the allocation. | Recovery paused before alternate dispatch. Steps and tokens matched the checkpoint and no memory or child return appeared. |
| SIGKILL during the alternate summarization request, or inside settlement of the subsequent child summary return. | An unconfirmed inference consumes its hold exactly once. No speculative memory or return may commit. | Both reopened runs paused. Only the latter retained the previously committed memory. Neither repeated inference, published an artifact or returned a partial summary. A second resume left the state unchanged. |
| A second SQLite connection held a write transaction during admission or settlement of an approved operation. | A busy writer leaves the grant, budget and journal unchanged. | Both attempts to write returned a lock error. After release, the grant bound to one attempt. Repeating settlement left one step and 120 charged tokens. This case exercises the repository directly. |
| ENOSPC during blob or receipt synchronization. | Partial files cannot enter the committed manifest or authorize success. | Both runs paused with two steps, seven tokens, an empty manifest and no pending staging file. A blob written before receipt failure can remain unreferenced. |
| EIO while verifying the tool result or rechecking the final artifact. | The live disposition must replay even after the disk becomes readable. | The pre-settlement failure paused with an empty manifest. The final verification failure retained the committed artifact and failed the run. Both now replay. |
| SIGKILL after a real approved shell container started. | Inspect the owned process, clean it up and preserve the consumed grant without repeating the shell. | Recovery recorded the running container, removed it and paused with an unknown tool outcome. Two charged steps, one consumed grant and zero remaining containers survived repeated resume. Replay used no Docker operations. |

The first six rows are covered by [combined faults, SQLite contention and filesystem tests](../tests/test_failure_injection.py). The last uses a uniquely labeled, network-isolated container and a separate owner process. [Docker owner-death test](../integration/test_interrupted_shell.py)

## Replay defect and correction

The initial EIO tests reproduced divergence at journal sequences 6 and 7. The engine recorded the resulting disposition, but the transient read failure was missing from the replay inputs. It now records a failed verification with the artifact digest. Replay consumes that observation at the corresponding read. Successful verification still reads and checks the artifact, and successful historical journals retain their original event format. Exception text stays outside the journal. [Execution engine](../src/long_horizon_agent_harness/engine.py) · [Replay](../src/long_horizon_agent_harness/replay.py)

## Regression evidence and limits

Existing tests also exercised provider rate limits, deadlines and unavailable routes, rollback at journal insertion, competing executor locks, exact grant consumption, interrupted edits, and Docker timeout, output, CPU, PID, memory and scratch limits. [Recovery](../tests/test_recovery.py) · [Provider failures](../tests/test_fallback.py) · [Transactions](../tests/test_repository.py) · [Docker resource checks](../integration/test_docker.py)

Step 22's original 63/64 cohort remains preserved. Its first harness dispatch-queue trial reported `hidden functional execution failed`. That diagnostic covers several failure paths and cannot establish a Docker root cause. The archived focused recheck passed 4/4 and the archived full recheck passed 64/64.

Process termination exercises the local OS and SQLite commit boundaries. Provider timeouts, ENOSPC and EIO were injected. These tests do not measure power loss, permanent media failure, real provider outage frequency or universal exactly-once execution. Replay still requires its referenced source blobs. Historical failures without a recorded verification error may still diverge.

The final locked suite passed 370 routine tests with 85% package coverage and 13 Docker integrations. All 64 final offline evaluations passed, including all four dispatch-queue trials. The initial Step 25 cohort also passed 64/64. The grading failure did not recur. Offline replay matched 977 events across 58 historical runs and 12 events from the Step 24 fallback smoke run. Ruff, strict mypy, lock and whitespace checks passed. Pytest emitted the existing optional PySocks dependency warning.
