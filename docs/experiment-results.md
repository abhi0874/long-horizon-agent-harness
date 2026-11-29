# Step 13 experiment results · November 29, 2026 IST

**Historical initial cohort verdict: FAIL.** All 36 scheduled local trials finished and were independently scored. Neither arm submitted an accepted deliverable. At the close of this cohort, Milestone 1 had real-model acceptance in **1/3 categories** from the earlier structured-document success. The final retest below subsequently verified all three categories. [Historical evidence](ollama-validation.md)

## Paired local results

Each cell gives **artifact-correct / end-to-end successes** out of three independent trials. All 18 task/repetition pairs tied on end-to-end outcome.

| Task | Harness | Naive loop | Recorded termination |
| --- | ---: | ---: | --- |
| Ledger report | 3 / 0 | 0 / 0 | Harness reached 24 steps. Baseline exhausted repair. |
| Ledger code | 0 / 0 | 0 / 0 | Both exhausted repair before publishing the required files. |
| Workshop document | 3 / 0 | 3 / 0 | Harness reached 24 steps. Baseline exhausted repair. |
| Workshop site | 0 / 0 | 0 / 0 | Both exhausted repair before publication. |
| Orchard change | 0 / 0 | 0 / 0 | Both exhausted repair before publication. |
| Shift union | 0 / 0 | 0 / 0 | Adapter reported malformed responses in both arms. Both exhausted repair. |
| **Totals** | **6 / 0** | **3 / 0** | **6 step-limit and 30 repair-limit terminations** |

| All 18 trials per arm | Steps | Reported input / output tokens | Charged tokens | Cumulative seconds including grading |
| --- | ---: | ---: | ---: | ---: |
| Harness | 168 | 160,914 / 17,123 | 230,261 | 580.318 |
| Naive loop | 54 | 35,611 / 3,706 | 91,541 | 185.073 |

Each arm had six model attempts without usage and charged the full 8,704-token reservation for each. The three extra correct harness artifacts were ledger reports. The small fixed subset, repeated model, shared execution policy and early stops limit generalization. Shorter runs often reflect rejection before tool dispatch.

## Failure evidence and corrections

* **Research.** Both Step 11 ledger traces published level-one section headings and bulleted source listings. The public task omitted those formatting details. Before freezing, both arms received the same Markdown guidance and explicit submission instructions. The original public task, fixtures and validators stayed fixed. The three scored harness reports met every artifact check. The baseline’s first report included a matching quotation and citation, but also a prose introduction in Findings. The scorer requires each nonempty Findings line to be a cited quotation. Its generic citation failure can therefore reflect formatting alone.
* **Submission.** In each historical coding run the model wrote both files by step four, then requested six more writes to the Python file. The scored revision gave both arms the list of missing paths and an explicit completion cue after publication. Correct harness reports and documents still reached the cap. The baseline emitted array-wrapped or otherwise invalid decisions. Existence of the files never generated automatic success.
* **Tool-call cardinality.** The shared submission prompt omitted the existing one-call-per-response instruction. Both arms proposed batches on multi-file or multi-source tasks. The engine rejected them before dispatch. Naive repair requests also placed the correction ahead of the rejected assistant turn. After the cohort closed, the working tree restored explicit cardinality and moved baseline repair guidance after the offending message. A regression exercises a rejected batch followed by an admitted single call in both arms. This revision has offline evidence only. The original scored policy remains available for historical harness replay.
* **Malformed responses.** All twelve shift-union model attempts returned the adapter’s normalized malformed-response error. The sanitized traces establish the classification and conservative charge. The underlying wire-format defect cannot be identified from those records.

## Freeze and evidence

No Git commit existed. The scored source-tree SHA-256 was `f3a440e0a8d21198c4c3625d292f9208bd9c73807e635f0033417b5db7e8de15`. Before the first trial, the runner's inputs and 69 candidate files were archived. The hash covers a canonical JSON map of relative filenames to content hashes. All 69 matched again after trial 36. There were zero development generations. Both arms used Ollama 0.40.16, `qwen3.8:latest`, API digest `47951e4a666180bc2aedfc93c169472f2de783696fe196efbf063f5730ecf163`, temperature zero and a resident context of 8,192 tokens. The fixed budgets were 24 steps, 48,000 tokens, 512 output tokens, 60 seconds per request and 180 seconds per trial. The scheduled arm ordering, fresh workspaces, frozen fetches, restricted Docker grading and three repetitions followed the [protocol](step13-protocol.md).

Private records under `.runs/step13/` include `freeze.json`, `source.tar.gz`, `local.json`, `trials.jsonl`, `trace-summary.json` and all 36 databases and blob directories in `traces/`. The aggregate and incremental records matched the schedule. Each result’s prompt hashes, usage, steps, termination, final state hash and published blob digests were reconciled against its journal or database. Per-trial model, settings, fixture hashes, duration and validator reasons are in `local.json`.

## Endurance and offline checks

The scripted run committed a two-task plan, published the first artifact and repeatedly read it. Execution was interrupted after admission at step 51. Reopening preserved the completed prerequisite, active successor, budget and deadline. A safe read retry used step 52. The final artifact completed the second task at step 100. The run used **50 model and 50 tool attempts**, 350 charged tokens and zero outstanding reservations. Its 204 events replayed offline and an independent repeat matched its final state hash. A companion tape left work outstanding at the cap and was refused attempt 101. Both runs and their hashes are recorded in `endurance.json`. This tests persistence and accounting over many steps with a synthetic provider.

On the scored revision, routine pytest passed **232 tests**, with **84%** coverage, and **12 Docker integrations** passed. The first complete mock cohort during local inference scored 31/32 harness and 32/32 baseline. One dispatch-queue Docker functional check failed. The evidence does not identify the cause. An isolated repeat on the identical frozen revision passed 32/32 per arm. Both reports are preserved as `mock.json` and `mock-frozen-isolated.json`.

After the prompt correction, **233 routine tests**, **12 Docker integrations** and **32/32 mock trials per arm** passed, with **84%** coverage. Locked sync, lockfile, Ruff lint/format, strict mypy and whitespace checks passed. The 18 scored harness journals and six Step 11 journals replayed offline across 550 events. The separate final mock report is `mock-followup.json`.

Gitleaks 8.30.1 found no leaks among the repository candidates. A separate scan of the private reports, logical database dumps and blobs flagged two generic-key matches in `freeze.json`. Both values were verified independently as digests: the secret-scanning workflow file’s SHA-256 and the model API digest. The evidence scan exited 1. The original manifest and scanner rules were preserved. Neither tested canary appeared in the exported evidence.

## Final benchmark retest · November 29, 2026 IST

**PASS.** All 36 scheduled trials ran and received independent artifact scores. Retest acceptance was 3/3 categories. The original cohort above scored 0/18 in each arm. The retest followed failure-driven tuning on the same task family. Selected pilots guided changes to the public ledger-report format, submission review, bounded repair and safe rejection recording. The 36 original trials and all development pilots, including the two successful pilots with unreplayable redacted inputs, remain separate historical records. [Development evidence](step13-completion-pilots.md)

The checkout had no Git commit. The frozen source-tree SHA-256 was `37bd0053a908353b2a60afe892314951f4561a7c25bcb312cefd09c629a568b1`. The archive contains 71 candidate files. Their individual hashes and the hashes of 543 original and development evidence files matched after the retest. The archived manifest records prompt, fixture, implementation and validator identities. Both arms used Ollama 0.40.16, `qwen3.8:latest`, digest `47951e4a666180bc2aedfc93c169472f2de783696fe196efbf063f5730ecf163` and verified resident context of 8,192 tokens. Temperatures, ordering, tool policies and budgets followed the original protocol. Each trial had up to 24 steps, 48,000 charged tokens, 512 output tokens, 60 seconds per request and 180 seconds overall.

### Local outcomes

Cells show end-to-end successes and validator-correct artifacts out of three trials.

| Task | Harness success / artifact | Naive success / artifact |
| --- | ---: | ---: |
| ledger-report | 3 / 3 | 3 / 3 |
| ledger-code | 3 / 3 | 2 / 2 |
| workshop-document | 3 / 3 | 2 / 2 |
| workshop-site | 3 / 3 | 0 / 0 |
| orchard-change | 3 / 3 | 0 / 0 |
| shift-union | 3 / 3 | 2 / 2 |
| **Overall (18 per arm)** | **18 / 18** | **9 / 9** |

Both arms passed 9 pairs and both failed 0. The harness alone passed 9 and the naive loop alone passed 0. The small, fixed retest supports a comparison on these tasks.

| Arm | Steps | Reported input / output tokens | Charged tokens | Unknown-usage attempts | Median duration |
| --- | ---: | ---: | ---: | ---: | ---: |
| harness | 102 | 70,226 / 5,394 | 75,620 | 0 | 13.220 s |
| naive | 92 | 68,877 / 9,425 | 78,302 | 0 | 15.105 s |

### Failure and replay evidence

* workshop-site, naive, 1 trial(s). engine failed: invalid proposal; repair exhausted. missing or unexpected committed artifact paths. Model response counts for each trial were stop (3), tool_calls (2).
* orchard-change, naive, 3 trial(s). engine failed: invalid proposal; repair exhausted. missing or unexpected committed artifact paths. Model response counts for each trial were stop (2), tool_calls (2).
* ledger-code, naive, 1 trial(s). engine failed: redacted_action. missing or unexpected committed artifact paths. Model response counts for each trial were redacted_action (1), redacted_decision (1), tool_calls (1).
* workshop-site, naive, 2 trial(s). engine failed: invalid proposal; repair exhausted. missing or unexpected committed artifact paths. Model response counts for each trial were stop (2), tool_calls (2).
* workshop-document, naive, 1 trial(s). engine failed: model reported task failure. missing or unexpected committed artifact paths. Model response counts for each trial were stop (1).
* shift-union, naive, 1 trial(s). engine failed: invalid proposal; repair exhausted. missing or unexpected committed artifact paths. Model response counts for each trial were length (2).

Offline replay matched 36/36 trial journals and 523 events. It disabled sockets, live inference, real tool dispatch, publication and Docker execution. Replay verifies recorded state transitions and digest-checked artifacts. Independent validator scores come from the original grading pass.

### Endurance and verification

The synthetic recovery run completed at 100 charged steps with 50 model attempts, 50 tool attempts, 350 charged tokens and zero remaining holds. It recovered after the committed step-51 read intent and retried at step 52. Its offline replay matched 204 events. The companion run exhausted its budget at 100 attempts and refused attempt 101. Its replay also matched 204 events.

Locked sync and lockfile verification, Ruff lint and format, strict mypy and Git whitespace checks passed. Routine pytest passed 245 tests with 84% branch-inclusive coverage. Twelve Docker integrations passed. The separate offline evaluation passed 64/64 trials. Gitleaks results are recorded in the retest verification record.

The private retest directory is `.runs/step13-retest/`. It contains `freeze.json`, `source.tar.gz`, `local.json`, `trials.jsonl`, per-trial databases and blobs, `mock.json` and `results.json`. The latter joins each trial’s score, timing and accounting to its replay receipt and includes the endurance outcomes.

Gitleaks 8.30.1 reported zero candidate findings. The private evidence export had one generic-key match. Its value independently matched the SHA-256 of the secret-scanning workflow file. The scanner configuration and original evidence were preserved.
