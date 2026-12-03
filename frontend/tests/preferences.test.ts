import test from "node:test";
import assert from "node:assert/strict";
import { budgetValue, compactPreference } from "../lib/preferences.ts";

test("budget defaults require bounded positive whole numbers", () => {
    for (const input of ["", "0", "21", "1e1", "2.3", "-1", " 2"])
        assert.equal(budgetValue(input, 20), null);
    assert.equal(budgetValue("20", 20), 20);
});
test("only the explicit compact preference collapses navigation", () => {
    assert(compactPreference("compact"));
    for (const value of [null, "expanded", "invalid"])
        assert(!compactPreference(value));
});
