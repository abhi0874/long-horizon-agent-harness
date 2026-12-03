import test from "node:test";
import assert from "node:assert/strict";
import {
    catalogFilters,
    catalogQuery,
    defaultFilters,
    citation,
    inspector,
    tokens,
} from "../lib/inspection.ts";
test("opaque run and artifact references survive navigation", () => {
    const key = "a".repeat(64),
        id = "b".repeat(64);
    assert.equal(
        inspector(
            new URLSearchParams({
                screen: "artifacts",
                run: key,
                artifact: id,
            }),
        ),
        ["artifacts", key, id].join(":"),
    );
    for (const q of [
        { screen: "artifacts", run: "../x" },
        { screen: "artifacts", artifact: id },
        { screen: "memory", run: key, artifact: id },
    ])
        assert.equal(
            inspector(new URLSearchParams(q as Record<string, string>)),
            "invalid",
        );
});
test("only explicit web citations are navigable", () => {
    assert.equal(
        citation("https://example.org/source"),
        "https://example.org/source",
    );
    for (const s of [
        "file:///home",
        "javascript:void(0)",
        "//example.org",
        "https://user@example.org",
    ])
        assert.equal(citation(s), null);
});
test("source highlighting preserves every input character", () => {
    const s = 'const label = "<img>"; // return';
    assert.equal(tokens(s).join(""), s);
    assert(tokens(s).includes("const"));
});

test("catalog URLs round-trip all filters and exclude unrelated query values", () => {
    const f = {
        q: "report & proof",
        status: "paused",
        route: "native",
        sort: "steps",
        order: "asc",
        from: "2026-01-02",
        to: "2026-01-03",
    };
    assert.deepEqual(catalogFilters(catalogQuery(f)), f);
    const invalid = catalogFilters(
        new URLSearchParams(
            "from=2026-02-30&to=bad&sort=invalid&status=wrong&ticket=private",
        ),
    );
    assert.deepEqual(invalid, defaultFilters);
    assert.equal(catalogQuery(invalid).toString(), "");
});
