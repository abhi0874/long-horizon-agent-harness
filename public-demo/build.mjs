// Build only the browser runtime. No Python or user code runs on the host.
import { build } from "esbuild";
import { mkdir, readFile, writeFile } from "node:fs/promises";
import { gzipSync } from "node:zlib";
import { COMPONENT_MODULE_NAMES } from "./node_modules/@pydantic/monty/dist/worker/componentModules.js";

const worker = "node_modules/@pydantic/monty/dist/worker";
await mkdir("runtime", {recursive: true});
await build({
  entryPoints: {monty: worker + "/index.js", worker: worker + "/browserWorkerEntry.js"},
  bundle: true, external: ["node:fs/promises"], platform: "browser", format: "esm", target: "es2022",
  outdir: "runtime", minify: true, legalComments: "inline"
});
for (const name of COMPONENT_MODULE_NAMES) {
  const bytes = await readFile(worker + "/component/" + name);
  await writeFile("runtime/" + name + ".bin", gzipSync(bytes, {level: 9}));
}
await writeFile("runtime/modules.json", JSON.stringify(COMPONENT_MODULE_NAMES));
const notices = [];
for (const name of ["@pydantic/monty", "@bytecodealliance/preview2-shim", "@opentelemetry/api", "@opentelemetry/api-logs"]) {
  notices.push(name, await readFile("node_modules/" + name + "/LICENSE", "utf8"));
}
await writeFile("runtime/licenses.txt", notices.join("\n\n"));
