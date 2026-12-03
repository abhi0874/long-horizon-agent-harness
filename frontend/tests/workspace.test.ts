import test from "node:test";
import assert from "node:assert/strict";
import {
    commits,
    Frames,
    remaining,
    terminal,
    StreamReset,
    type JournalEvent,
} from "../lib/workspace.ts";
const event = (seq: number): JournalEvent => ({
    run: "r",
    seq,
    group: "tool",
    kind: "settled",
    summary: "settled",
    task: null,
    attempt: null,
    at_us: "123456789",
    truncated: false,
});
const frame = (seq: number) =>
    "id: " +
    seq +
    "\nevent: commit\ndata: " +
    JSON.stringify(event(seq)) +
    "\n\n";
test("stream decoder accepts fragmented records, heartbeats and coalesced commits", () => {
    const f = new Frames("r"),
        buf = frame(2).replaceAll("\n", "\r\n");
    assert.deepEqual(f.push(": heartbeat\n\n" + buf.slice(0, -2)), []);
    assert.deepEqual(f.push(buf.slice(-2) + frame(3)), [event(2), event(3)]);
});
test("reconnection discards duplicates, rejects gaps and cross-run frames", () => {
    assert.deepEqual(commits([event(4)], [event(4), event(5)], "r", 4), [
        event(4),
        event(5),
    ]);
    for (const row of [event(6), { ...event(5), run: "other" }])
        assert.throws(() => commits([], [row], "r", 4), StreamReset);
});
test("reset, malformed, oversized and inconsistent envelopes require a new snapshot", () => {
    for (const input of [
        "event: reset\ndata: {}\n\n",
        frame(1).replace("id: 1", "id: 2"),
        frame(1).replace('"seq":1', '"seq":null'),
        frame(1).replace('{"run"', "{untrusted"),
        "x".repeat(9000),
    ])
        assert.throws(() => new Frames("r").push(input), StreamReset);
});
test("remaining budget accounts for holds, overruns and counters beyond numeric precision", () => {
    assert.equal(remaining("9007199254741001", "9007199254740992", 3), "6");
    assert.equal(remaining(5, 6), "0");
});
test("paused runs keep watching, all four terminal states finish streaming", () => {
    for (const s of ["succeeded", "failed", "cancelled", "exhausted"] as const)
        assert.equal(terminal(s), true);
    for (const s of ["ready", "paused", "running"] as const)
        assert.equal(terminal(s), false);
});
