import type { Wire, Period } from "./model";
let session: Wire["SessionGrant"] | null = null;
let launch: Promise<void> | undefined;
export class SessionExpired extends Error {}
export class ApiProblem extends Error {
    constructor(
        public status: number,
        message: string,
    ) {
        super(message);
    }
}
async function send(
    path: string,
    init: RequestInit = {},
    stream = false,
): Promise<Response> {
    const r = await fetch("/api/v1/" + path, {
        ...init,
        signal: stream
            ? init.signal
            : init.signal
              ? AbortSignal.any([init.signal, AbortSignal.timeout(15000)])
              : AbortSignal.timeout(15000),
        mode: "same-origin",
        // Send only the loopback origin. Firefox suppresses the Origin proof
        // for same-origin JSON writes under the document's no-referrer policy.
        referrer: location.origin + "/",
        referrerPolicy: "same-origin",
        credentials: "same-origin",
        redirect: "error",
        cache: "no-store",
        headers: {
            ...(session ? { Authorization: "Bearer " + session.bearer } : {}),
            ...(init.method
                ? {
                      "Content-Type": "application/json",
                      ...(session ? { "X-Horizon-CSRF": session.csrf } : {}),
                  }
                : {}),
        },
    });
    if (r.status === 401) {
        session = null;
        launch = undefined;
        throw new SessionExpired(
            "Open a fresh launch link from your terminal.",
        );
    }
    if (!r.ok)
        throw new ApiProblem(
            r.status,
            r.status === 409
                ? "Run state or request identity changed. Refresh before continuing."
                : r.status === 422
                  ? "The service rejected this configuration. Review the fields and local policy."
                  : r.status === 403
                    ? "The local security policy refused this request."
                    : r.status === 429
                      ? "Too many requests. Wait a moment before retrying."
                      : "The local service could not complete this request.",
        );
    return r;
}
async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
    return (await send(path, init)).json();
}
export function connect() {
    const ticket = new URLSearchParams(location.hash.slice(1)).get("ticket");
    if (ticket)
        history.replaceState(null, "", location.pathname + location.search);
    if (session) return Promise.resolve();
    if (!launch) {
        if (!ticket)
            return Promise.reject(
                new SessionExpired(
                    "Open the launch link from your local Horizon terminal.",
                ),
            );
        launch = request<Wire["SessionGrant"]>("session", {
            method: "POST",
            body: JSON.stringify({ ticket }),
        })
            .then((s) => {
                session = s;
            })
            .catch((error) => {
                launch = undefined;
                throw error;
            });
    }
    return launch;
}
export const overview = (period: Period, signal: AbortSignal) =>
    request<Wire["Overview"]>("overview?period=" + period, { signal });
export const recent = (signal: AbortSignal, cursor = "") =>
    request<Wire["Page_RunView_"]>(
        "runs?limit=4&sort=created&order=desc" +
            (cursor ? "&cursor=" + encodeURIComponent(cursor) : ""),
        {
            signal,
        },
    );
export const health = (signal: AbortSignal) =>
    request<Wire["HealthView"]>("health", { signal });
export async function logout() {
    await send("session", { method: "DELETE", body: "{}" });
    session = null;
    launch = undefined;
}

export const capabilities = (signal: AbortSignal) =>
    request<Wire["Capabilities"]>("capabilities", { signal });
export const createRun = (body: Wire["Create"]) =>
    request<Wire["RunView"]>("runs", {
        method: "POST",
        body: JSON.stringify(body),
    });
export const getRun = (key: string, signal?: AbortSignal) =>
    request<Wire["RunView"]>("runs/" + encodeURIComponent(key), { signal });
export const executeRun = (key: string, revision: number) =>
    request<Wire["Ack"]>("runs/" + encodeURIComponent(key) + "/execute", {
        method: "POST",
        body: JSON.stringify({ expected_revision: revision }),
    });

type WorkspacePages = {
    tasks: Wire["TaskView"];
    attempts: Wire["AttemptView"];
    approvals: Wire["ApprovalView"];
    delegations: Wire["ChildView"];
};
export async function runRows<K extends keyof WorkspacePages>(
    key: string,
    kind: K,
    signal: AbortSignal,
) {
    const path = "runs/" + encodeURIComponent(key) + "/" + kind + "?limit=100";
    const items: WorkspacePages[K][] = [];
    let cursor: string | null = null,
        revision: number | null = null;
    do {
        const page: {
            items: WorkspacePages[K][];
            next: string | null;
            revision: number | null;
        } = await request(
            path + (cursor ? "&cursor=" + encodeURIComponent(cursor) : ""),
            { signal },
        );
        revision = page.revision;
        items.push(...page.items);
        cursor = page.next;
    } while (cursor);
    return { items, revision };
}
export const eventHistory = (
    key: string,
    after: number,
    limit: number,
    signal: AbortSignal,
) =>
    request<Wire["Page_Event_"]>(
        "runs/" +
            encodeURIComponent(key) +
            "/events?after=" +
            after +
            "&limit=" +
            limit,
        { signal },
    );
export const eventDetail = (key: string, seq: number, signal: AbortSignal) =>
    request<Wire["EventDetail"]>(
        "runs/" + encodeURIComponent(key) + "/events/" + seq,
        { signal },
    );
export const openStream = (key: string, after: number, signal: AbortSignal) =>
    send(
        "runs/" + encodeURIComponent(key) + "/stream?after=" + after,
        { signal, headers: { Accept: "text/event-stream" } },
        true,
    );

export function operatorCommand(
    p: import("./controls").Proposal,
    command: import("./controls").Command,
    body: Wire["Command"] | Wire["Decision"],
) {
    const route =
        command === "approve" || command === "deny"
            ? "approvals/" + encodeURIComponent(p.approval!.id) + "/decision"
            : command;
    return request<Wire["Ack"] | Wire["RunView"]>(
        "runs/" + encodeURIComponent(p.run.key) + "/" + route,
        { method: "POST", body: JSON.stringify(body) },
    );
}
export const requestReplay = (key: string, revision: number) =>
    request<Wire["JobRef"]>("runs/" + encodeURIComponent(key) + "/replay", {
        method: "POST",
        body: JSON.stringify({ expected_revision: revision }),
    });
export const replayStatus = (job: string, signal: AbortSignal) =>
    request<Wire["JobView"]>("jobs/" + encodeURIComponent(job), { signal });

export const historyPage = (query: string, signal: AbortSignal) =>
    request<Wire["Page_RunView_"]>("runs?" + query, { signal });
export const artifactPage = (
    key: string,
    cursor: string,
    signal: AbortSignal,
) =>
    request<Wire["Page_ArtifactView_"]>(
        "runs/" +
            encodeURIComponent(key) +
            "/artifacts?limit=50" +
            (cursor ? "&cursor=" + encodeURIComponent(cursor) : ""),
        { signal },
    );
export const memoryPage = (key: string, query: string, signal: AbortSignal) =>
    request<Wire["Page_MemoryView_"]>(
        "runs/" + encodeURIComponent(key) + "/memories?" + query,
        { signal },
    );
export const artifactInfo = (key: string, id: string, signal: AbortSignal) =>
    request<Wire["ArtifactDetail"]>(
        "runs/" +
            encodeURIComponent(key) +
            "/artifacts/" +
            encodeURIComponent(id),
        { signal },
    );
export async function saveAttachment(
    key: string,
    artifact: Wire["ArtifactView"] | null,
    revision: number,
    signal: AbortSignal,
) {
    const base = "runs/" + encodeURIComponent(key);
    const r = artifact
        ? await send(
              base +
                  "/artifacts/" +
                  encodeURIComponent(artifact.id) +
                  "/download",
              { signal },
          )
        : await send(base + "/trace", {
              method: "POST",
              body: JSON.stringify({ expected_revision: revision }),
              signal,
          });
    if (!r.headers.get("content-disposition")?.startsWith("attachment;"))
        throw new Error("Attachment unavailable.");
    const bytes = await r.arrayBuffer();
    if (artifact) {
        const digest = Array.from(
            new Uint8Array(await crypto.subtle.digest("SHA-256", bytes)),
            (n) => n.toString(16).padStart(2, "0"),
        ).join("");
        if (artifact.size !== bytes.byteLength || digest !== artifact.digest)
            throw new Error("Artifact verification failed.");
    }
    signal.throwIfAborted();
    const url = URL.createObjectURL(
        new Blob([bytes], { type: "application/octet-stream" }),
    );
    const link = document.createElement("a");
    link.href = url;
    link.download = artifact
        ? artifact.path.split("/").at(-1)!
        : "horizon-trace.html";
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 30000);
}

export const localSettings = (signal: AbortSignal) =>
    request<Wire["Settings"]>("settings", { signal });
export const sessionStatus = (signal: AbortSignal) =>
    request<Wire["SessionInfo"]>("session", { signal });
export const updateDefaults = (
    generation: number,
    defaults: Wire["LocalConfig"],
) =>
    request<Wire["Settings"]>("settings", {
        method: "PATCH",
        body: JSON.stringify({ expected_generation: generation, defaults }),
    });
