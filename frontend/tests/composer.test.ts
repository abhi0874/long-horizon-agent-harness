import assert from "node:assert/strict";
import test from "node:test";
import { initialDraft, issues, type Limits } from "../lib/composer.ts";

const limits: Limits = {
    default_config: {
        provider: "ollama",
        model: "qwen3.8:latest",
        max_steps: 8,
        max_tokens: 32000,
        max_output_tokens: 512,
        timeout_s: 30,
        time_limit_s: 120,
        max_retries: 1,
        stuck_recoveries: 0,
    },
    ceilings: {
        max_tokens: 32000,
        max_output_tokens: 1024,
        time_limit_s: 600,
        max_steps: 12,
    },
    routes: ["native", "compatible"],
    tools: ["write_file", "read_file", "shell"],
    approval_required: ["shell"],
    restrictions: [],
};

function draft() {
    const result = initialDraft(limits);
    result.goal = "Write the status file.";
    result.target = { path: "reports/status.txt", sha256: "a".repeat(64) };
    return result;
}

test("default draft uses the qualified provider and scoped write permission", () => {
    const d = draft();
    assert.deepEqual(issues(d, limits), {});
    assert.deepEqual(d.policy.allow, ["write_file"]);
    assert.equal(d.config.fallback_order, null);
    assert.deepEqual(
        issues(
            {
                ...d,
                config: { ...d.config, fallback_order: "native,compatible" },
            },
            limits,
        ),
        {},
    );
});
test("composer rejects ceilings and budgets that cannot cover the selected request", () => {
    const d = draft();
    Object.assign(d.config, {
        max_steps: 13,
        max_tokens: 511,
        timeout_s: 121,
        max_retries: 0,
        fallback_order: "compatible,native",
    });
    assert.deepEqual(Object.keys(issues(d, limits)).sort(), [
        "fallback_order",
        "max_output_tokens",
        "max_steps",
        "timeout_s",
    ]);
});
test("unqualified provider and permissions outside the launch policy are rejected", () => {
    const d = draft();
    Object.assign(d.config, { provider: "gemini" });
    d.policy.allow.push("shell");
    assert.deepEqual(Object.keys(issues(d, limits)).sort(), [
        "permissions",
        "provider",
    ]);
    d.policy.require_approval.push("shell");
    assert.equal(issues(d, limits).permissions, undefined);
    d.policy.allow.push("unlisted");
    assert.ok(issues(d, limits).permissions);
});
test("artifact validation rejects traversal, repeated names and incomplete digests", () => {
    const d = draft();
    d.subtasks.push(
        { ...d.target, path: d.target.path.toUpperCase() },
        { path: "../escape", sha256: "abc" },
    );
    assert.deepEqual(Object.keys(issues(d, limits)).sort(), [
        "hash2",
        "path1",
        "path2",
    ]);
});
