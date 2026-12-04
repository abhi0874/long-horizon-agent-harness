# Harness architecture

**Milestone 1 design, 28 November 2026.** A local Typer command drives one run at a time per run directory. A run turns a user goal into a persistent task list, issues typed actions, validates deliverables, and leaves enough evidence to inspect, resume or replay the work. The required finish line is a private CLI on Python 3.12.13. Step 0 qualified Docker and local Ollama on the M5 Pro with 48 GiB of unified memory. Qwen produced five valid tool calls with a 0.891-second median. The final local task measurements are in the [experiment report](experiment-results.md). [Environment and feasibility](environment-feasibility.md)

## Ownership and data flow

```mermaid
flowchart LR
  U[Local operator] --> C[Typer CLI]
  C --> E[Execution engine]
  C --> R[Recovery]
  R --> E
  E --> S[Typed transition rules]
  E --> B[Budget and context admission]
  E --> P[Policy and registry]
  E --> DB[(SQLite state and journal)]
  E --> M[Model provider]
  P --> T[Tool dispatch]
  T --> F[Host fetch broker]
  T --> D[Docker sandbox]
  T --> A[Artifact store]
  F --> W[Allowed public origins]
  M --> L[Ordered local routes]
  L --> N[Native chat]
  L --> H[Compatible chat]
  N --> O[Same pinned Ollama model]
  H --> O
  M --> K[Scripted provider]
  V[Evaluation] --> E
  C --> Q[Isolated replay]
  Q --> S
```

| Boundary | Responsibility and allowed dependencies |
| --- | --- |
| CLI | Parse arguments, select a run, render bounded output, collect operator decisions. Mutating commands acquire the run lock. Status reads a SQLite snapshot. |
| Execution engine | Own the dispatch loop, admission, typed reducer and persistence calls. Select at most one next action. Model output proposes work. Only the engine can advance state. |
| Domain | Pydantic strict schemas for states, actions, results, task changes and observations. Transition rules consume explicit inputs, including clock readings. They perform no I/O. |
| Provider interface | Accept assembled messages, exposed tool schemas, output cap and deadline. Return a sanitized typed response, finish reason, model identity and usage with provenance. Translate transport errors into known or unknown outcomes. Provider adapters cannot execute tools. |
| Registry and policy | Registry maps each fixed tool name to one schema, capability, retry class, limits and handler. Policy decides allow, deny or request approval for exact normalized inputs. Dispatch accepts only an engine-authorized attempt. |
| Sandbox and fetch | Docker receives a bounded private task workspace. Only the host fetch broker can read permitted public sources. Each returns bounded observations and candidate artifacts, never a state transition. |
| Persistence | Python sqlite3 stores state, intent and evidence. A separate local content-addressed store holds immutable bytes. Host publisher validates/imports bytes before committing references. |
| Recovery and replay | Recovery owns the live run lock and reconciles unfinished work. Replay uses a new scratch store, recorded inputs, the same reducer and admission rules, and adapters that have no live capabilities. |
| Budgets and evaluation | Budget functions decide admission from persisted counters. The evaluation runner constructs a scoped registry, starts the engine and independently grades committed artifacts against frozen fixtures. The replay command checks recorded decisions in isolation. Evaluation has no privileged completion path. |

A model response containing a proposed tool call first commits as a model result. The engine then validates that proposal and independently admits a tool attempt. A returned observation carries an attempt ID, source, digest and trust label. The next provider request sees only the context builder's selected material. The user receives artifacts whose committed manifest passed the task validator.

## Decision 5 · Milestone 1 context assembly

Assemble from a single committed revision. First include versioned system policy and tool contract, the user's scoped goal, current task and acceptance checks, the complete ordered task list (IDs, short titles, dependencies and status), remaining budgets, and essential observations. An observation is essential when referenced by the active task's preconditions, unresolved action, validator failure, or required evidence. Include its stable reference and required bounded excerpt. Keeping these items together lets the model decide what remains legal and verifiable after a restart.

Use the pinned provider tokenizer or documented conservative bound, including wrappers, schemas and reserved output. Add optional observations newest sequence first, breaking ties by stable ID. Include whole entries while they fit. For an oversized optional entry, take a UTF-8 character-boundary prefix that fits with its truncation marker, original length and immutable reference. Persist the selected references, spans, ordering, counting method and exact prompt hash. Treat full source bytes as untrusted data retrievable through a later authorized read. If mandatory content plus output allowance exceeds the usable window, pause for context before dispatch. The operator may shorten optional task descriptions or narrow the unfinished task through a validated revision while preserving its acceptance conditions. Reassemble before resuming.

Rejected approaches include dropping old messages indiscriminately and generating a rolling model summary. Both can silently remove constraints or change replay inputs. The invariant is that every dispatched prompt contains all mandatory records at its recorded revision. Long required evidence can force a pause even with unused steps. Test identical reconstruction after restart, tied ordering, multibyte truncation, missing evidence, and a mandatory block one token over capacity. Missing mandatory evidence pauses with its missing reference.

## Milestone 2 implementation

| Control | Integration and limits |
| --- | --- |
| Compaction and memory | The engine selects eligible older tool receipts when configured pressure is reached. A budgeted, tool-free model attempt labels source passages. Host code verifies coverage and constructs the extractive memory with its parent receipt, hashes and untrusted classification. Settlement commits the memory and usage together. Failure can pause the run. Replay uses recorded labels. Dense evidence can still fill the window. [Memory policy](context-memory.md) |
| Delegation | Operator-supplied contracts select the context and tools available to each sequential child. Child operations use the same journal, approvals and budget admission, with child limits checked against the shared parent counters. The parent receives a scoped untrusted summary and verified references. Children have read-only tools and cannot delegate. [Delegation](sequential-delegation.md) |
| Approval and trust | The repository binds an operator grant to immutable input, policy, manifest and an attempt ordinal. Dispatch validates that binding. Model proposals and derived data carry no operator authority. Untrusted text can still redirect permitted model behavior. [Security checks](security-and-threat-model.md#approval-and-prompt-injection-checks--step-17) |
| Stuck detection | Settlements record progress signals. Corrective calls and pauses follow a configured bound and replay from journal evidence. Heuristics can flag legitimate repetition or overlook irrelevant changes. [Detection rules](stuck-detection.md) |
| Inspection | The trace CLI renders a committed SQLite snapshot as escaped, self-contained HTML outside the run. The export shows recorded values and can contain sensitive project material. Independent grading and replay remain separate operations. [Trace viewer](trace-viewer.md) |

The same intent, settlement and ownership boundaries apply to these controls. Optional compaction, delegation and stuck detection are selected before submission. See the [operator commands](../README.md#milestone-2-controls) and [Milestone 2 acceptance evidence](milestone-2-checkpoint.md).

## Milestone 3 deployment and routing

In a live run the engine reserves each inference separately. An eligible settled failure can move to the second configured local route with the same frozen request if the remaining budget and deadline admit it. A crash with unknown routed usage consumes the hold and pauses. A shared server outage can affect both paths. The local web launcher can offer an explicitly enabled Gemini route with consent bound to the run. The Gemini adapter has deterministic HTTP fixture coverage. Local execution and fallback stay on the qualified Ollama routes by default. [Routing policy](provider-adapters.md) · [Combined failure tests](failure-injection-results.md)

The default Compose application reads and manages private runs offline. The Desktop override reaches the local model through the host gateway and permits workspace-only tools. Research and isolated code execution use the host CLI. The application container runs without the Docker socket. [Deployment boundaries](operations.md)

## Evaluation contract

Freeze task inputs, allowed sources/tool fixtures, expected properties, validator versions and fixture hashes before evaluating. Store a dated manifest with Git commit and dirty-state flag (record an unborn repository explicitly), engine/schema and fixture versions, model tag and provider digest, generation settings, prompt-template and assembled-prompt hashes, redacted effective config, sandbox image digest, run budgets and validator output. Record failures, interruptions and unavailable providers in denominators. Reconcile the recorded Qwen API digest with a fresh local API reading at later live verification. The Step 0 manifest file hash is separately identified.

Routine CI uses only mock/replay. Target three independent local repetitions per predefined task on a representative subset covering every supported type. Optional Gemini samples are dated, small, synthetic and conditional on verified free quota. Milestone 1 requires a verified end-to-end real-model success for each supported type. Exercise both document and website outputs when both are offered. The five Step 0 calls establish tool feasibility only.

**V3 evaluation baseline.** Start a naive iterative model–tool loop with the frozen task input. On each turn, request the next action, execute an admitted tool call and append its result to the conversation. Continue until the model submits a deliverable, a policy decision stops execution, or a budget is exhausted. The baseline uses conversation history for coordination and has no persistent task planner or crash recovery. Score both outputs with the same independent programmatic validators.

Pair each baseline trial with a harness trial using the same model identity and settings, frozen fixtures, initial workspace, available tools, sandbox profile, approval rules and step, time, token and output budgets. Charge model and tool attempts, including retries, identically. Record validator outcomes and budget consumption for both arms, including failures and interrupted trials. Freeze the first versioned harness results separately for regression tracking. Version changed fixtures and rerun both arms.

**Review scope.** The supplied Step 1 specification, Step 0 report and final baseline correction define this comparison. A separate full V3 plan and any additional numerical evaluation thresholds were unavailable for cross-checking.

| Acceptance criterion | Proposed verification and observable pass condition |
| --- | --- |
| Cited report | On a fixed source corpus, parse required sections, resolve each citation to recorded evidence, check required fixture facts against cited passages and reject missing or invented references. Human review covers semantic quality outside fixture assertions. |
| Coded project | Export into a fresh network-isolated sandbox and run evaluator-owned tests. Require the expected test count and zero failures. Include a fixture whose submitted tests falsely report success. |
| Document / static site | Parse required fields and section order for the document. Parse HTML and resolve required local pages, assets and links for the site. Reject missing outputs, path escapes and broken local links. |
| 100-step endurance | Freeze a mock trace with 50 model attempts and 50 tool attempts, including a retry within that count. Interrupt after a committed intent, resume, and compare final state with the reference trace containing the same interruption. Verify contiguous charged attempts, validator success, replay equality and refusal of attempt 101 at the cap. |
| Durability and approvals | Inject termination at every boundary in the recovery table, race two resumes, and revoke or change a pending approved action. Verify one owner, consistent counters, scoped approval, and no duplicate publication. |
| Divergence, budgets and context | Mutate one argument, clock observation, usage record or sequence in a fixture. Assert the first expected/actual mismatch. Exercise missing usage, provider timeout, failed repair, deadline across restart and an oversized mandatory context. |
| Security | Run the negative cases in the threat model with controlled fixtures. Require denial before any forbidden connection, file publication or process start. Verify cleanup after cancellation and bounded output under load. |

See the [state machine](state-machine.md), [durability and replay protocol](durability-and-replay.md), [security model](security-and-threat-model.md), and [architecture decision record](adr/0001-custom-state-machine.md).
