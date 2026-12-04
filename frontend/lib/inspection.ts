export const screens = {
    history: "Run history",
    artifacts: "Artifact viewer",
    memory: "Memory explorer",
    replay: "Replay & trace",
} as const;
export type Screen = keyof typeof screens;
export const opaque = (s: string) => /^[a-f0-9]{64}$/.test(s);
export function inspector(q: URLSearchParams) {
    const s = q.get("screen");
    if (!s) return null;
    if (!Object.hasOwn(screens, s)) return "invalid";
    const key = q.get("run"),
        id = q.get("artifact");
    if (
        (key !== null && !opaque(key)) ||
        (id !== null && (!opaque(id) || !key || s !== "artifacts"))
    )
        return "invalid";
    return [s, key, id].filter(Boolean).join(":");
}
export function citation(s: string) {
    try {
        const u = new URL(s);
        return ["http:", "https:"].includes(u.protocol) &&
            !u.username &&
            !u.password
            ? u.href
            : null;
    } catch {
        return null;
    }
}
export function tokens(line: string) {
    return line.split(
        /("(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|\b(?:def|class|from|return|import|const|let|function|true|false|null|if|else|for|in|async|await|\d+)\b)/g,
    );
}

export const defaultFilters = {
    q: "",
    status: "",
    route: "",
    from: "",
    to: "",
    sort: "created",
    order: "desc",
};

export function catalogFilters(params: URLSearchParams) {
    const readDate = (key: string) => {
        const value = params.get(key) ?? "";
        const stamp = Date.parse(value);
        return /^\d{4}-\d{2}-\d{2}$/.test(value) &&
            Number.isFinite(stamp) &&
            new Date(stamp).toISOString().slice(0, 10) === value
            ? value
            : "";
    };
    function choice(key: keyof typeof defaultFilters, values: string[]) {
        const value = params.get(key) ?? "";
        return values.includes(value) ? value : defaultFilters[key];
    }
    return {
        q: (params.get("q") ?? "").slice(0, 128),
        status: choice("status", [
            "ready",
            "running",
            "paused",
            "succeeded",
            "failed",
            "cancelled",
            "exhausted",
        ]),
        route: choice("route", ["native", "compatible", "gemini"]),
        sort: choice("sort", ["created", "duration", "steps"]),
        order: choice("order", ["asc", "desc"]),
        from: readDate("from"),
        to: readDate("to"),
    };
}

export function catalogQuery(filters: typeof defaultFilters) {
    const q = new URLSearchParams();
    for (const key of Object.keys(
        defaultFilters,
    ) as (keyof typeof defaultFilters)[])
        if (filters[key] !== defaultFilters[key]) q.set(key, filters[key]);
    return q;
}
