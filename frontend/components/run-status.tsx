"use client";
import { useEffect, useRef, useState } from "react";
import {
    Activity,
    ArrowDown,
    ArrowLeft,
    ArrowRight,
    Blocks,
    CheckCircle2,
    Circle,
    CircleDot,
    CircleX,
    CircleMinus,
    ChevronRight,
    Clock3,
    Flag,
    Layers,
    ListChecks,
    Play,
    Radio,
    RefreshCw,
    ShieldCheck,
    SlidersHorizontal,
    Workflow,
} from "lucide-react";
import {
    eventDetail,
    eventHistory,
    executeRun,
    SessionExpired,
} from "../lib/client";
import { count, type Wire } from "../lib/model";
import { remaining, type JournalEvent, commits } from "../lib/workspace";
import { RunControls } from "./run-controls";
import { Modal, useRunCommands } from "./shell";
import { useWorkspace } from "../lib/use-workspace";

const taskIcons = {
    succeeded: CheckCircle2,
    active: CircleDot,
    pending: Circle,
    failed: CircleX,
    stopped: CircleMinus,
} satisfies Record<Wire["TaskStatus"], typeof Circle>;

function TaskIndicator({ status }: { status: Wire["TaskStatus"] }) {
    const Icon = taskIcons[status];
    return <Icon size={16} aria-hidden="true" />;
}

function time(us: string) {
    return new Date(Number(BigInt(us) / 1000n)).toISOString().slice(11, 19);
}
function elapsed(us: string | null) {
    if (us === null) return "Unavailable";
    const seconds = BigInt(us) / 1000000n;
    return seconds < 60n
        ? seconds + "s"
        : seconds / 60n + "m " + (seconds % 60n) + "s";
}
function Ledger({
    label,
    used,
    limit,
    held = 0,
}: {
    label: string;
    used: string | number;
    limit: string | number;
    held?: string | number;
}) {
    const tokens = label === "Tokens",
        available = remaining(limit, used, held);
    return (
        <section className={"budget-tile " + (tokens ? "lavender" : "blue")}>
            <h3>
                {tokens ? <Layers /> : <Workflow />}
                {label}
            </h3>
            <p className="big-metric">
                {count(used)} <small>/ {count(limit)}</small>
            </p>
            <meter
                aria-label={label + " committed and reserved"}
                min={0}
                max={100}
                value={
                    BigInt(limit) > 0n
                        ? Number(
                              ((BigInt(used) + BigInt(held)) * 10000n) /
                                  BigInt(limit),
                          ) / 100
                        : 0
                }
                aria-valuetext={
                    count(used) +
                    " charged, " +
                    count(held) +
                    " held, " +
                    count(available) +
                    " remaining"
                }
            />
            <p>
                {count(available)} remaining
                {tokens ? " · " + count(held) + " held" : ""}
            </p>
        </section>
    );
}
function EventRow({
    row,
    attempt,
    expired,
}: {
    row: JournalEvent;
    attempt?: Wire["AttemptView"];
    expired: (e: unknown) => void;
}) {
    const [sheetOpener, setSheetOpener] = useState<HTMLElement | null>(null);
    const [open, setOpen] = useState(false),
        [body, setBody] = useState(""),
        [retry, bump] = useState(0),
        [failed, setFailed] = useState(false);
    useEffect(() => {
        if (!open) return;
        const c = new AbortController();
        void eventDetail(row.run, row.seq, c.signal)
            .then((d) => {
                if (
                    !c.signal.aborted &&
                    d.event.run === row.run &&
                    d.event.seq === row.seq
                )
                    setBody(JSON.stringify(d.details, null, 2).slice(0, 4800));
            })
            .catch((e) => {
                if (!c.signal.aborted) {
                    if (e instanceof SessionExpired) expired(e);
                    else setFailed(true);
                }
            });
        return () => c.abort();
    }, [row.run, row.seq, expired, open, retry]);
    const group = row.group === "run" && attempt ? attempt.kind : row.group;
    const detail = (
        <div className="event-body">
            {attempt && (
                <p>
                    Attempt snapshot · step {attempt.step} · {attempt.kind} ·{" "}
                    {attempt.status}
                    {attempt.route ? " · " + attempt.route : ""}
                    {attempt.result_summary
                        ? " · " + attempt.result_summary
                        : ""}
                </p>
            )}
            {failed ? (
                <button
                    onClick={() => {
                        setFailed(false);
                        bump((v) => v + 1);
                    }}
                >
                    Retry event details
                </button>
            ) : (
                <pre>{body || "Reading event details…"}</pre>
            )}
            {row.truncated && (
                <small>Large journal payload abbreviated by the API.</small>
            )}
        </div>
    );
    return (
        <li data-seq={row.seq}>
            <details
                onToggle={(e) => {
                    setOpen(e.currentTarget.open);
                }}
            >
                <summary
                    onClick={(e) => {
                        if (
                            matchMedia("(max-width:767px)").matches &&
                            !e.currentTarget.parentElement?.hasAttribute("open")
                        ) {
                            e.preventDefault();
                            setSheetOpener(e.currentTarget);
                            setOpen(true);
                        }
                    }}
                >
                    <span
                        className={
                            "event-dot g-" +
                            (["model", "tool", "task", "approval"].includes(
                                group,
                            )
                                ? group
                                : "run")
                        }
                    />
                    <span className="event-name">
                        <strong>
                            {attempt &&
                            (row.kind === "admission" || row.kind === "settled")
                                ? attempt.name +
                                  " · " +
                                  (row.kind === "admission"
                                      ? "reserved"
                                      : "settled")
                                : row.summary}
                        </strong>
                        <small>
                            #{row.seq} · {group}
                            {row.task ? " · " + row.task : ""}
                        </small>
                    </span>
                    <time>{time(row.at_us)}</time>
                    <ChevronRight size={15} />
                </summary>
                {open && !sheetOpener && detail}
            </details>
            {sheetOpener && (
                <Modal
                    title={"Event " + row.seq}
                    sheet
                    returnTo={sheetOpener}
                    close={() => {
                        setOpen(false);
                        setSheetOpener(null);
                    }}
                >
                    {detail}
                </Modal>
            )}
        </li>
    );
}
function Timeline({
    rows,
    attempts,
    runKey,
    expired,
}: {
    rows: JournalEvent[];
    attempts: Wire["AttemptView"][];
    runKey: string;
    expired: (e: unknown) => void;
}) {
    const [filter, setFilter] = useState("all"),
        [follow, setFollow] = useState(false),
        [older, setOlder] = useState<JournalEvent[] | null>(null),
        [busy, setBusy] = useState(false),
        [error, setError] = useState("");
    const scroller = useRef<HTMLDivElement>(null),
        active = useRef<AbortController | undefined>(undefined);
    useEffect(() => () => active.current?.abort(), []);
    const shown = older ?? rows,
        byId = new Map(attempts.map((a) => [a.id, a])),
        filtered = shown.filter(
            (e) =>
                filter === "all" ||
                e.group === filter ||
                (e.attempt && byId.get(e.attempt)?.kind === filter),
        );
    useEffect(() => {
        if (follow && !older && scroller.current)
            scroller.current.scrollTop = scroller.current.scrollHeight;
    }, [follow, rows, older, filter]);
    async function previous() {
        const end = (shown[0]?.seq ?? 1) - 1;
        if (end < 1) return;
        const base = Math.max(0, end - 100);
        active.current?.abort();
        const c = new AbortController();
        active.current = c;
        setBusy(true);
        setError("");
        try {
            const page = await eventHistory(runKey, base, end - base, c.signal);
            setOlder(commits([], page.items, runKey, base));
            scroller.current?.scrollTo(0, 0);
        } catch (e) {
            if (!c.signal.aborted) {
                if (e instanceof SessionExpired) expired(e);
                else setError("Earlier events unavailable.");
            }
        } finally {
            if (!c.signal.aborted) setBusy(false);
        }
    }
    return (
        <section className="ws-panel timeline">
            <div className="panel-head">
                <h3>
                    <Activity /> Execution timeline
                </h3>
                <label className="filter">
                    <SlidersHorizontal size={15} />
                    <select
                        aria-label="Filter events"
                        value={filter}
                        onChange={(e) => setFilter(e.target.value)}
                    >
                        {[
                            "all",
                            "run",
                            "model",
                            "tool",
                            "task",
                            "approval",
                            "compaction",
                            "delegation",
                            "fallback",
                            "stuck",
                            "recovery",
                        ].map((v) => (
                            <option key={v} value={v}>
                                {v === "all" ? "All events" : v}
                            </option>
                        ))}
                    </select>
                </label>
            </div>
            <div
                className="stream-list"
                ref={scroller}
                tabIndex={0}
                role="region"
                aria-label="Committed events in chronological order"
            >
                <ol>
                    {filtered.map((e) => (
                        <EventRow
                            key={e.seq}
                            row={e}
                            attempt={byId.get(e.attempt ?? "")}
                            expired={expired}
                        />
                    ))}
                </ol>
                {!filtered.length && <p>No matching events in this window.</p>}
            </div>
            <footer>
                <button
                    disabled={busy || (shown[0]?.seq ?? 1) <= 1}
                    onClick={() => void previous()}
                >
                    <ArrowLeft />
                    Earlier
                </button>
                {older ? (
                    <button onClick={() => setOlder(null)}>
                        Latest events <ArrowRight />
                    </button>
                ) : (
                    <button
                        aria-pressed={follow}
                        onClick={() => setFollow((v) => !v)}
                    >
                        <ArrowDown />
                        {follow ? "Following latest" : "Follow latest"}
                    </button>
                )}
            </footer>
            {error && <p role="alert">{error}</p>}
        </section>
    );
}
export function RunStatus({
    commandsOnly = false,
    runKey,
    expired,
}: {
    runKey: string;
    commandsOnly?: boolean;
    expired: (e: unknown) => void;
}) {
    const { data, rows, probe, connection, refresh } = useWorkspace(
        runKey,
        expired,
    );
    const [starting, setStarting] = useState(false),
        [error, setError] = useState("");
    const latch = useRef(false);
    const [accepted, setAccepted] = useState<number>();
    const run = data?.run,
        b = run?.budget;
    const available =
        (connection === "Live" || connection === "Opening stream") &&
        accepted !== run?.revision &&
        (run?.config?.provider === "gemini" || probe?.ollama === "available");
    const [reviewRevision, reviewStart] = useState<number>();
    const canStart =
        !!run &&
        !run.inspect_only &&
        available &&
        !starting &&
        !error &&
        run.selectable_actions.includes("execute");
    useRunCommands(
        canStart
            ? [
                  {
                      id: run.key + ":" + run.revision + ":execute",
                      label: "Start execution · " + run.goal,
                      review: () => reviewStart(run.revision),
                  },
              ]
            : [],
    );
    async function start() {
        if (
            !run ||
            !available ||
            latch.current ||
            !run.selectable_actions.includes("execute")
        )
            return;
        setError("");
        latch.current = true;
        setStarting(true);
        try {
            await executeRun(run.key, run.revision);
            setAccepted(run.revision);
        } catch (e) {
            if (e instanceof SessionExpired) expired(e);
            else
                setError(
                    "Start outcome unconfirmed. Refresh the persisted state before another decision.",
                );
        } finally {
            setStarting(false);
            latch.current = false;
        }
    }
    const startReview = reviewRevision !== undefined && run && (
        <Modal title="Start this run?" close={() => reviewStart(undefined)}>
            <p>{run.goal}</p>
            <p>
                Run {run.id} · revision {reviewRevision}
            </p>
            <button
                disabled={!canStart || reviewRevision !== run.revision}
                onClick={() => {
                    reviewStart(undefined);
                    void start();
                }}
            >
                Confirm start
            </button>
        </Modal>
    );
    const controls = run && data && (
        <RunControls
            commandsOnly={commandsOnly}
            run={run}
            approvals={data.approvals}
            attempts={data.attempts}
            fresh={["Opening stream", "Live", "Journal complete"].includes(
                connection,
            )}
            refresh={refresh}
            expired={expired}
        />
    );
    if (commandsOnly)
        return (
            <>
                {startReview}
                {controls}
                {error && <p role="alert">{error}</p>}
            </>
        );
    return (
        <div className="workspace">
            {startReview}
            <div className="workspace-head">
                <div>
                    <div className="stream-state" role="status">
                        <Radio size={15} />
                        {connection}
                    </div>
                    <h2>{run?.goal ?? "Reading persisted run…"}</h2>
                    {run && (
                        <p>
                            <span
                                className="ws-status"
                                data-status={run.status}
                            >
                                {run.status}
                            </span>{" "}
                            Revision {run.revision} ·{" "}
                            {run.phase.replaceAll("_", " ")}
                        </p>
                    )}
                </div>
                <div className="ws-actions">
                    <button
                        onClick={() => {
                            setError("");
                            refresh();
                        }}
                        aria-label="Refresh status"
                    >
                        <RefreshCw size={16} />
                        Refresh
                    </button>
                    {run?.selectable_actions.includes("execute") && (
                        <button
                            className="start-btn"
                            disabled={!available || starting || !!error}
                            onClick={() => void start()}
                        >
                            <Play size={16} />
                            {starting ? "Requesting start…" : "Start execution"}
                        </button>
                    )}
                </div>
            </div>
            {connection === "Reconnecting" && (
                <p role="status">
                    Connection interrupted. Reconnecting to the committed
                    journal…
                </p>
            )}
            {run?.status === "ready" &&
                run.config?.provider === "gemini" &&
                !run.selectable_actions.includes("execute") && (
                    <p role="status">
                        Gemini execution is unavailable. Check the local
                        launcher.
                    </p>
                )}
            {run?.status === "ready" &&
                run.config?.provider === "ollama" &&
                probe &&
                probe.ollama !== "available" && (
                    <p role="status">
                        The qualified local Ollama model is unavailable. Start
                        the local service and refresh.
                    </p>
                )}
            {error && <p role="alert">{error}</p>}
            {run && data && b && (
                <>
                    {run.reason &&
                        (run.phase !== "await_approval" ||
                            run.reason !== "approval required") && (
                            <section className="decision">
                                <ShieldCheck />
                                <div>
                                    <strong>
                                        {run.status === "cancelled"
                                            ? "Run cancelled"
                                            : run.status === "exhausted"
                                              ? "Budget exhausted"
                                              : run.status === "paused"
                                                ? "Run paused"
                                                : "Run outcome"}
                                    </strong>
                                    <p>{run.reason}</p>
                                </div>
                            </section>
                        )}
                    {controls}
                    <div className="budget-grid">
                        <Ledger
                            label="Steps"
                            used={b.charged_steps}
                            limit={b.max_steps}
                        />
                        <Ledger
                            label="Tokens"
                            used={b.charged_tokens}
                            limit={b.max_tokens}
                            held={b.held_tokens}
                        />
                        <section className="budget-tile cream">
                            <h3>
                                <Clock3 />
                                Elapsed time
                            </h3>
                            <p className="big-metric">
                                {elapsed(run.elapsed_us)}
                            </p>
                            <p>
                                At last observation · {time(b.observed_us)} UTC
                            </p>
                        </section>
                    </div>
                    <div className="ws-grid">
                        <Timeline
                            rows={rows}
                            attempts={data.attempts}
                            runKey={runKey}
                            expired={expired}
                        />
                        <div className="ws-side">
                            <section className="ws-panel">
                                <div className="panel-head">
                                    <h3>
                                        <ListChecks /> Task progress
                                    </h3>
                                    <span className="total">
                                        {
                                            data.tasks.filter(
                                                (t) => t.status === "succeeded",
                                            ).length
                                        }
                                        /{data.tasks.length}
                                    </span>
                                </div>
                                {data.tasks.map((t) => (
                                    <details key={t.id} className="task-row">
                                        <summary>
                                            <TaskIndicator status={t.status} />
                                            <span>{t.description}</span>
                                            <small>{t.status}</small>
                                        </summary>
                                        <p>
                                            {t.evidence ??
                                                "No verification evidence recorded."}
                                        </p>
                                        {t.acceptance && (
                                            <p>Target · {t.acceptance.path}</p>
                                        )}
                                        {t.dependencies.length > 0 && (
                                            <p>
                                                Depends on{" "}
                                                {t.dependencies.join(", ")}
                                            </p>
                                        )}
                                        {t.verified_manifest && (
                                            <p>
                                                Verified manifest ·{" "}
                                                {t.verified_manifest}
                                            </p>
                                        )}
                                    </details>
                                ))}
                            </section>
                            <section className="ws-panel">
                                <div className="panel-head">
                                    <h3>
                                        <Blocks /> Execution details
                                    </h3>
                                </div>
                                <dl>
                                    {Object.entries({
                                        Provider:
                                            run.config?.provider ??
                                            "Unavailable",
                                        Model:
                                            run.config?.model ?? "Unavailable",
                                        "Reported input":
                                            b.reported_input === null
                                                ? "Unavailable"
                                                : count(b.reported_input),
                                        "Reported output":
                                            b.reported_output === null
                                                ? "Unavailable"
                                                : count(b.reported_output),
                                        "Unknown usage attempts": count(
                                            b.unknown_usage_attempts,
                                        ),
                                        "Deadline (UTC)": new Date(
                                            Number(
                                                BigInt(b.deadline_us) / 1000n,
                                            ),
                                        )
                                            .toISOString()
                                            .replace("T", " ")
                                            .slice(0, 19),
                                    }).map(([k, v]) => (
                                        <div key={k}>
                                            <dt>{k}</dt>
                                            <dd>{v}</dd>
                                        </div>
                                    ))}
                                </dl>
                            </section>
                            {data.children.length > 0 && (
                                <section className="ws-panel">
                                    <h3>
                                        <Flag />
                                        Delegation
                                    </h3>
                                    {data.children.map((c) => (
                                        <details key={c.name}>
                                            <summary>
                                                {c.name} · {c.state}
                                            </summary>
                                            <p>{c.objective}</p>
                                            <p>
                                                {c.charged_steps ?? "Unknown"} /{" "}
                                                {c.allocated_steps} steps ·{" "}
                                                {c.charged_tokens ?? "Unknown"}{" "}
                                                / {c.allocated_tokens} tokens
                                            </p>
                                            <p>{c.summary?.slice(0, 1500)}</p>
                                        </details>
                                    ))}
                                </section>
                            )}
                        </div>
                    </div>
                </>
            )}
        </div>
    );
}
