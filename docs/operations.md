# Local operations

The host CLI supports the full local tool set. The application container packages the same CLI for workspace-only tasks and offline inspection. It has no Docker CLI or socket mount. Separate tool-execution containers still use the pinned, network-isolated sandbox managed by the host CLI. Use the host workflow for public research tools, code execution, benchmark grading and cleanup of any host-owned tool containers. [Sandbox profile](tools-and-sandbox.md)

## Install and build

From a clean checkout, run `uv sync --locked`, `uv lock --check` and `uv run --locked harness --help` with Python 3.12.13 and uv 0.11.26. Run `uv build` to produce the 1.1.1 wheel and source archive. To test the wheel with only locked runtime dependencies, create a separate environment:

```sh
uv venv --python 3.12.13 wheel-env
UV_PROJECT_ENVIRONMENT=wheel-env uv sync --locked --no-dev --no-install-project
uv pip install --python wheel-env/bin/python --no-deps dist/long_horizon_agent_harness-1.1.1-py3-none-any.whl
wheel-env/bin/harness --help
```

Run the following from the checkout. The first image build can contact registries and the package index to retrieve pinned inputs. The runtime image copies the non-editable installation from the builder. Its base images use immutable digests and the application dependencies come from `uv.lock`. The build context allowlists package source and build metadata. It excludes local configuration, credentials, Git metadata, test fixtures and private runs. [uv Docker guide](https://docs.astral.sh/uv/guides/integration/docker/)

```sh
docker compose build
docker compose run --rm harness --help
```

Compose starts one CLI process per command. It drops all Linux capabilities, enables no-new-privileges, runs as UID/GID 10001 and mounts a read-only root plus a 64 MiB temporary filesystem. A project-scoped named volume holds `/runs`. Compose removes the one-shot containers while retaining the volume. Keep the same Compose project name between commands. There are no published ports, credentials or inherited provider configuration in the Compose files. Default networking is disabled. [Compose service settings](https://docs.docker.com/reference/compose-file/services/)

## Execute and approve

On the host, start the cached model as shown in the README and use `uv run --locked harness` before the equivalent subcommands. Use a fresh private run directory under `.runs/`. The operator supplies the acceptance artifact digest. Use `--require-approval TOOL` to pause before a permitted tool's exact proposal runs.

On Docker Desktop for macOS, start Ollama on the Mac with the same loopback-only binding and cloud disabled:

```sh
OLLAMA_HOST=127.0.0.1:11439 OLLAMA_CONTEXT_LENGTH=8192 OLLAMA_NUM_PARALLEL=1 OLLAMA_NO_CLOUD=1 ollama serve
```

The opt-in Compose override gives the application a bridge network. The local adapter connects only to `host.docker.internal:11439` in this mode, verifies the model digest and disables redirects and ambient proxies. The Compose override itself is not a network egress firewall. The CLI allows the four workspace tools and rejects network research, program execution and non-Ollama providers before dispatch. The tool sandbox remains a separate host-managed execution boundary. [Docker Desktop host connectivity](https://docs.docker.com/desktop/features/networking/networking-how-tos/)

```sh
docker compose -f compose.yaml -f compose.ollama.yaml run --rm \
  -e HARNESS_FALLBACK_ORDER=native,compatible -e HARNESS_MAX_TOKENS=32000 \
  harness submit proof 'Write exactly ORBIT-7 into proof.txt with no newline.' \
  proof.txt d8982cb287e5106dab981c09e681d9d58febce97d5e8eea812c857c1f78f6887 \
  --require-approval write_file
docker compose -f compose.yaml -f compose.ollama.yaml run --rm harness execute proof
docker compose run --rm harness status proof
```

Inspect the pending tool, arguments and artifact precondition. Copy the actual pending ID from `status` into the approval command:

```sh
docker compose -f compose.yaml -f compose.ollama.yaml run --rm harness approve proof APPROVAL_ID
```

To decline, run `docker compose run --rm harness deny proof APPROVAL_ID`. To stop a run, use `cancel proof`. On interruption use `resume proof` with the Ollama override. A pending approval still requires an operator decision. An uncertain operation pauses or follows its recorded recovery classification. A repeated execution on an existing run is refused. [Recovery and replay](durability-and-replay.md#using-recovery-and-replay)

Compose sets the provider and model explicitly. Set budget and fallback overrides at submission via `run -e NAME=value`. The stored run policy applies to later commands. Omitting the fallback setting starts with the compatible Ollama path. To start on native, use `native,compatible` at submission. To set a compatible-first order with fallback, use `compatible,native`. Host mode keeps the original 127.0.0.1 endpoint. The application image defaults to offline operation. [Provider configuration](provider-adapters.md)

## Replay, traces and backup

Replay, status, cancellation, denial and trace export work without the networking override. Trace output must use a fresh path outside the selected run, within the volume in this workflow. Copy the generated file to a private host directory for offline opening.

```sh
mkdir -p .runs
umask 077
docker compose run --rm harness replay proof
docker compose run --rm harness trace proof proof.html
docker compose run --rm -T --entrypoint cat harness proof.html > .runs/proof.html
```

Before backup, finish active CLI commands and ensure there are no other writers. Archive the complete run directory together, including SQLite and any WAL files, blobs and publication receipts. On the host, copy or archive the private run directory while quiescent and restore into a fresh directory under the correct owner. In Compose, stream the archive to the host and restore only an archive you created and trust into a separate project volume. Replay checks the restored evidence. Keep backups and trace exports private.

```sh
umask 077
docker compose run --rm -T --entrypoint tar harness -C /runs -cf - proof > .runs/proof.tar
docker compose -p harness-restore run --rm -T --entrypoint tar harness \
  --keep-old-files -C /runs -xf - < .runs/proof.tar
docker compose -p harness-restore run --rm harness replay proof
```

## Troubleshooting and verification

- **Run is missing.** Use the same Compose project name for submission, execution, backup and status. A fresh project creates a fresh volume. Keep volume deletion separate from routine container cleanup.
- **Execution requires the Ollama override.** Add both Compose files to the execution, approval or resume command. Offline preparation and replay remain available.
- **Ollama is unavailable.** Check the native host listener at `127.0.0.1:11439`, the cached model digest and the Desktop host gateway. Keep Ollama bound to loopback. Use the host CLI on platforms where that gateway is unavailable.
- **Container rejects the tool scope.** Use the host CLI for fetch, search, Python, shell or tests. Approval cannot grant a tool excluded by container policy.
- **Permission denied or lock busy.** Use a private volume initialized by the image. Keep run directories owned by the executing user with mode 0700 and wait for the current CLI owner. [Host troubleshooting](troubleshooting.md)

Verified November 30, 2026 on ARM64 macOS with Docker Desktop Engine 29.9.3, Compose 5.7.1, a Linux ARM64 application image and Ollama 0.40.16. A clean host checkout built the wheel and source archive, and a separate environment installed the wheel with locked runtime dependencies. Fresh Compose commands submitted, executed, resumed pending approval, approved, inspected and exported two local tasks. Each route wrote the verified seven-byte artifact once in two steps and charged 734 tokens. Both replayed nine committed events without networking. The native backup also replayed nine events after restore into a fresh volume. Runtime inspection confirmed the non-root user, dropped capabilities, no-new-privileges, read-only root and absent Docker socket. Other host platforms and Linux AMD64 application images remain unqualified.

## Final checkpoint demonstration

Start the dedicated local Ollama server as above. From the repository root, run the following in a shell. The smoke driver injects one availability failure during review, independently reads the committed seven-byte artifact and checks usage. The process-kill fixture separately interrupts a synthetic owner after publication and verifies recovery without duplicate publication.

```sh
(
  set -eu
  umask 077
  mkdir -p .runs
  demo=$(mktemp -d .runs/v3-demo.XXXXXXXX)
  uv run --locked python smoke/provider_compatibility.py "$demo/fallback" fallback
  uv run --locked harness replay "$demo/fallback"
  uv run --locked harness trace "$demo/fallback" "$demo/fallback.html"
  uv run --locked pytest -q 'tests/test_recovery.py::test_sigkill_resume_and_offline_replay[after_publication-2-2-0]'
)
```

The independent-review ZIP contains the source and synthetic fixtures. Private historical journals stay with their operator. A reviewer can use the commands above to generate fresh replay and trace evidence. [Final acceptance record](milestone-3-checkpoint.md)
