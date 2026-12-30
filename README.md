# Long-Horizon Agent Harness

Horizon is a local-first Python agent harness with a web workspace for a single operator. It can produce cited reports, small tested Python projects, structured documents and static websites. Each run records its task list, model and tool attempts, approval decisions, budget charges and artifact hashes in SQLite. You can recover interrupted work and replay recorded decisions offline.

**[Try the online playground](https://horizon-walkthrough.vercel.app/try.html)** · [Explore a recorded run](https://horizon-walkthrough.vercel.app/) · [Run the full workspace locally](#run-horizon-locally)

## Try Horizon online

The playground runs in your browser without a local installation.

| Mode | What you can try |
| --- | --- |
| **Write** | Enter a short prompt and download the answer as text. |
| **Research** | Enter a topic such as *solar energy*. Read the cited summary, inspect the Wikipedia excerpts and download the report with source links. |
| **Python** | Ask for a program, review or edit the draft, then select **Run Python**. You can also select **write your own code** to run a snippet without an API key. |

For AI requests, choose the **Free demo** (shared Gemini, up to two requests per IP per ten minutes, subject to region and quota) or **Use my own API key**. Select Gemini, OpenAI, Anthropic, OpenRouter, Groq or Mistral AI and enter a supported text model ID. Your browser sends your personal key directly to the selected provider. Its access rules, quota and charges apply.

The recorded walkthrough shows an operator approving a specific file write, verifying the artifact and replaying the run. The full workspace runs locally and adds multi-step execution, tool permissions, persistent memory, sequential delegation, recovery and live monitoring. [Playground source](public-demo/) · [Frontend guide](docs/frontend.md) · [Milestone 4 checkpoint](docs/milestone-4-checkpoint.md) · [V3 checkpoint](docs/milestone-3-checkpoint.md)

[![Horizon demo landing page with links to the live prompt playground and recorded run](docs/images/demo/horizon-landing-1440.png)](https://horizon-walkthrough.vercel.app/)

[Download v1.1.1 from GitHub Releases](https://github.com/abhi0874/long-horizon-agent-harness/releases/tag/v1.1.1) · [Browse workspace screenshots](docs/ui-wireframes.md) · [Read the benchmark results](docs/experiment-results.md) · [Review the optional Gemini integration for the local workspace](https://github.com/abhi0874/long-horizon-agent-harness/pull/1)

### Online research and Python

Research sends the topic to English Wikipedia. The selected model receives up to three introductory excerpts. Horizon checks that citation numbers refer to retrieved sources. Readers can open the excerpts and check individual claims. If the answer lacks usable citations, Horizon shows the retrieved excerpts on their own.

Python runs only when the visitor selects **Run Python**. A fresh browser worker uses a self-hosted [Monty](https://github.com/pydantic/monty) WebAssembly interpreter with a two-second execution budget, an 8 MB interpreter memory limit and a 12,000-character output limit. It supports a Python subset with no network, host files or package installs. The first run downloads about 9 MB. The full Docker and research workflows remain local.

To rebuild the playground, run `npm ci --ignore-scripts && npm run build` in `public-demo/`. With the frontend development dependencies and browser installed, run `node smoke/playground-api.mjs` and `node smoke/playground.mjs chromium` from the repository root. These checks use synthetic provider responses.

## Architecture

Both the CLI and web workspace use the same execution engine. It reserves budget before dispatch, detects repeated actions and can switch between two local Ollama API paths within a shared budget. The web interface connects to an authenticated loopback API. The scripted provider powers offline regression tests.

```mermaid
flowchart LR
    U[Local operator] --> C[Typer CLI]
    U --> H[Horizon browser UI]
    H --> W[Authenticated loopback API]
    C --> E[Execution engine]
    W --> E
    W --> S
    E --> G[Charged model intent]
    G --> N[Native Ollama]
    G --> O[OpenAI-compatible Ollama]
    N --> M[One pinned local model]
    O --> M
    G --> X[Mock or recorded response]
    E --> S[(SQLite state and journal)]
    E --> T[Typed tool registry]
    T --> F[Host fetch broker]
    T --> D[Network-isolated Docker]
    T --> A[Content-addressed artifacts]
    S --> R[Offline replay in a scratch store]
    A --> R
    A --> V[Independent benchmark validators]
```

![Offline trace viewer showing a successful scripted recovery with 20 charged steps and 44 events](docs/images/synthetic-trace.png)

The screenshot shows a synthetic recovery test with a fixed clock. Its token charges come from the scripted provider.

## Prerequisites and installation

For the full local workspace, run the following commands from the repository root using uv, Git and Python 3.12.13 on a local filesystem. Platform qualification was on Apple Silicon macOS. Routine checks use the locked Python environment. Local live tasks require Ollama and the cached `qwen3.8:latest` identified by the API digest below. Docker-backed tasks and grading require the existing local Unix socket at `~/.docker/run/docker.sock` and the cached linux/amd64 image identified in the sandbox guide. The review package contains source, synthetic fixtures and documentation. Live demos require the exact model in your local cache, and Docker validation requires the pinned image. [Sandbox guide](docs/tools-and-sandbox.md)

```sh
uv python install 3.12.13
uv sync --locked
uv lock --check
uv run --locked harness --help
```

## Run Horizon locally

From the repository root, install the optional web extra and build the static frontend. The verified host used Node 26.5.0 and Python 3.12.13.

```sh
uv sync --locked --extra web
(cd frontend && npm ci && npm run build)
uv run --locked --extra web python -m long_horizon_agent_harness.web \
  --root .runs/horizon --ui frontend/out --port 8765
```

Open the one-time link printed by the launcher. Use **New run** to set a task, permitted tools, and an expected artifact digest. Review and create the run, then choose **Start execution**. Run history links to artifacts and replay. **Settings → End local session** revokes access. For live execution, start the qualified local Ollama server below. [Frontend setup and verification](docs/frontend.md) · [Backend setup](docs/web-backend.md) · [API contracts](docs/api-contracts.md)

The Slate & Ivory overview below shows eight synthetic runs persisted in an isolated browser-test catalog. A new, empty catalog displays zero runs. [Screen gallery](docs/ui-wireframes.md) · [v1.1.1 review notes](docs/release-1.1.1.md)

![Horizon overview with synthetic run metrics, activity and provider health](docs/images/dashboard/overview-1440.png)

## Run the CLI locally

Start the dedicated server in a separate terminal. For the demonstration, the model must already be cached.

```sh
OLLAMA_HOST=127.0.0.1:11439 OLLAMA_CONTEXT_LENGTH=8192 OLLAMA_NUM_PARALLEL=1 OLLAMA_NO_CLOUD=1 ollama serve
```

Run the demo from the checkout. It submits a real task, independently verifies its bytes, replays its journal, then runs a synthetic process-kill recovery case. It creates a fresh private directory under `.runs/`.

```sh
sh smoke/demo.sh
```

For manual CLI operation, use a fresh run path and supply the required artifact name and digest.

```sh
mkdir -p .runs
HARNESS_PROVIDER=ollama HARNESS_MAX_TOKENS=20000 HARNESS_TIMEOUT_S=60 \
  uv run --locked harness submit .runs/proof 'Write exactly ORBIT-7 into proof.txt with no newline.' \
  proof.txt d8982cb287e5106dab981c09e681d9d58febce97d5e8eea812c857c1f78f6887
uv run --locked harness execute .runs/proof
uv run --locked harness status .runs/proof
uv run --locked harness replay .runs/proof
```

Use `harness resume DIRECTORY` after interruption. Use `harness approve DIRECTORY APPROVAL_ID` or `harness deny DIRECTORY APPROVAL_ID` for a pending exact action, and `harness cancel DIRECTORY` to stop a run. Configuration precedence is environment, local `.env`, then defaults. Default provider configuration is scripted mock for Python callers. The CLI defaults to the qualified Ollama model. Set `HARNESS_FALLBACK_ORDER=native,compatible` to permit one switch between the pinned local Ollama transports. External adapters support offline contract testing. Live external inference is blocked by the free-only policy. [Provider configuration and limits](docs/provider-adapters.md) [CLI and settings](docs/agent-loop.md) · [Troubleshooting](docs/troubleshooting.md)

## Run with Docker Compose

Build locally and test CLI startup from the repository root.

```sh
docker compose build
docker compose run --rm harness --help
```

| Capability | Host CLI | Default Compose | Ollama Compose override |
| --- | --- | --- | --- |
| Prepare workspace-only runs, inspect, cancel, deny, replay, export traces | Supported | Supported | Supported |
| Execute, resume or approve workspace-only runs | Local Ollama | Use the Ollama override | Local Ollama via Docker Desktop |
| Public research tools, isolated code/test execution and benchmark grading | Host workflow | Use the host CLI | Use the host CLI |
| Run storage | Private local directory | Named volume | Same named volume |

The default service has no network. The opt-in Ollama override uses the Docker Desktop host gateway to reach the pinned local server. Both modes use a non-root user, a read-only root and a private run volume. The application container receives no host Docker socket. Verified on Apple Silicon macOS with Docker Desktop and a Linux ARM64 image. [Container run, approval, backup and restore commands](docs/operations.md)

## Milestone 2 controls

- Set `HARNESS_COMPACTION_PERCENT=75` before submission to enable source-linked extractive memory. Each classifier call consumes ordinary step, time and token budget. [Memory policy](docs/context-memory.md)
- Pass `--delegation FILE` once per operator-defined JSON contract to `harness submit`. Children run sequentially with explicitly selected inputs and read-only permissions. Their model and tool attempts charge the parent budget. [Delegation contract and example](docs/sequential-delegation.md)
- Set `HARNESS_STUCK_THRESHOLD=3` to detect repeated behavior. Set `HARNESS_STUCK_RECOVERIES` to bound corrective calls (default 2, range 0–8). Legitimate polling can trigger a pause. [Detection rules](docs/stuck-detection.md)
- Export with `uv run --locked harness trace DIRECTORY OUTPUT.html`. Choose a fresh path outside the run. Open the file offline to inspect budgets and filter timeline entries. Keep exports private. [Trace viewer](docs/trace-viewer.md)

The operator approves an exact pending action through the local CLI. Untrusted observations, retained memory and child returns carry evidence without granting authority. Prompt injection can still influence permitted behavior or outputs. [Approval and injection checks](docs/security-and-threat-model.md#approval-and-prompt-injection-checks--step-17)

The Milestone 2 demo runs two local tasks, verifies artifacts and budget accounting, replays both runs and creates their HTML traces. [Demo commands and checkpoint](docs/milestone-2-checkpoint.md#reproduce-the-local-demonstration)

## Evaluation and checks

The 16-task benchmark covers five research tasks, five coding tasks, three documents and three sites. On November 29, 2026, the six-task retest ran three repetitions per arm. The harness passed 18/18 and the naive loop passed 9/18, compared with 0/18 each in the original cohort. The local model was Ollama 0.40.16 with `qwen3.8:latest`, API digest `47951e4a666180bc2aedfc93c169472f2de783696fe196efbf063f5730ecf163`. The retest followed failure-driven tuning. The result describes these tasks and this model. All 36 retest journals replayed offline. A separate synthetic recovery run completed at 100 charged steps. [Public-safe results](docs/experiment-results.md) · [Milestone evidence](docs/milestone-1-checkpoint.md)

In the separate adapter comparison, each Ollama path passed 9/9 live trials on the same model and server. All 18 journals replayed, and external inference stayed blocked. Gemini has mocked contract coverage. [Adapter comparison](docs/provider-evaluation-results.md) · [Provider compatibility](docs/provider-compatibility.md)

The compaction ablation yielded 9/9 successes per setting. Memory-bearing requests shrank 5.8% against their raw-receipt equivalents. Classification raised total token use 23.2%, and neither setting exhausted context. [Ablation results](docs/context-ablation-results.md)

```sh
uv sync --locked --extra web
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked mypy src tests smoke
uv run --locked pytest --cov --cov-report=term-missing
uv run --locked pytest -q integration
uv run --locked python -m long_horizon_agent_harness.evaluation.runner --mode mock --arm both --repetitions 2
git diff --check
```

Routine pytest and the configured quality workflow use offline fixtures. The integration and benchmark commands require the local Docker image. Run Gitleaks 8.30.1 in directory mode against a temporary snapshot of intended tracked files with `--config .gitleaks.toml --redact=100`. Run its Git-history scan once commits exist.

## Repository map

| Path | Purpose |
| --- | --- |
| `src/long_horizon_agent_harness/` | CLI, execution engine, persistence, providers, sandbox, research and evaluation |
| `tests/` | Routine offline tests, including process-kill recovery and synthetic endurance |
| `frontend/` | Horizon static UI, locked npm dependencies and browser verification |
| `public-demo/` | Online writing, cited research and browser-based Python playground |
| `integration/`, `smoke/` | Docker integrations, local Ollama demos and offline playground checks |
| `fixtures/` | Reviewed synthetic research corpora |
| `docs/`, `.github/workflows/` | Architecture, evidence and verification workflows |
| `.runs/` | Private, ignored journals, artifacts and experimental records |

## Boundaries and limitations

The host broker scopes web access and treats fetched text as untrusted. Docker has no network, runs as non-root with dropped capabilities, and receives bounded scratch space and read-only staged inputs. Docker shares a kernel and does not provide a hard security boundary. Arbitrary program execution requires exact approval. Keep local run directories, credentials and traces private. [Threat model](docs/security-and-threat-model.md)

Recovery assumes a trusted local filesystem and cooperating processes. Unknown effects can pause a run. Replay requires compatible policy and intact recorded inputs and blobs. The 100-step result uses a scripted provider. Broader model reliability and other platforms remain unverified. The v1.1.1 release passed all three GitHub Actions workflows. One earlier Docker-backed grade failed for an unresolved reason. [Failure-injection evidence](docs/failure-injection-results.md) [Architecture](docs/architecture.md) · [Persistence](docs/persistence.md) · [Recovery and replay](docs/durability-and-replay.md) · [Research](docs/research.md) · [Provider evidence](docs/ollama-validation.md) · [Evaluation](docs/evaluation.md)

The full Horizon workspace runs on the host with a numeric loopback address. The public demo provides a recorded run and a browser playground. Chromium and Firefox passed the full browser suites. Native Safari core flows were tested with an instrumented local build after WebDriver session setup timed out. VoiceOver announced the Settings session control’s label. Its spoken role remains unconfirmed. HTML artifacts open as source or downloads. The v1.1.1 local release blocks external inference and has mocked Gemini contract coverage. The opt-in integration is available for review in pull request #1. Cross-platform qualification is limited to the documented Apple Silicon setup. [Browser evidence and limitations](docs/milestone-4-checkpoint.md)

## Licensing

The harness is available under the MIT License. Third-party dependencies retain their own licenses. [MIT License](LICENSE) · [Dependency licenses](docs/dependency-licenses.md)
