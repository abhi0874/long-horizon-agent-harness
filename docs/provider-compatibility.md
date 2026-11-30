# Provider compatibility · November 30, 2026 IST

## Step 23 smoke evidence

| Endpoint and model | Evidence | Outcome | Input / output tokens | Steps / replay events |
| --- | --- | --- | ---: | ---: |
| Native Ollama `/api/chat`, `qwen3.8:latest` | Live on loopback, native protocol smoke driver | Verified tool call, artifact and JSON completion | 1,503 / 57 | 3 / 10 |
| Ollama `/v1/chat/completions`, same cached tag | Live on loopback, Step 22 compatible adapter | Verified tool call, artifact and JSON completion | 1,499 / 351 | 3 / 10 |
| Gemini `generateContent`, `gemini-3.1-flash-lite` candidate | Documentation and mocked Gemini contract using synthetic model ID | Live account access and interoperability unverified | — | — |
| OpenRouter, `openrouter/free` | Documentation only | Upstream capability and availability depend on route. The harness endpoint allowlist excludes OpenRouter. | — | — |

Both local runs used Ollama 0.40.16, API digest `47951e4a666180bc2aedfc93c169472f2de783696fe196efbf063f5730ecf163`, fresh private stores, identical prompts, a write-only allowlist, and the same admission and submission policy. Each made two model calls and one tool call, committed exactly `ORBIT-7` to proof.txt and submitted it. Total charges matched reported usage (1,560 native and 1,850 compatible), with zero outstanding reservations. Both journals replayed with sockets and tool dispatch disabled. These are single feasibility observations. Native inference used the native format schema and disabled thinking. The compatible run used its adapter defaults. The token counts do not measure relative efficiency.

The default Ollama CLI driver retains its qualified OpenAI-compatible transport. The Step 23 native measurement used a synthetic verification driver. Both local protocols now have execution and evaluation support. The compatible model-name validator now admits Ollama tags containing a colon. The native Gemini model-path restriction is unchanged. To repeat, start the dedicated server described in the README and run each command with a fresh directory.

```sh
uv run --locked python smoke/provider_compatibility.py .runs/native-example native
uv run --locked python smoke/provider_compatibility.py .runs/compatible-example compatible
```

## Free cloud assessment

Google lists standard input and output as free for Gemini 3.1 Flash-Lite on eligible free-tier projects. The model supports function calling and structured outputs. Active RPM, input TPM and daily requests are project-specific and visible in AI Studio. Upgrading to paid service involves separate billing setup. Unpaid data can be used for product improvement and reviewed by humans, subject to the applicable regional terms. [Pricing](https://aistudio.google.com/docs/pricing#gemini-3.1-flash-lite) · [Capabilities](https://aistudio.google.com/docs/models/gemini-3.1-flash-lite) · [Quotas](https://aistudio.google.com/docs/rate-limits) · [Billing](https://aistudio.google.com/docs/billing) · [Data terms](https://aistudio.google.com/docs/terms)

OpenRouter’s free router filters routes for requested features including tools and structured outputs. Its published free-variant limit for the zero-purchase tier is 20 requests per minute and 50 per day. Actual capacity and remaining daily quota are account- and route-dependent. Upstream providers set their own training and retention policies. A free route alone establishes neither specific model identity nor zero retention. [Free router](https://openrouter.ai/openrouter/free) · [Published limits](https://openrouter.ai/docs/api_reference/limits.md) · [Provider policies](https://openrouter.ai/docs/guides/privacy/provider-logging)

There was no explicit authorization for external task transmission. Only public documentation was accessed. Cloud credentials, project eligibility and remaining quotas were not inspected. Provider spend was $0. Mock fixtures exercise unsupported capabilities, missing credentials before dispatch, HTTP 429, unavailable providers, deadlines and sanitized errors. Step 22’s first offline cohort remains archived at 63/64 after an unexplained dispatch-queue grading failure; the isolated and full repeats remain separate evidence.

## Final checkpoint matrix

| Path | Verification through Step 28 | Deployment boundary |
| --- | --- | --- |
| Ollama native | 9/9 validated benchmark submissions. Also verified in the fallback and Compose demonstrations. | Host loopback or explicit Docker Desktop gateway |
| Ollama compatible chat | 9/9 validated benchmark submissions on the same server and digest. Also verified after a controlled native failure. | Same local deployment |
| Native Gemini | 12 deterministic HTTP contract cases, including tool calls, usage and errors. Live compatibility unverified. | External inference blocked |
| Other external compatible endpoints and OpenRouter | No live trials. OpenRouter remains outside the allowlist. | No authorized free-only external inference route |

The paired trials used fallback-disabled runs and a total of 252 replayed events. The controlled fallback demonstration independently charged each provider attempt. [Trial-level measurements](provider-evaluation-results.md) · [Checkpoint](milestone-3-checkpoint.md)
