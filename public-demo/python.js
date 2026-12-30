import { createWorkerPool } from "./runtime/monty.js";

let compiled;
async function loadRuntime() {
  const signal = AbortSignal.timeout(45000);
  const names = await (await fetch("./runtime/modules.json", {signal})).json();
  const modules = await Promise.all(names.map(async name => {
    const response = await fetch("./runtime/" + name + ".bin", {signal});
    if (!response.ok) throw new Error("Runtime unavailable");
    const bytes = response.body.pipeThrough(new DecompressionStream("gzip"));
    const wasm = new Response(bytes, {headers: {"Content-Type": "application/wasm"}});
    return [name, await WebAssembly.compileStreaming(wasm)];
  }));
  return Object.fromEntries(modules);
}

export async function runPython(source) {
  if (!source.trim() || source.length > 12000) throw new Error("Invalid program size");
  compiled ??= loadRuntime().catch(error => {
    compiled = undefined;
    throw error;
  });
  const pool = await createWorkerPool(await compiled, {
    workerUrl: new URL("./runtime/worker.js", import.meta.url),
    maxProcesses: 1, requestTimeout: 4
  });
  let session;
  let output = "";
  try {
    session = await pool.checkout({limits: {
      maxMemory: 8000000, maxFeedDurationSecs: 2, maxRecursionDepth: 128,
      maxTotalSleepSecs: 0, maxSuspensions: 32
    }});
    // Discard the final expression so only bounded text crosses into the UI.
    await session.feedRun(source + "\nNone", {
      printCallback(_stream, text) {
        if (output.length + text.length > 12000) throw new Error("Output limit exceeded");
        output += text;
      }
    });
    return {ok: true, output};
  } catch (error) {
    const message = String(error.message).slice(0, 500);
    if (/timeout|timed out|duration/i.test(message)) return {ok:false, output:"Execution time limit reached."};
    if (/memory|allocator|crash/i.test(message)) return {ok:false, output:"Python stopped at a resource limit."};
    return {ok:false, output:message || "Python could not finish this program."};
  } finally {
    try { await session?.close(); } finally { await pool.close(); }
  }
}
