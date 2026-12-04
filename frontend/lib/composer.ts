import type { Wire } from "./model";
export type Config = Wire["SelectedConfig"];
export type Limits = Wire["Capabilities"];
export type Draft = Omit<Wire["Create"], "request_id">;
export const numericFields = {
    max_steps: "Step budget",
    max_tokens: "Token budget",
    time_limit_s: "Time limit (seconds)",
    max_output_tokens: "Output token cap",
    timeout_s: "Request timeout (seconds)",
    max_retries: "Retry limit",
    compaction_percent: "Compaction threshold (%)",
    stuck_threshold: "Stuck detection threshold",
    stuck_recoveries: "Recovery attempts",
};
export function initialDraft(c: Limits): Draft {
    const d = c.default_config;
    return {
        goal: "",
        target: { path: "", sha256: "" },
        subtasks: [],
        policy: {
            allow: c.tools.includes("write_file") ? ["write_file"] : [],
            require_approval: c.approval_required.includes("write_file")
                ? ["write_file"]
                : [],
            fetch_prefix: [],
            delegations: [],
        },
        config: {
            ...d,
            compaction_percent: d.compaction_percent ?? null,
            stuck_threshold: d.stuck_threshold ?? null,
            fallback_order: d.fallback_order ?? null,
        },
    };
}
export const lines = (value: string) =>
    value
        .split("\n")
        .map((v) => v.trim())
        .filter(Boolean);
const pathOk = (p: string) =>
    p.length <= 1024 &&
    p.split("/").length <= 32 &&
    p.split("/").every((x) => /^[a-zA-Z0-9_][\w.-]{0,119}$/.test(x));
const digestOk = (s: string) => /^[a-f0-9]{64}$/.test(s);
const textOk = (s: string) => s.trim().length > 0 && s.length <= 4096;
function urlOk(value: string) {
    try {
        const u = new URL(value);
        return (
            ["http:", "https:"].includes(u.protocol) &&
            !u.username &&
            !u.password &&
            !u.search &&
            !u.hash
        );
    } catch {
        return false;
    }
}
export function issues(d: Draft, c: Limits): Record<string, string> {
    const errors: Record<string, string> = {},
        cfg = d.config,
        p = d.policy;
    if (!textOk(d.goal)) errors.goal = "Enter a goal of 1–4,096 characters.";
    const seen = new Set<string>();
    [d.target, ...d.subtasks].forEach((t, i) => {
        const k = t.path.toLowerCase();
        if (!pathOk(t.path) || seen.has(k) || i >= 32)
            errors["path" + i] = "Enter a unique relative workspace path.";
        seen.add(k);
        if (!digestOk(t.sha256))
            errors["hash" + i] =
                "Enter all 64 lowercase hexadecimal characters.";
    });
    for (const [k, label] of Object.entries(numericFields)) {
        const n = cfg[k as keyof typeof numericFields];
        const min =
            (
                {
                    max_retries: 0,
                    stuck_recoveries: 0,
                    stuck_threshold: 2,
                } as Record<string, number>
            )[k] ?? 1;
        const max = c.ceilings[k] ?? (k === "stuck_recoveries" ? 8 : 100);
        if (
            n === null &&
            (k === "compaction_percent" || k === "stuck_threshold")
        )
            continue;
        if (n === null || !Number.isSafeInteger(n) || n < min || n > max)
            errors[k] =
                label + " must be an integer from " + min + " to " + max + ".";
    }
    if (cfg.timeout_s > cfg.time_limit_s)
        errors.timeout_s = "Request timeout exceeds the run time limit.";
    if (cfg.max_output_tokens > cfg.max_tokens)
        errors.max_output_tokens = "Output cap exceeds the token budget.";
    if (cfg.provider === "gemini") {
        if (cfg.model !== c.gemini_model)
            errors.provider = "Gemini is unavailable in this local session.";
        else if (cfg.gemini_consent !== true)
            errors.gemini_consent =
                "Acknowledge what this run sends to Google.";
    } else if (
        cfg.provider !== "ollama" ||
        cfg.model !== "qwen3.8:latest" ||
        cfg.gemini_consent
    )
        errors.provider = "Select the qualified local model.";
    if (
        cfg.fallback_order &&
        (cfg.provider !== "ollama" ||
            !["compatible,native", "native,compatible"].includes(
                cfg.fallback_order,
            ) ||
            !cfg.fallback_order.split(",").every((r) => c.routes.includes(r)) ||
            cfg.max_retries < 1)
    )
        errors.fallback_order =
            "Both local routes and at least one retry are required.";
    if (
        p.allow.some((t) => !c.tools.includes(t)) ||
        p.require_approval.some((t) => !p.allow.includes(t)) ||
        p.allow.some(
            (t) =>
                c.approval_required.includes(t) &&
                !p.require_approval.includes(t),
        )
    )
        errors.permissions = "Review the launch tool and approval policy.";
    if (
        (p.allow.includes("fetch_url") && !p.fetch_prefix.length) ||
        p.fetch_prefix.length > 16 ||
        p.fetch_prefix.some((v) => !urlOk(v))
    )
        errors.scope =
            "Enter up to 16 permitted HTTP(S) URL prefixes without credentials, queries or fragments.";
    const names = new Set<string>();
    p.delegations.forEach((j, i) => {
        if (
            i >= 16 ||
            !/^[a-zA-Z0-9][\w.:-]{0,159}$/.test(j.name) ||
            names.has(j.name) ||
            !textOk(j.objective) ||
            ![j.max_steps, j.max_tokens].every(
                (n) => Number.isSafeInteger(n) && n > 0,
            ) ||
            j.max_steps > cfg.max_steps ||
            j.max_tokens > cfg.max_tokens ||
            !j.permitted_tools.every(
                (t) =>
                    ["read_file", "fetch_url"].includes(t) &&
                    p.allow.includes(t),
            ) ||
            j.context_inputs.length > 16 ||
            !j.context_inputs.every(textOk) ||
            j.urls.length > 16 ||
            !j.urls.every(
                (u) =>
                    urlOk(u) &&
                    p.fetch_prefix.some((prefix) => u.startsWith(prefix)),
            ) ||
            Object.entries(j.artifacts ?? {}).length > 16 ||
            !Object.entries(j.artifacts ?? {}).every(
                ([path, hash]) => pathOk(path) && digestOk(hash),
            )
        )
            errors["child" + i] =
                "Check the unique name, objective, read-only scope, references and parent budget.";
        names.add(j.name);
    });
    return errors;
}
