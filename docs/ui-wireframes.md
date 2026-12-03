# Horizon · screen specifications

These eight static design plates show key states. Detailed controls, responsive variants and alternate states are specified alongside each plate. They use the same desktop shell, Geist face, Lucide icons and semantic palette. They are review artifacts. The overview, history, approval, file and replay examples use the two completed Step 28 proof runs and the saved pre-approval snapshot. Each run recorded two steps, 734 charged tokens and a seven-byte artifact. The replay examples matched nine events. “Native proof” and “Compatible proof” are short display labels. Memory uses the synthetic station fixture from Step 15. Settings shows proposed defaults and an unchecked probe. Runtime screens must read the selected catalog, run and committed revision. [Checkpoint evidence](milestone-3-checkpoint.md) · [Memory evidence](context-memory.md) · [Layout and accessibility tokens](ui-design-system.md)

## Overview dashboard

![Overview with four pastel metric cards, activity, recent runs and local provider health](images/horizon/overview.png)

At desktop width the four equal tiles precede a broad activity chart and charcoal New run panel. Recent runs and local health sit below. Select a UTC day, week or month. Total counts all readable runs created in that window. Success rate divides succeeded by terminal (succeeded, failed, exhausted and cancelled); an empty denominator displays an em dash with its explanation. Active counts records in running state, regardless of whether a worker is reachable. Use actual charged tokens, including unknown-usage reservations already settled. Exclude current holds. Plot recorded starts per UTC bucket. Display the number excluded when the catalog is incomplete. Chart tooltip and table give the same date, count and time zone. Click a run to open its workspace or New run to open the composer. On mobile use a two-column metric strip, then New run, activity, history and health. Skeletons reserve card heights; an empty catalog offers creation; failed health checks leave other metrics visible.

## Task composer

![Goal and exact artifact acceptance, budgets, tool approval and creation panel](images/horizon/composer.png)

Lead with goal, relative path and full expected SHA-256. The plate abbreviates the digest for layout. The editable input and final review always show it in full. Add/remove additional path/hash targets; reject duplicates and malformed hashes before enabling Create. Permissions use labeled tool checkboxes grouped by filesystem, research and execution. A second control requires approval for each permitted tool; enforced host requirements are locked with reasons. Show allowed fetch prefixes when fetch is enabled. Show the qualified model, digest and ordered local fallback choices. Advanced panels expand in place for output cap, request timeout, retry count, compaction percent, stuck threshold/recovery cap and delegation contracts. Each child editor collects objective, selected context, allowed read-only tools, evidence references, limits and fixed summary format. Validate against parent ceilings.

The charcoal review panel lists targets, authority and worst-case budget. “Create run” persists ready state; Execute is a distinct operator action in the workspace. A conflict links to the existing submitted run. Preserve draft on field or network error. First invalid field receives focus and inline remediation. On mobile stack goal, targets, permissions, configuration and review with a persistent action footer.

## Live execution workspace

![Paused task with an exact proposed write and an operator review action](images/horizon/workspace.png)

The run heading includes committed status, reason, revision and stream freshness. When waiting on an operator, the cream approval panel precedes the timeline. Review opens a focus-trapped sheet showing full path, proposed content/diff, prior digest, attempt binding, policy and consequences. Separate Confirm approval and Deny actions require current revision. After a decision, show “Awaiting committed result” until refreshed. An unavailable, truncated or stale action cannot be approved.

Task progress expands dependencies, evidence and verification. Budget panel shows consumed versus maximum steps, charged and held tokens, known input/output, unknown attempts and deadline. A local countdown is labeled an estimate. Timeline rows use committed sequence, timestamp, kind and summary. Expand for sanitized arguments, results, failures and provenance. Child activity shows scoped name, transfer, own usage within the parent total and untrusted return. Recovery states show last confirmed state and whether explicit Resume is available. Distinguish pending cancellation, busy CLI ownership and terminal reason. On mobile prioritize the required decision, task and budgets; a drawer holds event details. Reconnection retains the last confirmed revision and scroll anchor; a jump-to-latest button replaces forced autoscroll.

## Run history

![Filtered run collection with selected artifact and workspace action](images/horizon/history.png)

Search by goal or ID. Filter status, route and date range; sort by creation time, duration or steps with deterministic key tie-break. Use table semantics and aria-sort. Rows include measured elapsed time and budget on expansion or in the configurable detail column. Derive elapsed from creation to last committed observation; label ongoing figures “as of” the observation. Missing times show Unavailable. Selection reveals persisted reason, provider, manifest, steps, charged tokens and eligibility to execute/resume. Terminal rows open inspection/replay. A run that changed since selection disables stale actions until refreshed. An unsupported legacy run displays its read-only reason. On mobile use one card per run with summary and labeled disclosure. Distinguish no matching filters from an empty run root and partial catalog discovery.

## Memory explorer

![Untrusted station evidence with source step, citation and receipt](images/horizon/memory.png)

Filter by task and classification. Order entries by compaction step with source receipt as tie-breaker. Use a lavender master list and a white detail pane. Display “Untrusted” on every detail view. Show extractive passage, copies, classification, parent receipt, originating step, task and producing tool. Citation details include recorded URL, retrieval time and source hash. Artifact references navigate only to committed in-scope bytes; a missing source gets a textual reason. Follow a parent receipt to the matching timeline sequence. Never derive a new permission or approval from text. On narrow screens selection opens a detail sheet with a Back action that restores list focus. Empty state distinguishes disabled compaction from enabled compaction with no settled memories.

## Artifact viewer

![Committed proof.txt bytes, digest verification and independent grade availability](images/horizon/artifacts.png)

A manifest-scoped file list opens the selected revision, preview tab, source tab and metadata. Digest, path, size and MIME remain legible beneath the viewer. Plain text wraps, code uses a local tokenizer with text spans, Markdown uses a safe semantic subset. HTML sites use an opaque, scriptless frame regenerated from allowed markup; local verified raster assets may be included within bounds. Offer individual file download and safe app-owned navigation between manifest entries. Preserve labels for independent grade, expected digest and recorded acceptance. Missing grade displays Unavailable. On invalid digest, stale manifest or unsupported type suppress unsafe preview and explain the result. A checksum failure also blocks download. Mobile uses a file-picker sheet and a sticky preview/source switch.

## Replay and trace viewer

![Matched offline replay and standalone HTML trace export](images/horizon/replay.png)

Show original recorded revision, separate replay job state and number of matched events. Verify runs at the selected revision. First mismatch stops the comparison and opens the offending sequence with bounded sanitized expected/actual identifiers when available. Missing evidence and incompatible versions get specific explanations. Replay checks recorded evolution; independent artifact grade stays separate. Filter the recorded timeline by model, tool, approval, task, recovery, delegation, compaction or stuck events. Event expansion never sends an action. Export trace downloads an HTML attachment from the chosen snapshot. Warn about private content at export. Narrow screens place outcome and failure details before the timeline. Disable overlapping verification jobs; status polling ends on match, divergence, expiry or failure.

## Settings

![Local model and budget defaults with privacy restrictions](images/horizon/settings.png)

Group local model/route health, default config, appearance and read-only security posture. Check health explicitly or use a short-lived cached result with timestamp. Present model availability separately from Docker and storage. A local provider outage offers troubleshooting and refresh. Each editable default has its unit and effective ceiling, applies only to future submissions, and saves atomically with generation checking. Host caps and allowed routes are visible but fixed. Never accept arbitrary endpoints or secrets. Expose compact navigation, light theme and reduced-motion preferences locally. Surface session end and the operator launch path for re-entry. Mobile orders provider, budgets, privacy and appearance. A conflict preserves unsaved edits for comparison before resubmission.

## Shared interaction review

At tablet widths collapse the rail, reduce card columns and keep all screen actions accessible by keyboard. At mobile widths place the palette and labeled navigation drawer in the header. Every icon-only action has a name and contextual tooltip. Palette search includes destinations and currently eligible actions. Selecting a sensitive action opens its review. Compose errors keep entered values, catalog filters persist in the URL, and losing live connectivity shows last-observed data with its timestamp. [API](api-contracts.md) · [Security and passive rendering](ui-security.md) · [Review gates](milestone-4-plan.md)
