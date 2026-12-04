import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { mkdtemp, readFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createInterface } from "node:readline";
import {
    checkTargets,
    launchBrowser,
    captureScreenshots,
} from "./test-browser.mjs";
const root = await mkdtemp(join(tmpdir(), "horizon-inspection-")),
    live = process.argv.includes("--live");
const browser = await launchBrowser(),
    contexts = [],
    errors = [],
    external = [];
let server, lines, origin;
async function boot() {
    server = spawn(
        "../.venv/bin/python",
        ["tests/control_backend.py", root, ...(live ? ["--live"] : [])],
        { stdio: ["pipe", "pipe", "inherit"] },
    );
    lines = createInterface({ input: server.stdout })[Symbol.asyncIterator]();
    const first = await lines.next();
    assert(!first.done, "Backend failed at startup");
    origin = "http://127.0.0.1:" + JSON.parse(first.value).port;
}
async function pipe(s) {
    server.stdin.write(s + "\n");
    const line = await lines.next();
    assert(
        !line.done,
        "Fixture terminated before confirming " + s.split(" ")[0],
    );
    return JSON.parse(line.value);
}
async function stop() {
    for (const c of contexts.splice(0)) await c.close();
    if (server && server.exitCode === null) {
        server.stdin.end();
        await once(server, "exit");
    }
}
async function open(query = "") {
    const c = await browser.newContext({
        viewport: { width: 1440, height: 900 },
        reducedMotion: "reduce",
    });
    contexts.push(c);
    const p = await c.newPage();
    p.setDefaultTimeout(20000);
    p.on("pageerror", (e) => errors.push(e.message));
    await p.route("**/*", (route) => {
        if (new URL(route.request().url()).origin !== origin) {
            external.push(1);
            return route.abort();
        }
        return route.continue();
    });
    await p.goto(
        origin +
            "/" +
            (query ? "?" + query : "") +
            "#ticket=" +
            (await pipe("ticket")),
    );
    return p;
}
const button = (p, name) => p.getByRole("button", { name, exact: true });
const state = (p, s) =>
    p
        .locator('.ws-status[data-status="' + s + '"]')
        .waitFor({ timeout: 90000 });
async function captures(p, state) {
    for (const [width, height] of [
        [1440, 900],
        [1024, 768],
        [390, 844],
        [320, 844],
    ]) {
        await p.setViewportSize({ width, height });
        await p.evaluate(() => document.fonts.ready);
        await p.evaluate(
            () =>
                new Promise((resolve) =>
                    requestAnimationFrame(() => requestAnimationFrame(resolve)),
                ),
        );
        let trigger;
        if (width < 768 && (state === "memory" || state === "artifacts")) {
            trigger =
                state === "memory"
                    ? p.getByRole("button", { name: /^Step \d+ ·/ }).first()
                    : button(p, "Choose file");
            await trigger.focus();
            await trigger.press("Enter");
            const sheet = p.getByRole("dialog");
            await sheet.waitFor();
            assert(
                await sheet.evaluate(
                    (el) =>
                        el.matches(":modal") &&
                        getComputedStyle(el).overflowY === "auto",
                ),
            );
            if (state === "memory") {
                await sheet
                    .getByText("Untrusted · derived", { exact: true })
                    .waitFor();
                await sheet.getByText(/2026-01-01T00:00:00Z/).waitFor();
                assert.match(
                    await sheet.innerText(),
                    /Source SHA-256 · [a-f0-9]{64}/,
                );
                await sheet.evaluate((el) => (el.scrollTop = el.scrollHeight));
                assert(await sheet.evaluate((el) => el.scrollTop > 0));
                await button(sheet, "Back to entries").click();
                assert(
                    await trigger.evaluate(
                        (el) => el === document.activeElement,
                    ),
                );
                await trigger.press("Enter");
            }
        }
        await checkTargets(p);
        const layout = await p.evaluate(() => ({
            viewport: innerWidth,
            width: document.documentElement.scrollWidth,
            overflow: [...document.querySelectorAll("body *")]
                .filter((e) => e.getBoundingClientRect().right > innerWidth + 1)
                .slice(0, 8)
                .map((e) => e.tagName + "." + e.className),
        }));
        assert(
            layout.width <= layout.viewport,
            JSON.stringify({ state, width, ...layout }),
        );
        await p.evaluate(
            await readFile("node_modules/axe-core/axe.min.js", "utf8"),
        );
        const violations = await p.evaluate(async () =>
            (
                await window.axe.run(document, {
                    runOnly: {
                        type: "tag",
                        values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"],
                    },
                })
            ).violations.map((v) => [v.id, v.nodes.map((n) => n.target)]),
        );
        assert.deepEqual(violations, []);
        if (captureScreenshots && width !== 320) {
            // Previous evidence checks can leave the page scrolled to a citation.
            if (!trigger) await p.evaluate(() => window.scrollTo(0, 0));
            await p.screenshot({
                path:
                    "../docs/images/inspection/" + state + "-" + width + ".png",
            });
        }
        if (trigger) {
            await p.keyboard.press("Escape");
            await p.getByRole("dialog").waitFor({ state: "detached" });
            assert(
                await trigger.evaluate((el) => el === document.activeElement),
            );
        }
    }
    await p.setViewportSize({ width: 1440, height: 900 });
}
const side = (p, label) =>
    p.locator("aside").getByRole("button", { name: label, exact: true });
try {
    await boot();
    const dashboard = await open("screen=history");
    await dashboard.getByText("No matching runs.", { exact: true }).waitFor();
    const key = await pipe("seed direct"),
        p = await open("run=" + key);
    await button(p, "Start execution").click();
    await state(p, "succeeded");
    const record = await pipe("inspect " + key);
    assert(record.valid);
    await side(p, "Artifact viewer").click();
    await p.getByText(live ? "ORBIT-7" : "OK", { exact: true }).waitFor();
    await p.getByText("File identity and validation", { exact: true }).click();
    await p.getByText(record.digest, { exact: true }).waitFor();
    const download = p.waitForEvent("download");
    await button(p, "Download file").click();
    const data = await download;
    assert.equal(
        await readFile(await data.path(), "utf8"),
        live ? "ORBIT-7" : "OK",
    );
    await side(p, "Memory explorer").click();
    await p.getByText("No compacted memory matches this selection.").waitFor();
    await side(p, "Replay & trace").click();
    await button(p, "Verify recorded run").click();
    await p.getByText(/· matched ·/).waitFor();
    const trace = p.waitForEvent("download");
    await button(p, "Export HTML trace").click();
    const saved = await trace;
    assert.equal(saved.suggestedFilename(), "horizon-trace.html");
    const traceText = await readFile(await saved.path(), "utf8");
    assert.match(traceText, /proof\.txt/);
    await side(p, "Run history").click();
    await p.getByRole("button", { name: /Write proof.txt/ }).waitFor();
    console.log(
        live ? "Local Ollama" : "Scripted provider",
        "verified persisted artifact, history, offline replay and exported trace",
        record,
    );
    if (!live) {
        const refs = await pipe("inspection");
        const h = await open("screen=history");
        await button(h, "Publish field observations").waitFor();
        await captures(h, "history");
        await h.getByLabel("Sort by").selectOption("steps");
        await h.getByLabel("Order", { exact: true }).selectOption("asc");
        await h.waitForFunction(
            () =>
                document.querySelector('th[aria-sort="ascending"]')
                    ?.textContent === "Budget" &&
                document
                    .querySelector("tbody tr")
                    ?.textContent?.includes("Write proof.txt"),
        );
        await h.getByRole("searchbox").fill("field-review");
        await h.waitForFunction(
            () =>
                document.querySelectorAll(".catalog-table tbody tr").length ===
                    1 &&
                document
                    .querySelector(".catalog-table")
                    ?.textContent.includes("Publish field observations"),
        );
        await h.getByLabel("Status", { exact: true }).selectOption("failed");
        await h.getByText("No matching runs.").waitFor();
        const field = h.getByRole("searchbox");
        const fieldHeight = (await field.boundingBox()).height;
        assert(fieldHeight >= 44);
        console.log(
            "Desktop history search height:",
            fieldHeight,
            "CSS pixels",
        );
        await h.getByLabel("Provider route").selectOption("native");
        await h.getByText("Date range · UTC", { exact: true }).click();
        await h.getByLabel("From", { exact: true }).fill("2026-01-01");
        await h.getByLabel("Through", { exact: true }).fill("2026-12-31");
        const selection = new URL(h.url()).search;
        async function restored(page) {
            assert.equal(
                await page.getByRole("searchbox").inputValue(),
                "field-review",
            );
            for (const [label, value] of Object.entries({
                Status: "failed",
                "Provider route": "native",
                "Sort by": "steps",
                Order: "asc",
                From: "2026-01-01",
                Through: "2026-12-31",
            }))
                assert.equal(
                    await page.getByLabel(label, { exact: true }).inputValue(),
                    value,
                );
            assert.equal(new URL(page.url()).search, selection);
        }
        await side(h, "Settings").click();
        await side(h, "Run history").click();
        await restored(h);
        await h.goBack();
        await h.goBack();
        await restored(h);
        const deep = await open(selection.slice(1));
        await restored(deep);
        await deep.close();
        const a = await open("screen=artifacts&run=" + refs.report);
        await button(a, "report.md").click();
        await a
            .getByRole("heading", { name: "Field observations", exact: true })
            .waitFor();
        await captures(a, "artifacts");
        await a.setViewportSize({ width: 390, height: 844 });
        const picker = button(a, "Choose file");
        await picker.click();
        await button(a.getByRole("dialog"), "check.py").click();
        await a.locator("code b").filter({ hasText: "def" }).waitFor();
        assert(await picker.evaluate((el) => el === document.activeElement));
        await picker.press("Enter");
        await button(a.getByRole("dialog"), "report.md").click();
        await a.setViewportSize({ width: 1440, height: 900 });
        await button(a, "Show source").click();
        assert.match(
            await a.locator(".artifact-text pre").innerText(),
            /^# Field observations/,
        );
        await button(a, "check.py").click();
        await a.locator("code b").filter({ hasText: "def" }).waitFor();
        await button(a, "index.html").click();
        await a.getByText(/HTML source · static preview unavailable/).waitFor();
        assert.match(
            await a.locator(".artifact-text pre").innerText(),
            /<img /,
        );
        assert.equal(
            await a.locator(".artifact-text img,.artifact-text iframe").count(),
            0,
        );
        const foreignId = new URL(a.url()).searchParams.get("artifact");
        assert.match(foreignId, /^[0-9a-f]{64}$/);
        await button(a, "withheld.txt").click();
        await a.getByText(/Access restricted/).waitFor();
        assert.equal(
            await a.getByRole("button", { name: "Download file" }).count(),
            0,
        );
        assert(
            !(await a.locator("main").innerText()).includes(
                "/private/fixture-only",
            ),
        );
        const m = await open("screen=memory&run=" + refs.memory);
        await m.getByText("Untrusted · derived", { exact: true }).waitFor();
        assert.match(
            await m.locator("dd").first().innerText(),
            /^[\da-f]{64}$/,
        );
        await m.getByRole("link", { name: /Open cited source/ }).waitFor();
        await m.getByText("Inspect source attempt", { exact: true }).click();
        await m.getByText(/Step .*fetch_url · succeeded/).waitFor();
        await captures(m, "memory");
        await m.getByLabel("Task ID").fill("missing-task");
        await m
            .getByText("No compacted memory matches this selection.")
            .waitFor();
        const r = await open("screen=replay&run=" + refs.report);
        await button(r, "Verify recorded run").click();
        await r.getByText(/· matched ·/).waitFor();
        await captures(r, "replay");
        const invalid = await open("screen=artifacts&run=wrong");
        await invalid
            .getByRole("alert")
            .filter({ hasText: "Invalid run or artifact reference" })
            .waitFor();
        const missing = await open(
            "screen=artifacts&run=" + refs.memory + "&artifact=" + foreignId,
        );
        await missing.getByText(/This record is unavailable/).waitFor();
        await pipe("expire");
        await button(missing, "Retry").click();
        await missing
            .locator(".connection")
            .filter({ hasText: "Session required" })
            .waitFor();
    }
    assert.deepEqual(errors, []);
    assert.deepEqual(external, []);
} finally {
    await stop();
    await browser.close();
    await rm(root, { recursive: true, force: true });
}
