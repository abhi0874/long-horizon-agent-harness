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
  for (const control of [...modes, submit, consent]) control.disabled = running;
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
  result.hidden = true;
}

async function sharedAnswer(task) {
  const response = await fetch("/api/task", {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify({goal: task, consent: true}),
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
  if (!task || task.length > 1500) return invalid(goal, "Enter a task of 1–1,500 characters.");
  const ownKey = modes.some(option => option.checked && option.value === "personal");
  const selected = provider.value;
  const modelId = model.value.trim();
  const secret = ownKey ? key.value.trim() : "";
  if (ownKey && !/^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$/.test(modelId)) {
    return invalid(model, "Enter a valid text model ID for the selected provider.");
  }
  if (ownKey && !/^[!-~]{1,512}$/.test(secret)) return invalid(key, "Enter the API key issued by this provider.");

  key.value = "";
  discardFile();
  running = true;
  updateControls();
  status.textContent = "Running your task…";
  try {
    const text = ownKey ? await generatePersonal(selected, modelId, task, secret) : await sharedAnswer(task);
    if (ownKey && secret.length >= 12 && text.includes(secret)) throw new PlaygroundError();
    output.textContent = text;
    fileUrl = URL.createObjectURL(new Blob([text], {type: "text/plain;charset=utf-8"}));
    download.href = fileUrl;
    result.hidden = false;
    status.textContent = "Task finished.";
    document.querySelector("#result-title").focus();
  } catch (error) {
    status.textContent = ownKey ? personalError(selected, error)
      : error instanceof PlaygroundError ? error.message : "The free demo could not finish. Your prompt is still here.";
  } finally {
    running = false;
    updateControls();
  }
});

window.addEventListener("pagehide", () => {
  key.value = "";
});
updateControls();
