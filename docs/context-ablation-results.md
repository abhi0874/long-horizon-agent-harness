# Context compaction ablation · November 30, 2026 IST

**Both settings completed 9/9 local trials with independently correct artifacts.** At the frozen 55% threshold, compaction reduced the size of action requests carrying memory. Producing those summaries cost more tokens than the action calls saved. Neither arm exhausted its context, step, time or token budget.

## Local Ollama results

Three fresh runs per task per setting. All 18 terminated with `Submitted committed artifacts`. The report validator checked calculations, quotations and fetch-backed URLs. The site validator checked the committed pages, local links, assets and restricted build. The Step 15 smoke and all scripted runs are excluded from these totals. [Frozen protocol](context-ablation-protocol.md) · [Per-trial measurements](context-ablation-results.json)

| Task | End-to-end off / on | Correct artifacts off / on | Charged steps off / on | Reported tokens off / on |
| --- | --- | --- | ---: | ---: |
| Orchard change | 3 / 3 | 3 / 3 | 21 / 27 | 16,671 / 22,485 |
| Chair shortfall | 3 / 3 | 3 / 3 | 25 / 27 | 20,631 / 22,275 |
| Trail directory | 3 / 3 | 3 / 3 | 27 / 36 | 25,590 / 32,747 |

| All nine runs per setting | Disabled | Enabled |
| --- | ---: | ---: |
| Action calls / summary calls | 41 / 0 | 39 / 21 |
| Serialized action request bytes | 199,182 | 174,642 |
| Serialized summary request bytes | 0 | 87,279 |
| All request bytes | 199,182 | 261,921 |
| Provider input / output tokens | 59,833 / 3,059 | 74,412 / 3,095 |
| Charged tokens / steps | 62,892 / 73 | 77,507 / 90 |
| Unknown-usage attempts / context exhaustions | 0 / 0 | 0 / 0 |
| Total duration including grading | 140.785 s | 167.459 s |
| Median trial duration including grading | 14.031 s | 15.360 s |
| Offline replay events matched | 182 | 216 |

**Byte savings.** Across the 21 action requests carrying memory, restoring the raw parent receipts at the same snapshot gave 112,734 UTF-8 bytes. The dispatched versions used 106,248 bytes, a 6,486-byte reduction (5.8%). The reconstruction kept the task, clock, tools, ordering and budgets fixed. Across whole arms, action traffic fell 12.3%, while total request bytes rose 31.5% after including the classifiers. These are serialized harness requests. The tokenizer and the adapter's HTTP body use different representations.

**Token and time cost.** Classification used 23,291 input and 108 output tokens over 21 steps and 49.724 seconds of recorded attempt time. Action calls used 8,784 fewer tokens with compaction. Net usage increased by 14,615 tokens (23.2%). Two disabled chair runs fetched the first source twice. Each enabled chair run fetched each source once. Different action histories contribute to the arm totals. Nine enabled runs classified a prior receipt immediately before a successful final review. This incurred a cost on tasks that also succeeded without summarization. The experiment cannot establish which individual calls were dispensable.

**Retention.** All 12 stored research memories reconstructed the exact corresponding frozen page text. Their URLs, source hashes and fetch references matched the committed parent receipts. All nine site memories retained the publication metadata, and the referenced blob sizes and hashes verified. The checker compared the memory objects in the subsequent action requests with their persisted versions. All carried the untrusted classification. No tested evidence loss or malformed summary was observed. The comparisons establish retention of these facts, independent of the model's interpretation of them.

## Separate scripted endurance test

A deterministic six-source task compressed five older observations. The worker was killed during its third classification, after two memories and a new intent had committed. Reopening preserved both memories and the outstanding reservation. Recovery charged the unknown attempt its full 3,878-token hold, retried under a new reservation, and finished in 20 steps with 3,962 synthetic charged tokens and zero outstanding. The final action reconstructed all six readings and their URLs from active context. The exact artifact, all five source passages including repetition counts, parent receipts, content hashes and trust labels verified. The last request used 5,887 bytes; expanding the five memories at that snapshot yielded 8,959 bytes. All 44 events replayed with sockets and tool dispatch disabled. Early test setup runs encountered a strict timestamp type error and workspace-permission error before the interruption scenario ran. Both setup errors were corrected in the test fixture. [Scripted measurements](context-ablation-synthetic.json)

## Freeze, reproduction and limits

The cohort used Ollama 0.40.16, local `qwen3.8:latest`, API digest `47951e4a666180bc2aedfc93c169472f2de783696fe196efbf063f5730ecf163`, temperature zero and a verified 8,192-token resident window. The checkout had no Git commit. SHA-256 of the canonical 33-file input manifest was `d4136010eb57a1929a2b9b2b51e195daa6ddd3a0b2d354330acb433d17bd265f`. The manifest matched before and after all 18 trials. Matched settings, task identities, prompt and fixture hashes, validator versions and image references were checked across all repetitions. Private journals, grades, start records and the full freeze manifest are under `.runs/step20/cohort/`.

To reproduce, start the qualified local server and Docker as described in the README. From the checkout, use fresh paths for the private cohort and scored output.

```sh
uv run --locked python smoke/context_ablation.py .runs/step20-repeat
uv run --locked python smoke/analyze_context_ablation.py .runs/step20-repeat .runs/step20-repeat.json
uv run --locked pytest -q tests/test_context_endurance.py
```

The comparison covers three short tasks on one model with one threshold. Disabled and enabled policies also differ in receipt order and representation, and the local model can cache prompts. Perfect artifact scores in both arms leave no observed success advantage. The larger byte reduction on the repetitive synthetic input does not establish a benefit for long real-model tasks.

## Local verification

Locked installation and lockfile checks, Ruff lint and format, strict mypy, and Git whitespace checks passed. The routine suite passed 310 tests at 85% branch-inclusive package coverage. The optional urllib3 SOCKS dependency warning remained. All 12 Docker integrations, 64 offline mock evaluations and 40 historical journal replays (579 events) passed separately. Gitleaks 8.30.1 reported zero findings across 96 repository candidates. The checks ran locally.
