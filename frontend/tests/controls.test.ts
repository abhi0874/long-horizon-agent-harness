import test from "node:test";
import assert from "node:assert/strict";
import { commandBody, eligible, type Proposal } from "../lib/controls.ts";
import type { Wire } from "../lib/model";
const run: Wire["RunView"] = {
    key: "one",
    id: "run",
    revision: 3,
    status: "paused",
    phase: "await_approval",
    goal: "Write proof",
    config: null,
    reason: null,
    created_us: "0",
    elapsed_us: null,
    manifest: "manifest",
    owner: "unknown",
    inspect_only: false,
    selectable_actions: ["cancel", "approve", "deny"],
    budget: {
        charged_steps: 1,
        charged_tokens: 10,
        held_tokens: 0,
        reported_input: 9,
        reported_output: 1,
        unknown_usage_attempts: 0,
        max_steps: 10,
        max_tokens: 100,
        observed_us: "1",
        deadline_us: "100000",
    },
};
const approval: Wire["ApprovalView"] = {
    id: "approval",
    operation_id: "op",
    task_id: "task",
    ordinal: 1,
    arguments: { path: "proof.txt" },
    tool: "write_file",
    manifest: "manifest",
    policy_version: "1",
    status: "pending",
    requested_us: "0",
    binding: "binding",
    decidable: true,
};
const proposal: Proposal = { run, approval, kind: "decision" };
test("approval submits the reviewed identifier, binding and revision", () => {
    assert(eligible(proposal, run, [approval], "approve", 90));
    assert.deepEqual(commandBody(proposal, "approve"), {
        decision: "approve",
        binding: "binding",
        expected_revision: 3,
    });
    for (const change of [
        { id: "replaced" },
        { binding: "replaced" },
        { operation_id: "other" },
        { ordinal: 2 },
        { status: "consumed" },
        { decidable: false },
    ]) {
        assert.equal(
            eligible(
                proposal,
                run,
                [{ ...approval, ...change }],
                "approve",
                90,
            ),
            false,
        );
    }
});
test("expired, stale and out-of-scope decisions fail closed", () => {
    for (const action of ["approve", "deny"] as const) {
        assert.equal(eligible(proposal, run, [approval], action, 100), false);
        for (const change of [
            { revision: 4 },
            { key: "other" },
            { manifest: "changed" },
            { inspect_only: true },
            { selectable_actions: [] },
        ]) {
            assert.equal(
                eligible(
                    proposal,
                    { ...run, ...change },
                    [approval],
                    action,
                    90,
                ),
                false,
            );
        }
    }
});
test("operator controls require the precise selected action and revision", () => {
    const p: Proposal = { kind: "cancel", run };
    assert(eligible(p, run, [], "cancel", 101));
    assert(!eligible(p, run, [], "resume", 90));
    assert.deepEqual(commandBody(p, "cancel"), { expected_revision: 3 });
});
