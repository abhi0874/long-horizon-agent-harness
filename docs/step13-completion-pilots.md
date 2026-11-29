# Step 13 completion pilots · November 29, 2026 IST

**Ready for a benchmark retest.** On the qualified implementation, all ten local development runs submitted explicitly, passed their independent artifact validators and replayed offline. That includes two harness successes per required category, a naive-loop success per category and one additional harness coding diagnostic. The 36-trial comparison remains a separate, failed cohort. [Original experiment](experiment-results.md)

## What failed in the original trials

The audit joined each model and tool attempt to its operation in all 36 archived SQLite stores. Run status, reason, step count and journal endpoint matched the recorded results. No trace contained a valid completion decision. No trial terminated for context, token, time or approval limits. There were no approval records. All 186 files in the original evidence directory matched their initial hashes after the pilots.

| Observed failure | Trials | Trace evidence |
| --- | ---: | --- |
| Repeated actions, missing submission, step exhaustion | 6 | Harness ledger reports and workshop documents revisited published paths and used all 24 steps. All six artifacts passed independent scoring. |
| Invalid terminal response, repair exhausted | 6 | Naive reports and documents attempted decisions in arrays or other invalid forms. Three document artifacts passed. The three reports failed Findings syntax. |
| Multiple native calls, repair exhausted | 18 | Both arms on ledger-code, workshop-site and orchard-change proposed batches where a single admitted call was required. Required artifacts were missing. |
| Malformed provider response, repair exhausted | 6 | Both shift-union arms had two normalized adapter errors each. The original records omit wire details. The twelve unknown-usage attempts were charged conservatively. |

The engine correctly withheld success from the nine validator-correct outputs. The scored submission instructions omitted single-call cardinality, and the naive correction preceded the rejected turn in conversation history. The initial pilots exercised both existing post-cohort fixes on the real model. In the naive report pilot, the quotation and source were correct and the run submitted, but introductory prose in Findings violated the scorer's quotation-only rule. The benchmark ledger prompt now publishes that formatting contract. Its historical version, hidden expectations and scoring code remain available unchanged.

## Corrective iterations

All local pilots used the cached `qwen3.8:latest` with API digest `47951e4a666180bc2aedfc93c169472f2de783696fe196efbf063f5730ecf163`, resident context 8,192, temperature zero, 512 output tokens, 24 steps, 48,000 tokens, 60 seconds per request and 180 seconds per run. Both arms used the same public assignment, allowed tools, frozen inputs, isolated stores and external validators. The model received no validator feedback or hidden test cases.

| Private report stem | End-to-end | End-to-end plus replay | Observation |
| --- | ---: | ---: | --- |
| `current` | 5/6 | 5/6 | The post-cohort harness passed all three categories. The naive report failed the formatting rule. |
| `clarified` | 8/12 | 8/12 | Both naive reports passed. Both harness reports were correct but exhausted their steps. A harness coding run paused with an uncertain outcome; a naive coding run failed tool policy with redacted output. |
| `review` | 5/6 | 4/6 | Structured submission review passed all three harness tasks. The naive document run tried to submit before publishing its file. |
| `final` (bounded repair iteration) | 6/6 | 5/6 | A premature declaration could use the existing charged repair. A second premature declaration fails. One successful naive coding trace stopped during replay. |
| `qualified` | 6/6 | 6/6 | Both arms passed all three tasks. Naive coding recovered from a rejected response whose usage and disposition replayed. |
| `confirmation` | 3/3 | 3/3 | Fresh harness runs repeated the research, coding and document successes in 7, 5 and 3 steps respectively. |
| `shift` | 1/1 | 1/1 | A focused diagnostic passed the hidden interval tests in 5 steps. The wire had two singleton tool calls with JSON-object arguments followed by a stop decision. The historical malformed replies could not be reproduced or reconstructed. |

Once every required path is committed, both drivers request one structured review decision. The model can submit, pause, fail or request one correction using an allowed tool. A correction follows ordinary schema validation, permissions, intent reservation and settlement. A declaration with missing paths is eligible for bounded repair. A committed path alone never supplies a completion decision.

Two intermediate naive coding successes (one each in `review` and `final`) had a redacted, indispensable response before their successful repair. Their original traces cannot replay, and neither counts toward qualification. The corrected evaluation boundary rejects sensitive model output before parsing or dispatch and records its normalized disposition and usage. Rejected decision text can consume one charged repair. Rejected tool actions fail closed. Injected canaries cover both paths. Offline replay reconstructs the naive conversation builder from the model intent's recorded history descriptor and checks the recomputed hashes and event order.

## Qualification and evidence

The last three reports cover three research, four coding and three document successes. All ten have explicit stop decisions and digest-verified final state, with 142 replayed journal events across them. Replay disabled sockets, model generation, real tool dispatch, publication and Docker execution. The qualified candidate-tree hash before documentation was `a887c7f5b9c047f60477c925f4f2e5de2f0cb0ee0cd95a2b5caf372835a2b5d8`; the checkout has no Git commit.

Private files are under `.runs/step13-fix/`. Each report has its scheduled JSONL records and a directory of per-trial journals and blobs. `original-audit.json` contains the 36 classifications, `replay-*.json` contains replay receipts or limitations, and `shift-wire.jsonl` contains response structure only. The narrower pilot selection and small repetition counts support retesting. Website performance and the comparative success rate require a new, separately labeled benchmark cohort.

Locked sync and lockfile validation, Ruff lint and format, strict mypy and Git whitespace checks passed. Routine pytest passed 245 tests at 84% branch-inclusive package coverage. All 12 Docker integrations and 64 offline mock trials passed. Gitleaks 8.30.1 found zero leaks in the candidate files or exported pilot evidence. The private qualification summary is `.runs/step13-fix/qualification.json`.
