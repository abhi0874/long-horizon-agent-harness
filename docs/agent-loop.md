# Running an artifact task locally

The Step 7 loop accepts tasks whose completion can be checked against an operator-supplied workspace path and SHA-256. The primary task remains required throughout the run. A matching hash triggers a read of the durable blob, then the tool receipt, budget settlement, manifest publication and task success commit together. Final validation rereads every required artifact from the committed manifest. This validator checks exact bytes. The independent benchmark validators also grade source evidence, coding behavior, document structure and static site assets. [Evaluation](evaluation.md)

## CLI

Use a private directory on a local filesystem with trusted ancestors. Start the cached model's dedicated local server in a separate terminal with the tested context setting. Submission records the required model digest offline. After admission, the adapter checks the cached tag and digest at its fixed loopback endpoint. The tag check and generation share the request deadline. The commands assume the existing model cache and a fresh run directory.

```sh
OLLAMA_HOST=127.0.0.1:11439 OLLAMA_CONTEXT_LENGTH=8192 OLLAMA_NUM_PARALLEL=1 OLLAMA_NO_CLOUD=1 ollama serve
```

```sh
export HARNESS_PROVIDER=ollama HARNESS_MAX_STEPS=6 HARNESS_MAX_TOKENS=20000
export HARNESS_MAX_OUTPUT_TOKENS=256 HARNESS_TIMEOUT_S=60 HARNESS_TIME_LIMIT_S=180
mkdir -p .runs
uv run harness submit .runs/proof 'Write ORBIT-7 into proof.txt with no newline.' proof.txt d8982cb287e5106dab981c09e681d9d58febce97d5e8eea812c857c1f78f6887
uv run harness execute .runs/proof
uv run harness status .runs/proof
```

Submission enables only `write_file` by default. Repeated `--allow TOOL` options specify the complete allowlist. Use `--require-approval write_file` at submission to review publication. Arbitrary Python and shell execution always require exact approval and use the existing isolated Docker registry. Host-side fetch requires an operator-supplied `--fetch-prefix`. Model-proposed plan changes may add deliverables listed at submission with `--subtask path=sha256`. Each active task may write only its authorized deliverable.

Status reports the reason, counters, tasks, committed artifacts and any pending operation, arguments and approval ID. Review that exact operation before granting it.

```sh
uv run harness approve .runs/proof APPROVAL_ID
uv run harness deny .runs/proof APPROVAL_ID
uv run harness cancel .runs/proof
```

Approval consumption occurs inside intent reservation. Granting continues that specific pending action in the same owner session. Denial cancels. Ctrl-C cancels an active executor and conservatively closes outstanding work. A second mutating CLI returns busy while the stable run-file flock is held. Inspection uses a read-only SQLite transaction. Execution accepts only a ready run. Use `harness resume DIRECTORY` for an interrupted run and `harness replay DIRECTORY` to check its recorded decisions offline. Unresolved effects remain paused for inspection or cancellation. The Python engine also accepts the existing scripted mock and an injected clock. Routine CI uses the offline path.

## One decision cycle

1. Select the current active task from the authoritative list. Assemble a versioned policy, permitted tool schemas, original goal, task list and criteria, subtask scope, remaining budgets and committed artifact digests. Attach bounded tool observations newest first with their source, attempt ID, trust label, character span and truncation status. Repair instructions and essential evidence must fit. A context failure records a durable pause before provider admission.
2. Commit the operation and attempt, charge a step and reserve tokens. Store the hash of the assembled provider contract, selected observation spans, output cap, window, deadline and counting method. Dispatch only after admission. The versioned protocol accepts one native tool call or one strict JSON decision for a plan revision, completion check, pause or failure. The local adapter uses temperature zero, bounded nonstreaming responses and a wall timeout. [Ollama compatibility API](https://docs.ollama.com/api/openai-compatibility)
3. Settle the model response before any proposed tool can run. A validated full-list plan revision commits with its model receipt. Existing acceptance conditions, completed tasks, dependency and membership constraints remain protected. Invalid schemas may receive one corrective request when retries are enabled. Permission denials stop the run. A transient provider retry reuses the frozen request and operation with a new charged attempt. Tool errors with uncertain effects pause for reconciliation.
4. Validate the proposed tool independently against the allowlist, active target, registry schema, approval policy and manifest. Reserve its own intent and charge its step. Observations enter later prompts as untrusted data. A model's completion declaration goes through the same artifact validator. Known failure, cancellation, exhausted budgets and unresolved outcomes retain their durable reasons and evidence.

The local context admission estimate counts serialized UTF-8 bytes, 1,024 units for rendering overhead and the requested output allowance. This is a conservative assembly heuristic. For real admission the engine separately reserves the *entire dedicated 8,192-token input window plus the output cap*. This bound relies on the operator owning the local server, using the specified window and keeping its model configuration stable. The smoke server reported a resident context length of 8,192. The byte estimate alone does not certify arbitrary model templates. A complete usage report replaces the hold. Partial or absent usage consumes at least the full hold. Reported reservation breaches stop further admission. An output-cap violation suppresses dispatch of the proposal. Wall-clock deadlines include time spent awaiting approval, and a live monotonic countdown guards the owner session. An elapsed deadline suppresses late publication. Transport timeouts can leave remote work uncertain.

## Local smoke evidence, 2026-11-28

The cached model was `qwen3.8:latest`. The local tags API reported digest `47951e4a666180bc2aedfc93c169472f2de783696fe196efbf063f5730ecf163`. This matches the Step 0 API reading. The earlier on-disk manifest byte hash used a different measurement. The test used 6 maximum steps, 20,000 tokens, a 256-token output cap, 60 seconds per request and a 180-second run deadline.

| Attempt | Sanitized result | Usage or verification |
| --- | --- | --- |
| 1 · model | Empty text, finish reason `tool_calls`, one `write_file` call with `{"path":"proof.txt","text":"ORBIT-7","expected":null}` | 8,448 reserved, 698 input and 52 output reported |
| 2 · tool | `ok`, published `proof.txt` as seven bytes of plain text | Verified SHA-256 `d8982cb287e5106dab981c09e681d9d58febce97d5e8eea812c857c1f78f6887` |

The verified run ended `succeeded` with 2 charged steps, 750 tokens and zero held. Its private receipts and blob remain under `.runs/step7-verified/`. An earlier run under `.runs/step7-smoke/` wrote the right bytes, repeated the write twice and exhausted six steps and 3,153 reported tokens before declaring completion. This prompted validation during tool settlement. The separate opt-in smoke test reproduced the successful call and independently checked the committed bytes. No model download or cloud inference was used.

```sh
uv run pytest -q                    # offline routine suite
uv run pytest -q integration/       # local Docker only
uv run pytest -q -s smoke/test_ollama.py
```

One successful artifact task establishes this integration path. The smoke test covered one real-model task. Step 9 tests recovery and replay separately using synthetic inputs.
