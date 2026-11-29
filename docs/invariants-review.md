# Step 10 state-invariants review

Reviewed the Step 7–9 execution paths in the current checkout against the [state machine](state-machine.md), [durability protocol](durability-and-replay.md), [persistence contract](persistence.md) and [security boundaries](security-and-threat-model.md). Git had no commits, so historical per-step diffs were unavailable. Each row records a verified property of the implemented local harness.

| Invariant | Implementation | Regression evidence |
| --- | --- | --- |
| Commit before dispatch | `Repository.reserve` commits the attempt and charge before `Engine._generate` or `Engine._tool` dispatches. Ollama verifies its digest within generation. | `test_multistep_script_atomic_plan_and_deterministic_hash`, `test_local_completion_contract`, `test_sigkill_resume_and_offline_replay` |
| Atomic state, result and audit | `Repository.settle`, `_transaction` and `_event` share one SQLite transaction. The committed manifest controls visibility. | `test_atomic_failure_in_admission_and_settlement` injects a journal failure. `test_sigkill_resume_and_offline_replay` kills a process inside settlement. |
| Legal transitions and duplicate settlement | `_change` checks revision, time and terminal state. `settle` returns an existing receipt before mutation. | `test_illegal_edits_and_transitions_leave_no_trace`, `test_approval_settlement_and_completion` |
| Step, token, retry and time limits | `reserve` checks cumulative charges and retry ordinal. `settle` charges unknown or late usage conservatively. `Engine._recover_attempt` retains the original deadline and frozen request. | `test_transient_retries_keep_identity`, `test_restart_clock_preserves_full_unknown_charge`, `test_request_timeout_charges_hold_and_keeps_reported_usage`, `test_clock_rollback_during_publication_keeps_old_manifest` |
| Attempt-specific approval | `Repository.decide` grants the immutable operation. `reserve` binds and consumes the grant. `Registry._dispatch` checks the consumed attempt. | `test_approval_decision_is_exact_and_durable`, `test_approval_expiry_at_commit_leaves_request_unconsumed`, `test_registry_through_repository` |
| One executor | `Owner.hold` flocks a stable inode. `Engine._session` covers execution and recovery. Tool dispatch also holds ownership and claims admission once. | `test_competing_resume_rejected_until_owner_dies`, `test_registry_through_repository` |
| Uncertain effects | `Engine._recover_attempt` leaves uncertain shell programs and ambiguous edits paused. Cleanup checks run, attempt and image before continuation. | `test_uncertain_shell_is_never_repeated`, `test_interrupted_edit_requires_complete_proof`, Docker `test_run_scoped_orphan_cleanup` |
| Single tested publication | `Workspace.receipt` binds the attempt, manifests and artifact. `Engine._publication` verifies bytes and preconditions before settling the original intent. | `test_sigkill_resume_and_offline_replay` checks calls and receipts at five crash boundaries. `test_damaged_attempt_receipt_pauses_without_publication` checks conflicting proof. |
| Offline replay and divergence | `replay`, `RecordedRegistry` and `CheckedStore.committed` reconstruct decisions against an isolated database and compare each event, then the final hash. | `test_replay_first_difference_is_sanitized`, `test_sigkill_resume_and_offline_replay` check first mismatch, disabled live calls and unchanged source artifacts. |
| Secret exclusion | `Repository.record`, `_operation`, `settle` and `Credentials.redact` protect persistence. Replay rejects indispensable redacted inputs and bounds diagnostics. | `test_persistent_redaction`, `test_redacted_model_input_stops_replay_and_never_reaches_disk` inspect checkpoint, WAL/SHM, replay files and errors. |

## Corrections

- Model submission previously contacted Ollama before admission. Digest lookup now starts inside the admitted call and shares its deadline.
- A new registry previously forgot that an open attempt had already dispatched. All registries now share the admitting handle’s single-use dispatch permission. A reopened handle must enter recovery.
- Late complete usage previously released reserved tokens. Settlement now retains the reported counts and charges at least the full hold.
- A backward clock during publication could commit task success, and rollback during generation could leave a successful proposal available to recovery. Both outcomes now pause atomically at settlement. Approval and internal validation recheck time at the decision boundary.

## Limits

The tests cover cooperative processes on local macOS storage and the tested Docker configuration. The operator, host clock across downtime, provider usage reports and filesystem durability are trusted. Process-kill tests exercise SQLite and publication boundaries. Power loss, distributed ownership and universal exactly-once effects are outside the evidence. Replay requires retained inputs, verified blobs and compatible decision logic. A historical trace affected by a corrected decision can legitimately diverge. Secret tests cover configured literal credentials and recognized sensitive fields.

## Local verification · November 28, 2026

Locked sync and lockfile validation, Ruff lint and format, strict mypy and Git whitespace checks passed. Pytest passed 203 routine tests with 83% package coverage including branches. All 11 Docker integration tests and all four offline mock evaluations passed. Gitleaks 8.30.1 found no leaks in the 60 tracked and candidate files. These results describe local runs.
