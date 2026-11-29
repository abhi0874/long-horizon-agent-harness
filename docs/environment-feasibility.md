# Step 0 · Environment and feasibility

**Verified 28 November 2026 (IST) · PASS**

The machine ran the Docker controls and passed the local Ollama tool-calling threshold without a model download or a paid service. **Use Ollama with the cached `qwen3.8:latest` for real-model work.** Python 3.12.13 is installed and verified through uv. Gemini is an optional synthetic-evaluation provider subject to project eligibility and quota. Semantic Scholar needs separate availability and licensing confirmation before the harness relies on it.

The repository was empty apart from Git metadata. This check used the V3 scope supplied in the request and the 120-hour Milestone 1 target.

## Machine and tools

| Command or probe | Actual result |
| --- | --- |
| `uname -a`, `sw_vers` | macOS 27.3, build 26C5047e. Darwin 27.3.0, arm64. |
| `sysctl machdep.cpu.brand_string hw.memsize hw.logicalcpu` | Apple M5 Pro, 51,539,607,552 bytes (48 GiB) of unified memory, 18 logical CPUs. |
| `system_profiler SPDisplaysDataType` | Integrated Apple M5 Pro GPU, 20 GPU cores, Metal 4. GPU and CPU share the unified memory pool. |
| `df -h .`, `diskutil info /System/Volumes/Data` | Workspace volume 926 GiB total, 313 GiB used, 585 GiB available. APFS container free space 627.7 GB (627,684,118,528 bytes). |
| `command -v python3.12`, `python3 --version`, `uv python list --only-installed` | No Python 3.12 on PATH or in uv's discovered interpreters. Default 3.14.6. uv also found 3.11.15 and 3.9.6. Standard Homebrew, framework and local binary locations checked for 3.12 were absent. A cached untagged Docker image in the Python repository returned 3.11.18 and emitted an amd64-on-arm64 warning. |
| `git --version`, `uv --version` | Git 2.54.0 (Apple Git-157). uv 0.11.26 (aarch64-apple-darwin). |
| `docker context show`, `docker version`, filtered `docker info --format` | `desktop-linux`. CLI and Engine 29.9.3, Desktop 4.100.1 (247138). Server linux/arm64. cgroup v2 with cgroupfs, 18 CPUs visible to the VM, 8,317,202,432 bytes (about 7.75 GiB) of Linux VM memory, overlayfs. |
| `ollama --version`, `GET /api/version` after launching a temporary server | Installed client and test server 0.40.16. No reachable default daemon at the initial check. |

### Python setup completion · 28 November 2026 (IST)

The user authorized this uv-managed installation. All commands below exited 0. The home directory is shown as `~` for publication. The inventory above preserves the pre-installation state.

```text
$ uv python install 3.12
Downloading cpython-3.12.13-macos-aarch64-none (download) (23.8MiB)
 Downloaded cpython-3.12.13-macos-aarch64-none (download)
Installed Python 3.12.13 in 4.21s
 + cpython-3.12.13-macos-aarch64-none (python3.12)

$ uv python list --only-installed
cpython-3.14.6-macos-aarch64-none     /usr/local/bin/python3.14 -> ../../../Library/Frameworks/Python.framework/Versions/3.14/bin/python3.14
cpython-3.14.6-macos-aarch64-none     /usr/local/bin/python3 -> ../../../Library/Frameworks/Python.framework/Versions/3.14/bin/python3
cpython-3.14.6-macos-aarch64-none     /Library/Frameworks/Python.framework/Versions/3.14/bin/python3.14
cpython-3.14.6-macos-aarch64-none     /Library/Frameworks/Python.framework/Versions/3.14/bin/python3 -> python3.14
cpython-3.12.13-macos-aarch64-none    ~/.local/bin/python3.12 -> ~/.local/share/uv/python/cpython-3.12-macos-aarch64-none/bin/python3.12
cpython-3.12.13-macos-aarch64-none    ~/.local/share/uv/python/cpython-3.12-macos-aarch64-none/bin/python3.12
cpython-3.11.15-macos-aarch64-none    ~/.local/share/uv/python/cpython-3.11-macos-aarch64-none/bin/python3.11
cpython-3.9.6-macos-aarch64-none      /usr/bin/python3

$ uv python find 3.12
~/.local/share/uv/python/cpython-3.12-macos-aarch64-none/bin/python3.12

$ uv run --no-project --python 3.12 python --version
WARN `--no-project` was provided, but no project was found
Python 3.12.13

$ python3 --version
Python 3.14.6
```

The system Python was not replaced. A read-only SHA-256 check of the current cached Qwen manifest returned `b3f6f186092bf21a84c443c0e8c5069a8e4accb2b6b7a7b20baf9180d0ff0f11`. This file hash differs from the exact Ollama API digest recorded for the earlier 5/5 test below. Both identifiers retain their provenance. This update did not start Ollama or repeat inference, so the current API digest was not rechecked.

## Docker

The probes used the cached native `busybox:1.37.0` image (linux/arm64, image ID `sha256:a7dbc319b1438115a207e11930dc4bb3e643dcb3ec0bdd694bb36cd8fad289ec`). Commands were issued by an inline Python 3 shell probe using `docker run`, `docker inspect --format`, `docker exec`, `docker stop`, `docker container inspect`, and `docker ps -a`. The bind source was a temporary directory containing a synthetic fixture.

The main container ran with these options and `sleep 120`. A shell executed each probe with `docker exec`.

```text
--pull=never --rm --user=65534:65534 --cap-drop=ALL
--security-opt=no-new-privileges --network=none --read-only
--cpus=0.5 --memory=64m --memory-swap=64m --pids-limit=16
--mount type=bind,src=<temporary directory>,dst=/input,readonly
--tmpfs /scratch:rw,noexec,nosuid,nodev,size=8m,mode=1777
--shm-size=8m --log-driver=none
```

| Check | Configuration and actual result |
| --- | --- |
| Execution and non-root | Detached container started. `id` returned `uid=65534(nobody) gid=65534(nobody) groups=65534(nobody)`. |
| Dropped capabilities | Inspect showed `CapDrop=["ALL"]`. `/proc/self/status` showed zero in all five capability masks, `NoNewPrivs: 1` and `Seccomp: 2` (filtering active). |
| Network isolation | Inspect showed `none`. `ip -o link show` showed loopback up and inactive tunnel devices. `ip route show` was empty. `nc -w 2 192.0.2.1 80` failed to connect. The probe covered the observed interface state and one IPv4 connection attempt. |
| CPU | Inspect showed 500,000,000 nano-CPUs. `cpu.max` returned `50000 100000`. In a three-second shell busy loop, `cpu.stat` showed about 1.512 CPU-seconds of additional usage and `nr_throttled` rose from 0 to 31. |
| Memory and swap | Inspect showed 67,108,864 bytes for memory and combined memory-plus-swap. cgroup readback was `memory.max=67108864`, `memory.swap.max=0`. A BusyBox `awk` process growing a string exited 137 and `memory.events` reached `oom=1`, `oom_kill=1`. Swap was checked by cgroup readback. |
| PIDs | Inspect and `pids.max` showed 16. Attempted concurrent `sleep` processes produced `can't fork: Resource temporarily unavailable`. `pids.events` went from `max 0` to `max 1`. |
| Read-only root and bind mount | The synthetic fixture was readable. `touch /rootfs-probe` and `touch /input/fixture` both returned `Read-only file system` as UID 65534 and again as UID 0 in a fresh container. |
| Bounded writable storage | `dd` wrote 1 MiB to `/scratch`. A 9 MiB write returned `No space left on device`. `wc -c` reported exactly 8,388,608 bytes. Mount info showed `/dev/shm` at 8 MiB and `/dev` on a 64 MiB tmpfs. Those two mounts were checked by readback only. |
| Writable workspace mount | A fresh non-root run wrote `synthetic-output` to a deliberately writable fixture in a second host mount. The host read back the exact string. Writable host bind mounts can consume the host's available space. The verified 8 MiB bound applies to `/scratch`. |
| Cleanup | After the stress checks, a follow-up exec in that container failed with `procReady not received`. The probe used a forced-removal fallback and removed its temporary bind directory. In fresh containers, `docker container inspect` returned `No such container` after a manual stop and after normal exit under `--rm`. A final container listing and temp-directory scan showed no Step 0 resources. |

Docker is not a hard security boundary. The controls exercise ordinary runtime enforcement for synthetic workloads. Containers share the Docker VM's Linux kernel. Host bind mounts expose the selected files and a writable mount can modify them. The probe used a read-only input, an explicitly bounded scratch mount, and a separate writable bind round-trip. Personal use qualifies for Docker Desktop's free license. [Docker Engine security](https://docs.docker.com/engine/security/) · [Docker Desktop license](https://docs.docker.com/subscription-billing/desktop-license/)

**Platform coverage.** Tests ran on macOS/arm64 with Docker Desktop's Linux VM. Windows and WSL 2 were unavailable on this host. Docker Desktop on Windows can run Linux containers on WSL 2, where CPU and memory ceilings are also governed by the shared WSL VM configuration. File sharing and permissions differ between Windows and Linux filesystems. For a Windows run, check `wsl --version`, `wsl -l -v` and `docker version`, confirm a Linux daemon and the intended distro integration, then repeat the probes from a Linux-filesystem workspace in the WSL distro. Confirm removal by container name after each probe, particularly when stopping a Windows CLI from WSL. [Docker Desktop WSL 2](https://docs.docker.com/desktop/features/wsl/) · [Docker Desktop VM backends](https://docs.docker.com/desktop/features/vmm/)

## Ollama tool-call feasibility

**Threshold set before testing.** At least 3 of 5 valid structured calls and median wall time of at most 60 seconds across all five attempts. A valid response contained exactly one call with the expected tool name, argument keys, values, and types. Tools were synthetic schemas and were never executed.

The cache contained a local `qwen3.8:latest`. Ollama's library lists Qwen3.8 as a tool-capable 27B family. The local `GET /api/tags` showed a 18,174,721,847-byte NVFP4 MLX variant, digest `47951e4a666180bc2aedfc93c169472f2de783696fe196efbf063f5730ecf163`. `POST /api/show` confirmed the `tools` capability. The measured resident size reported by `GET /api/ps` was 19,942,264,552 bytes, all reported in its `size_vram` field on this unified-memory host. That fit within 48 GiB at the tested context. [Ollama Qwen3.8 model listing](https://ollama.com/library/qwen3.8)

An inline Python probe launched `ollama serve` on loopback port 11439 with `OLLAMA_NO_CLOUD=1` and the existing model cache. It issued five independent, non-streaming `POST /api/chat` calls with the same three function schemas. Settings were a 4,096-token context, temperature 0, thinking disabled, 128 maximum generated tokens, five-minute keep-alive, and a 90-second per-request timeout. Times include HTTP and model work. The first request included cold load.

| Attempt and synthetic request | Returned tool and arguments | Wall time | Valid |
| --- | --- | ---: | --- |
| 1. Find book BK-42 | `lookup_book({"catalog_id":"BK-42"})` | 11.035 s | Yes |
| 2. Current temperature in Oslo | `get_temperature({"city":"Oslo"})` | 1.619 s | Yes |
| 3. Inventory for SKU 107 | `get_inventory({"sku":107})` | 0.891 s | Yes |
| 4. Find book ZETA-9 | `lookup_book({"catalog_id":"ZETA-9"})` | 0.861 s | Yes |
| 5. Current temperature in Kyoto | `get_temperature({"city":"Kyoto"})` | 0.710 s | Yes |

**Result: 5/5 valid, 0 failures, 0.891 s median.** Ollama reported 6.411 s of load time for the first request. The server exited with code 0 and a follow-up health probe returned `ConnectionRefusedError`. No fallback model was needed. These five single-turn schema checks establish preliminary feasibility. Quality, stability and latency over long contexts and multiple tool turns remain open until harness runs are available.

## Free external services

All four services were checked against official sources on **28 November 2026 (IST)**. The public HTTP probes used `curl` with no explicit authentication and recorded only status codes or selected public fields.

### Gemini Developer API

- Google lists `gemini-3.1-flash-lite` and `gemini-3.8-flash` with free standard input and output and with function calling. Flash-Lite is the first candidate for optional synthetic runs. These models' pricing tables list Google Search grounding as unavailable on their API free tier. [Official pricing](https://aistudio.google.com/docs/pricing#gemini-3.1-flash-lite) · [Flash-Lite model](https://aistudio.google.com/docs/models/gemini-3.1-flash-lite) · [Flash pricing](https://aistudio.google.com/docs/pricing#gemini-3.8-flash) · [Flash model](https://aistudio.google.com/docs/models/gemini-3.8-flash)
- The current docs define requests per minute (RPM), input tokens per minute (TPM), and requests per day (RPD) per project, shared across its keys. RPD resets at midnight Pacific. Google directs users to AI Studio for active numerical limits. No universal RPM, TPM or RPD for either candidate was established from the public documentation. Project values and usable capacity remain unverified. [Rate limits](https://aistudio.google.com/docs/rate-limits)
- India is listed as supported. Eligible Free Tier projects can run without billing or a payment method. Some projects or accounts require mobile device verification. Unpaid prompts and outputs can be used to improve Google products and may be reviewed by people under the unpaid terms applicable to this use. Use synthetic, non-sensitive inputs. [Available regions](https://aistudio.google.com/docs/available-regions) · [Billing](https://aistudio.google.com/docs/billing) · [Account and project verification](https://aistudio.google.com/docs/verification) · [Additional terms](https://aistudio.google.com/docs/terms#unpaid-services)
- **Manual check.** Select the intended Free Tier project in AI Studio, confirm Cloud Billing is unlinked, complete free device verification if required, and record the model's active RPM, input TPM and RPD on the rate-limit screen. Then use the project's API key privately for one synthetic tool-call request. Record date, model, status, latency and outcome. Skip Tier 3 if the project requires billing, shows no usable quota or remains unavailable after normal rate-limit handling. [AI Studio projects](https://aistudio.google.com/projects) · [Active rate limits](https://aistudio.google.com/rate-limit) · [Function calling](https://aistudio.google.com/docs/function-calling)

### OpenRouter

- The official zero-credit limit for `:free` variants is **20 RPM and 50 requests per day**. Failed attempts may count against the daily cap. Provider throttling and available route capacity can add limits. A free account API key is required for inference, with no credit purchase for these variants. Some other $0 offerings have different eligibility. [Free model collection](https://openrouter.ai/collections/free-models/) · [Rate limits and key status](https://openrouter.ai/docs/api_reference/limits)
- `GET https://openrouter.ai/api/v1/models` returned free variants whose advertised parameters included `tools`, including `liquid/lfm-3-1.7b:free`, `nvidia/nemotron-3.5-lightning:free`, and `google/gemma-4-26b-a4b-it:free`. This confirms listing status at the time of the check. No authenticated inference was attempted. [Models API](https://openrouter.ai/api/v1/models)
- OpenRouter retains request metadata. Its published payload retention policy includes opt-in logging, safety retention and legal exceptions. Upstream providers have separate training, logging and retention policies. **Manual check.** Use the model's endpoint listing and account privacy settings to confirm the specific provider's policy and routing eligibility, verify key status through `GET /api/v1/key`, and run a synthetic tool request on a named `:free` variant if an account test is needed. The free catalog may rotate. [OpenRouter data collection](https://openrouter.ai/docs/guides/privacy/data-collection) · [Provider logging](https://openrouter.ai/docs/guides/privacy/provider-logging)

### GitHub REST and Search

- GitHub documents **60 unauthenticated REST requests per hour per originating IP** and a separate **10 unauthenticated search requests per minute** for eligible search endpoints. Code search requires authentication and has a documented authenticated limit of 10 RPM. Secondary limits also apply. API terms prohibit abusive or excessive traffic, token sharing to exceed limits, and downloading data for spam. Repository reuse is governed by applicable licenses. [REST rate limits](https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api) · [Search API](https://docs.github.com/en/rest/search/search#rate-limit) · [API terms](https://docs.github.com/en/site-policy/github-terms/github-terms-of-service#h-api-terms) · [Repository licensing](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/licensing-a-repository)
- `GET https://api.github.com/rate_limit` returned core limit/remaining `60/60` and search `10/10` at the time of the call. Repository search for `git in:name org:git` returned HTTP 200. Code search for `printf repo:git/git` returned HTTP 401. To recheck live availability, query `/rate_limit` from the current network and read `x-ratelimit-*` response headers on actual requests.

### Semantic Scholar

- Semantic Scholar publishes **1,000 requests per second shared across unauthenticated users** of the public endpoints and warns that it may further throttle traffic. Some endpoints require a key. The published introductory authenticated rate is **1 RPS** across endpoints. `GET https://api.semanticscholar.org/graph/v1/paper/search?query=sorting+algorithms&limit=1&fields=paperId` returned **HTTP 429** without a key. The shared pool offers no project-specific request allocation. [Academic Graph API access and limits](https://www.semanticscholar.org/product/api)
- The API license grants limited internal use for model training/evaluation and dataset transformation for legitimate noncommercial research or education. It prescribes attribution for public use of the data, including a link with `utm_source=api` and name/logo requirements. Other uses, including commercial use, require contacting AI2 about expanded permission. Full-text rights depend on the original source. The license's fit for an agent that uses API data to produce cited reports still needs confirmation. [Semantic Scholar API License Agreement](https://api.semanticscholar.org/license/)
- **Manual check.** Describe the intended report workflow to AI2 in the API key request, confirm permission and the assigned limits, then make one minimal authenticated metadata request and record the status. Key approval and live authenticated capacity were unverified. Plan cited-report acceptance with research sources permitted and available at evaluation time, with Semantic Scholar optional pending those checks.

## Evaluation and Milestone 1 acceptance

| Tier | Scope and policy |
| --- | --- |
| Tier 1 · Mock and replay | Routine development and CI. Use deterministic synthetic or recorded fixtures only. No live inference or external API quota needed. |
| Tier 2 · Local model | Use the cached Ollama model and record the model digest, settings, elapsed time, task outcome and failure reason. Predefine a representative subset before running it if the full suite is too costly. Target three independent repetitions per selected task. Include every supported task type in the subset. |
| Tier 3 · Gemini free tier | Optional, dated runs after verifying the chosen project's eligibility and available RPM, TPM and RPD. Start with one synthetic task per supported type, record model, date, request counts and outcome, and pace or defer runs to stay within verified limits. Keep cloud account data and credentials out of captured evidence. |

**Local estimate.** A representative subset of three tasks at three repetitions each gives nine runs. Assuming 10–20 model requests per run, 90–180 requests at the observed 0.891-second median would take roughly 1.3–2.7 minutes of request time if calls resembled the short synthetic probes. A planning scenario of 5–15 seconds per full-run request gives roughly 7.5–45 minutes of inference for the same suite. These are estimates excluding tool execution, review, retries and additional cold loads. Re-estimate after the first full runs. The current measurements support reserving time for a small repeated local suite within a 2–3-hour session.

**Cloud estimate.** Three tasks at an assumed 10–20 model requests per run need 30–60 requests before retries. Verify remaining RPD against that count and calculate the per-minute pace as no more than the smaller of remaining RPM capacity and active input TPM divided by estimated input tokens per request. Spread runs across quota windows or reduce the optional sample if needed. The Gemini estimate cannot be turned into a dated throughput commitment until project limits are measured. For comparison, OpenRouter's published 50-request zero-credit daily cap could cover the lower end of 30–60 requests before retries. It is not required for the evaluation tiers.

**Milestone 1 requires at least one verified end-to-end real-model success for each supported task type.**

- Research produces a report with citations that can be checked against the sources.
- A small coded project runs and passes its tests.
- Structured document or static website output passes its task's artifact checks. If both are separate supported types in V3, require a success for each.

The acceptance evidence should identify the task, provider, model or digest, date, artifact and verification result. The Step 0 tool-call pass does not count toward Milestone 1.

## Remaining risks and verdict

- **Setup complete.** Python 3.12.13 is installed and executable through uv. No required Step 0 setup blockers remain.
- **Real-model qualification.** Long-run latency, context memory headroom and success rates are unmeasured. The local model passed the preliminary gate.
- **Optional services.** Gemini project quotas and free API access need manual verification before Tier 3. OpenRouter inference remains untested. Semantic Scholar returned 429 and needs access and license confirmation for the proposed use.
- **Platform coverage.** Windows/WSL behavior is documented and needs a Windows host to verify.

**PASS.** Required Step 0 feasibility checks are satisfied for this Mac using Ollama as the primary real provider. Gemini remains optional and Semantic Scholar access remains unresolved. Prior successful Docker and Ollama tests were retained. The setup follow-up performed only the authorized Python installation, local verification and this report update. Application development has not started.
