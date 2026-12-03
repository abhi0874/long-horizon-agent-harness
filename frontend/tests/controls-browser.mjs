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
const root = await mkdtemp(join(tmpdir(), "horizon-controls-")),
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
async function open(key = "") {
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
            (key ? "?run=" + key : "") +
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
async function palette(page, expected, choose) {
    await page.getByRole("button", { name: /^Commands/ }).click();
    const entries = page.getByRole("option");
    const prefixes = [
        "Start execution ·",
        "Cancel run ·",
        "Resume run ·",
        "Approve ",
        "Deny ",
    ];
    assert.deepEqual(
        (await entries.allTextContents())
            .flatMap((t) => prefixes.filter((p) => t.startsWith(p)))
            .sort(),
        [...expected].sort(),
    );
    if (choose) await entries.filter({ hasText: choose }).click();
    else await page.keyboard.press("Escape");
}
async function review(p) {
    await button(p, "Review action").click();
    const dialog = p.getByRole("dialog");
    await dialog.waitFor();
    return dialog;
}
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
        if (captureScreenshots && width !== 320)
            await p.screenshot({
                path: "../docs/images/controls/" + state + "-" + width + ".png",
            });
    }
    await p.setViewportSize({ width: 1440, height: 900 });
}
try {
    await boot();
    const key = await pipe("seed approval");
    let p = await open(key);
    await button(p, "Start execution").waitFor();
    await p.waitForFunction(
        () => !document.querySelector(".start-btn")?.disabled,
    );
    await palette(
        p,
        ["Start execution ·", "Cancel run ·"],
        "Start execution ·",
    );
    assert.equal((await pipe("inspect " + key)).status, "ready");
    await button(p.getByRole("dialog"), "Confirm start").click();
    await button(p, "Review action").waitFor({ timeout: 90000 });
    const pending = await pipe("inspect " + key);
    assert.deepEqual(pending.approvals, ["pending"]);
    assert.equal(pending.artifacts, 0);
    await stop();
    await boot();
    p = await open(key);
    await button(p, "Review action").waitFor();
    await palette(p, ["Approve ", "Deny ", "Cancel run ·"], "Approve ");
    const d = p.getByRole("dialog");
    await p.waitForFunction(() =>
        document.activeElement?.matches("dialog h3[data-review-intro]"),
    );
    const accessible = await d.ariaSnapshot();
    assert.match(accessible, /heading "write_file · attempt 1"/);
    assert.match(accessible, /button "Deny action"/);
    assert.match(accessible, /button "Approve exact action"/);
    assert(
        accessible.indexOf('button "Deny action"') <
            accessible.indexOf('button "Approve exact action"'),
    );
    assert.deepEqual(JSON.parse(await d.locator("pre").innerText()), {
        expected: null,
        path: "proof.txt",
        text: live ? "ORBIT-7" : "OK",
    });
    await d.getByText("Attempt identity and policy", { exact: true }).click();
    assert.match(
        await d
            .locator("dt")
            .filter({ hasText: "Decision binding" })
            .locator("+ dd")
            .innerText(),
        /^[a-f0-9]{64}$/,
    );
    await d.getByText("Attempt identity and policy", { exact: true }).click();
    if (!live) await captures(p, "approval");
    let posts = 0;
    p.on("request", (r) => {
        if (r.url().endsWith("/decision")) posts++;
    });
    await button(d, "Approve exact action").evaluate((b) => {
        b.click();
        b.click();
    });
    await state(p, "succeeded");
    await palette(p, []);
    const approved = await pipe("inspect " + key);
    assert.deepEqual(approved.approvals, ["consumed"]);
    assert(approved.valid);
    assert.equal(approved.steps, 2);
    assert.equal(posts, 1);
    await p.getByText("Approval records (1)", { exact: true }).click();
    await p.getByText(/write_file · attempt 1 · consumed/).waitFor();
    console.log(
        live ? "Local Ollama" : "Deterministic provider",
        "consumed approval across server restart",
        approved,
    );
    if (!live) {
        const denyKey = await pipe("seed approval");
        const a = await open(denyKey);
        await button(a, "Start execution").click();
        await button(a, "Review action").waitFor();
        const b = await open(denyKey);
        const da = await review(a);
        await button(b, "Review action").waitFor();
        await palette(b, ["Approve ", "Deny ", "Cancel run ·"], "Deny ");
        const db = b.getByRole("dialog");
        // Deliver A's reviewed request after B commits denial.
        let release;
        const gate = new Promise((r) => {
            release = r;
        });
        let entered;
        const intercepted = new Promise((r) => {
            entered = r;
        });
        await a.route(
            "**/decision",
            async (r) => {
                entered();
                await gate;
                await r.continue();
            },
            { times: 1 },
        );
        const stalePromise = a.waitForResponse(
            (r) => r.url().endsWith("/decision") && r.status() === 409,
        );
        const stale = stalePromise.then(
            () => true,
            () => false,
        );

        await button(da, "Approve exact action").click();
        await intercepted;
        await button(db, "Deny action").click();

        await state(b, "cancelled");
        release();
        assert(await stale, "Held command must receive a 409");
        await state(a, "cancelled");
        const denied = await pipe("inspect " + denyKey);
        assert.deepEqual(denied.approvals, ["denied"]);
        assert.equal(denied.artifacts, 0);
        await stop();
        await boot();
        const cancelKey = await pipe("seed direct");
        const history = await open();
        const row = history
            .locator(".recent tr")
            .filter({ has: history.locator(".badge.ready") })
            .first();
        await row.getByRole("button", { name: /^Cancel / }).click();
        const sheet = history.getByRole("dialog");
        await captures(history, "cancel");
        await pipe("lock " + cancelKey);
        await button(sheet, "Confirm cancellation").click();
        await history.getByText(/Action refused/).waitFor();
        assert.equal((await pipe("inspect " + cancelKey)).status, "ready");
        await pipe("unlock");
        await row.getByRole("button", { name: /^Cancel / }).click();
        await button(sheet, "Confirm cancellation").click();
        await state(history, "cancelled");
        assert.equal((await pipe("inspect " + cancelKey)).steps, 0);
        const lostKey = await pipe("seed direct"),
            lost = await open(lostKey);
        let cancellations = 0;
        lost.on("request", (r) => {
            if (r.url().endsWith("/cancel")) cancellations++;
        });
        await lost.evaluate(() => {
            const original = window.fetch;
            window.fetch = async (...args) => {
                const response = await original(...args);
                if (response.url.endsWith("/cancel") && response.ok) {
                    window.fetch = original;
                    throw new TypeError("Simulated response loss");
                }
                return response;
            };
        });
        await button(lost, "Cancel run").click();
        await button(lost.getByRole("dialog"), "Confirm cancellation").click();
        await state(lost, "cancelled");
        assert.equal(cancellations, 1);
        assert.equal((await pipe("inspect " + lostKey)).status, "cancelled");
        await lost.getByText(/Outcome unconfirmed/).waitFor();
        const recovery = await pipe("seed direct");
        await pipe("block");
        const r = await open(recovery);
        await button(r, "Start execution").click();
        await r.getByText("generate · reserved", { exact: true }).waitFor();
        await pipe("kill " + recovery);
        const abandoned = await pipe("inspect " + recovery);
        assert(abandoned.held > 0);
        assert.equal(abandoned.phase, "intent");
        await button(r, "Refresh status").click();
        await button(r, "Review recovery").waitFor();
        await captures(r, "recovery");
        await palette(r, ["Resume run ·"], "Resume run ·");
        await button(r.getByRole("dialog"), "Confirm resume").click();
        await state(r, "succeeded");
        const recovered = await pipe("inspect " + recovery);
        assert.equal(recovered.steps, 3);
        assert.equal(recovered.tokens, abandoned.held + 734);
        assert(recovered.valid);
        await r.getByText("Offline replay status", { exact: true }).click();
        await button(r, "Verify recorded run").click();
        await r.getByText(/· matched ·/).waitFor();
        const expiry = await pipe("seed direct");
        const e = await open(expiry);
        await button(e, "Cancel run").waitFor();
        await palette(e, ["Start execution ·", "Cancel run ·"], "Cancel run ·");
        await pipe("expire");
        await button(e.getByRole("dialog"), "Confirm cancellation").click();
        await e
            .locator(".connection")
            .filter({ hasText: "Session required" })
            .waitFor();
        await palette(e, []);
        assert.equal((await pipe("inspect " + expiry)).status, "ready");
        console.log(
            "Concurrent stale rejection, denial, lock conflict, cancellation, session expiry and killed-worker recovery passed",
            recovered,
        );
    }
    assert.deepEqual(errors, []);
    assert.deepEqual(external, []);
} finally {
    await stop();
    await browser.close();
    await rm(root, { recursive: true, force: true });
}
