import { generateText, GeminiError } from "./gemini.js";

const instruction = "Respond to the visitor's task in concise plain text, within 150 words. You have no tools, files, or workspace access.";

const chatProviders = new Map([
  ["openai", {url: "https://api.openai.com/v1/chat/completions", tokenField: "max_completion_tokens"}],
  ["openrouter", {url: "https://openrouter.ai/api/v1/chat/completions", tokenField: "max_completion_tokens"}],
  ["groq", {url: "https://api.groq.com/openai/v1/chat/completions", tokenField: "max_completion_tokens"}],
  ["mistral", {url: "https://api.mistral.ai/v1/chat/completions", tokenField: "max_tokens"}],
]);

const providerLabels = {
  gemini: "Google Gemini",
  openai: "OpenAI",
  anthropic: "Anthropic",
  openrouter: "OpenRouter",
  groq: "Groq",
  mistral: "Mistral AI",
};

export async function generatePersonal(provider, model, goal, key) {
  if (provider === "gemini") {
    if (!/^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/.test(model)) throw new GeminiError("model");
    const availability = await fetch("/api/task", {
      cache: "no-store",
      credentials: "omit",
      signal: AbortSignal.timeout(5000)
    });
    if (!availability.ok) throw new GeminiError("unavailable");
    if (!(await availability.json()).eligible) throw new GeminiError("region");
    return generateText(goal, key, model);
  }

  const chat = chatProviders.get(provider);
  const anthropic = provider === "anthropic";
  if (!chat && !anthropic) throw new GeminiError("provider");
  if ((provider === "openrouter" && model.endsWith(":online")) ||
      (provider === "groq" && model.startsWith("groq/compound"))) {
    throw new GeminiError("model");
  }

  const response = await fetch(chat?.url ?? "https://api.anthropic.com/v1/messages", {
    method: "POST",
    cache: "no-store",
    credentials: "omit",
    redirect: "error",
    signal: AbortSignal.timeout(25000),
    headers: anthropic ? {
      "Content-Type": "application/json",
      "x-api-key": key,
      "anthropic-version": "2023-06-01",
      "anthropic-dangerous-direct-browser-access": "true"
    } : {"Content-Type": "application/json", Authorization: "Bearer " + key},
    body: JSON.stringify(anthropic ? {
      model, system: instruction, messages: [{role: "user", content: goal}], max_tokens: 768
    } : {
      model,
      messages: [{role: "system", content: instruction}, {role: "user", content: goal}],
      [chat.tokenField]: 768,
      ...(provider === "openrouter" ? {plugins: [{id: "web", enabled: false}]} : {})
    })
  });
  if (response.status === 429) throw new GeminiError("quota");
  if (response.status === 401 || response.status === 403) throw new GeminiError("key");
  if (response.status === 402) throw new GeminiError("billing");
  if (response.status === 400 || response.status === 404) throw new GeminiError("model");
  if (!response.ok) throw new GeminiError("unavailable");
  const data = await response.json();
  const completed = anthropic ? data.stop_reason === "end_turn" : data.choices?.[0]?.finish_reason === "stop";
  const raw = anthropic && Array.isArray(data.content)
    ? data.content.filter(part => part?.type === "text").map(part => part.text).join("")
    : data.choices?.[0]?.message?.content;
  if (!completed || typeof raw !== "string" || !raw.trim() || raw.length > 12000) {
    throw new GeminiError("blocked");
  }
  return raw.trim();
}

export function personalError(provider, error) {
  const label = providerLabels[provider];
  const messages = {
    quota: label + " rate or quota limit reached. Check your project’s usage limits.",
    key: label + " rejected this key or its permissions. Check that it belongs to the selected provider and allows browser requests.",
    model: label + " could not use this model. Check the model ID and your project’s access.",
    billing: label + " reported insufficient credit. Check your project’s billing settings.",
    blocked: label + " did not return a complete text answer. Try a shorter or different prompt.",
    region: "The Gemini option is unavailable in your region. Choose another provider if you have its key.",
  };
  return messages[error?.code] ?? label + " could not complete the request. Check your connection and provider access.";
}
