# Sequential delegation

An operator can attach named subtask contracts to a new run. The parent sees the objective and a `delegate(name)` control action. It chooses when to start each subtask. A successful handoff suspends parent generation until the child returns. Each contract can run once. A child has no delegation action. Runs without contracts keep the Milestone 1 prompt and replay format.

Pass one `--delegation FILE` option per JSON contract to `harness submit`. Python callers can set `Metadata.delegations`. This example lets the child analyze an explicitly supplied observation.

```json
{
  "name": "inspect",
  "objective": "Return the observed station code.",
  "context_inputs": ["Synthetic station reading records ORBIT-7."],
  "permitted_tools": [],
  "urls": [],
  "artifacts": {},
  "max_steps": 3,
  "max_tokens": 15000,
  "summary_format": "summary-artifacts-v1"
}
```

Child prompts contain their objective, selected untrusted inputs, current allocation, scoped observations and applicable repair guidance. The parent task list, unrelated artifacts, other agents' conversations and unrelated compacted memory stay outside that prompt. With compaction enabled, the same source-bound classifier operates on the active child's receipts. The parent receives a validated untrusted return such as `{"summary":"ORBIT-7","artifacts":{}}`, tagged with the handoff and producing attempt. The private operator journal retains underlying evidence.

**Permissions.** The child may have zero tools, or a subset of the parent's `read_file` and `fetch_url` permissions. Declare selected committed files as path-to-SHA-256 pairs. Digests must match at handoff and at read admission. Returned artifact references must match selected pairs. A child fetch requires an exact selected URL and passes the host broker's checks. Child fetches reject redirects and use a cache scoped to the handoff. Parent-required approvals still bind exact attempts under the child's scope. The child cannot write files, launch processes or edit the parent plan.

**Accounting and recovery.** The parent model settlement records the handoff, contract hash and opening budget counters. Each child operation carries that handoff's scope. One owner and one open intent serialize execution. Child usage is the difference in the parent counters over that interval. Model generation, tool calls, retries and compaction each require a new parent admission. The child must also have enough steps and tokens for the reservation. Unknown usage consumes the full hold. The parent deadline includes approvals and downtime. The handoff and return are internal state changes included in the producing model receipt. A valid return and its usage commit atomically.

A child allocation refusal pauses the run. Malformed summaries consume bounded repair attempts. Permanent provider failures and prohibited tools can terminate the parent. A crash preserves the opening counters and settled receipts. Recovery reuses a committed return and applies normal charged retry rules to unsettled calls. Replay consumes the same receipts, clocks and scoped inputs in an isolated store.

**Local evidence, November 29, 2026.** The local `qwen3.8:latest` smoke verified a child-only station reading, a structured return, exact parent artifact bytes and the sum of provider usage. The run charged four steps and 1,957 tokens, including one child step and 222 child tokens. Offline replay matched 11 commits. Reproduce with the qualified loopback server running and a fresh private path:

```sh
mkdir -p .runs
uv run --locked python smoke/delegation.py .runs/delegation-example
```

Routine tests cover two successive children, scoped reads and fetches, approvals, repair and compaction limits, synthetic credential exclusion and process termination after handoff, child admission and return. Summary content remains a model claim. Independent artifact validation belongs to the parent or evaluator.
