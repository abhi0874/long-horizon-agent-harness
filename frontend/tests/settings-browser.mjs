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
    browserName,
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
async function captures(p, state) {
    for (const [width, height] of [
        [1440, 900],
        [1024, 768],
        [390, 844],
        [320, 844],
    ]) {
        await p.setViewportSize({ width, height });
        await p.evaluate(() => {
            scrollTo(0, 0);
            return document.fonts.ready;
        });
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
                path: "../docs/images/settings/" + state + "-" + width + ".png",
            });
    }
    await p.setViewportSize({ width: 1440, height: 900 });
}
try {
    await boot();
    const p = await open();
    await p.getByText("Local API connected").waitFor();
    await p.keyboard.press("Tab");
    assert.equal(await p.locator(":focus").innerText(), "Skip to main content");
    await p.keyboard.press("Enter");
    await p.keyboard.press("Control+k");
    await p.getByRole("combobox").fill("settings");
    await p.keyboard.press("Enter");
    const step = p.getByLabel("Step budget", { exact: true });
    await step.waitFor();
    assert.equal(await p.title(), "Settings · Horizon");
    assert.equal(await p.getByRole("main").count(), 1);
    await p.getByText("Reduced motion", { exact: true }).waitFor();
    const original = await step.inputValue();
    await step.fill("0");
    assert.equal(await step.getAttribute("aria-invalid"), "true");
    assert(await button(p, "Save defaults").isDisabled());
    await step.fill(original);
    const second = await open("screen=settings");
    await second.getByLabel("Step budget").waitFor();
    await button(p, "Save defaults").click();
    await p.getByText("Defaults saved for future runs.").waitFor();
    await button(second, "Save defaults").click();
    await second
        .getByText("Defaults changed in another session.", { exact: false })
        .waitFor();
    await button(second, "Discard draft and reload").click();
    await second.getByText("Recorded defaults loaded.").waitFor();
    await captures(p, "settings");
    await button(p, "End local session").click();
    await p.getByText("Session required", { exact: true }).waitFor();
    assert.equal(await step.count(), 0);
    await pipe("expire");
    await button(second, "Refresh settings").click();
    await second.getByText("Session required", { exact: true }).waitFor();
    assert.deepEqual(errors, []);
    assert.deepEqual(external, []);
    console.log(
        browserName,
        "Settings, generation conflicts, keyboard, expiry, logout and axe at four sizes passed.",
    );
} finally {
    await stop();
    await browser.close();
    await rm(root, { recursive: true, force: true });
}
