# Loop and stuck detection

Set `HARNESS_STUCK_THRESHOLD` to an integer from 2 through 100 before submitting a new run. Leaving it unset preserves the historical loop. `HARNESS_STUCK_RECOVERIES` sets the run-wide correction allowance from 0 through 8 and defaults to 2. Zero requests an immediate pause on detection. Both settings are frozen with the run.

## What counts as progress

The engine inspects committed receipts before selecting the next model request. Each active task and delegated scope has its own history. A new evidence fingerprint, a changed and previously unseen artifact manifest, a newly observed plan structure, or a task completion or delegation handoff breaks a streak. A repeated fetch with changed extracted text therefore counts as progress. Request identifiers, retrieval times, token consumption, plan revision numbers and compaction calls do not. For plan comparison the engine uses task IDs, statuses, dependencies and acceptance conditions. For evidence it hashes the tool, observed data and file or directory subject. Original receipts retain provenance.

Within a streak, the following rules apply in order:

| Condition | Recorded reason |
| --- | --- |
| Threshold consecutive publications leave the manifest unchanged | Redundant writes |
| Threshold consecutive failed receipts | Repeated failures |
| Threshold identical action fingerprints | Repeated action |
| An ordered group of two through four actions repeats the threshold number of times | Cyclic actions |
| Four times the threshold in observations without progress | Unchanged task and evidence |

Model proposals that dispatch a tool count at tool settlement. Failed model calls can contribute directly. Existing fail-fast policy, malformed-response limits, deadlines and unknown-outcome rules can terminate or pause work before a streak forms.

## Recovery, budgets and restart

The first corrective request includes feedback to change approach using existing evidence. Subsequent corrections ask for a scoped replan. Normal validation still decides whether a plan or tool action is legal. Evaluation task membership stays fixed and a child cannot edit the parent plan. Corrections start a fresh observation streak. Previously seen evidence and the count of corrections persist. Once the allowance is spent, the next detection pauses the run.

Settlement atomically records compact progress signals in `progress_v1` alongside usage, state and journal evidence. A corrective model intent records `stuck_v1` with the reason, triggering step and correction number. Diagnostics contain fixed labels, counters and digests. Each corrective call needs a fresh parent reservation and any applicable child allocation. An ordinary malformed-output repair or intervening compaction remains separately charged. The engine suppresses transport retries on the corrective request. If the owning process dies with that request unsettled, recovery charges its full hold and pauses. A committed correction is reused. Offline replay recomputes the decision from recorded inputs.

A changing but irrelevant observation can appear productive. A quiet workspace can be a legitimate wait. The detector has no independent knowledge of either situation. Its counters identify a reason to intervene. Operators choose the threshold to suit the task. The detector scans run receipts at decision boundaries, and the tested cycles have periods at most four.

## Local smoke · November 29, 2026

With the qualified local server running, execute `uv run --locked python smoke/stuck.py .runs/stuck-example` using a fresh directory. The operator task polls an empty workspace for an absent file. The threshold is 2 and the recovery allowance is 1. The test records the observed disposition even when the model stops before detection.

An initial driver error stopped setup before inference. In the first inference trial, local `qwen3.8:latest` supplied a dot as the root directory. Path validation rejected it after one charged model step and 803 tokens. Five events replayed. The next trial specified the supported empty-string root. The first list established evidence and two unchanged lists triggered feedback after step 6. The model kept polling. After two more unchanged lists, the engine paused at 10 steps (five model and five tool attempts), with 6,422 charged tokens and 23 matching offline replay events. The single corrective model call was step 7. These observations describe a controlled local task.
