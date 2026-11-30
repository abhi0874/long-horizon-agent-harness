# Provider configuration

Ollama is the default for CLI submission. The qualified digest and dedicated loopback settings are in the [local validation record](ollama-validation.md). Direct construction of RunConfig retains its scripted Python default for fixtures and historical runs.

| HARNESS_PROVIDER | HARNESS_ENDPOINT | Credential |
| --- | --- | --- |
| ollama | Leave unset. Uses the qualified local port. | None |
| openai_compatible | Explicitly set to `http://127.0.0.1:PORT/v1` or `https://api.openai.com/v1`. | Only the latter receives HARNESS_OPENAI_API_KEY as a bearer header. |
| gemini | Leave unset or explicitly select `https://generativelanguage.googleapis.com/v1beta`. | HARNESS_GEMINI_API_KEY in the x-goog-api-key header |

For either explicitly configured adapter, set HARNESS_MODEL to an explicit model identifier. The normal settings precedence is process environment, private local dotenv file, then defaults. Submit and execute with the same provider, endpoint and model selection. The free-only execution policy blocks live dispatch to cloud-backed configurations. Their wire contracts remain available to in-process HTTP fixtures. Replay uses recorded inputs offline. Model availability, account pricing, remote context capacity and real service compatibility were unverified in Step 22.

The compatible adapter uses nonstreaming chat completions, function tools, max_completion_tokens and a JSON-schema submission review. It requires the returned model name to match the requested identifier. Gemini uses generateContent, systemInstruction, functionDeclarations and functionCall parts. Usage includes reported thinking and tool-use counts. Submission review uses a JSON response schema. The local engine still validates each decision and independently admits each tool attempt. The adapters support text and function proposals. Tool-role transcripts needing external call IDs, multimodal data and streaming are outside this contract. [Gemini generateContent](https://ai.google.dev/api/generate-content)

Requests use the existing conservative 8,192-token input reservation plus output allowance, the absolute run/request deadline and a bounded response body. Missing counts preserve the existing unknown-usage charge. Adapters perform one dispatch per admitted attempt. The engine owns charged retries, approval gates and atomic settlement. HTTP redirects and ambient proxies are disabled. Credentials are isolated by provider and excluded from serialized configuration. Raw HTTP error bodies stay outside journal and trace output.

Run the synthetic adapter checks with `uv run --locked pytest -q tests/test_adapters.py`. They use in-process HTTP handlers with no service access or billing.

The local protocol comparison and cloud eligibility assessment are in the [Step 23 compatibility matrix](provider-compatibility.md).


## Free-only fallback

Leave `HARNESS_FALLBACK_ORDER` unset for the single-provider default. To opt in, set it to `native,compatible` or `compatible,native` before submission, with `HARNESS_PROVIDER=ollama`, the qualified local model and at least one allowed retry. The submitted order stays fixed across restarts. Both routes use the dedicated, trusted loopback Ollama service on port 11439 with cloud disabled and check the cached model digest before inference. They share one server and one model. A server outage can affect both.

Only a typed rate limit, timeout or temporary unavailability permits a switch. The second attempt reuses the exact frozen request, tool scope and absolute deadline. Each attempt needs its own committed intent, charged step and token reservation. Partial or unknown usage incurs at least the full reservation. A switch uses the existing retry allowance. Later operations stay on the last admitted route. A failed final route terminates the request. Stuck detection and approval gates remain in force.

The admission journal identifies the selected route. A settled recoverable failure records the reason and eligible next route in the same transaction as usage. Recovery after that commit rechecks the frozen request, execution scope, deadline and budget before another dispatch. An interrupted routed attempt with no settled outcome charges the reservation and pauses for review. Replay derives the route from recorded configuration and attempt ordinals and checks journal events using recorded responses.

Explicit operator authorization and enforceable zero-cost eligibility would both be necessary for external inference. None of the allowlisted cloud routes currently supplies that guarantee. Credentials, model labels and an operator's selection do not unlock external requests. Other loopback ports also lack the qualified server and model identity. Keep the dedicated local service under operator control.

On November 30, 2026, the native route wrote the seven verified bytes `ORBIT-7`. An injected unavailable error interrupted its submission request. The compatible route completed submission with the same model. Four steps covered three model attempts and one write. Two live responses reported 1,560 tokens combined. The simulated failure consumed its 8,704-token reservation, yielding 10,264 charged tokens and zero held. All 12 events replayed offline. This verifies a controlled protocol failure on one host. Repeat with a fresh private directory:

```sh
uv run --locked python smoke/provider_compatibility.py .runs/fallback-demo fallback
```
