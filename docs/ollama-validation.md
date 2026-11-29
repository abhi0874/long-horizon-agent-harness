# Local Ollama validation · November 28–29, 2026 IST

The qualified adapter handled real native tool calls, charged usage and replayed six recorded runs offline. The structured document met end-to-end acceptance twice. Research and coding still need an independently validated run that also reaches engine success.

## Startup and identity

Port 11439 refused a loopback connection before startup. A dedicated Ollama 0.40.16 process ran on `127.0.0.1:11439` with cloud disabled, one parallel request and an 8,192-token context. The existing 18,174,721,847-byte `qwen3.8:latest` entry appeared in `/api/tags`; `/api/show` advertised completion, vision, tools and thinking. The resident-model list was initially empty. After generation, `/api/ps` reported this model with context length 8,192. The validation exercised text and tool calling. The dedicated process was stopped after the live checks.

The API digest was **47951e4a666180bc2aedfc93c169472f2de783696fe196efbf063f5730ecf163**. Step 0's second hash, **b3f6f186092bf21a84c443c0e8c5069a8e4accb2b6b7a7b20baf9180d0ff0f11**, matched the 252,084-byte file at `models/manifests/registry.ollama.ai/library/qwen3.8/latest` in the Ollama cache. Layer 1210 (zero-based) in that file references a 251,763-byte manifest blob. Hashing that blob produced the exact API digest. Both readings therefore describe identifiable local objects. Each admitted generation checks the tag against the pinned API digest.

## Real category attempts

Both passes used the same frozen public prompts, scoped tool schemas and independent validators. Research used the pinned local source corpus. Coding validation ran four hidden functional cases inside the restricted Docker sandbox. The model received the public prompt, output paths, policy and observations. Validator code, expected answers, hidden cases and mock responses stayed outside its context.

Limits per task were 16 steps, 24,000 tokens, 512 output tokens per request, a 60-second request deadline and 180 seconds overall. Temperature was zero. The first pass used the incoming adapter. The second verified the parser and timeout corrections below. Duration includes engine execution and independent validation, measured before replay. All category generations reported both token counts.

| Pass | Task | Steps | Input / output tokens | Charged | Seconds | Engine and independent validator | Replay events |
| --- | --- | ---: | ---: | ---: | ---: | --- | ---: |
| Initial | Research report | 16 | 14,491 / 1,005 | 15,496 | 50.423 | Step limit. Section validation failed. | 35 |
| Initial | Coding project | 16 | 14,492 / 1,399 | 15,891 | 48.523 | Step limit. README and four functional cases passed. | 35 |
| Initial | Structured document | 3 | 1,771 / 157 | 1,928 | 4.098 | Succeeded. Document schema, order, types and values passed. | 10 |
| Reviewed | Research report | 16 | 14,491 / 1,005 | 15,496 | 37.394 | Step limit. Section validation failed. | 35 |
| Reviewed | Coding project | 16 | 14,564 / 1,648 | 16,212 | 50.973 | Step limit. README and four functional cases passed. | 35 |
| Reviewed | Structured document | 3 | 1,771 / 157 | 1,928 | 3.954 | Succeeded. Document validation passed. | 10 |

Research fetched the frozen source and published a report. Its heading levels failed the existing section parser, which returned before quotation scoring. The public prompt names the sections but leaves heading level unspecified. Coding repeatedly wrote files and exhausted its steps before submitting. Neither outcome counts toward real-model acceptance. The corrected runner returned exit 1 for the cohort. All SQLite journals, committed blobs, per-attempt reservations, usage and validator results remain under the private, Git-ignored `.runs/step11-validation/` and `.runs/step11-reviewed/` directories.

Each replay opened the source database read-only, reconstructed state in a fresh temporary store and matched the event sequence and final hash. The runner disabled socket creation, Ollama generation and live tool dispatch during replay. This checks decisions under recorded observations. Separate real generations can differ, as the coding token counts show.

## Budget and failure evidence

| Local budget check | Measured outcome |
| --- | --- |
| Admission below reservation | An 8,703-token budget could not fund the 8,704-token hold. Zero steps, tokens or HTTP requests. |
| Mandatory context | A deliberately reduced 128-unit assembly window paused on a mandatory estimate of 3,487. Zero dispatches. The live server retained its 8,192-token context. |
| One output token | Ollama returned finish reason `length`, 694 input tokens and one output token. The engine charged 695 and terminated with repair exhausted. |
| One-second request timeout | The adapter reached the completion endpoint and timed out. One step, 8,704 charged, zero remaining hold, no artifact publication. |
| Missing usage, fault injected | A real tool-call response reported 694 input and 503 output tokens. Removing only its usage field at the transport boundary produced an 8,704-token charge and null persisted counts. The one-step cap prevented tool dispatch. |

Assembly counts serialized UTF-8 bytes plus framing and output allowance. This is a conservative estimate. Real admission reserves the entire qualified input window plus the output cap. Timely complete provider counts settle the hold, including reported cached input. Token counts are provider observations. Client deadlines bound waiting and publication; remote cancellation and computation after timeout remain unverified.

Offline transport fixtures exercised connection refusal, read and HTTP timeouts, rate limits, missing model, invalid JSON, malformed assistant fields, unsupported finish reasons, truncated output, verbose content, the 128-KiB transport cap, missing usage and reported zero. They ran through the real adapter, engine and repository. Each transient retry consumed a fresh charged step and reservation. Synthetic canaries were checked in outgoing URLs, headers and bodies, normalized errors, debug logs, original database files, journals and isolated replay files including WAL/SHM when present.

**Corrections.** HTTP 408/504 now use the shared timeout classification. Previously they could consume an unavailable-provider retry. The response parser handles null tool lists, validates assistant roles and call types, and rejects malformed falsy content and non-list call containers. Malformed responses follow the bounded repair path.

## Reproduction

Use the existing locked environment and cached image. Start the dedicated server as documented in the [local command guide](agent-loop.md), adding `OLLAMA_NUM_PARALLEL=1`. Use a fresh private output directory for each cohort.

```sh
uv run --locked python smoke/validate_ollama.py .runs/step11-new
uv run --locked pytest -q -s smoke/test_ollama_limits.py
```

Routine pytest collects only `tests/`. Both live commands are opt-in. The category runner exits unsuccessfully when any task misses engine or validator acceptance.

**Final local checks.** Locked dependency sync and lockfile verification, Ruff lint and formatting, strict mypy, and Git whitespace checks passed. All 217 routine tests passed with 84% branch-inclusive package coverage. All 11 Docker integrations, four offline mock evaluations and five opt-in local budget checks passed. Gitleaks 8.30.1 found no leaks across 64 candidate files. These counts exclude the six independently scored real category attempts above.
