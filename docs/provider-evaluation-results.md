# Local provider-path evaluation · November 30, 2026

Both Ollama paths completed 9/9 tasks. All 18 runs explicitly submitted independently correct artifacts. Each adapter took 27 model attempts and 18 tool attempts. Every model response reported usage, and neither adapter produced a malformed response or a late or invalid model receipt.

| Task | Native passes | Compatible passes | Native / compatible charged steps | Native / compatible reported tokens | Native / compatible median trial seconds |
| --- | ---: | ---: | ---: | ---: | ---: |
| Ledger research report | 3/3 | 3/3 | 21 / 21 | 16,056 / 16,056 | 7.165 / 7.250 |
| Ledger coding project | 3/3 | 3/3 | 15 / 15 | 10,108 / 10,080 | 10.342 / 9.940 |
| Workshop handoff document | 3/3 | 3/3 | 9 / 9 | 5,391 / 5,391 | 2.992 / 2.882 |
| All trials | **9/9** | **9/9** | **45 / 45** | **31,555 / 31,527** | **7.165 / 7.250** |

The native path reported 29,372 input and 2,183 output tokens. The compatible path reported 29,379 input and 2,148 output tokens. All 28 net additional native tokens came from coding. In repetition one, native received seven fewer reported input tokens. In repetition three, it produced 35 more output tokens. Those two paired READMEs differed in content hash. All paired Python implementations, research reports and structured documents matched byte for byte. Both coding versions passed the same hidden functional checks.

Total trial time was 68.850 seconds native and 65.713 seconds compatible. Duration includes engine execution, storage and grading. Pair order alternated, but the trials shared a warmed server and its caches. The 85-millisecond difference in overall median duration cannot establish a transport speed advantage. Three tasks on one server and model give limited evidence about reliability elsewhere.

## Conditions and evidence

The frozen cohort used Ollama 0.40.16 and cached `qwen3.8:latest` at digest `47951e4a666180bc2aedfc93c169472f2de783696fe196efbf063f5730ecf163`. Native used `/api/chat` and compatible used `/v1/chat/completions`. Both received the same public tasks, frozen sources, tool permissions, validator versions, 8,192-token context and per-run budgets. Thinking was disabled through each protocol's own setting. Fallback was disabled. All 18 scheduled starts have one grade each. Provider expenditure was **$0**. [Frozen protocol](provider-evaluation-protocol.md)

The checkout included uncommitted work atop `44648a2e40aa106602c49eb076cca1867afe8d35`. The experiment-input hash was `e001d7c2bc2438ce8eb6b38dd6a9ee7942e5a6f0336c5d004e87de26d1dd8b09` before and after collection. The machine-readable record includes individual file hashes, trial order, artifact hashes, validation outcomes, termination reasons, reported usage, duration and replay counts. [Per-trial results and freeze manifest](provider-evaluation-results.json)

With Ollama stopped, the archive check regraded the committed artifacts against the frozen citations, hidden functional cases and document rules. It reconciled every attempt with the persisted budget and verified zero outstanding reservations. Offline replay matched all 252 events and final states with model calls, sockets and tool dispatch blocked. To repeat with the dedicated server and cached Docker image described in the README, use fresh output paths:

```sh
uv run --locked python smoke/provider_evaluation.py .runs/provider-comparison
uv run --locked python smoke/analyze_provider_evaluation.py .runs/provider-comparison .runs/provider-comparison/results.json
```

The publication archive contains revisions to `cli.py`, `config.py` and `ollama.py` made after the Step 26 freeze. Each file’s current SHA-256 differs from its entry in the original experimental manifest. The manifest and trial results still describe the implementation used for the recorded cohort. [Container packaging and current CLI behavior](operations.md)

## Separate compatibility and regression checks

The 12 native Gemini HTTP fixture cases passed, covering structured decisions, tool calls, reported and missing usage, errors, deadlines, credential isolation and offline replay. Gemini live compatibility and performance remain unverified. Local regression checks passed with 370 routine tests, 85% coverage, 13 Docker integrations, 64 offline mock evaluations and 58 historical replays comprising 977 events.
