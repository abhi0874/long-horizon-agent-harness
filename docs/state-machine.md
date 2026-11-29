# Run, task and attempt transitions

A run owns a goal and a versioned list of tasks. An operation identifies one logical action. An attempt records one admission to execute it. The following tables define the allowed transitions. Reject every unlisted transition and leave the revision and journal unchanged. Every accepted mutation requires the exclusive lock, matching expected revision and a journal entry in the same transaction.

```mermaid
stateDiagram-v2
    [*] --> Ready
    Ready --> Running
    Running --> Paused
    Paused --> Running
    Running --> Succeeded
    Running --> Failed
    Running --> Exhausted
    Paused --> Exhausted
    Ready --> Cancelled
    Running --> Cancelled
    Paused --> Cancelled
    Ready --> Exhausted
```

| From → to | Guard and durable effect |
| --- | --- |
| Create → Ready | Valid goal, immutable limits, initial workspace manifest and acceptance criteria. Insert initial task and list version, create counters and deadline. |
| Ready → Running | Clock and budget admit work. Select first eligible task in list order. |
| Running → Paused | Approval needed, outcome unknown, context insufficient, or clock unreliable. Save reason, evidence, pending proposal and active task. No new dispatch while paused. |
| Paused → Running | Reason resolved by recorded decision or evidence, deadline and budget admit continuation. Approval binds to the pending operation. Revalidate all preconditions. |
| Running → Succeeded | Every required task succeeded, at least one deliverable exists, all task and run validators pass against committed manifest, and all attempts are settled. Commit final manifest and validator evidence. |
| Running → Failed | Permanent error, failed required task with no permitted repair, or operator resolves an unknown as failure. Record reason and stop outstanding tasks. |
| Any nonterminal → Cancelled | Operator cancels or denies a required action. Owner stops work, records disposition of any in-flight attempt (possibly unknown), and preserves evidence for inspection. |
| Any nonterminal → Exhausted | Deadline reached, or required next attempt cannot be admitted within remaining hard limits. Stop work and persist limiting dimension and any unresolved outcome. A last admitted attempt can finish at the step cap and complete the run before deadline. |

Terminal states are immutable. Deadline includes pauses and downtime. Status reads cannot change a run. An idle paused run whose deadline elapsed is marked Exhausted on the next owner entry. When interruption and deadline coincide, record the outstanding outcome, then give elapsed deadline precedence over further work. Cancellation is accepted by the active owner at an interrupt or by a mutating CLI command taking the lock when idle. A competing CLI cannot edit an active run. A process crash leaves durable state at the last commit. Recovery examines that state under lock.

**Task transitions.** New tasks start Pending. Pending → Active requires satisfied dependencies, Running run, and zero other active tasks. Active → Succeeded requires the task's validator evidence at the current artifact version. Active → Failed records a permanent failure and fails the run. On cancellation, exhaustion or failure, mark remaining Pending/Active tasks Stopped with the run reason. Succeeded tasks retain their evidence. Pausing preserves Active and the cursor. Every committed plan edit operates on an expected list version, increments it once, and atomically journals the delta. Allow adding bounded scoped subtasks, editing pending descriptions and reordering eligible future work. Reject cycles, duplicate IDs, removal of required goals, weakening acceptance checks, dependencies on missing tasks, and edits to completed tasks. Preserve an active task's identity and evidence on operator clarification. Stable task IDs survive reordering. Reject a plan that would invalidate already verified deliverables, and rerun final validation before run success.

**Execution phases.** Each run has one cursor. Select → Assemble for a model request or Select → Validate for a tool proposal. Assemble → Validate on sufficient context, otherwise pause. Validate → AwaitApproval when policy requires it. A grant returns to Validate, denial cancels. Validate → Intent only after admission. A repairable schema error returns a bounded diagnostic to Select. Operator denial of a required action cancels the run. Intent is the durable state throughout external execution. Success or known error passes through one settlement transaction to Select or a terminal run. Ambiguous outcome moves to Reconcile with the attempt still identified. Recovery can enter Reconcile directly from Intent. Reconcile → Select only after recording resolution or closing the old attempt as unknown with retry expressly allowed. Otherwise pause or terminate. No phase can dispatch from an uncommitted intent. Deterministic validators over stored data are internal. A validator launching a process is a tool attempt.

## Decision 6 · Steps and other budgets

Charge one step when committing a model or tool intent, including each retry and each model-assisted repair. An interrupted intent consumes its step even if dispatch cannot be proven. This conservative boundary gives a reproducible upper limit when the process dies between a local commit and an external call. Rejected alternatives include counting only successful actions or charging every internal transition. The former conceals failed work and the latter makes limits depend on bookkeeping. The invariant is that steps used equal the count of committed attempt rows. Local admission failures, approval, recovery inspection, deterministic transitions and replay comparisons cost zero live steps. Test an interruption immediately after admission, repeated errors, and a final successful attempt at the exact limit.

| Resource | Admission and settlement |
| --- | --- |
| Steps and retries | Atomically check and increment against the run limit. Proposed default of at most one retry per logical operation for transient failures, subject to retry class and all budgets. Proposed repair limit of one model-assisted repair per invalid proposal chain, pending fixture verification. Give up on repeated invalid output. A fresh ID cannot reset the same retry chain. Disable implicit transport/SDK retries. |
| Wall time | Persist UTC creation time, absolute deadline and last observed UTC time. In a live owner session use the earlier of remaining wall time and a monotonic countdown initialized from the persisted remaining allowance. Persist observed elapsed time and remaining allowance at transitions, never increase it. On restart subtract downtime using UTC and cap at the prior remaining allowance. A backward jump pauses for recorded clock reconciliation without granting time. A trustworthy host clock across downtime is an assumption. Bound blocking calls and backoff by remaining time. At deadline abort local execution, kill the owned sandbox, record unknown remote work if needed, and admit no further work or late success. OS scheduling and remote cancellation can delay physical cleanup. |
| Input and output tokens | Persist provider/model, context limit, pricing-free eligibility if relevant, counting method, prompt allowance and requested output cap including thinking when applicable. Before each model attempt reserve a conservative upper bound for the full serialized request plus maximum generated tokens. Require available budget after existing charges and holds. If no supportable bound or enforceable output cap exists under a strict token budget, decline dispatch. |
| Settlement | Convert the hold to reported total when complete trustworthy usage is available, release unused allowance and keep reported input/output separately. For timeout, missing or partial usage, charge the full reservation and mark usage unknown or partial. If a provider reports more than reserved, record actual usage, mark the breach and stop further dispatch as Exhausted. Provider accounting and hidden tokens limit claims about hard token enforcement. Local step admission and deadline decisions remain enforceable. |

Persist observations of admission time, deadline checks, backoff and settlement, including usage source and timeout disposition. Replay consumes those observations in order. Bounded output bytes, artifact quotas and sandbox limits are specified in the [security model](security-and-threat-model.md).
