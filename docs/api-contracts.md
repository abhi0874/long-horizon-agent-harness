# Horizon · REST and event contracts

All routes below are relative to `/api/v1`. These are the frozen Step 30 wire contracts. Step 31 implements the backend. JSON uses strict Pydantic input types, rejects unknown fields, duplicate keys, floats for integers, oversize payloads and ambient provider settings from browsers. The [generated OpenAPI](openapi-v1.json) describes the implemented API. Client generation belongs to the frontend step. Authentication applies to all routes except the one-time session exchange. Every mutation, including inspection jobs, requires the current CSRF proof and exact Origin. [Session protocol](ui-security.md)

The optional Gemini extension adds `gemini_model` to capabilities. A null value means the launcher offers Ollama only. When the launcher advertises Gemini, a run can select `provider: "gemini"` with that model, `gemini_consent: true` and no fallback order. Admission requires the stored Gemini model to match the launcher’s selection. A launcher with Gemini disabled rejects new cloud runs and cannot dispatch their inference. Settings defaults still select Ollama. The key stays in the backend configuration. Historical Gemini runs without this consent remain inspect-only. [Gemini setup](frontend.md#run-with-gemini)

## Types

```text
Id = V3 state.Id                 Hash = lowercase SHA-256, 64 hex digits
RunKey = opaque catalog handle   N = nonnegative integer
Us = decimal string             Rev = nonnegative safe JSON integer
Page<T> = {items:T[], next:string|null, revision:Rev|null}
Target = {path:V3 relative artifact path, sha256:Hash}
Policy = {allow:ToolName[], require_approval:ToolName[], fetch_prefix:string[],
          delegations:V3.Delegation[0..16]}
LocalConfig = {provider:"ollama", model:"qwen3.8:latest",
  fallback_order:null|"native,compatible"|"compatible,native",
  max_steps:int, max_tokens:int, max_output_tokens:int, time_limit_s:int,
  timeout_s:int, max_retries:int, compaction_percent:int|null,
  stuck_threshold:int|null, stuck_recoveries:int}
Create = {request_id:UUID, goal:V3.Text, target:Target, subtasks:Target[],
          policy:Policy, config:LocalConfig}
BudgetView = {charged_steps:N, charged_tokens:N, held_tokens:N,
  reported_input:N|null, reported_output:N|null, unknown_usage_attempts:N,
  max_steps:N, max_tokens:N, observed_us:Us, deadline_us:Us}
RunView = {key:RunKey, id:Id, goal:string, revision:Rev, status:V3.RunStatus,
  phase:V3.Phase, reason:string|null, created_us:Us, elapsed_us:Us|null,
  manifest:Hash, config:LocalConfig|null, budget:BudgetView,
  selectable_actions:Action[], owner:"web"|"unknown", inspect_only:bool}
Action = "execute"|"cancel"|"resume"|"approve"|"deny"
Event = {run:RunKey, seq:Rev, at_us:Us, kind:string, group:string,
  summary:string, task:Id|null, attempt:Id|null, truncated:bool}
ApprovalView = {id:Hash, operation_id:Hash, task_id:Id, ordinal:N,
  arguments:SafeFields, tool:ToolName, manifest:Hash, policy_version:Id,
  status:V3.Approval.status, requested_us:Us, binding:Hash, decidable:bool}
ArtifactView = {id:opaque, path:string, digest:Hash, size:N, media_type:string,
  manifest:Hash, validation:"digest_verified"|"recorded_pass"|"recorded_fail"|"unknown"}
Command = {expected_revision:Rev}
Decision = Command & {binding:Hash, decision:"approve"|"deny"}
Ack = {run:RunKey, accepted_revision:Rev, action:Action, state:"accepted"}
Problem = {code:string, message:string, request_id:UUID, fields?:{field:string,code:string}[]}
```

Use explicit projections even for V3 domain types. Map microsecond timestamps and counts beyond JavaScript's safe integer range losslessly (large legacy counters use decimal strings in BudgetView, documented union with N). Null means unavailable, zero means measured zero. SafeFields is a per-tool allowlisted argument object with redacted untrusted values. Return the V3 task fields id, description, dependencies, status, evidence and verified_manifest; decode only recognized acceptance schemas. ToolName is a key of the installed registry filtered by launch policy. Strict DTOs intersect V3 field constraints with published operator ceilings. Enforce nonempty unique targets, 1–32 total, at most 16 fetch prefixes; validate every path via workspace.parts, scope via Research and every delegation via state.Delegation. Approval tools must be allowed. Enforce child read-only scope and shared budgets. Configuration maps to RunConfig with its cross-field checks. A missing fallback order selects the default compatible Ollama route. Reject endpoints, credential fields, cloud models and arbitrary validators. The operator supplies expected hashes. CLI environment defaults resolve once in the service and are validated before use. Copy the complete defaults from settings, apply operator choices and submit the complete config, including nullable policies. [Backend setup and example](web-backend.md)

## Operations

R requires the launch-bound cookie and an Authorization bearer held in page memory. Use authenticated fetch for downloads and streams. W adds Origin, CSRF, JSON body and validated launch capabilities. Run-specific endpoints below use `R0 = /runs/{key}`. Lists accept bounded opaque cursors and limits (default 25, max 100). A page of a run collection carries its source revision; reject continuation across changed revisions and restart the collection. Scope cursors to resource, filters, sort and session. For cross-run history use a short-lived immutable catalog result, stable key tie-breaker and null revision.

| Method and route | Access and input | Success |
| --- | --- | --- |
| POST /session | One-time launch ticket | 200 session cookie and {bearer:string,csrf:string,expires_us:Us} |
| GET /session; DELETE /session | R; W logout | 200 {expires_us:Us}; 204 and close streams |
| GET /capabilities | R | 200 {tools:ToolName[], default_config:LocalConfig, ceilings:map<string,N>, routes:string[], approval_required:ToolName[], restrictions:string[]} |
| POST /runs | W Create, explicit validated settings | 201 RunView and Location, 200 for identical retried creation, 409 for changed request identity |
| GET /runs | R q (goal/ID, max 128), status, route, created range, sort (created, duration, steps), asc/desc, cursor | 200 Page<RunView>; null duration sorts last |
| GET /overview | R period=day/week/month in UTC | 200 {as_of_us:Us, total:N, succeeded:N, terminal:N, running:N, charged_tokens:N, bins:{start_us:Us,starts:N}[], excluded:N}; same creation window throughout |
| GET R0; GET R0/budget | R | 200 RunView; 200 {revision:Rev,budget:BudgetView} |
| POST R0/execute, /resume, /cancel | W Command, under owner or via bound active worker | 202 Ack for accepted background work; 200 committed RunView for synchronous cancellation |
| GET R0/approvals; POST R0/approvals/{id}/decision | R page; W Decision | 200 Page<ApprovalView>; 202 Ack for continuation, 200 RunView for settled denial |
| GET R0/tasks | R page | 200 Page<TaskView> in persisted task order |
| GET R0/attempts | R page, optional kind, task | 200 Page<{id,operation_id,ordinal,step,kind,name,status,reserved,input_tokens?,output_tokens?,started_us,ended_us?,route?,result_summary?}> from settled or intent records |
| GET R0/events; GET R0/events/{seq} | R page after sequence; R exact sequence | 200 Page<Event> in ascending sequence; 200 {event:Event,details:SafeFields} |
| GET R0/stream | R SSE with after or Last-Event-ID | 200 text/event-stream, one selected run |
| GET R0/memories | R page; optional task, label | 200 Page<{origin_step,trust,task,source_step,parent,receipt_hash,tool,passages:[{field,label,text,copies}],citations:string[],retrieved_at:datetime|null,source_hash:Digest|null,artifacts:ArtifactRef[]}> |
| GET R0/delegations | R page | 200 Page<{name,objective,permitted_tools,allocated_steps,allocated_tokens,charged_steps?,charged_tokens?,state,summary?,artifacts:ArtifactRef[],source_seq?}>; derive activity from contract and transfer records |
| GET R0/artifacts | R page | 200 Page<ArtifactView> from committed manifest |
| GET R0/artifacts/{id}; GET R0/artifacts/{id}/download | R, manifest and digest binding | 200 {artifact:ArtifactView,format:text/markdown/code/html/binary,excerpt:string or null,truncated:bool}; verified bytes as attachment |
| POST R0/replay | W Command, bounded offline job at expected revision | 202 {job:opaque,revision:Rev}; poll GET /jobs/{job} (R) for {state:queued/running/matched/diverged/error,revision:Rev,events:N or null,first_seq:Rev or null,diagnostic:string or null} |
| POST R0/trace | W Command | 200 text/html as attachment rendered from the requested snapshot; UI collects the response as a download |
| GET /health | R, fixed probes only | 200 {observed_us:Us, storage:Health, docker:Health, ollama:Health, model:string or null,digest:Hash or null}; Health=available/unavailable/unchecked |
| GET /settings; PATCH /settings | R; W {expected_generation:N,defaults:LocalConfig} | 200 {generation:N,defaults:LocalConfig,restrictions:string[]}; atomically replace private validated defaults for future runs |

TaskView is the allowlisted V3 Task projection described above. On attempt rows, kind, name and route are bounded strings, status is V3.Outcome, all counts are N and times use Us. Replay divergence details use the existing first-mismatch sequence and hash prefixes when available. Never parse an arbitrary error string into HTML. A provider selection in capabilities is a closed enum, and settings returns only an operator-default config projected through LocalConfig. Active run budgets are immutable from HTTP.

ArtifactRef carries run-scoped path and digest. Optional observations return null when absent. Legacy config outside the web allowlist is inspect-only; project safe model/route labels as available. Scope inspection jobs to a session, cap at two per operator and evict completed jobs after ten minutes. Restart loses ephemeral job state; repeat offline verification at an explicitly selected revision. Serve binary and HTML downloads with attachment disposition, bounded size and a safe basename. [Preview boundary](ui-security.md)

## Example sequence and conflict handling

A submitted task can request `write_file` for `proof.txt` with digest `d8982cb287e5106dab981c09e681d9d58febce97d5e8eea812c857c1f78f6887`, and require approval for that tool. Select Execute with the displayed revision. When the engine pauses, GET approvals returns the exact normalized arguments, manifest, policy and ordinal. The server computes binding from the run ID, approval and operation IDs, canonical arguments, manifest, ordinal and policy. Refuse approval if the entire security-relevant proposal cannot be safely displayed. On decision rederive under the same owner, compare revision and binding, and pass only the stored approval ID to the existing grant or denial path. A mismatched grant returns 409 with no dispatch.

For running cancellation, the supervisor checks run identity and revision on receipt, acknowledges only a live worker's IPC receipt and defers application until the next settled boundary. A changed owner, terminal state or expired deadline wins. Bind the pending request to the current worker generation. A settled in-flight attempt may advance the revision before cancellation is applied. The client refreshes after interruption or any ambiguous HTTP result and never retries a mutation automatically. No-op transport acknowledgements create no journal events. All mutations reject 401 expired session, 403 origin/authority, 404 unknown handle, 409 busy/stale/invalid transition, 413 size, 422 validation, 429 worker/stream cap or 503 unavailable as applicable. Only safe reads may retry with bounded backoff. Supply Retry-After for overload. Unknown server errors return sanitized 500 Problem.

## SSE and resynchronization

Read R0 and remember revision r, then connect with after=r. The server returns committed journal rows with seq greater than r, including commits between snapshot and connection. Each frame has id equal to decimal seq, event type commit and data equal to Event. The last-event header overrides the initial query on reconnection. Ignore duplicate seq, require contiguous progression per run. Unknown kinds use a generic redacted envelope and still advance the cursor. Heartbeats every 15 seconds are comments without IDs. Close snapshots between batches. Bound each payload to 8 KiB, each batch to 64 rows, each session to two streams and the local server to eight. Set a five-second socket write deadline; disconnect a slow consumer. When cursor is invalid, ahead, refers to a replaced store or is more than 1,024 events behind, send a reset control frame without ID and close. Client closes the fetch stream, fetches a new snapshot and opens a new stream. On auth expiry close and require a new launcher exchange. Fetch paged history independently for older events. Counters are replaced from a versioned snapshot, never incremented by counting frames.
