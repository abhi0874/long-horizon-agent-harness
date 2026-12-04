import test from "node:test";
import assert from "node:assert/strict";
import { count, successRate, utc } from "../lib/model.ts";
test("rates use completed terminal observations", () => {
    assert.equal(successRate(2, 3), "66.7%");
    assert.equal(successRate(0, 0), "—");
    assert.equal(successRate(0, 5), "0%");
});
test("large counters retain precision", () =>
    assert.equal(count("9007199254740993"), "9,007,199,254,740,993"));
test("bucket labels preserve UTC boundaries", () => {
    assert.equal(utc("0", "day"), "00:00");
    assert.equal(utc("0", "month"), "1 Jan");
});

test("text and focus tokens meet AA contrast on their assigned surfaces", async () => {
    const { readFile } = await import("node:fs/promises");
    const css = await readFile(
        new URL("../app/styles.css", import.meta.url),
        "utf8",
    );
    function token(name: string) {
        const value = css.match(
            new RegExp("--" + name + ":\\s*(#[a-f0-9]+)"),
        )?.[1];
        assert.ok(value);
        return value;
    }
    function luminance(hex: string) {
        const raw = hex.slice(1);
        const rgb = (
            raw.length === 3
                ? raw
                      .split("")
                      .map((c) => c + c)
                      .join("")
                : raw
        )
            .match(/../g)!
            .map((s) => parseInt(s, 16) / 255)
            .map((s) =>
                s <= 0.04045 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4,
            );
        return 0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2];
    }
    function contrast(a: string, b: string) {
        const v = [luminance(a), luminance(b)].sort((a, b) => b - a);
        return (v[0] + 0.05) / (v[1] + 0.05);
    }
    for (const surface of ["white", "canvas", "blue", "cream", "lavender", "sage"]) {
        assert(contrast(token("ink"), token(surface)) >= 4.5);
        assert(contrast(token("muted"), token(surface)) >= 4.5);
        assert(contrast(token("focus"), token(surface)) >= 3);
    }
    assert(contrast(token("white"), token("panel-dark")) >= 4.5);
    assert(contrast(token("rail-text"), token("rail")) >= 4.5);
    assert(contrast(token("line-strong"), token("white")) >= 3);
    assert(contrast(token("blue"), token("rail")) >= 4.5);
});
