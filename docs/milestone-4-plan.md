# Milestone 4 · scope freeze

This document preserves the design-time plan. The implementation, verified results and remaining limitations are recorded in the [Milestone 4 checkpoint](milestone-4-checkpoint.md).

The deliverable is a single-user local web companion to the MIT V3 CLI. Scope consists of the eight [screens](ui-wireframes.md), [design system](ui-design-system.md), [HTTP contracts](api-contracts.md), [architecture](ui-architecture.md) and [security controls](ui-security.md). Browser delivery targets current desktop Chromium, Firefox and Safari, plus responsive touch layouts. Qualification begins on the existing Apple Silicon host. Cloud inference, remote serving, accounts, schedulers, cross-run search of private file contents, free-form shell/SQL consoles and a replacement database are outside this milestone. No V3 experiment is rerun or reinterpreted by this design.

## Dependency decision

Proposed exact direct pins for the first implementation lock are listed below. Python remains 3.12 with the existing Pydantic 2.14.4 and uv lock; add the web server as an optional dependency group. Frontend assets build once with a separate immutable npm lock and run offline. Check peer ranges, notices, advisories, offline font inclusion and reproducibility before adopting the pins. Security-driven pin revisions require an explicit maintenance note. No dependency installation or compatibility test was performed for Step 30.

| Use | Candidates |
| --- | --- |
| Static UI and types | next 16.4.6, react and react-dom 19.3.1, typescript 5.9.3 |
| Styling | tailwindcss and @tailwindcss/postcss 4.3.5; shadcn CLI 4.23.1 for build-time source generation. Review and vendor the selected component sources, record their registry content hashes and lock generated primitive dependencies. |
| Charts, icons, type | recharts 3.10.1, lucide-react 1.73.0, @fontsource-variable/geist 5.3.0 |
| API | fastapi 0.165.0, uvicorn 0.55.0, existing sqlite3, redactor and domain types |
| QA | Reuse pytest, Ruff, mypy and Gitleaks. Lock browser testing tools and browser revisions in the first tooling change. Use the browser's fetch and ReadableStream APIs for authenticated SSE. |

The JS candidates use locally observed package metadata, except shadcn, whose pin was checked against npm. Server pins were checked against PyPI. These upstream packages use permissive open-source licenses; retain font and icon notices in the distributed bundles. [FastAPI](https://pypi.org/project/fastapi/) · [Uvicorn](https://pypi.org/project/uvicorn/) · [shadcn](https://www.npmjs.com/package/shadcn)

## Implementation sequence and exit gates

| Order | Work after design approval | Evidence required before moving on |
| --- | --- | --- |
| 1 | Extract shared CLI command service and add optional, between-settlements worker yield. Add bounded read projections. | Same CLI output, policies, costs and replay hashes on identical synthetic inputs. 377 baseline tests, 13 Docker cases, 64 offline evaluations and 76 archived replays continue to pass. Historical unknowns stay unknown. |
| 2 | Build loopback session, catalog, read API, submit and worker lifecycle. | Exercise typed OpenAPI examples and rejected inputs, same-request retries, CLI/web ownership races, revision conflicts, restricted endpoints and stale grants. Kill actual workers before/after admission, publication and settlement. Zero duplicate tested writes and no budget resets. |
| 3 | Implement static shell, composer, overview, history and live workspace. | Mock CI creates a run, validates the target, waits for approval, denies one run and approves another. Refresh/reconnect does not repeat commands. Disconnect between snapshot and stream and mid-frame; deduplicated sequences match SQLite including CLI writes. |
| 4 | Add memory, artifact, replay, trace and settings screens. | Check untrusted memory provenance, read-only child scope, malformed document rendering and standalone trace downloads. Replay with network/provider/tool dispatch disabled. Compare original manifest, journal and blobs before and after. Exercise missing evidence and first divergence. |
| 5 | Visual, security and release qualification. | Screenshot all eight screens at 1440, 1024 and 390px plus 320px reflow. Check 200% zoom, keyboard-only navigation, reduced motion, contrast, screen-reader approval review, focus restoration and empty/loading/stale/error states. Run hostile origin and passive preview tests, canary scans across frontend build, logs and exports, and all existing regression gates. |

## Acceptance and risk decisions

- For overview, recompute each displayed value from test databases at the recorded revisions. Compare exact totals, all terminal denominators, UTC bins, unavailable observations, excluded-store count and ordering. Grade artifact validation and replay separately from run termination.
- For concurrent operations, race CLI, two web tabs and a restarted supervisor. At most one mutator owns a run. Reject stale arguments before admission; active cancel remains pending through a bounded operation. Verify the resulting session replays, including crash after cancel acknowledgement and before commit. If cooperative cancellation cannot preserve historical replay, block that implementation gate.
- Slow SSE clients must respect stream, page and time bounds. Exercise long journals, a full catalog and unavailable Docker/Ollama. Check WAL snapshots are released while clients idle. Report measured peak memory, latency and rejected work on the qualified host before making performance claims.
- A foreign page, Host mismatch, expired ticket, spoofed Origin, replayed CSRF proof from another session, asset URL or unsafe preview must never trigger an engine command. Check fixture canaries, attempted path substitutions, terminal escape characters, remote URLs and manifest changes. Publish only synthetic design assets and reports.
- Install host CLI without the web extra, then install the web extra in a clean environment. Block outbound network at runtime. Check default CSP, static routing, self-hosted fonts and localhost-only model access. Use synthetic mock runs for routine CI and a separate local Ollama acceptance run with verified published bytes, a real approval and offline replay. Hosted CI and runtime web security remain unverified until implementation.
- Design review checked the released V3 interfaces for lock scope, safe reads, journal sequence/revision equality, attempt charging, approval binding and manifest-only reads. Remaining engineering risks are the cancel/yield boundary, resource-bounded reads across multiple stores, safe filesystem identity under races, and browser-specific opaque preview behavior. Each has a test gate above. Milestone 4 adds presentation and operator commands while leaving historical schema and replay formats intact.
