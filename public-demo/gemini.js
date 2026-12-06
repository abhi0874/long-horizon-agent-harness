const models = "https://generativelanguage.googleapis.com/v1beta/models/";

export class GeminiError extends Error {
  constructor(code) {
    super(code);
    this.code = code;
  }
}

export async function generateText(goal, key, model = "gemini-3.5-flash-lite") {
  const response = await fetch(models + encodeURIComponent(model) + ":generateContent", {
    method: "POST",
    cache: "no-store",
    credentials: "omit",
    redirect: "error",
    signal: AbortSignal.timeout(25000),
    headers: {"Content-Type": "application/json", "x-goog-api-key": key},
    body: JSON.stringify({
      systemInstruction: {parts: [{text: "You are the writing assistant in a professional portfolio demo. Respond to the visitor's writing task in concise plain text, within 150 words. You have no tools, files, or access to a workspace."}]},
      contents: [{role: "user", parts: [{text: goal}]}],
      generationConfig: {candidateCount: 1, maxOutputTokens: 768}
    })
  });
  if (response.status === 429) throw new GeminiError("quota");
  if (!response.ok) {
    const detail = await response.json().catch(() => null);
    const invalidKey = detail?.error?.details?.some?.(item => item?.reason === "API_KEY_INVALID");
    throw new GeminiError(response.status === 401 || response.status === 403 || invalidKey ? "key" : "unavailable");
  }
  const data = await response.json();
  const candidate = data.candidates?.[0];
  if (candidate?.finishReason !== "STOP" || !Array.isArray(candidate.content?.parts)) {
    throw new GeminiError("blocked");
  }
  const result = candidate.content.parts
    .filter(part => part?.thought !== true && typeof part?.text === "string")
    .map(part => part.text).join("").trim();
  if (!result || result.length > 12000) throw new GeminiError("blocked");
  const sources = candidate.citationMetadata?.citationSources ?? [];
  const citations = sources.map(source => source?.uri)
    .filter(uri => typeof uri === "string" && /^https?:\/\//i.test(uri));
  return result + (citations.length ? "\n\nSources\n" + citations.join("\n") : "");
}
