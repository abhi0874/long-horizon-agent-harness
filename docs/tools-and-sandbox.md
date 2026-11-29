# Workspace tools and Docker execution

The host constructs a Registry with a run repository, private blob store, credentials, explicitly allowed tool names and an optional local Docker supervisor. Use a dedicated blob directory owned by the host user with mode 0700, separate from SQLite and under trusted ancestors. The model receives only the tool definitions allowed for this run.

## Dispatch and evidence

Validate a proposal with `Registry.validate(name, arguments)`. The caller reserves the corresponding Step 4 Operation. For arbitrary shell or Python, request and grant the exact operation before reservation. `dispatch(attempt_id)` reloads the committed intent, checks kind, current manifest, retry class, tool permission, approval consumption where required, and deadline. Dispatch holds the run lock and consumes a one-use permission from the repository handle and process that admitted the attempt. Recreating a registry or reopening SQLite cannot renew that permission. The typed result identifies the operation and attempt. The caller settles the attempt through the repository. An unsuccessful or uncertain call requires an explicit disposition. There is no automatic retry.

Host-side search and fetch use the same committed-intent and settlement contract. [Research tools and source policy](research.md)

| Tool | Arguments and result | Retry classification |
| --- | --- | --- |
| read_file | Logical path. Returns UTF-8 content up to 64 KiB. Larger reads fail. | Idempotent against the admitted manifest |
| list_directory | Optional logical directory, empty for root. Sorted immediate names. | Idempotent |
| write_file | Path, text and required expected digest (null for create). Returns verified Artifact metadata. | Idempotent with matching precondition or verified desired state |
| edit_file | Path, expected digest, exact old text, replacement and desired SHA-256. Ambiguous matches and conflicting digests fail. | Idempotent under these preconditions. An uncertain edit requires reconciliation |
| run_shell / run_python | Exact approved program and selected input paths. Returns status, exit code when observed, and bounded sanitized streams. | Never auto-retry |
| run_tests | Selected inputs. Fixed Python unittest discovery from the immutable input snapshot. Empty suites fail. | Safe to retry in a new sandbox |

Logical paths use bounded ASCII components. Hidden, parent, empty and absolute components are rejected. File tools resolve names through the SQLite manifest. Only validated SHA-256 names reach the host filesystem, relative to a pinned directory descriptor. Reads use no-follow, check regular-file type, link count and length, then verify the bytes. The sandbox receives a newly materialized read-only subset of this manifest.

Writes stage a private exclusive temporary file in the blob directory, flush and fsync it, atomically replace the digest path, fsync the directory and reread the verified blob. A directory lock serializes the store-size check and new publication across cooperating store handles. Each text blob is limited to 1 MiB, each logical manifest to 256 files, and the private blob store to 64 MiB of file content, including retained old blobs. A successful file tool returns evidence for the caller's `Repository.settle(..., artifacts=result.artifacts)` transaction. A pre-settlement interruption can leave unreferenced bytes. Reconcile using the admitted operation, expected manifest, desired digest, durable receipt and verified bytes. Atomic replacement covers one file on one filesystem. Sandbox scratch files are discarded on removal. Persistent writes go through the file tools.

## Docker policy and measured behavior

Use the locally cached image `python@sha256:7fbad8e4652eae0186429a6f26cf5b23e27e8c6fd7ac4d0cfd7a6988cdeea1e1` for linux/amd64. It supplies Python 3.11.18, its standard library (including unittest) and /bin/sh. The host harness uses Python 3.12.13. The supervisor requires a trusted Docker executable and an explicitly selected absolute local Unix socket. Pulls are disabled. The Docker client receives a temporary empty configuration and a minimal environment. Program source travels in a private host-created input file. The single host mount is read-only. Writable work is on a 32 MiB tmpfs, with shared memory separately limited to 8 MiB.

The container runs as 65534:65534 with all capabilities dropped, no-new-privileges, network none, read-only root, one CPU, 256 MiB memory, zero extra swap, 64 PIDs and Docker logs disabled. The supervisor drains both streams concurrently and stops at 64 KiB per stream. It discards partial output on overflow and timeout. The execution deadline is bounded by the caller, configured timeout and 30 seconds. The supervisor checks container ownership and force-removes it on exit or interruption. Daemon management operations have their own bounded timeouts. Cleanup failure requires host attention before further dispatch. Run-scoped cleanup checks run/attempt labels, image and deterministic container name before removal. The recovery owner coordinates cleanup with live execution under the same run lock. [Recovery protocol](durability-and-replay.md)

On 28 November 2026, local Docker Desktop on Apple Silicon ran the amd64 image under emulation. The real integration suite observed:

- UID/GID 65534, zero effective capabilities, no-new-privileges enabled, blocked connection to an external test address, failed writes to root and the input mount, and successful reading of a selected file.
- CPU throttle count increased under load. Process creation reached EAGAIN and incremented the PID controller's limit counter. Scratch writes reached ENOSPC at 33,554,432 bytes. A 400 MiB allocation caused Docker to report an OOM kill.
- Shell exit 17 survived in the result. A 10-second sleep hit a one-second deadline. Flooding either output stream produced an output-limit result. Run-scoped cleanup removed a deliberately retained test container and found none on the second pass.
- The host credential canary was absent from the container environment and CLI arguments. A synthetic value assembled inside the container was masked on both output streams.

Run `uv run pytest -q integration` separately on a machine with the pinned image. The integration suite defaults to the macOS Docker Desktop socket and accepts `HARNESS_DOCKER_SOCKET` for another trusted local socket. Routine pytest discovery stays under tests/. Docker is not a hard security boundary. This profile has been exercised on the identified Mac. Docker state, artifacts and local secrets remain under the trusted host's control.
