"use client";
import {
    useCallback,
    useEffect,
    useRef,
    useState,
    useSyncExternalStore,
    type ReactNode,
} from "react";
import {
    ArrowLeft,
    ArrowRight,
    BookOpen,
    Clock,
    Download,
    FileText,
    FolderOpen,
    History,
    Layers,
    Search,
    ShieldCheck,
} from "lucide-react";
import {
    ApiProblem,
    SessionExpired,
    artifactInfo,
    artifactPage,
    getRun,
    historyPage,
    memoryPage,
    saveAttachment,
    eventHistory,
    eventDetail,
    runRows,
} from "../lib/client";
import {
    catalogFilters,
    catalogQuery,
    defaultFilters,
    citation,
    screens,
    tokens,
    type Screen,
} from "../lib/inspection";
import { count, type Wire } from "../lib/model";
import { Modal } from "./shell";
import { RunStatus } from "./run-status";
import { ReplayStatus } from "./run-controls";

const narrowQuery = "(max-width: 767px)";
function subscribeWidth(change: () => void) {
    const media = matchMedia(narrowQuery);
    media.addEventListener("change", change);
    return () => media.removeEventListener("change", change);
}
function useMobileSheet() {
    const narrow = useSyncExternalStore(
        subscribeWidth,
        () => matchMedia(narrowQuery).matches,
        () => false,
    );
    const [opener, setOpener] = useState<HTMLElement | null>(null);
    if (!narrow && opener) setOpener(null);
    return { narrow, opener, open: setOpener, close: () => setOpener(null) };
}
type Nav = (view: string) => void;
type Exp = (e: unknown) => void;
type Run = Wire["RunView"];
type Art = Wire["ArtifactView"];
type Load<T> = (signal: AbortSignal) => Promise<T>;
function problem(e: unknown) {
    if (e instanceof ApiProblem)
        return (
            (
                {
                    403: "Access restricted. The requested content cannot be displayed.",
                    404: "This record is unavailable. It may have been removed or replaced.",
                    409: "The snapshot changed or its contents could not be verified. Refresh the selection.",
                    413: "This record exceeds the inspection limit.",
                } as Record<number, string>
            )[e.status] ?? e.message
        );
    return "The local service could not verify this request.";
}
function useRead<T>(load: Load<T>, expired: Exp) {
    const [record, set] = useState<{
            load: Load<T>;
            data?: T;
            error?: string;
        }>(),
        [n, bump] = useState(0);
    useEffect(() => {
        const c = new AbortController();
        void load(c.signal)
            .then((data) => {
                if (!c.signal.aborted) set({ load, data });
            })
            .catch((e) => {
                if (c.signal.aborted) return;
                if (e instanceof SessionExpired) expired(e);
                else set({ load, error: problem(e) });
            });
        return () => c.abort();
    }, [load, expired, n]);
    return {
        data: record?.load === load ? record.data : undefined,
        error: record?.load === load ? record.error : undefined,
        retry: () => {
            set(undefined);
            bump((i) => i + 1);
        },
    };
}
function Feedback({ error, retry }: { error?: string; retry: () => void }) {
    return (
        <p role="status">
            {error ?? "Reading local records…"}{" "}
            {error && <button onClick={retry}>Retry</button>}
        </p>
    );
}
const utc = (v: string) =>
    new Date(Number(BigInt(v) / 1000n))
        .toISOString()
        .replace("T", " ")
        .slice(0, 19);
function Links({ run, nav, current }: { run: Run; nav: Nav; current: string }) {
    return (
        <nav className="inspect-links" aria-label="Selected run views">
            {Object.entries({
                run: "Workspace",
                artifacts: "Artifacts",
                memory: "Memory",
                replay: "Replay & trace",
            }).map(([id, label]) => (
                <button
                    key={id}
                    aria-current={id === current ? "page" : undefined}
                    onClick={() => nav(id + ":" + run.key)}
                >
                    {label}
                </button>
            ))}
        </nav>
    );
}
function HistoryList({
    screen,
    nav,
    expired,
}: {
    screen: Screen;
    nav: Nav;
    expired: Exp;
}) {
    const readFilters = useCallback(
        () =>
            screen === "history"
                ? catalogFilters(new URLSearchParams(location.search))
                : defaultFilters,
        [screen],
    );
    const [filter, set] = useState(readFilters),
        [cursor, page] = useState("");
    useEffect(() => {
        function restore() {
            set(readFilters());
            page("");
        }
        window.addEventListener("popstate", restore);
        return () => window.removeEventListener("popstate", restore);
    }, [readFilters]);
    function change(k: keyof typeof filter, v: string) {
        const next = { ...filter, [k]: v };
        if (screen === "history") {
            const url = new URL(location.href);
            for (const name of Object.keys(defaultFilters))
                url.searchParams.delete(name);
            const query = catalogQuery(next);
            query.forEach((value, name) => url.searchParams.set(name, value));
            history.replaceState(
                { ...history.state, catalog: query.toString() },
                "",
                url,
            );
        }
        page("");
        set(next);
    }
    const q = new URLSearchParams({
        limit: "16",
        sort: filter.sort,
        order: filter.order,
    });
    for (const k of ["q", "status", "route"] as const)
        if (filter[k]) q.set(k, filter[k]);
    if (cursor) q.set("cursor", cursor);
    for (const [k, v] of [
        ["created_from", filter.from],
        ["created_to", filter.to],
    ])
        if (v)
            q.set(
                k,
                String(
                    Date.parse(v) * 1000 +
                        (k === "created_to" ? 86399999999 : 0),
                ),
            );
    const query = q.toString(),
        res = useRead(
            useCallback((s) => historyPage(query, s), [query]),
            expired,
        );
    const choose = (r: Run) =>
        nav((screen === "history" ? "run" : screen) + ":" + r.key);
    return (
        <>
            <div className="inspect-hero powder">
                <History />
                <div>
                    <h2>
                        {screen === "history" ? "Run catalog" : "Choose a run"}
                    </h2>
                    <p>
                        {screen === "history"
                            ? "Search local runs and inspect their recorded outcomes."
                            : "Select the persisted run to inspect."}
                    </p>
                </div>
            </div>
            <section className="inspect-panel">
                <div className="inspect-filters">
                    <label>
                        <Search size={15} />
                        Search runs
                        <input
                            type="search"
                            maxLength={128}
                            placeholder="Goal or run ID"
                            value={filter.q}
                            onChange={(e) => change("q", e.target.value)}
                        />
                    </label>
                    {(
                        [
                            [
                                "status",
                                "Status",
                                [
                                    "",
                                    "ready",
                                    "running",
                                    "paused",
                                    "succeeded",
                                    "failed",
                                    "cancelled",
                                    "exhausted",
                                ],
                            ],
                            [
                                "route",
                                "Provider route",
                                ["", "native", "compatible", "gemini"],
                            ],
                            [
                                "sort",
                                "Sort by",
                                ["created", "duration", "steps"],
                            ],
                            ["order", "Order", ["desc", "asc"]],
                        ] as const
                    ).map(([k, name, options]) => (
                        <label key={k}>
                            {name}
                            <select
                                aria-label={name}
                                value={filter[k]}
                                onChange={(e) => change(k, e.target.value)}
                            >
                                {options.map((v) => (
                                    <option key={v} value={v}>
                                        {v || "All"}
                                    </option>
                                ))}
                            </select>
                        </label>
                    ))}
                </div>
                <details>
                    <summary>Date range · UTC</summary>
                    {(["from", "to"] as const).map((k) => (
                        <label key={k}>
                            {k === "from" ? "From" : "Through"}{" "}
                            <input
                                type="date"
                                value={filter[k]}
                                onChange={(e) => change(k, e.target.value)}
                            />
                        </label>
                    ))}
                </details>
            </section>
            <section className="inspect-panel">
                <h3>Run records</h3>
                {!res.data ? (
                    <Feedback {...res} />
                ) : !res.data.items.length ? (
                    <p>No matching runs.</p>
                ) : (
                    <div className="history-scroll">
                        <table className="catalog-table">
                            <caption>Local run records</caption>
                            <thead>
                                <tr>
                                    <th>Run</th>
                                    <th>Provider</th>
                                    <th
                                        aria-sort={
                                            filter.sort === "created"
                                                ? filter.order === "asc"
                                                    ? "ascending"
                                                    : "descending"
                                                : undefined
                                        }
                                    >
                                        Created · UTC
                                    </th>
                                    <th
                                        aria-sort={
                                            filter.sort === "steps"
                                                ? filter.order === "asc"
                                                    ? "ascending"
                                                    : "descending"
                                                : undefined
                                        }
                                    >
                                        Budget
                                    </th>
                                    <th
                                        aria-sort={
                                            filter.sort === "duration"
                                                ? filter.order === "asc"
                                                    ? "ascending"
                                                    : "descending"
                                                : undefined
                                        }
                                    >
                                        Duration
                                    </th>
                                </tr>
                            </thead>
                            <tbody>
                                {res.data.items.map((r) => (
                                    <tr key={r.key}>
                                        <td>
                                            <span
                                                className={"badge " + r.status}
                                            >
                                                {r.status}
                                            </span>
                                            <h4>
                                                <button
                                                    onClick={() => choose(r)}
                                                >
                                                    {r.goal}
                                                </button>
                                            </h4>
                                            <details>
                                                <summary>Inspect run</summary>
                                                <small>{r.id}</small>
                                                <ReplayStatus
                                                    run={r}
                                                    expired={expired}
                                                    anchor={"replay-" + r.key}
                                                />
                                                <Links
                                                    run={r}
                                                    nav={nav}
                                                    current="history"
                                                />
                                            </details>
                                        </td>
                                        <td>
                                            {r.config?.provider ??
                                                "Unavailable"}
                                            <small>{r.config?.model}</small>
                                        </td>
                                        <td>{utc(r.created_us)}</td>
                                        <td>
                                            {count(r.budget.charged_steps)} /{" "}
                                            {count(r.budget.max_steps)} steps
                                            <small>
                                                {count(r.budget.charged_tokens)}{" "}
                                                charged ·{" "}
                                                {count(r.budget.held_tokens)}{" "}
                                                held tokens
                                            </small>
                                        </td>
                                        <td>
                                            {r.elapsed_us === null
                                                ? "Unavailable"
                                                : String(
                                                      BigInt(r.elapsed_us) /
                                                          1000000n,
                                                  ) + "s"}
                                        </td>
                                    </tr>
                                ))}
                            </tbody>
                        </table>
                    </div>
                )}
                <div className="inspect-actions">
                    {cursor && (
                        <button onClick={() => page("")}>First page</button>
                    )}
                    {res.data?.next && (
                        <button onClick={() => page(res.data!.next!)}>
                            More runs <ArrowRight />
                        </button>
                    )}
                </div>
            </section>
        </>
    );
}
async function manifest(key: string, s: AbortSignal) {
    const items: Art[] = [];
    let cursor = "";
    do {
        const r = await artifactPage(key, cursor, s);
        items.push(...r.items);
        cursor = r.next ?? "";
    } while (cursor);
    return items;
}
function DownloadButton({
    run,
    art,
    expired,
}: {
    run: Run;
    art: Art | null;
    expired: Exp;
}) {
    const [busy, set] = useState(false),
        [msg, notice] = useState("");
    const active = useRef<AbortController | null>(null);
    useEffect(() => () => active.current?.abort(), []);
    async function save() {
        if (active.current) return;
        const c = new AbortController();
        active.current = c;
        set(true);
        notice("");
        try {
            await saveAttachment(run.key, art, run.revision, c.signal);
            notice("Download requested.");
        } catch (e) {
            if (!c.signal.aborted) {
                if (e instanceof SessionExpired) expired(e);
                else notice(problem(e));
            }
        } finally {
            active.current = null;
            if (!c.signal.aborted) set(false);
        }
    }
    return (
        <div>
            <button disabled={busy} onClick={() => void save()}>
                <Download size={15} />
                {busy
                    ? "Preparing…"
                    : art
                      ? "Download file"
                      : "Export HTML trace"}
            </button>
            {msg && <p role="status">{msg}</p>}
        </div>
    );
}
function Markdown({ text }: { text: string }) {
    const out: ReactNode[] = [];
    let code: string[] | null = null;
    for (const [i, line] of text.split("\n").entries()) {
        if (line.startsWith("```")) {
            if (code) out.push(<pre key={i}>{code.join("\n")}</pre>);
            code = code ? null : [];
            continue;
        }
        if (code) {
            code.push(line);
            continue;
        }
        if (!line.trim()) continue;
        if (/^#{2,6} /.test(line))
            out.push(<h5 key={i}>{line.replace(/^#{2,6} /, "")}</h5>);
        else if (/^# /.test(line))
            out.push(<h4 key={i}>{line.replace(/^#{1,6} /, "")}</h4>);
        else if (line.startsWith("> "))
            out.push(<blockquote key={i}>{line.slice(2)}</blockquote>);
        else out.push(<p key={i}>{line}</p>);
    }
    if (code) out.push(<pre key="end">{code.join("\n")}</pre>);
    return out;
}
function ArtifactBody({
    run,
    id,
    expired,
}: {
    run: Run;
    id: string;
    expired: Exp;
}) {
    const res = useRead(
            useCallback((s) => artifactInfo(run.key, id, s), [run.key, id]),
            expired,
        ),
        [source, set] = useState(false),
        d = res.data;
    if (!d) return <Feedback {...res} />;
    return (
        <>
            <div className="inspect-title">
                <h3>{d.artifact.path}</h3>
                <span className="proof">
                    {d.artifact.validation === "digest_verified"
                        ? "Digest verified"
                        : d.artifact.validation.replaceAll("_", " ")}
                </span>
            </div>
            <p>
                {d.artifact.media_type} · {count(d.artifact.size)} bytes
            </p>
            <details>
                <summary>File identity and validation</summary>
                <dl>
                    <dt>SHA-256</dt>
                    <dd>{d.artifact.digest}</dd>
                    <dt>Manifest</dt>
                    <dd>{d.artifact.manifest}</dd>
                    <dt>Independent grade</dt>
                    <dd>Unavailable in this projection</dd>
                </dl>
            </details>
            {d.format === "markdown" && (
                <button
                    className="source-switch"
                    aria-pressed={source}
                    onClick={() => set((v) => !v)}
                >
                    {source ? "Show report" : "Show source"}
                </button>
            )}
            {d.format === "html" && (
                <p>HTML source · static preview unavailable.</p>
            )}
            <div className="artifact-text">
                {d.excerpt === null ? (
                    <p>Binary file. Text preview unavailable.</p>
                ) : d.format === "markdown" && !source ? (
                    <Markdown text={d.excerpt} />
                ) : d.format === "code" ? (
                    <pre>
                        <code>
                            {tokens(d.excerpt).map((t, i) =>
                                i % 2 ? <b key={i}>{t}</b> : t,
                            )}
                        </code>
                    </pre>
                ) : (
                    <pre>{d.excerpt}</pre>
                )}
            </div>
            {d.truncated && <p>Excerpt limited to 16,384 characters.</p>}
            <DownloadButton
                key={id}
                run={run}
                art={d.artifact}
                expired={expired}
            />
        </>
    );
}
function Artifacts({
    run,
    id,
    expired,
    nav,
}: {
    run: Run;
    id?: string;
    expired: Exp;
    nav: Nav;
}) {
    const res = useRead(
        useCallback((s) => manifest(run.key, s), [run.key]),
        expired,
    );
    const sheet = useMobileSheet();
    if (!res.data) return <Feedback {...res} />;
    const selected = id ?? res.data[0]?.id;
    const files = (
        <section className="inspect-index sage">
            <h3>
                <FolderOpen />
                Committed files
            </h3>
            {res.data.map((a) => (
                <button
                    key={a.id}
                    aria-pressed={a.id === selected}
                    onClick={() => {
                        sheet.close();
                        nav("artifacts:" + run.key + ":" + a.id);
                    }}
                >
                    <FileText size={16} />
                    {a.path}
                </button>
            ))}
            {!res.data.length && <p>No committed files.</p>}
        </section>
    );
    return (
        <div className="inspect-split">
            {sheet.narrow ? (
                <>
                    <button
                        aria-haspopup="dialog"
                        onClick={(e) => sheet.open(e.currentTarget)}
                    >
                        <FolderOpen size={16} /> Choose file
                    </button>
                    {sheet.opener && (
                        <Modal
                            title="Choose a committed file"
                            sheet
                            close={sheet.close}
                            returnTo={sheet.opener}
                        >
                            {files}
                        </Modal>
                    )}
                </>
            ) : (
                files
            )}
            <section className="inspect-panel">
                {selected ? (
                    <ArtifactBody
                        key={selected}
                        run={run}
                        id={selected}
                        expired={expired}
                    />
                ) : (
                    <p>No artifact selected.</p>
                )}
            </section>
        </div>
    );
}
function SourceAttempt({
    run,
    entry,
    expired,
}: {
    run: Run;
    entry: Wire["MemoryView"];
    expired: Exp;
}) {
    const data = useRead(
        useCallback((s) => runRows(run.key, "attempts", s), [run.key]),
        expired,
    );
    const parent = data.data?.items.find(
        (a) => a.id === entry.parent && a.step === entry.source_step,
    );
    return !data.data ? (
        <Feedback {...data} />
    ) : parent ? (
        <p>
            Step {parent.step} · {parent.name} · {parent.status} ·{" "}
            {utc(parent.started_us)} UTC
        </p>
    ) : (
        <p>Source attempt unavailable at this revision.</p>
    );
}
function Memory({ run, nav, expired }: { run: Run; nav: Nav; expired: Exp }) {
    const [task, setTask] = useState(""),
        [label, setLabel] = useState(""),
        [cursor, page] = useState(""),
        [selected, select] = useState("");
    const query = new URLSearchParams({
        limit: "25",
        ...(task ? { task } : {}),
        ...(label ? { label } : {}),
        ...(cursor ? { cursor } : {}),
    }).toString();
    const res = useRead(
            useCallback((s) => memoryPage(run.key, query, s), [query, run.key]),
            expired,
        ),
        files = useRead(
            useCallback((s) => manifest(run.key, s), [run.key]),
            expired,
        );
    const [sourceOpen, setSourceOpen] = useState(false);
    const m =
        res.data?.items.find((e) => String(e.origin_step) === selected) ??
        res.data?.items[0];
    const sheet = useMobileSheet();
    const detail = (
        <section className="inspect-panel">
            {!res.data ? (
                <Feedback {...res} />
            ) : !m ? (
                <p>No compacted memory matches this selection.</p>
            ) : (
                <>
                    <div className="inspect-title">
                        <h3>Source evidence</h3>
                        <span className="untrusted">Untrusted · derived</span>
                    </div>
                    <p>
                        {m.tool} · source step {m.source_step} · compaction step{" "}
                        {m.origin_step}
                    </p>
                    {m.passages.map((p, i) => (
                        <blockquote key={i}>
                            <small>
                                {p.field} · {p.label} · {p.copies} copies
                            </small>
                            <p>{p.text}</p>
                        </blockquote>
                    ))}
                    <details open>
                        <summary>Provenance</summary>
                        <dl>
                            <dt>Parent reference</dt>
                            <dd>{m.parent}</dd>
                            <dt>Source receipt</dt>
                            <dd>{m.receipt_hash}</dd>
                        </dl>
                    </details>
                    <details
                        onToggle={(e) => setSourceOpen(e.currentTarget.open)}
                    >
                        <summary>Inspect source attempt</summary>
                        {sourceOpen && (
                            <SourceAttempt
                                run={run}
                                entry={m}
                                expired={expired}
                            />
                        )}
                    </details>
                    {m.citations.map((c) => (
                        <p key={c}>
                            {citation(c) ? (
                                <a
                                    href={citation(c)!}
                                    rel="noopener noreferrer"
                                    target="_blank"
                                >
                                    Open cited source · {c}
                                </a>
                            ) : (
                                c
                            )}
                            <br />
                            Retrieved · {m.retrieved_at ?? "Unavailable"}
                            <br />
                            Source SHA-256 · {m.source_hash ?? "Unavailable"}
                        </p>
                    ))}
                    {m.artifacts.map((a) => {
                        const item = files.data?.find(
                            (f) => f.path === a.path && f.digest === a.digest,
                        );
                        return (
                            <p key={a.path}>
                                {item ? (
                                    <button
                                        onClick={() =>
                                            nav(
                                                "artifacts:" +
                                                    run.key +
                                                    ":" +
                                                    item.id,
                                            )
                                        }
                                    >
                                        {a.path}
                                    </button>
                                ) : (
                                    a.path + " · verified reference unavailable"
                                )}
                            </p>
                        );
                    })}
                </>
            )}
        </section>
    );
    return (
        <>
            <div className="inspect-filters inspect-panel">
                {(
                    [
                        [task, setTask, "Task ID"],
                        [label, setLabel, "Classification"],
                    ] as const
                ).map(([v, fn, title]) => (
                    <label key={title}>
                        {title}
                        <input
                            value={v}
                            onChange={(e) => {
                                fn(e.target.value);
                                page("");
                                select("");
                            }}
                        />
                    </label>
                ))}
            </div>
            <div className="inspect-split">
                <section className="inspect-index lilac">
                    <h3>
                        <Layers />
                        Memory entries
                    </h3>
                    {res.data?.items.map((e) => (
                        <button
                            key={e.origin_step}
                            aria-pressed={m === e}
                            aria-haspopup={sheet.narrow ? "dialog" : undefined}
                            onClick={(event) => {
                                select(String(e.origin_step));
                                if (sheet.narrow)
                                    sheet.open(event.currentTarget);
                            }}
                        >
                            Step {e.origin_step} · {e.task}
                        </button>
                    ))}
                    {cursor && (
                        <button onClick={() => page("")}>First page</button>
                    )}
                    {res.data?.next && (
                        <button onClick={() => page(res.data!.next!)}>
                            More entries
                        </button>
                    )}
                </section>
                {sheet.narrow && m
                    ? sheet.opener && (
                          <Modal
                              title="Memory detail"
                              sheet
                              close={sheet.close}
                              returnTo={sheet.opener}
                          >
                              <button onClick={sheet.close}>
                                  <ArrowLeft size={16} /> Back to entries
                              </button>
                              {detail}
                          </Modal>
                      )
                    : detail}
            </div>
        </>
    );
}
function RecordedEvent({
    run,
    seq,
    expired,
}: {
    run: Run;
    seq: number;
    expired: Exp;
}) {
    const result = useRead(
        useCallback((s) => eventDetail(run.key, seq, s), [run.key, seq]),
        expired,
    );
    return result.data ? (
        <pre>{JSON.stringify(result.data.details, null, 2).slice(0, 4800)}</pre>
    ) : (
        <Feedback {...result} />
    );
}
function Replay({ run, expired }: { run: Run; expired: Exp }) {
    const [cursor, set] = useState(0),
        [group, filter] = useState("all"),
        [seq, select] = useState<number>();
    const res = useRead(
        useCallback(
            (s) => eventHistory(run.key, cursor, 25, s),
            [run.key, cursor],
        ),
        expired,
    );
    return (
        <>
            <div className="inspect-pair">
                <section className="inspect-panel lilac">
                    <h3>
                        <ShieldCheck />
                        Journal verification
                    </h3>
                    <ReplayStatus
                        run={run}
                        expired={expired}
                        expanded
                        jump={(n) => {
                            set(Math.max(0, n - 1));
                            filter("all");
                            select(n);
                        }}
                    />
                </section>
                <section className="inspect-panel cream">
                    <h3>
                        <BookOpen />
                        Standalone trace
                    </h3>
                    <p>
                        Download the existing offline viewer. The HTML file may
                        contain private run content. Open it locally after
                        download.
                    </p>
                    <DownloadButton run={run} art={null} expired={expired} />
                </section>
            </div>
            <section className="inspect-panel">
                <h3>
                    <Clock />
                    Recorded journal
                </h3>
                <label>
                    Event group{" "}
                    <select
                        value={group}
                        onChange={(e) => filter(e.target.value)}
                    >
                        {[
                            "all",
                            "model",
                            "tool",
                            "approval",
                            "run",
                            "task",
                            "recovery",
                            "delegation",
                            "compaction",
                            "stuck",
                            "fallback",
                        ].map((g) => (
                            <option key={g}>{g}</option>
                        ))}
                    </select>
                </label>
                {!res.data ? (
                    <Feedback {...res} />
                ) : (
                    <ol className="evidence-list">
                        {!res.data.items.some(
                            (e) => group === "all" || e.group === group,
                        ) && <li>No matching events on this page.</li>}
                        {res.data.items
                            .filter((e) => group === "all" || e.group === group)
                            .map((e) => (
                                <li key={e.seq}>
                                    <span>#{e.seq}</span>
                                    <button
                                        aria-expanded={seq === e.seq}
                                        onClick={() =>
                                            select(
                                                seq === e.seq
                                                    ? undefined
                                                    : e.seq,
                                            )
                                        }
                                    >
                                        {e.summary}
                                    </button>
                                    <small>
                                        {e.group} · {utc(e.at_us)} UTC
                                    </small>
                                    {seq === e.seq && (
                                        <RecordedEvent
                                            run={run}
                                            seq={seq}
                                            expired={expired}
                                        />
                                    )}
                                </li>
                            ))}
                    </ol>
                )}
                {cursor > 0 && (
                    <button onClick={() => set(0)}>First events</button>
                )}
                {res.data?.next && (
                    <button onClick={() => set(res.data!.items.at(-1)!.seq)}>
                        Later events
                    </button>
                )}
            </section>
        </>
    );
}
function Selected({
    screen,
    runKey,
    id,
    expired,
    nav,
}: {
    screen: Screen;
    runKey: string;
    id?: string;
    expired: Exp;
    nav: Nav;
}) {
    const res = useRead(
            useCallback((s) => getRun(runKey, s), [runKey]),
            expired,
        ),
        r = res.data;
    return (
        <>
            <button className="back-link" onClick={() => nav("history")}>
                <ArrowLeft size={15} />
                Run history
            </button>
            {!r ? (
                <Feedback {...res} />
            ) : (
                <>
                    <div className="inspect-hero powder">
                        <FileText />
                        <div>
                            <small>
                                {r.status} · revision {r.revision}
                            </small>
                            <h2>{r.goal}</h2>
                            <Links run={r} nav={nav} current={screen} />
                        </div>
                    </div>
                    {!r.inspect_only && r.selectable_actions.length > 0 && (
                        <RunStatus
                            commandsOnly
                            runKey={runKey}
                            expired={expired}
                        />
                    )}
                    {screen === "artifacts" ? (
                        <Artifacts
                            run={r}
                            id={id}
                            expired={expired}
                            nav={nav}
                        />
                    ) : screen === "memory" ? (
                        <Memory run={r} nav={nav} expired={expired} />
                    ) : (
                        <Replay run={r} expired={expired} />
                    )}
                </>
            )}
        </>
    );
}
export function Inspection({
    view,
    nav,
    expired,
}: {
    view: string;
    nav: Nav;
    expired: Exp;
}) {
    const [screen, key, id] = view.split(":") as [Screen, string?, string?];
    return (
        <div className="inspection">
            {!Object.hasOwn(screens, screen) ? (
                <p role="alert">
                    Invalid run or artifact reference.{" "}
                    <button onClick={() => nav("history")}>
                        Open run history
                    </button>
                </p>
            ) : key && screen !== "history" ? (
                <Selected
                    screen={screen}
                    runKey={key}
                    id={id}
                    nav={nav}
                    expired={expired}
                />
            ) : (
                <HistoryList screen={screen} nav={nav} expired={expired} />
            )}
        </div>
    );
}
