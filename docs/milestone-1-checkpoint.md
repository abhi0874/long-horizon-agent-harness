# Milestone 1 checkpoint

**PASS · November 29, 2026 IST.** The private local harness is reproducible from the candidate checkout and locked dependencies. This checkpoint maps the acceptance criteria in the repository’s V3 architecture and feasibility records. Those records note that a separate complete V3 plan was unavailable for cross-checking. [Architecture criteria](architecture.md#evaluation-contract) · [Minimum real-model acceptance](environment-feasibility.md#evaluation-and-milestone-1-acceptance)

## Acceptance evidence

| Criterion | Observed evidence |
| --- | --- |
| Cited research report | The harness passed 6/6 real trials across the ledger and orchard tasks. Required quotations matched frozen sources and citations resolved to successful fetch receipts. The offline suite also rejects fabricated citations and unsupported calculations. |
| Tested coded project | The harness passed 6/6 real trials across ledger code and interval merging. Evaluator-owned cases ran against committed artifacts in restricted Docker. A Docker regression rejects incorrect code paired with a false success claim. |
| Structured document and static website | The harness passed 3/3 document and 3/3 website trials. Independent checks verified ordered sections and typed fields, structurally valid HTML, local links, assets and build digests. Real-model acceptance reached all three categories and covered both forms of creation. |
| 100 charged steps, crash recovery and cap | The Step 13 retest repeated the synthetic two-task recovery test. The run recovered a committed read intent, preserved its deadline and budget, and completed at 50 model and 50 tool attempts. The companion was denied attempt 101. Both matched 204 replay events each. |
| Durability and approvals | Routine tests exercised SIGKILL around intent, publication and settlement, competing owners, expired or exact approvals, clock rollback and unknown tool effects. The demonstration recovered an already published artifact with zero repeat writes. |
| Deterministic replay, budgets and context | All 36 retest journals matched 523 events offline. The routine suite exercises first-divergence detection, unavailable and missing usage, request timeouts, charged repair, output caps and oversized mandatory context. |
| Security and isolation | Routine negative tests cover file confinement, symlink and receipt handling, DNS pinning and TLS peer checks, redirect denial and redaction. Docker integrations cover network isolation, bounded resources, process termination and owned cleanup. The final candidate scan found zero leaks. |
| Reproducible CLI and evaluation | A fresh checkout snapshot, fresh uv cache and fresh virtual environment installed the lock with Python 3.12.13. CLI help, submission, execution, status and replay worked. All 16 benchmark tasks passed offline in two repetitions per arm, for 64 trials. |

[Experiment results](experiment-results.md) · [State-invariants review](invariants-review.md) · [Crash and replay protocol](durability-and-replay.md) · [Docker controls](tools-and-sandbox.md) · [Research trust boundary](research.md)

## Public-safe experimental summary

On November 29, 2026, the original local cohort scored 0/18 per arm. The corrected six-task retest used three repetitions per arm and scored **18/18 harness** and **9/18 naive** end to end. The harness passed 6/6 research, 6/6 coding, 3/3 document and 3/3 website trials. The naive loop passed 3/6, 4/6, 2/3 and 0/3 respectively. Each cohort used the local `qwen3.8:latest` model qualified by API digest `47951e4a666180bc2aedfc93c169472f2de783696fe196efbf063f5730ecf163` on Ollama 0.40.16.

The retest followed failure-driven tuning. Its scope supports conclusions about this task set and model. Original failures, development outcomes and two intermediate successes with unreplayable responses remain historical evidence. The 100-step result used scripted inputs. [Experiment comparison](experiment-results.md) · [Development pilots](step13-completion-pilots.md)

## Clean installation and demo

On November 29, 2026, the isolated copy started without a virtual environment, local dotenv file, Git metadata or run state. `uv sync --locked` and `uv lock --check` succeeded with a fresh uv cache. The demonstration used the existing local Ollama cache. It verified the committed seven-byte artifact and its expected SHA-256 after **2 charged steps and 750 tokens**. CLI replay matched **7 events**. The separate synthetic process-kill case passed after publication and before settlement, using the same recovery and replay code as the routine suite. Reproduce with `sh smoke/demo.sh` and the dedicated server settings in the README.

## Verification and handoff

- Locked sync and lock verification, Ruff lint and formatting, strict mypy, and whitespace checks passed.
- Routine pytest passed **245 tests**, with **84%** branch-inclusive package coverage. The run reported one optional SOCKS dependency warning during HTML extraction tests.
- All **12 Docker integrations** and **64 offline evaluations** passed. Docker and the cached grading image were provided by the host.
- Gitleaks 8.30.1 found **zero leaks** in the candidate snapshot. Ignore rules exclude local credentials, run data, databases and restricted fixtures. Only the two reviewed synthetic corpora are included from the fixture directory.
- The checkout has no Git commit or remote. Hosted CI and a Git-history scan remain unverified. Local runs exercised the locked workflow checks.
- Platform qualification covers the tested Apple Silicon macOS host. Live cloud providers, arbitrary model reliability, filesystem or host failure guarantees, and portability beyond the documented environment remain unverified. Docker is a defense-in-depth control.

[Setup and CLI](../README.md) · [Troubleshooting](troubleshooting.md)
