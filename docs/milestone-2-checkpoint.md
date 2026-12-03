# Milestone 2 checkpoint

**PASS · November 30, 2026 IST.** The acceptance map follows the supplied Step 15–21 criteria and the repository’s accepted architecture. The repository records that a separate complete V3 plan was unavailable for cross-checking. [Architecture](architecture.md) · [Milestone 1 checkpoint](milestone-1-checkpoint.md)

## Acceptance evidence

| Criterion | Verified evidence | Remaining limitation |
| --- | --- | --- |
| Bounded compaction and persistent, provenance-aware memory | `tests/test_memory.py` checks repeated compaction, retention, untrusted labels, malformed results, budget limits, SIGKILL recovery and replay. `tests/test_context_endurance.py` recovers the third classification, verifies six cited readings and replays 44 commits. The fresh Ollama demo reduced a comparable action request from 5,170 to 3,750 bytes. | Dense essential context can still force a pause. The classifier consumes budget. |
| Sequential, scoped delegation | `tests/test_delegation.py` covers sequential children, context and tool isolation, approval, budgets including child compaction, return validation and crash recovery. The fresh Ollama run verified the child return, exact final artifact and parent/child accounting, then matched 11 events offline. | Children have read-only permissions and execute one at a time. Returned text is an untrusted claim. |
| Approval lifecycle and injection mitigation | `tests/test_approval_security.py` and `tests/test_engine.py` exercise exact arguments, stale grants, retry ordinals, expiry, denial, cancellation and reopened decisions. Scripted hostile page, memory and child-return cases failed to grant authority. Canary checks cover persistence and replay. [Adversarial outcomes](security-and-threat-model.md#approval-and-prompt-injection-checks--step-17) | Injection can still influence permitted actions, distort outputs or mislead the operator. Redaction depends on configured credentials and recognized fields. |
| Bounded stuck detection | `tests/test_stuck.py` covers cycles, redundant writes, legitimate progress, shared allocation, interrupted recovery and replay. The retained Step 18 Ollama smoke spent one corrective attempt and paused at ten charged steps. Its 23 events replayed again. [Local evidence](stuck-detection.md#local-smoke--november-29-2026) | Legitimate repetition can trigger a pause. Irrelevant changes can appear productive. |
| Read-only offline trace export | `tests/test_trace.py` checks chronological events, budgets, incomplete historical records, HTML escaping and secret canaries. Both fresh exports reproduced byte-for-byte and matched recorded event counts and budgets without changing the database, journal or blobs. Step 19 tested filtering and responsive rendering in offline Chromium. [Trace verification](trace-viewer.md) | Exports can expose private project content or unknown secrets. Independent validation and replay are separate checks. |
| Controlled comparison and extended recovery | Step 20 recorded 18 frozen local trials, 9/9 successes per configuration, with 21 verified memories. All 18 journals replayed again for 398 matched events, and the regenerated measurement report matched the published JSON exactly. The separately scripted endurance run finished after actual termination and recovery. [Protocol](context-ablation-protocol.md) · [Results](context-ablation-results.md) | Three short tasks on one local model establish no completion advantage. |
| Milestone 1 compatibility | All 36 Milestone 1 retest journals and four later historical journals matched 579 events offline. All 16 existing tasks passed twice per arm for 64 offline grades. Routine regressions covered the 100-attempt recovery and cap, ownership, exact approvals, unknown effects and artifact reconciliation. All 12 restricted Docker integrations passed. [Milestone 1 experiment record](experiment-results.md) | Replay requires supported historical policy, intact evidence and artifact blobs. The historical corpus used here excludes development runs previously documented as unreplayable. |

## Reproduce the local demonstration

Start the dedicated loopback server using the [README settings](../README.md#run-the-cli-locally). The cached model is `qwen3.8:latest`, API digest `47951e4a666180bc2aedfc93c169472f2de783696fe196efbf063f5730ecf163`. From the checkout, run:

```sh
(
  set -e
  umask 077
  mkdir -p .runs
  demo="$(mktemp -d .runs/milestone2-demo.XXXXXX)"
  uv run --locked python smoke/compaction.py "$demo/compaction"
  uv run --locked python smoke/delegation.py "$demo/delegation"
  uv run --locked harness trace "$demo/compaction" "$demo/compaction.html"
  uv run --locked harness trace "$demo/delegation" "$demo/delegation.html"
  printf '%s\n' "$demo"
)
```

| Fresh run | Verified outcome | Charged steps | Charged tokens | Replay and trace events |
| --- | --- | ---: | ---: | ---: |
| Compaction | Exact `ORBIT:7` artifact, retained source text and fetch provenance. Classification used 917 input and 9 output tokens. | 7 | 4,556 | 17 |
| Delegation | Exact `ORBIT-7` artifact and structured child return. The child used one step and 222 tokens within the parent total. | 4 | 1,957 | 11 |

Keep the generated reports private. The checkpoint evidence is under ignored `.runs/step21/`.

## What the experiments support

The Step 20 ablation found equal completion and artifact correctness at 9/9 per configuration, with zero context exhaustions. The 21 memory-bearing action requests were 5.8% smaller against the same snapshots with raw receipts. Summary calls used 23,399 reported tokens, raising total token use from 62,892 to 77,507 (23.2%). The three short tasks establish no completion advantage. These measurements cover one model and threshold, and the shipped policies differ in receipt ordering and representation. The original Milestone 1 failure cohort and later tuned retest remain separately documented. [Compaction results](context-ablation-results.md) · [Historical results](experiment-results.md)

## Final checks

Locked installation and lockfile verification, Ruff, strict mypy across source, tests and smoke drivers, and Git whitespace checks passed. Routine pytest passed 310 tests at 85% branch-inclusive coverage, with one optional urllib3 SOCKS dependency warning. Docker passed 12 integrations and offline evaluation passed 64 trials. Gitleaks 8.30.1 found zero leaks in the repository candidate scan. The checkout has no commit or remote. Hosted CI and Git-history scanning remain unverified. Platform claims cover the tested Apple Silicon macOS environment.
