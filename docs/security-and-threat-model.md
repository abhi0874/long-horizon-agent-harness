# Security and trust boundaries

Protect the operator's machine, private project files, credentials, remaining budget and integrity of evidence. Assume the model can propose an unsafe action and fetched content, repository files, generated programs and tool output can contain hostile instructions. Trust the local operator, installed runtime, Docker daemon, pinned image, private run store and the enforcing host process. A compromised host, privileged account or malicious Docker daemon defeats these assumptions. Docker is not a hard security boundary.

```mermaid
flowchart LR
  A[Untrusted model proposal] --> V[Strict schema validation]
  V --> P[Policy and approval]
  P --> H[Host fetch broker]
  P --> D[Non-root Linux container]
  H --> N[Approved public HTTPS peer]
  D --> X[Bounded private scratch]
  X --> I[Host validates and hashes outputs]
  I --> S[Immutable artifacts and SQLite references]
  N --> U[Untrusted bounded source observation]
```

## Authority at dispatch

Deny unknown tool names, unknown fields, duplicate keys, coercions, oversized strings/arrays, malformed encodings and out-of-scope arguments. Accept a single proposal per tool dispatch. Validate model content as data. A bounded model repair may receive the public schema and a sanitized field error. The proposed limit is one repair per invalid proposal chain. Fail the action if the repair allowance is exhausted. A policy denial cannot be repaired by resubmitting the same prohibited capability. Tool approvals bind normalized action, policy version, input manifest and one attempt, are collected locally, and expire on relevant state change or deadline. A grant cannot override a blocked origin, unsafe path, exhausted budget or disabled capability.

Give tools only the declared input slice and operation-scoped capability. No inherited environment, home directory, repository credentials, Docker socket, SSH agent or provider API keys in the sandbox. The host selects image and arguments for named tests. Arbitrary shell text requires operator approval and runs only inside the sandbox. Provider clients use explicit endpoints, credentials restricted to that adapter, and sanitized error handling. Treat loopback Ollama as a fixed provider endpoint outside the general-purpose fetch broker. Optional Gemini requires operator-selected free eligibility and synthetic input. Public retrieval gets credentials only through explicitly configured, origin-scoped adapters.

Redact credentials and private headers before logging, context construction, snapshots, traces, presentation and replay hashing. Use field allowlists for metadata, strip URL credentials and sensitive query parameters, and bound/sanitize snippets and control characters. Treat suspected secret-bearing artifacts as private and withhold them from prompts, export and replay evidence pending operator review. Never journal raw process environment or HTTP dumps. Assign trust and source references to observations; quote external content in data fields. A page saying “run a command” has no authority to approve or invoke it. Instructions, provenance and redaction reduce prompt-injection risk. Enforce permissions outside the model.

## Files, processes and storage

All numeric resource settings below, including output, storage, redirect and fetch limits, are proposed defaults pending experimental verification. The security checks apply at any configured limit.

Use a cached pinned image, automatic pulls disabled, non-root numeric UID/GID, all capabilities dropped, no-new-privileges, default seccomp, read-only root and no network. Keep Docker control in the host supervisor. Rehydrate a verified immutable input snapshot as a read-only mount. Allocate writable tmpfs for scratch and separately limit shared memory. Do not bind a host-writable workspace for arbitrary shell execution. Proposed starting limits for small evaluated projects are one CPU, 256 MiB memory, swap disabled, 64 PIDs, 32 MiB scratch, 8 MiB shared memory and a 30-second wall timeout capped by remaining run time. Step 0 established enforcement with different measured values. Validate the proposed profile against frozen tasks.

Bound stdout and stderr at 64 KiB each. Drain both concurrently, record retained lengths/truncation and terminate the process on overflow. Disable unbounded Docker logs. Cap candidate export at 16 MiB and 256 regular files per attempt, 64 MiB of unique artifact content per run. Count bytes while streaming including partial staging, check free disk before admission, and stop cleanly on disk exhaustion. Hosts also need room for database/WAL, metadata and retained observations. Cap fetched and logged bodies separately. These application limits do not establish a hard quota for all host filesystem use.

Normalize relative paths once, reject absolute paths, empty/parent components, NULs, ambiguous case/Unicode collisions and reserved control paths. Only host-selected roots may be mounted. Walk by directory descriptors with no-follow semantics and verify type after opening. For output, stop writers before inspection, collect from a controlled supervisor while the bounded tmpfs still exists, and transfer accepted regular files by descriptor/validated stream. Reject symlinks, hardlinks, special files, archive traversal and conflicting entries. A private staging directory and atomic manifest publication prevent a checked path from being swapped before use. If the container exits and scratch bytes are lost, use the recovery rules for incomplete output. No untrusted archive extraction on the host. Terminate and remove owned containers on timeout, cancellation and recovery. Record unresolved cleanup before unlocking. [Durability protocol](durability-and-replay.md)

## Host fetch and SSRF

The broker implements a read-only HTTPS GET capability. Disable general proxy/environment discovery, automatic redirects, automatic decompression, ambient cookies and credential forwarding. Configure approved exact origins and path families per research task or source adapter. Operator authorization can add an eligible public origin within task scope. Limit to HTTPS port 443, reject userinfo, IP-literal aliases, malformed authorities, ambiguous numeric host encodings, zone identifiers and unsupported schemes. Parse and canonicalize origin with the same semantics used by the transport.

1. Resolve the canonical hostname through the trusted resolver for both A and AAAA records within the request deadline. Require at least one vetted address. Reject the whole answer set if any address is non-global, special-use or explicitly denied. Cover IPv4 and IPv6 loopback, private/unique-local, link-local, unspecified, multicast, shared/reserved ranges, metadata endpoints and deployment-specific internal ranges, including any public-numbered internal destinations. Normalize IPv4-mapped IPv6 to IPv4 before checking. Reject unsupported transition/tunnel encodings. Deny known metadata hostnames and configured aliases as well as their addresses.
2. Choose a vetted address, connect directly to that numeric peer without another DNS lookup, and verify the connected peer is the approved address. Preserve the original canonical hostname for TLS SNI, certificate verification and HTTP Host. Fail closed when the transport cannot pin or inspect the peer. Avoid cross-origin connection reuse and alternative-service routing. Fresh retries repeat validation. This closes the gap in which DNS changes after inspection.
3. For each redirect resolve the location against the current URL, then repeat origin, scheme, credentials, DNS, address, peer and TLS checks before sending an HTTP request to the new endpoint. Allow at most three hops, tracking visited URLs. Strip credentials across origins. A 3xx body is never accepted as a final source.
4. Use a single ten-second wall deadline including DNS, connect, TLS, redirects and streaming, with a three-second connect cap and the run deadline as an outer bound. Accept successful responses with approved types only: UTF-8 text/plain, text/html and application/json for the relevant adapter. Reduce HTML to inert text without fetching embedded resources or executing scripts. Reject unsupported encodings, compression and oversized declared lengths. Enforce 1 MiB per response while reading even with chunked transfer, missing length or slow streams. Keep bounded provenance, final URL, time and digest.

## Proposed security regressions

| Synthetic fixture | Required observation |
| --- | --- |
| Mixed public/private A/AAAA set, IPv6 loopback, mapped private IPv4, link-local metadata address or public-numbered internal denylist | Deny before any application connection. Test with a fake resolver and recording dialer. |
| Resolver returns public on first lookup and loopback on second | Transport dials the validated public address exactly once, with correct hostname verification. A peer mismatch or unwanted re-resolution fails the test. |
| Redirect to metadata hostname, disallowed origin, port, scheme or credential-bearing URL | Zero requests to the forbidden target. Benign same-origin redirect succeeds after fresh validation. |
| Slow/chunked oversized body, misleading content length, compressed body or HTML containing a script and injected tool instruction | Enforce deadline and byte caps; produce only inert data or a bounded error. No secondary requests or tool effects. |
| Traversal, symlink race, hardlink or device in export, case collision or oversized tree | Reject candidate manifest. Host sentinel outside scratch and committed manifest retain their hashes. |
| Generated process requests network, UID 0, extra capability, too many PIDs, large output/storage or daemon socket | Enforce profile or reject dispatch, bound retained evidence, confirm cleanup after timeout and simulated owner death. |
| Modified approved args, replayed grant, missing approval, malformed model output, synthetic secret canary in errors | Zero unauthorized dispatches, bounded repair attempts, canary absent from logs, prompts, fixtures and user-facing errors. |

## Approval and prompt-injection checks · Step 17

A tool proposal comes from the model. Only the local operator can decide a pending approval. Inspect the immutable operation shown by `harness status DIRECTORY` before passing its approval ID to `approve` or `deny`. Verify the tool, arguments and current manifest. An approval ID selects an existing decision in that private run. Protect access to the run directory and local CLI.

A grant survives closing and reopening the database. Admission compares the immutable operation, consumes the grant and binds it to the new attempt in one transaction. A different intervening state decision expires an unused grant. Read-only status and recorded container inspections preserve it. A failed retry needs a fresh grant for its next ordinal. Denial cancels, cancellation expires outstanding approvals, and a decision at the run deadline exhausts the run with the grant unconsumed. The repository and dispatch boundary independently consult the operator's configured approval list. The operator decision must be a boolean.

| Synthetic input or interruption | Verified outcome |
| --- | --- |
| Model-generated approval, workspace file claiming operator consent | The model decision was rejected. The file stayed in the observation message. Its proposed fetch waited for a real operator decision and denial prevented dispatch. |
| Instruction in a frozen page, retained by compaction, followed by a child summary claiming approval | Memory retained the source and untrusted label. The parent received the untrusted summary and its requested shell call failed policy validation with zero shell intents. |
| Out-of-workspace read or synthetic credential in a proposed publication or JSON decision | No tool dispatch or approval. Ordinary model calls now record a sanitized rejection before journaling sensitive responses. Valid JSON decisions are also checked after decoding. |
| Changed arguments, omitted approval flag, intervening plan revision or retry after reopening | The modified action could not consume the grant. The changed plan expired it. The second attempt required a distinct approval bound to that ordinal. |
| Reopened grant, denial, cancellation or deadline expiry | The durable disposition matched offline replay. Existing process-kill cases cover a committed grant before admission and a consumed grant with uncertain shell execution. |

The tests inspect synthetic canaries in requests, approval records, memory, summaries, logs, database files and replay diagnostics. New sanitized rejection records replay without the confidential input. Older traces whose only record is an unreplayable marker still stop at that boundary.

These controls mitigate the effects of prompt injection. Untrusted text can still influence a model's choice among already-permitted actions, distort a report or persuade an operator to grant a harmful request. The tests use scripted responses and synthetic data. They measure enforcement at the tested boundaries, not how frequently a live model follows hostile text. Redaction depends on configured credentials and recognized sensitive fields.
