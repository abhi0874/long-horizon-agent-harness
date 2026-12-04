import { checkTargets, launchBrowser, captureScreenshots, browserName } from "./test-browser.mjs";
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { createInterface } from "node:readline";

import { once } from "node:events";
const backend = spawn("../.venv/bin/python", ["tests/backend.py"], {
    stdio: ["pipe", "pipe", "inherit"],
});
const lines = createInterface({ input: backend.stdout })[
    Symbol.asyncIterator
]();

let browser;
try {
    const { value: launch } = await lines.next();
    const origin = new URL(launch).origin;
    browser = await launchBrowser();
    const page = await browser.newPage({
        viewport: { width: 1440, height: 900 },
        reducedMotion: "reduce",
    });
    const external = [],
        errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    await page.route("**/*", (route) => {
        if (new URL(route.request().url()).origin !== origin) {
            external.push("external request");
            return route.abort();
        }
        return route.continue();
    });
    // History and overview are independent reads. Let history finish first.
    const overviewGate = Promise.withResolvers();
    await page.route("**/api/v1/overview?*", async (route) => {
        await overviewGate.promise;
        await route.fallback();
    }, { times: 1 });
    const metrics = page.locator(".metric strong");
    try {
        await page.goto(launch);
        await page.getByText("No runs yet.", { exact: false }).waitFor();
        assert.equal(await metrics.locator(".skeleton").count(), 4);
        assert.equal(await page.locator('.metric strong[aria-busy="true"]').count(), 4);
    } finally {
        overviewGate.resolve();
    }
    assert.equal(new URL(page.url()).hash, "");
    await page.locator('.metric strong[aria-busy="false"]').first().waitFor();
    assert.deepEqual(await metrics.allTextContents(), ["0", "—", "0", "0"]);
    await page
        .locator(".connection")
        .getByText("Local API connected", { exact: true })
        .waitFor();
    backend.stdin.write("seed\n");
    assert.equal((await lines.next()).value, "seeded");
    await page.getByRole("button", { name: "Refresh dashboard" }).click();
    await page.getByText("Verify artifact hashes", { exact: true }).waitFor();
    await metrics.first().filter({ hasText: /^8$/ }).waitFor();
    assert.deepEqual(await metrics.allTextContents(), [
        "8",
        "83.3%",
        "2",
        "3,670",
    ]);
    await page
        .getByRole("button", { name: "Earlier runs", exact: true })
        .click();
    await page
        .getByRole("button", { name: "Archive index", exact: true })
        .waitFor();
    await page
        .getByRole("button", { name: "Latest runs", exact: true })
        .click();
    await page
        .getByRole("button", { name: "Verify artifact hashes", exact: true })
        .waitFor();
    for (const period of ["week", "month", "day"]) {
        const response = page.waitForResponse(
            (r) => r.url().endsWith("overview?period=" + period) && r.ok(),
        );
        await page.getByRole("button", { name: period, exact: true }).click();
        await response;
    }
    await page.getByRole("button", { name: "View data table" }).click();
    await page.locator(".datatable caption").waitFor();
    assert.equal(
        await page
            .locator(".datatable tbody td:last-child")
            .evaluateAll((c) =>
                c.reduce((s, v) => s + Number(v.textContent), 0),
            ),
        8,
    );
    await page.getByRole("button", { name: "Show chart" }).click();
    await page.keyboard.press("Control+k");
    await page.getByRole("combobox").fill("recent");
    await page.keyboard.press("Enter");
    await page.waitForFunction(() => document.activeElement.id === "runs");
    const current = page.locator("aside nav [aria-current]");
    assert.equal(await current.count(), 1);
    assert.equal(await current.getAttribute("aria-label"), "Recent runs");
    const other = page.getByRole("button", { name: "Task composer", exact: true });
    await other.hover();
    const background = (el) => getComputedStyle(el).backgroundColor;
    assert.notEqual(await other.evaluate(background), await current.evaluate(background));
    await page.keyboard.press("Tab");
    await other.focus();
    assert(await other.evaluate((el) => el.matches(":focus-visible") && getComputedStyle(el).outlineStyle !== "none"));

    await page.getByRole("button", { name: "New run", exact: true }).click();
    await page.getByLabel("Task goal").waitFor();
    await page.getByRole("button", { name: "Overview", exact: true }).click();
    await page.getByRole("button", { name: "Collapse sidebar" }).click();
    await page.getByRole("button", { name: "Expand sidebar" }).click();
    await page.getByRole("button", { name: "Overview", exact: true }).click();
    for (const [width, height] of [
        [1440, 900],
        [1024, 768],
        [390, 844],
        [320, 844],
    ]) {
        await page.setViewportSize({ width, height });
        await page.evaluate(() => document.fonts.ready);
            await checkTargets(page);
        assert(
            await page.evaluate(
                () =>
                    document.fonts.check("16px Geist") &&
                    matchMedia("(prefers-reduced-motion: reduce)").matches,
            ),
        );
        if (width === 1024) {
            const buttons = page.locator("aside nav button");
            await buttons.first().focus();
            await buttons.nth(1).hover();
            assert.equal(
                await page.locator("aside .navtip:visible").count(),
                0,
            );
            const labels = await buttons
                .locator("span:not(.mark)")
                .evaluateAll((nodes) =>
                    nodes.map((node) => {
                        const r = node.getBoundingClientRect();
                        return [r.top, r.bottom, r.width];
                    }),
                );
            assert(labels.length >= 2);
            assert(
                labels.every(
                    ([top, bottom, width], i) =>
                        width > 0 &&
                        bottom > top &&
                        (!i || top >= labels[i - 1][1]),
                ),
            );
        }
        if (width < 768) {
            await page.getByRole("button", { name: "Open navigation" }).click();
            await page
                .getByRole("dialog")
                .getByRole("button", { name: "Overview", exact: true })
                .click();
        }
        await page.evaluate(() => {
            document.activeElement?.blur();
            scrollTo(0, 0);
        });
        assert(
            await page.evaluate(
                () => document.documentElement.scrollWidth <= innerWidth,
            ),
        );
        // DevTools evaluation injects QA instrumentation independently of the application's CSP.
        const { readFileSync } = await import("node:fs");
        await page.evaluate(
            readFileSync("node_modules/axe-core/axe.min.js", "utf8"),
        );
        const issues = await page.evaluate(async () =>
            (
                await window.axe.run(document, {
                    runOnly: {
                        type: "tag",
                        values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"],
                    },
                })
            ).violations.map((v) => [v.id, v.nodes.map((n) => n.target)]),
        );
        assert.deepEqual(issues, []);
        if (width > 320 && process.argv.includes("--screenshots"))
            if (captureScreenshots)
                await page.screenshot({
                    path: "../docs/images/dashboard/overview-" + width + ".png",
                });
    }
    await page.route("**/api/v1/overview?*", (route) => route.abort());
    await page.getByRole("button", { name: "Refresh dashboard" }).click();
    await page.getByRole("button", { name: "Retry overview" }).waitFor();
    await page
        .locator(".connection")
        .filter({ hasText: "API read unavailable" })
        .waitFor();
    await page.getByText(/Showing the last observation/).waitFor();
    assert.equal(await metrics.first().innerText(), "8");
    await page.getByRole("button", { name: "week", exact: true }).click();
    await metrics.first().filter({ hasText: /^—$/ }).waitFor();
    assert.deepEqual(await metrics.allTextContents(), ["—", "—", "—", "—"]);
    assert.equal(await page.locator('.metric strong[aria-busy="true"]').count(), 0);
    await page.getByRole("button", { name: "Retry overview" }).waitFor();
    await page.unroute("**/api/v1/overview?*");
    await page.getByRole("button", { name: "Retry overview" }).click();
    await page.waitForFunction(
        () => document.querySelector(".metric strong").textContent === "8",
    );
    await page.setViewportSize({ width: 1440, height: 900 });
    backend.stdin.write("outcomes\n");
    assert.equal((await lines.next()).value, "outcomes committed");
    for (const state of ["paused", "failed", "exhausted"]) {
        await page.getByRole("button", { name: "Refresh dashboard" }).click();
        await page
            .getByRole("button", { name: "Inspect " + state + " run" })
            .click();
        await page.locator('.ws-status[data-status="' + state + '"]').waitFor();
        await page
            .locator(".decision")
            .getByText(
                state === "exhausted" ? "deadline" : "Fixture " + state,
                { exact: true },
            )
            .waitFor();
        if (state !== "paused")
            await page.getByText("Journal complete", { exact: true }).waitFor();
        assert.equal(
            await page
                .getByRole("button", {
                    name: /^(approve|deny|cancel|resume)$/i,
                })
                .count(),
            0,
        );
        await page
            .getByRole("button", { name: "Overview", exact: true })
            .click();
    }
    await page.getByRole("button", { name: "End session" }).click();
    await page.getByText("Session ended.", { exact: false }).waitFor();
    assert.equal(await page.locator(".recent tbody tr").count(), 0);
    assert.deepEqual(external, []);
    assert.deepEqual(errors, []);
    console.log(
        "Passed empty/populated data, UTC filters, chart table, keyboard palette, modal, rail, drawer, layout, axe, logout and local requests. " +
            browserName +
            " " +
            browser.version(),
    );
} finally {
    await browser?.close();
    backend.stdin.end();
    if (backend.exitCode === null) await once(backend, "exit");
}
