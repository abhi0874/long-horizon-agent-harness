const editor = document.querySelector("#editor");
const source = document.querySelector("#source");
const run = document.querySelector("#execute");
const output = document.querySelector("#stdout");
const status = document.querySelector("#python-status");
const save = document.querySelector("#save-source");
let revision = 0;

function clearOutput() {
  revision++;
  output.hidden = true;
  output.textContent = "";
  status.textContent = "";
}

export function openEditor(program) {
  if (program !== undefined) {
    source.value = program;
    clearOutput();
  }
  editor.hidden = false;
  source.focus();
  editor.scrollIntoView({block: "start"});
}

export function hideEditor() {
  editor.hidden = true;
  clearOutput();
}

source.addEventListener("input", clearOutput);
save.addEventListener("click", () => {
  if (!source.value.trim()) return source.focus();
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([source.value], {type: "text/plain;charset=utf-8"}));
  link.download = "horizon.py";
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 30000);
});

run.addEventListener("click", async () => {
  if (run.disabled) return;
  const code = source.value;
  if (!code.trim()) {
    status.textContent = "Enter a Python program first.";
    source.focus();
    return;
  }
  clearOutput();
  const current = revision;
  run.disabled = true;
  status.textContent = "Loading Python and running in this browser…";
  try {
    const {runPython} = await import("./python.js");
    const result = await runPython(code);
    if (current !== revision) return;
    status.textContent = result.ok ? "Run complete." : "Python stopped.";
    output.textContent = result.output || "No output. Use print() to display a value.";
    output.hidden = false;
    output.focus();
  } catch {
    if (current === revision) status.textContent = "Python could not start. Check your connection and browser support for WebAssembly.";
  } finally {
    run.disabled = false;
  }
});
