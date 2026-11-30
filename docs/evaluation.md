# Evaluation benchmark

The benchmark contains 16 synthetic tasks. Each trial starts with a private, empty workspace and database. Run both arms offline with the cached sandbox image and local Docker daemon. The optional trial log must have a new filename in an existing private directory.

```sh
uv run --locked python -m long_horizon_agent_harness.evaluation.runner --mode mock --arm both --repetitions 2
```

Use `--tasks` followed by ordered task IDs to run a subset. The default runs every task once per arm. Standard output contains one JSON aggregate. A failed trial gives the command a nonzero exit status. Add `--trial-log .runs/step12-trials.jsonl` to flush the schedule and each start and finish as execution proceeds. An interrupted process can leave a start without a finish. Include that trial and unstarted slots when accounting for the schedule.

| Category | Task IDs | What the evaluator scores |
| --- | --- | --- |
| Research (5) | `ledger-report`, `branch-daily`, `lamp-yield`, `orchard-change`, `chair-shortfall` | Ordered Markdown sections, exact quotations, cited URLs and committed fetch receipts matched to a hash-pinned synthetic corpus. The four fieldnote tasks additionally require a computed measure. The orchard and chair tasks each require two sources. |
| Coding (5) | `ledger-code`, `shift-union`, `stock-alert`, `reading-streak`, `dispatch-queue` | Required source and README, Python compilation, then four hidden functional cases per module inside the restricted sandbox. Cases cover empty inputs and task-specific boundaries such as touching intervals, missing stock, duplicate days and priority ties. |
| Document (3) | `workshop-document`, `fleet-dispatch`, `event-capacity` | Parse committed JSON, verify title, section order, exact fields and typed values, including ordered stops, calculated capacity and boolean flags. Duplicate JSON keys fail. |
| Website (3) | `workshop-site`, `market-guide`, `trail-directory` | Parse HTML, resolve local navigation, fragments and assets, verify a local body-color stylesheet, and compare a clean sandbox build's file hashes. The market and trail sites also require page-specific body text and fragment links. |

Difficulty is an author estimate. Standard tasks cover one source, a small transformation or direct structured output. Intermediate tasks combine extraction with calculation, ordering or linked output. Advanced tasks require cross-source reconciliation, interval merging or three-page navigation. The historical pilot factory retains the four original public prompts, budgets and fixtures. The current benchmark ledger-report prompt states the existing level-two heading, quotation-list and bare-URL requirements. Its prompt hash distinguishes new trials from the original cohort. Historical outcomes remain available in the [Step 11 validation record](ollama-validation.md).

## Baseline and scoring

The naive arm makes successive model requests using chronological assistant proposals and bounded, explicitly untrusted tool observations. It evicts oldest exchanges first when history exceeds the context window. The full harness uses its task-state context and selected observations. Both arms receive the same public task, output paths, model, tools, policies, artifact digests and budget limits. Both use the same intent admission, accounting and settlement. The benchmark uses a single operator-owned submission task. The naive arm has no planner or resume entry point for experiments.

Only public instructions enter the model context. Frozen research tools serve scoped synthetic records locally. Model access to repository files, hidden cases, expected outputs and validator feedback is excluded by the evaluation registry. The scripted mock produces a predefined sequence of responses. Its success exercises the evaluation plumbing. Validation uses the committed artifacts independently of those scripts. A restricted grading container gets the submitted code and case arguments. The expected return values stay on the host.

After all required paths are committed, the current Ollama adapter requests a single structured review decision. Both arms can submit, pause, fail, or request a correction through a permitted tool. A premature submission receives the existing bounded repair when eligible. End-to-end success requires successful termination and independent acceptance. Mock fixtures must also be consumed completely. The report records artifact acceptance separately, so a budget-exhausted run can retain credit for a correct artifact while failing the primary outcome. Read failure reasons when artifacts could not be verified, including missing Docker. Finite coding cases, synthetic evidence and the supported HTML/CSS subset limit generalization. Static build checks do not measure browser rendering.

## Reproducibility

Each report records mode, arm, repetition, model identity, digest, prompt/policy/request hashes, fixture and specification hashes, validator version, effective budget, steps, reported and charged tokens, unknown usage count, termination reason, artifact digests, duration and per-arm counts. Mock identity and token usage are synthetic. A local generation must pass the adapter’s pinned model check. Local results with no recorded response have a null observed digest. The report records null Git identity on an unborn checkout. A fixed logical clock stabilizes timely mocks while elapsed-time admission still enforces the deadline. Duration includes independent validation. Alternate which arm runs first across tasks and repetitions.

On November 28, 2026, the original four-task mock suite passed twice. Its report, coding project, document and site used 5, 5, 3 and 7 charged steps. The paired local experiment has a separately frozen protocol and denominator. [Step 13 protocol](step13-protocol.md)

## Step 12 verification · November 29, 2026

Both arms passed all 16 tasks twice, for 64 offline mock successes. All 32 task/arm pairs matched on every per-trial field except duration and repetition number. The 64 completed JSONL entries matched the aggregate results. The private outputs are `.runs/step12-mock.json` and `.runs/step12-trials.jsonl`. Git reported an unborn checkout and a null commit.

The locked checks passed with 229 routine tests, 84% branch-inclusive package coverage and 12 Docker integrations. Negative cases included absent receipts, fabricated citations, contradictory calculations, wrong code, invalid syntax, missing content and false completion. A separate test retained artifact credit for an exhausted run in both arms. Canary tests covered the aggregate and incremental log. Gitleaks scanned 69 candidate files and reported zero leaks. Step 11 real-model acceptance remains one of three categories.

## Final experiment record

| Question | Observed end-to-end result | Interpretation |
| --- | --- | --- |
| Harness versus naive iterative loop | Original cohort 0/18 per arm. After failure-driven tuning and separate pilots, the retest yielded 18/18 harness and 9/18 naive. | Six selected tasks on one local model. The original failures and two unreplayable development successes remain in the record. [Cohorts](experiment-results.md) |
| Compaction on versus off | Both arms passed 9/9. Comparable memory-bearing requests shrank 5.8%, while total reported tokens rose 23.2%. | No observed completion advantage on the three selected tasks. [Ablation](context-ablation-results.md) |
| Local Ollama transport | Native and compatible each passed 9/9. Both charged 45 steps. Reported tokens were 31,555 and 31,527 respectively. | One server, one model, three tasks. Duration includes grading. [Measurements](provider-evaluation-results.md) |
