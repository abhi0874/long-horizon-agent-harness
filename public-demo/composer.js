import { hideEditor, openEditor } from "./editor.js";
import { citedAnswer, researchSources } from "./research.js";
import { taskPrompt } from "./tasks.js";
import { generatePersonal, personalError } from "./providers.js";

const form = document.querySelector("#task-form");
const goal = document.querySelector("#goal");
const submit = form.querySelector("button");
const status = document.querySelector("#task-status");
const result = document.querySelector("#task-result");
const output = document.querySelector("#output");
const download = document.querySelector("#download");
const modes = [...form.querySelectorAll('input[name="access"]')];
const personal = document.querySelector("#personal-key");
const provider = document.querySelector("#provider");
const model = document.querySelector("#model");
const key = document.querySelector("#provider-key");
const consent = document.querySelector("#consent");
const kinds = [...document.querySelectorAll('input[name="kind"]')];
const guidance = document.querySelector("#mode-help");
const evidence = document.querySelector("#evidence");
const list = document.querySelector("#sources");
const resultTitle = document.querySelector("#result-title");
const drafts = new Map();
const settings = {
  write: {
    label: "Your task", placeholder: goal.placeholder, help: guidance.textContent, action: "Run task"
  },
  research: {
    label: "Research topic", placeholder: "For example, solar energy storage",
    help: "Use a short topic or keywords. Wikipedia receives the search. Your provider receives the topic and up to three public article excerpts.",
    action: "Research topic"
  },
  python: {
    label: "What should the program do?", placeholder: "Print the first ten Fibonacci numbers.",
    help: "AI will draft Python for you to review. Only Run Python executes the code.",
    action: "Generate Python"
  }
};
let kind = kinds.find(option => option.checked).value;

function selectTask(next) {
  drafts.set(kind, goal.value);
  kind = next;
  const config = settings[kind];
  goal.value = drafts.get(kind) ?? "";
  goal.placeholder = config.placeholder;
  goal.maxLength = kind === "research" ? 180 : 1500;
  goal.setCustomValidity("");
  goal.labels[0].textContent = config.label;
  guidance.textContent = config.help;
  submit.textContent = config.action;
  document.querySelector("#python-intro").hidden = kind !== "python";
  consent.checked = false;
  status.textContent = "";
  hideEditor();
  discardFile();
}

for (const option of kinds) option.addEventListener("change", () => selectTask(option.value));
document.querySelector("#open-editor").addEventListener("click", () => openEditor());
class PlaygroundError extends Error {}
let fileUrl;
let running = false;

function updateControls() {
  const ownKey = modes.some(option => option.checked && option.value === "personal");
  personal.hidden = !ownKey;
  for (const control of [provider, model, key]) {
    control.disabled = !ownKey || running;
    control.required = ownKey;
  }
  for (const control of [...modes, ...kinds, submit, consent, document.querySelector("#open-editor")]) control.disabled = running;
  goal.readOnly = running;
}

for (const option of modes) {
  option.addEventListener("change", () => {
    key.value = "";
    updateControls();
  });
}
provider.addEventListener("change", () => {
  key.value = "";
  model.value = provider.value === "gemini" ? "gemini-3.5-flash-lite" : "";
  model.setCustomValidity("");
});

for (const control of [goal, model, key]) {
  control.addEventListener("input", () => control.setCustomValidity(""));
}

function invalid(control, message) {
  control.setCustomValidity(message);
  control.reportValidity();
}

function discardFile() {
  if (fileUrl) URL.revokeObjectURL(fileUrl);
  fileUrl = undefined;
  download.removeAttribute("href");
  output.textContent = "";
  output.hidden = false;
  download.hidden = false;
  resultTitle.textContent = "Your result";
  list.replaceChildren();
  evidence.hidden = true;
  result.hidden = true;
}

function showSources(sources, expand = false) {
  evidence.hidden = sources.length === 0;
  for (const source of sources) {
    const item = document.createElement("li");
    const link = document.createElement("a");
    link.href = source.url;
    link.textContent = source.title;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    const details = document.createElement("details");
    details.open = expand;
    const summary = document.createElement("summary");
    summary.textContent = "Read excerpt";
    const excerpt = document.createElement("p");
    excerpt.textContent = source.extract;
    details.append(summary, excerpt);
    item.append(link, details);
    list.append(item);
  }
}

async function sharedAnswer(task, sources) {
  const body = {goal: task, consent: true};
  if (kind !== "write") body.mode = kind;
  if (sources.length) body.sources = sources.map(({title, extract}) => ({title, extract}));
  const response = await fetch("/api/task", {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify(body),
    cache: "no-store",
    signal: AbortSignal.timeout(35000)
  });
  if (response.status === 429) {
    throw new PlaygroundError("The free demo limit was reached. Try again later or choose Use my own API key.");
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok || typeof data.text !== "string" || !data.text.trim()) {
    throw new PlaygroundError(typeof data.message === "string" ? data.message : "The free demo could not finish. Try again later.");
  }
  return data.text;
}

form.addEventListener("submit", async event => {
  event.preventDefault();
  if (running || !consent.checked) return;
  const task = goal.value.trim();
  if (kind === "research" && (!task || task.length > 180)) return invalid(goal, "Enter a topic of up to 180 characters.");
  if (!task || task.length > 1500) return invalid(goal, "Enter a task of 1–1,500 characters.");
  const ownKey = modes.some(option => option.checked && option.value === "personal");
  const selected = provider.value;
  const modelId = model.value.trim();
  const secret = ownKey ? key.value.trim() : "";
  if (ownKey && !/^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$/.test(modelId)) {
    return invalid(model, "Enter a valid text model ID for the selected provider.");
  }
  if (ownKey && !/^[!-~]{1,512}$/.test(secret)) return invalid(key, "Enter the API key issued by this provider.");

  if (ownKey && (task.includes(secret) || modelId.includes(secret))) {
    return invalid(goal, "Keep your API key out of the prompt and model ID.");
  }
  key.value = "";
  discardFile();
  hideEditor();
  running = true;
  updateControls();
  status.textContent = "Running your task…";
  let sources = [];
  try {
    if (kind === "research") {
      status.textContent = "Looking up Wikipedia sources…";
      try {
        sources = await researchSources(task);
      } catch {
        throw new PlaygroundError("Wikipedia is unavailable. Try again later. No model request was sent.");
      }
      if (!sources.length) throw new PlaygroundError("No excerpts found. Try a shorter topic or different keywords.");
      status.textContent = "Preparing an answer from the retrieved sources…";
    }
    const text = ownKey
      ? await generatePersonal(selected, modelId, taskPrompt(kind, task, sources), secret)
      : await sharedAnswer(task, sources);
    if (ownKey && text.includes(secret)) throw new PlaygroundError("Provider output withheld. Check your provider settings.");
    if (kind === "python") {
      const program = text.replace(/^```(?:python|py)?\s*\n([\s\S]*?)\n```$/i, "$1");
      if (!program.trim() || program.includes("```") || program.length > 12000) {
        throw new PlaygroundError("The provider did not return a single Python program. Try a simpler request.");
      }
      status.textContent = "Draft ready. Review the code before running it.";
      openEditor(program);
      return;
    }
    if (kind === "research" && !citedAnswer(text, sources)) {
      throw new PlaygroundError("The response lacked usable citations. Try a more specific topic.");
    }
    showSources(sources);
    output.textContent = text;
    const refs = sources.map((source, i) => `[${i+1}] ${source.title} — ${source.url}`);
    const content = [text, ...refs].join("\n\n");
    fileUrl = URL.createObjectURL(new Blob([content], {type: "text/plain;charset=utf-8"}));
    download.href = fileUrl;
    download.download = sources.length ? "research.txt" : "result.txt";
    download.textContent = "Download " + download.download;
    result.hidden = false;
    status.textContent = "Task finished.";
    resultTitle.focus();
  } catch (error) {
    status.textContent = error instanceof PlaygroundError ? error.message
      : ownKey ? personalError(selected, error) : "The free demo could not finish. Your prompt is still here.";
    if (sources.length) {
      resultTitle.textContent = "Sources only";
      output.hidden = true;
      download.hidden = true;
      showSources(sources, true);
      result.hidden = false;
      resultTitle.focus();
    }
  } finally {
    running = false;
    updateControls();
  }
});

window.addEventListener("pagehide", () => {
  key.value = "";
});
selectTask(kind);
updateControls();
