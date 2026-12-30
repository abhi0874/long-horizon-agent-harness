import { taskPrompt } from "../tasks.js";
import { generateText, GeminiError } from "../gemini.js";

const origin = "https://horizon-walkthrough.vercel.app";
// Reviewed subset of Google's supported free-client regions for this portfolio.
const countries = new Set(("AR AU BD BR CA CL CO CR DO EC EG GH ID IL IN JP KE KH KR LK MA MX MY NG NP NZ PA PE PH PK PR PY QA SA SG TH TT TW US UY VN ZA AE BH JO KW OM TN TR").split(" "));
const messages = {
  invalid: "Enter a task of 1–1,500 characters.",
  consent: "Confirm the age and prompt-sharing notice to run your task.",
  region: "Live generation is unavailable in your region. You can still explore the recorded run.",
  origin: "Open the public playground to run a task.",
  quota: "The free request limit was reached. Try again later or explore the recorded run.",
  blocked: "Gemini could not return a complete answer. Try a shorter or different writing task.",
  unavailable: "Live generation is temporarily unavailable. Your task is still here.",
};
export default async function handler(req, res) {
  res.setHeader("Cache-Control", "private, no-store");
  const fail = (status, code) => res.status(status).json({error:code, message:messages[code]});
  if (req.method !== "GET" && req.method !== "POST") {
    res.setHeader("Allow", "GET, POST");
    return fail(405, "origin");
  }
  if (req.headers.host !== new URL(origin).hostname ||
      (req.headers.origin !== undefined && req.headers.origin !== origin) ||
      (req.method === "POST" && req.headers.origin !== origin) ||
      req.headers["sec-fetch-site"] !== "same-origin") return fail(403, "origin");
  const eligible = countries.has(req.headers["x-vercel-ip-country"]);
  if (req.method === "GET") return res.status(200).json({eligible});
  if (!eligible) return fail(403, "region");
  if (req.headers["content-type"]?.split(";")[0] !== "application/json") return fail(415, "invalid");
  if (Number(req.headers["content-length"]) > 20000) return fail(413, "invalid");
  const body = req.body;
  if (!body || typeof body !== "object" || Array.isArray(body) || Object.keys(body).some(k => !["goal","consent","mode","sources"].includes(k))) return fail(400, "invalid");
  if (body.consent !== true) return fail(400, "consent");
  const goal = typeof body.goal === "string" ? body.goal.trim() : "";
  if (!goal || goal.length > (body.mode === "research" ? 180 : 1500)) return fail(400, "invalid");
  let task;
  try {
    task = taskPrompt(body.mode ?? "write", goal, body.sources);
  } catch {
    return fail(400, "invalid");
  }
  const key = process.env.PLAYGROUND_GEMINI_KEY;
  if (!key) return fail(503, "unavailable");
  try {
    return res.status(200).json({text: await generateText(task, key)});
  } catch (error) {
    if (error instanceof GeminiError && error.code === "quota") return fail(429, "quota");
    if (error instanceof GeminiError && error.code === "blocked") return fail(422, "blocked");
    return fail(503, "unavailable");
  }
}
