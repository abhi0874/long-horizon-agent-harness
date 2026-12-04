import {
    checkTargets,
    launchBrowser,
    captureScreenshots,
} from "./test-browser.mjs";
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { createInterface } from "node:readline";
import { once } from "node:events";
import { readFileSync } from "node:fs";
import { createHash } from "node:crypto";
const live = process.argv.includes("--live");
const gemini = process.argv.includes("--gemini-fixture");
assert(!(live && gemini));
const backend = spawn(
    "../.venv/bin/python",
    ["tests/backend.py", ...(live ? [] : ["--mock-composer"]), ...(gemini ? ["--gemini-fixture"] : [])],
    { stdio: ["pipe", "pipe", "inherit"] },
);
const lines = createInterface({ input: backend.stdout })[
    Symbol.asyncIterator
]();
async function checkAccessibility(page) {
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
}
let browser;
try {
    const link = (await lines.next()).value;
    browser = await launchBrowser();
    const page = await browser.newPage({
        viewport: { width: 1440, height: 900 },
        reducedMotion: "reduce",
    });
    page.setDefaultTimeout(12000);
    const cursors = [];
    const errors = [],
        external = [],
        creates = [],
        starts = [];
    page.on("pageerror", (e) => errors.push(e.message));
    await page.route("**/*", (route) => {
        if (new URL(route.request().url()).origin !== new URL(link).origin) {
            external.push(1);
            return route.abort();
        }
        return route.continue();
    });
    page.on("request", (r) => {
        if (r.method() === "POST" && r.url().endsWith("/api/v1/runs"))
            creates.push(r.postDataJSON().request_id);
        if (r.url().includes("/stream?after="))
            cursors.push(Number(new URL(r.url()).searchParams.get("after")));
        if (r.url().endsWith("/execute")) starts.push(1);
    });
    const healthSnapshot = page
        .waitForResponse((r) => r.url().endsWith("/api/v1/health") && r.ok())
        .then((r) => r.json());
    const creationStatuses = [];
    page.on("response", (r) => {
        if (r.request().method() === "POST" && r.url().endsWith("/api/v1/runs"))
            creationStatuses.push(r.status());
    });
    if (!live)
        await page.addInitScript(() => {
            const original = window.fetch;
            window.fetch = (input, init) => {
                if (!String(input).includes("/stream?"))
                    return original(input, init);
                const c = new AbortController();
                window.interruptJournal = () => c.abort();
                return original(input, {
                    ...init,
                    signal: AbortSignal.any([init.signal, c.signal]),
                });
            };
        });
    await page.goto(link);
    await page.getByText("No runs yet.", { exact: false }).waitFor();
    await page.getByRole("button", { name: "New run", exact: true }).click();
    await page.getByRole("button", { name: "Review configuration" }).click();
    assert.equal(
        await page.locator("#goal").getAttribute("aria-invalid"),
        "true",
    );
    assert.equal(creates.length, 0);
    const expected = live ? "ORBIT-7" : "OK",
        hash = createHash("sha256").update(expected).digest("hex");
    await page
        .getByLabel("Task goal")
        .fill(
            "Use write_file to create proof.txt containing exactly " +
                expected +
                " with no newline.",
        );
    await page.locator("#path0").fill("proof.txt");
    await page.locator("#hash0").fill(hash);
    await page.getByLabel("Step budget", { exact: true }).fill("8");
    await page.getByLabel("Token budget", { exact: true }).fill("32000");
    await page.getByLabel("Time limit (seconds)", { exact: true }).fill("120");
    if (gemini) {
        await page.getByText("Provider & advanced budgets", { exact: true }).click();
        const provider = page.getByLabel("Inference provider");
        assert.equal(await provider.inputValue(), "ollama");
        await provider.selectOption({
            label: "Google Gemini · gemini-3.5-flash-lite",
        });
        await page.getByRole("button", { name: "Review configuration" }).click();
        const consent = page.getByRole("checkbox", { name: /send its goal/ });
        assert.equal(await consent.getAttribute("aria-invalid"), "true");
        assert.equal(await consent.getAttribute("aria-describedby"), "gemini_consent-error");
        assert.equal(creates.length, 0);
        await consent.check();
        assert.equal(await page.getByLabel("Provider fallback").count(), 0);
    }
    if (!live) {
        for (const [width, height] of [
            [1440, 900],
            [1024, 768],
            [390, 844],
            [320, 844],
        ]) {
            await page.setViewportSize({ width, height });
            await page.evaluate(() => {
                document.activeElement.blur();
                scrollTo(0, 0);
            });
            await page.evaluate(() => document.fonts.ready);
            await checkTargets(page);
            assert(
                await page.evaluate(
                    () => document.documentElement.scrollWidth <= innerWidth,
                ),
            );
            await page.evaluate(
                readFileSync("node_modules/axe-core/axe.min.js", "utf8"),
            );
            await checkAccessibility(page);
            if (width < 768) {
                const digest = page.getByRole("textbox", {
                    name: "Expected SHA-256 for target 1",
                    exact: true,
                });
                await digest.focus();
                assert.equal(await digest.inputValue(), hash);
                assert(
                    await digest.evaluate(
                        (el) => el.scrollHeight <= el.clientHeight + 1,
                    ),
                );
                await digest.evaluate((el) =>
                    el.scrollIntoView({ block: "center" }),
                );
                assert(
                    await digest.evaluate(
                        (el) =>
                            el.getBoundingClientRect().bottom <=
                            document
                                .querySelector(".review-card .primary")
                                .getBoundingClientRect().top,
                    ),
                );
                const main = page.getByRole("main");
                const dock = await page.getByRole("button", { name: "Review configuration" }).boundingBox();
                assert(dock && dock.y + dock.height <= height);
                const viewport = await main.boundingBox();
                assert(viewport && viewport.y + viewport.height <= dock.y);
                for (const label of ["Task goal", "Step budget", "Time limit (seconds)"]) {
                    const field = page.getByLabel(label, { exact: true });
                    await field.focus();
                    await field.evaluate((el) => el.scrollIntoView({ block: "nearest" }));
                    const box = await field.boundingBox();
                    assert(box && box.y >= viewport.y && box.y + box.height <= dock.y);
                }
                await main.evaluate((el) => el.scrollTo(0, 0));
                await page.evaluate(() => {
                    document.activeElement.blur();
                    scrollTo(0, 0);
                });
            }
            if (!gemini && captureScreenshots && width !== 320)
                await page.screenshot({
                    path: "../docs/images/composer/composer-" + width + ".png",
                });
        }
        await page.setViewportSize({ width: 1440, height: 900 });
        await page.getByLabel("Step budget", { exact: true }).fill("0");
        await page
            .getByRole("button", { name: "Review configuration" })
            .click();
        assert.equal(
            await page.locator("#max_steps").getAttribute("aria-invalid"),
            "true",
        );
        assert.equal(creates.length, 0);
        const invalidBudget = page.getByRole("spinbutton", {
            name: "Step budget",
            exact: true,
        });
        await checkAccessibility(page);
        const errorId = await invalidBudget.getAttribute("aria-describedby");
        assert.equal(errorId, "max_steps-error");
        assert.match(
            await page.locator("#" + errorId).innerText(),
            /Step budget must be an integer/,
        );
        await page.getByLabel("Step budget", { exact: true }).fill("8");
        assert.equal(await invalidBudget.getAttribute("aria-invalid"), "false");
        assert.equal(
            await invalidBudget.getAttribute("aria-describedby"),
            null,
        );
        // The backend refuses this submission. Editing and reviewing again starts a new request.
        await page
            .getByRole("button", { name: "Review configuration" })
            .click();
        const rejected = page.getByRole("dialog");
        await page.route(
            "**/api/v1/runs",
            (route) =>
                route.fulfill({
                    status: 422,
                    json: { code: "invalid_configuration" },
                }),
            { times: 1 },
        );
        await rejected
            .getByRole("button", { name: "Create run", exact: true })
            .click();
        await rejected
            .getByRole("alert")
            .filter({ hasText: "rejected this configuration" })
            .waitFor();
        await rejected.getByRole("button", { name: "Close dialog" }).click();
        assert.equal(await page.locator("#path0").inputValue(), "proof.txt");
        // Lose a real 201 response after the database commits; retry must return the same run.
        await page.evaluate(() => {
            const original = window.fetch;
            window.fetch = async (...args) => {
                const response = await original(...args);
                if (
                    response.status === 201 &&
                    response.url.endsWith("/api/v1/runs")
                ) {
                    window.fetch = original;
                    throw new TypeError(
                        "Simulated connection loss after persistence",
                    );
                }
                return response;
            };
        });
    }
    await page.getByRole("button", { name: "Review configuration" }).click();
    const dialog = page.getByRole("dialog");
    await dialog.getByText(hash, { exact: true }).waitFor();
    if (!live) await checkAccessibility(page);
    await dialog
        .getByRole("button", { name: "Create run", exact: true })
        .click();
    if (!live) {
        await dialog.getByRole("button", { name: "Check submission" }).click();
    }
    await page
        .getByRole("heading", { name: "Live workspace", exact: true })
        .waitFor();
    if (!live) {
        assert.deepEqual(creationStatuses, [422, 201, 200]);
        assert.equal(creates.length, 3);
        assert.notEqual(creates[0], creates[1]);
        assert.equal(creates[1], creates[2]);
    }
    const start = page.getByRole("button", { name: "Start execution" });
    await start.waitFor();
    const taskRow = page.locator(".task-row summary").first();
    await taskRow.locator("small").filter({ hasText: /^pending$/ }).waitFor();
    assert.equal(await taskRow.locator("svg circle").count(), 1);
    assert.equal(starts.length, 0);
    if (!live && !gemini) {
        await page.route(
            "**/api/v1/health",
            async (route) => {
                const data = await healthSnapshot;
                await route.fulfill({
                    json: {
                        ...data,
                        ollama: "unavailable",
                        model: null,
                        digest: null,
                    },
                });
            },
            { times: 1 },
        );
        await page.getByRole("button", { name: "Refresh status" }).click();
        await page
            .getByText("The qualified local Ollama model is unavailable.", {
                exact: false,
            })
            .waitFor();
        assert(await start.isDisabled());
        await page.getByRole("button", { name: "Refresh status" }).click();
    }
    if (gemini) {
        assert.equal((await healthSnapshot).ollama, "unavailable");
        await page.waitForFunction(() => !document.querySelector("button.start-btn")?.disabled);
        assert(await start.isEnabled());
    }
    async function captures(state) {
        for (const [width, height] of [
            [1440, 900],
            [1024, 768],
            [390, 844],
            [320, 844],
        ]) {
            await page.setViewportSize({ width, height });
            await page.evaluate(() => {
                document.activeElement.blur();
                scrollTo(0, 0);
            });
            assert(
                await page.evaluate(
                    () => document.documentElement.scrollWidth <= innerWidth,
                ),
            );
            await checkTargets(page);
            await checkAccessibility(page);
            if (!gemini && captureScreenshots && width !== 320)
                await page.screenshot({
                    path:
                        "../docs/images/workspace/" +
                        state +
                        "-" +
                        width +
                        ".png",
                });
        }
        await page.setViewportSize({ width: 1440, height: 900 });
    }
    await start.click();
    if (!live) {
        await page.locator('.ws-status[data-status="running"]').waitFor();
        await page.waitForFunction(() =>
            document
                .querySelector(".stream-list")
                ?.innerText.includes("generate"),
        );
        const lastSeq = Number(
            await page.locator(".timeline li").last().getAttribute("data-seq"),
        );
        const resumed = page.waitForRequest((r) =>
            r.url().endsWith("/stream?after=" + lastSeq),
        );
        await page.evaluate(() => window.interruptJournal());
        await resumed;
        await taskRow.locator("small").filter({ hasText: /^active$/ }).waitFor();
        assert.equal(await taskRow.locator("svg circle").count(), 2);
        await captures("running");
        backend.stdin.write("release\n");
    }
    await page
        .locator('.ws-status[data-status="succeeded"]')
        .waitFor({ timeout: 120000 });
    await page.getByText("Journal complete", { exact: true }).waitFor();
    await taskRow.locator("small").filter({ hasText: /^succeeded$/ }).waitFor();
    assert.equal(await taskRow.locator("svg path").count(), 1);
    if (!live) await captures("completed");
    assert.equal(starts.length, 1);
    backend.stdin.write("verify\n");
    const result = JSON.parse((await lines.next()).value);
    assert.equal(result.digest, hash);
    assert.deepEqual(
        await page
            .locator(".timeline [data-seq]")
            .evaluateAll((items) => items.map((i) => Number(i.dataset.seq))),
        result.events,
    );
    for (const [name, expected] of [
        ["Steps", "2 charged, 0 held, 6 remaining"],
        [
            "Tokens",
            result.tokens.toLocaleString("en-US") +
                " charged, 0 held, " +
                (32000 - result.tokens).toLocaleString("en-US") +
                " remaining",
        ],
    ]) {
        assert.equal(
            await page
                .getByRole("meter", { name: name + " committed and reserved" })
                .getAttribute("aria-valuetext"),
            expected,
        );
    }
    await page.getByLabel("Filter events").selectOption("tool");
    const row = page
        .locator(".timeline li")
        .filter({ hasText: "write_file · reserved" });
    await row.locator("summary").click();
    await row.locator("pre").filter({ hasText: "proof.txt" }).waitFor();
    if (!live) {
        await row.locator("summary").click();
        await page.setViewportSize({ width: 390, height: 844 });
        await row.locator("summary").click();
        const sheet = page.getByRole("dialog");
        await sheet.locator("pre").filter({ hasText: "proof.txt" }).waitFor();
        await checkAccessibility(page);
        await page.keyboard.press("Escape");
        await sheet.waitFor({ state: "hidden" });
        assert(
            await row
                .locator("summary")
                .evaluate((el) => el === document.activeElement),
        );
    }
    assert.equal(result.held, 0);
    assert(cursors.length > 0);
    if (!live) {
        backend.stdin.write("expire\n");
        assert.equal((await lines.next()).value, "idle deadline elapsed");
        // A rejected health probe can abort the run reads before they return.
        const refresh = page.getByRole("button", { name: "Refresh status" });
        await Promise.all([
            page.waitForResponse((response) => {
                const { pathname } = new URL(response.url());
                return (
                    response.status() === 401 &&
                    (pathname === "/api/v1/health" ||
                        pathname.startsWith("/api/v1/runs/"))
                );
            }),
            refresh.click(),
        ]);
        await page
            .locator(".connection")
            .filter({ hasText: "Session required" })
            .waitFor();
        assert.equal(await page.locator(".workspace").count(), 0);
    }
    if (live) {
        const navigate = (name) =>
            page
                .locator("aside")
                .getByRole("button", { name, exact: true })
                .click();
        await navigate("Artifact viewer");
        await page.getByText(expected, { exact: true }).waitFor();
        await navigate("Replay & trace");
        await page.getByRole("button", { name: "Verify recorded run" }).click();
        await page.getByText(/· matched ·/).waitFor();
        await navigate("Run history");
        await page.getByRole("button", { name: /Use write_file/ }).waitFor();
        await navigate("Settings");
        await page
            .getByRole("button", { name: "End local session", exact: true })
            .click();
        await page.getByText("Session required", { exact: true }).waitFor();
    }
    assert.deepEqual(errors, []);
    assert.deepEqual(external, []);
    console.log(live ? "Local Ollama" : gemini ? "Offline Gemini fixture" : "Offline fixture", result);
} finally {
    await browser?.close();
    backend.stdin.end();
    if (backend.exitCode === null) await once(backend, "exit");
}
