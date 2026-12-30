// Offline browser regression. Use the existing frontend Playwright installation.
import assert from "node:assert/strict";
import { createServer } from "node:http";
import { readFile, stat } from "node:fs/promises";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
import path from "node:path";
import { taskPrompt } from "../public-demo/tasks.js";
import { citedAnswer } from "../public-demo/research.js";

const require = createRequire(new URL("../frontend/package.json", import.meta.url));
const engine = require("playwright-core")[process.argv[2] || "chromium"];
const root = fileURLToPath(new URL("../public-demo/", import.meta.url));
const policies = require("../public-demo/vercel.json").headers;
const mime = {".js":"text/javascript", ".html":"text/html", ".css":"text/css", ".woff2":"font/woff2", ".json":"application/json"};
const server = createServer(async (req, res) => {
  const url = new URL(req.url, "http://localhost").pathname;
  const file = path.resolve(root, "." + url);
  if (!file.startsWith(root) || !(await stat(file).catch(() => null))?.isFile()) {
    return res.writeHead(404).end();
  }
  const policy = policies.find(item => new RegExp("^" + item.source + "$").test(url));
  for (const {key,value} of policy.headers) res.setHeader(key,value);
  res.setHeader("Content-Type", mime[path.extname(file)] ?? "application/octet-stream");
  res.end(await readFile(file));
});
const canary = "synthetic-test-value-for-playground";
const services = {
  gemini:"generativelanguage.googleapis.com", openai:"api.openai.com",
  anthropic:"api.anthropic.com", openrouter:"openrouter.ai",
  groq:"api.groq.com", mistral:"api.mistral.ai"
};
const excerpt = {pageid:42, title:"Test article", index:1, extract:"An excerpt. <img src=x>"};
const cited = "An excerpt [1].";
const draft = "```python\nprint(sum(range(1, 11)))\n```";
assert.throws(() => taskPrompt("research","topic",[]));
assert.throws(() => taskPrompt("shell","task"));
assert.throws(() => taskPrompt("write","task",[excerpt]));
assert(!citedAnswer("Fabrication [4]", [excerpt]));
assert(!citedAnswer("No citations", [excerpt]));
assert(!citedAnswer("Invalid [1] [0]", [excerpt]));
assert(citedAnswer("Supported [1, 2].", [excerpt,excerpt]));
assert(!citedAnswer("Missing [1, 2].", [excerpt]));
assert(!citedAnswer("Broken [1] [3, 4].", [excerpt,excerpt,excerpt]));
assert(!citedAnswer("[1]", [excerpt]));
await new Promise(resolve => server.listen(0,"127.0.0.1",resolve));
const home = "http://127.0.0.1:" + server.address().port;
let browser;
try {
  browser = await engine.launch();
  const page = await browser.newPage({viewport:{width:390,height:844}});
  page.setDefaultTimeout(10000);
  let answer = "Welcome!";
  let expectedHost;
  let personal = 0;
  let shared = 0;
  let pages = [excerpt];
  await page.route("**/*", async route => {
    const request = route.request();
    const url = new URL(request.url());
    const headers = request.headers();
    assert(!request.url().includes(canary));
    assert(!(request.postData() ?? "").includes(canary));
    const cors = {"access-control-allow-origin":home, "access-control-allow-methods":"GET, POST",
      "access-control-allow-headers":headers["access-control-request-headers"] || "*"};
    if (request.method() === "OPTIONS") return route.fulfill({headers:cors});
    if (url.origin === home || url.hostname === "en.wikipedia.org") {
      assert(!JSON.stringify(headers).includes(canary));
      if (url.hostname === "en.wikipedia.org") {
        assert.equal(url.searchParams.get("gsrsearch"),"Solar energy");
        return route.fulfill({headers:cors,json:{query:{pages}}});
      }
      if (url.pathname !== "/api/task") return route.continue();
      if (request.method() === "GET") return route.fulfill({json:{eligible:true}});
      shared++;
      const body = request.postDataJSON();
      assert.equal(body.consent,true);
      if (body.mode === "research") assert.equal(body.sources[0].extract,excerpt.extract);
      return route.fulfill({json:{text:answer}});
    }
    assert.equal(url.hostname,expectedHost);
    assert.equal(headers["x-goog-api-key"] ?? headers["x-api-key"] ?? headers.authorization,
      [services.gemini,services.anthropic].includes(expectedHost) ? canary : "Bearer " + canary);
    const prompt = request.postData();
    if (answer === draft) assert(prompt.includes("runnable Python"));
    if (answer === cited) assert(prompt.includes(excerpt.extract));
    personal++;
    const json = expectedHost === services.gemini
      ? {candidates:[{finishReason:"STOP",content:{parts:[{text:answer}]}}]}
      : expectedHost === services.anthropic ? {stop_reason:"end_turn",content:[{type:"text",text:answer}]}
      : {choices:[{finish_reason:"stop",message:{content:answer}}]};
    return route.fulfill({headers:cors,json});
  });
  await page.goto(home + "/try.html");
  const field = id => page.locator("#"+id);
  const choose = name => page.locator('input[value="'+name+'"] + span').click();
  async function submit(task) {
    await field("goal").fill(task);
    await field("consent").check();
    await page.locator('button[type="submit"]').click();
    await page.locator('button[type="submit"]:enabled').waitFor();
  }
  await submit("Say welcome");
  assert.equal(await field("output").textContent(),answer);
  await choose("research");
  answer = "Wrong [8]";
  await submit("Solar energy");
  assert(await field("output").isHidden());
  assert(await field("download").isHidden());
  assert.equal(await field("result-title").textContent(),"Sources only");
  assert.equal(await page.locator("#sources details[open] p").innerText(),excerpt.extract);
  assert.match(await field("task-status").innerText(),/citations/);
  pages = [];
  await submit("Solar energy");
  assert.equal(shared,2);
  pages = [excerpt];
  answer = cited;
  await submit("Solar energy");
  assert.equal(await page.locator("#sources a").getAttribute("href"),"https://en.wikipedia.org/?curid=42");
  assert.equal(await page.locator("#sources img").count(),0);
  const download = page.waitForEvent("download");
  await field("download").click();
  assert.match(await readFile(await (await download).path(),"utf8"),/curid=42/);
  await choose("python");
  answer = draft;
  await submit("Sum one to ten");
  assert.equal(shared,4);
  assert(await field("stdout").isHidden());
  await field("execute").click();
  await field("stdout").waitFor();
  assert.equal(await field("stdout").textContent(),"55\n");
  for (const [code,pattern] of [
    ["print(7*6)",/42/], ["print(open('file').read())",/Permission denied/],
    ["import socket",/Error/], ["while True: pass",/time limit/],
    ["print('x'*20000000)",/resource limit/], ["print('x'*12500)",/Output limit/]
  ]) {
    await field("source").fill(code);
    await field("execute").click();
    await field("stdout").waitFor();
    assert.match(await field("stdout").textContent(),pattern);
  }
  await page.locator('input[value="personal"]').check();
  for (const [provider, host] of Object.entries(services)) {
    expectedHost = host;
    await field("provider").selectOption(provider);
    await field("model").fill("test-model");
    for (const kind of ["research","python"]) {
      await choose(kind);
      answer = kind === "research" ? cited : draft;
      await field("provider-key").fill(canary);
      await submit(kind === "research" ? "Solar energy" : "Sum one to ten");
      assert.equal(await field("provider-key").inputValue(),"");
      if (kind === "research") assert.equal(await field("output").textContent(),cited);
      else {
        assert.equal(await field("source").inputValue(),"print(sum(range(1, 11)))");
        assert(await field("stdout").isHidden());
      }
      assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    }
  }
  assert.equal(personal,12);
  assert.equal(shared,4);
  assert(!(await page.content()).includes(canary));
  assert.deepEqual(await page.evaluate(() => [localStorage.length,sessionStorage.length]),[0,0]);
  console.log(engine.name(), "passed: shared modes, 12 personal requests, citations, downloads, Python review and limits, key isolation");
} finally {
  await browser?.close();
  server.close();
}
