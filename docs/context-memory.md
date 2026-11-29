# Context compaction and persistent memory

Set `HARNESS_COMPACTION_PERCENT=75` before submitting a new run to start considering compaction at 75% of its usable context window. Values from 1 through 100 are valid. The run freezes the setting in its public configuration. Leaving it unset retains the Milestone 1 context policy and historical replay hashes. The naive evaluation baseline retains its chat-history policy.

## Admission and retention

At each action turn, the engine compares the threshold with the larger of two measurements. The first is the serialized request's UTF-8 byte length plus 1,024 framing units and the reserved output. The second is the preceding action model's reported input tokens plus the next output allowance, when available. The local provider uses the qualified 8,192-token server window. An engine session can select a smaller usable window. The estimate limits request size independently of the trigger. The dedicated Ollama server must use the documented context settings.

The active request always includes policy, original goal, task list, acceptance conditions, completion evidence, budgets, manifest and artifact digests. The latest tool receipt stays verbatim. Older receipts are considered oldest first. The engine admits a tool-free classification request only when even the largest valid replacement would shrink the action request at the same snapshot. It rechecks pressure after each settlement. If essential material or the classification request cannot fit the window, execution pauses before dispatch.

Each memory entry is an extractive summary. The host preserves exact text passages, their order and consecutive repetition counts. The model labels them as evidence, decisions, completed work, unresolved work or errors. The host checks complete ordered coverage and constructs the summary from the committed receipt. Labels are advisory. Search hits, citations, original source hashes and fetch-log references, process errors, execution status and artifact references remain structured data. The full original receipt stays available. Neither action nor summary text can change the operator's allowlist or approve a tool.

## SQLite, restart and replay

A `compact` operation is a model attempt. Admission commits its frozen request, source fingerprint, step charge, token reservation and deadline. The validated `memory_v1` object lives inside the successful attempt's SQLite result. Its `origin_step` identifies the summarizer. Its source identifies the parent tool attempt, tool step, task, receipt digest, anchors and classified passages. Trust is fixed to `untrusted`. `Repository.memories()` returns entries in step order. `Memory.markdown()` renders a private, indented JSON literal for inspection. The engine passes structured memory in the user-data message.

A single settlement commits the response, validated memory, usage charge and journal evidence. A failed or late summary leaves the prior observation active. Malformed or sensitive output pauses the run with a sanitized reason. Step, token or run-deadline exhaustion retains its ordinary terminal status. Unknown usage consumes the full hold. After interruption the existing recovery path can retry the frozen request only under its original deadline, retry policy and a new reservation. An already committed summary is reused. Offline replay consumes recorded labels or sanitized failures and rebuilds the same memory from recorded tool results.

This policy favors checkable facts over free-form paraphrase. Dense, distinct passages and citation lists can fill the window. Each classification handles up to 128 passages. If an older record is ineligible it stays verbatim. Original receipts and summary evidence also consume local disk space. The registry and approval checks enforce authority independently of trust labels. A model can still misinterpret an observation.

## Reproduce the local smoke test

Start the dedicated loopback Ollama server using the README settings. From the checkout choose a fresh private directory under the ignored `.runs` directory.

```sh
mkdir -p .runs
uv run --locked python smoke/compaction.py .runs/compaction-example
```

The test uses two synthetic, frozen source pages and the cached model. It verifies the committed artifact bytes, citation, source hash, repetition count and isolated replay. The printed same-snapshot byte counts compare the complete serialized action request with and without memory while holding budgets, deadlines and tool schemas constant. Provider usage is available only for dispatched requests. The estimates include framing and output reservation.

## Local evidence · November 29, 2026

The final smoke used local `qwen3.8:latest`, API digest `47951e4a666180bc2aedfc93c169472f2de783696fe196efbf063f5730ecf163`, with a loaded 8,192-token context. Both the development and final runs completed in 7 charged steps and 4,556 tokens each. Each replay matched all 17 commits offline.

| Final run measurement | Observed result |
| --- | --- |
| Complete next action request, identical state, time and schemas | 5,170 UTF-8 bytes with raw receipts, 3,750 with validated memory. The reduction was 1,420 bytes (27.5%). |
| Provider usage | The summary cost 917 input and 9 output tokens. The action preceding the second fetch used 1,346 input tokens. The subsequent action with both readings used 1,334. Those action prompts contain different evidence. |
| Evidence and outcome | Memory retained the station name ORBIT, repeated monitoring line with its count, source URL, content hash and parent fetch reference. The latest raw reading supplied the count 7. The independent byte check verified `ORBIT:7`. |
| Process failures | Three SIGKILL cases covered committed admission, interrupted settlement and committed settlement. SQLite reopened consistently. Recovery charged unknown work and reused committed memory. Each recovered run replayed with ordinary tool dispatch and sockets disabled. |
| Compatibility | All 36 historical Milestone 1 retest journals replayed with compaction disabled, matching 523 events. The routine suite also covers its synthetic 100-step recovery case. |

The deliberately repetitive station record makes compression measurable on a small deterministic fixture. This smoke establishes feasibility for this input. The subsequent paired benchmark covers three existing tasks and reports the cost of summarization separately. [Step 20 ablation](context-ablation-results.md)
