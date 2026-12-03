"use client";
import { useCallback, useEffect, useState } from "react";
import {
    Layers3,
    CircleCheck,
    Activity as Pulse,
    Coins,
    RefreshCw,
    Terminal,
    HardDrive,
    Box,
    Cpu,
} from "lucide-react";
import { Shell, NewRun } from "../components/shell";
import { Settings } from "../components/settings";
import { Composer } from "../components/composer";
import { Inspection } from "../components/inspection";
import {
    catalogFilters,
    catalogQuery,
    inspector,
    screens,
    type Screen,
} from "../lib/inspection";
import { RunControls } from "../components/run-controls";
import { RunStatus } from "../components/run-status";
import { Activity } from "../components/activity";
import {
    connect,
    overview,
    recent,
    health,
    SessionExpired,
    logout,
} from "../lib/client";
import { count, successRate, utc, type Period, type Wire } from "../lib/model";

type Snap<T> = { data?: T; error?: string };
const dates = { day: "Today", week: "This week", month: "This month" };
export default function Dashboard() {
    const [view, setView] = useState("overview");
    const navigate = useCallback((next: string) => {
        const url = new URL(location.href);
        const sameManifest =
            next.startsWith("artifacts:") &&
            url.searchParams.get("screen") === "artifacts" &&
            url.searchParams.get("run") === next.split(":")[1];
        const catalog = catalogQuery(
            catalogFilters(
                url.searchParams.get("screen") === "history"
                    ? url.searchParams
                    : new URLSearchParams(history.state?.catalog),
            ),
        ).toString();
        url.search =
            next === "composer"
                ? "compose=1"
                : next.startsWith("run:")
                  ? "run=" + encodeURIComponent(next.slice(4))
                  : "";
        const [screen, key, id] = next.split(":");
        if (screen === "settings" || Object.hasOwn(screens, screen)) {
            url.search = new URLSearchParams({
                screen,
                ...(key ? { run: key } : {}),
                ...(id ? { artifact: id } : {}),
            }).toString();
        }
        if (screen === "history")
            new URLSearchParams(catalog).forEach((v, k) =>
                url.searchParams.set(k, v),
            );
        url.hash = "";
        history.pushState({ catalog }, "", url.pathname + url.search);
        setView(next);
        if (sameManifest) return;
        window.scrollTo(0, 0);
        requestAnimationFrame(() =>
            document.getElementById("overview")?.focus({ preventScroll: true }),
        );
    }, []);
    useEffect(() => {
        function restore() {
            const q = new URLSearchParams(location.search),
                k = q.get("run");
            if (q.get("screen") === "settings") {
                setView("settings");
                return;
            }
            const inspect = inspector(q);
            if (inspect) {
                setView(inspect);
                return;
            }
            setView(
                k && /^[0-9a-f]{64}$/.test(k)
                    ? "run:" + k
                    : q.has("compose")
                      ? "composer"
                      : "overview",
            );
        }
        restore();
        window.addEventListener("popstate", restore);
        return () => window.removeEventListener("popstate", restore);
    }, []);
    const [historyCursor, setHistoryCursor] = useState("");
    const [period, setPeriod] = useState<Period>("day"),
        [epoch, refresh] = useState(0),
        [connection, setConnection] = useState("connecting"),
        [message, setMessage] = useState("");
    const expired = useCallback((e: unknown) => {
        setConnection("locked");
        setMessage(
            e instanceof SessionExpired
                ? e.message
                : "Open a fresh launch link.",
        );
    }, []);
    const [summary, setSummary] = useState<
            Snap<Wire["Overview"]> & { period?: Period }
        >({}),
        [runs, setRuns] = useState<Snap<Wire["Page_RunView_"]>>({}),
        [provider, setProvider] = useState<Snap<Wire["HealthView"]>>({});
    useEffect(() => {
        const ctrl = new AbortController();
        const { signal } = ctrl;
        const fail = (e: unknown) => {
            if (signal.aborted) return;
            if (e instanceof SessionExpired) {
                setConnection("locked");
                setMessage(e.message);
            } else {
                setConnection("offline");
                setMessage(
                    "Local service unavailable. Check the launcher and retry.",
                );
            }
        };
        connect()
            .then(() => {
                if (signal.aborted) return;
                setConnection("connected");
                setMessage("");
                async function load<T>(
                    read: Promise<T>,
                    save: (s: Snap<T>) => void,
                ) {
                    try {
                        const data = await read;
                        if (!signal.aborted) save({ data });
                    } catch (e) {
                        if (!signal.aborted) {
                            if (e instanceof SessionExpired) fail(e);
                            else
                                save({
                                    error:
                                        e instanceof TypeError
                                            ? "Local connection interrupted."
                                            : "Read unavailable. Retry to check again.",
                                });
                        }
                    }
                }
                void load(overview(period, signal), (s) =>
                    setSummary((previous) => ({
                        ...s,
                        period,
                        data:
                            s.data ??
                            (previous.period === period
                                ? previous.data
                                : undefined),
                    })),
                );
                void load(recent(signal, historyCursor), setRuns);
                void load(health(signal), setProvider);
            })
            .catch(fail);
        return () => ctrl.abort();
    }, [period, epoch, historyCursor]);
    useEffect(() => {
        const recheck = () => refresh((n) => n + 1);
        window.addEventListener("focus", recheck);
        window.addEventListener("hashchange", recheck);
        return () => {
            window.removeEventListener("focus", recheck);
            window.removeEventListener("hashchange", recheck);
        };
    }, []);
    const connected = connection === "connected",
        s = connected && summary.period === period ? summary.data : undefined,
        p = provider.data;
    const retry = () => {
        setHistoryCursor("");
        refresh((n) => n + 1);
    };
    const metrics = [
        {
            label: "Total runs",
            value: s && count(s.total),
            note: dates[period] + " · UTC",
            icon: Layers3,
            color: "blue",
        },
        {
            label: "Success rate",
            value: s && successRate(s.succeeded, s.terminal),
            note: s
                ? s.terminal
                    ? s.succeeded + " of " + s.terminal + " terminal runs"
                    : "No terminal runs"
                : "Terminal runs",
            icon: CircleCheck,
            color: "sage",
        },
        {
            label: "Active runs",
            value: s && count(s.running),
            note: "Running in this window",
            icon: Pulse,
            color: "lavender",
        },
        {
            label: "Charged tokens",
            value: s && count(s.charged_tokens),
            note: "Settled usage",
            icon: Coins,
            color: "cream",
        },
    ];
    const end = async () => {
        try {
            await logout();
            setConnection("locked");
            setMessage("Session ended. Open a fresh launch link to reconnect.");
        } catch (e) {
            if (e instanceof SessionExpired) {
                expired(e);
                return;
            }
            setMessage("Could not confirm logout. Retry or stop the launcher.");
        }
    };
    return (
        <Shell
            page={
                view === "settings"
                    ? "Settings"
                    : view === "composer"
                      ? "Task composer"
                      : view.startsWith("run:")
                        ? "Live workspace"
                        : (screens[view.split(":")[0] as Screen] ??
                          (view === "invalid" ? "Unavailable" : "Overview"))
            }
            navigate={(next) => {
                const [, key] = view.split(":");
                navigate(
                    key && ["artifacts", "memory", "replay"].includes(next)
                        ? next + ":" + key
                        : next,
                );
            }}
            connectionLabel={
                connection === "locked"
                    ? "Session required"
                    : connection === "connecting"
                      ? "Connecting to API"
                      : connection === "offline" || summary.error
                        ? "API read unavailable"
                        : "Local API connected"
            }
            authenticated={connected}
            asOf={s?.as_of_us}
            connected={connected && !summary.error}
            onLogout={() => void end()}
        >
            {message && (
                <div className="notice" role="status">
                    {message}{" "}
                    {connection !== "locked" && (
                        <button onClick={retry}>Retry</button>
                    )}
                </div>
            )}
            {view === "settings" ? (
                connected && (
                    <Settings
                        expired={expired}
                        end={() => void end()}
                        nav={navigate}
                    />
                )
            ) : Object.hasOwn(screens, view.split(":")[0]) ||
              view === "invalid" ? (
                connected ? (
                    <Inspection
                        key={view.split(":").slice(0, 2).join(":")}
                        view={view}
                        expired={expired}
                        nav={navigate}
                    />
                ) : null
            ) : view === "composer" ? (
                connected ? (
                    <Composer
                        created={(key) => navigate("run:" + key)}
                        expired={expired}
                    />
                ) : null
            ) : view.startsWith("run:") ? (
                connected ? (
                    <RunStatus
                        key={view}
                        runKey={view.slice(4)}
                        expired={expired}
                    />
                ) : null
            ) : (
                <>
                    <div className="metrics" aria-label="Execution metrics">
                        {metrics.map((m) => (
                            <section
                                key={m.label}
                                className={"metric " + m.color}
                            >
                                <div className="metriclabel">
                                    {m.label}
                                    <m.icon />
                                </div>
                                <strong
                                    aria-busy={
                                        !s && connection === "connecting"
                                    }
                                >
                                    {m.value ??
                                        (connection === "connecting" ||
                                        (connected &&
                                            summary.period !== period) ? (
                                            <span className="skeleton" />
                                        ) : (
                                            "—"
                                        ))}
                                </strong>
                                <small>{m.note}</small>
                            </section>
                        ))}
                    </div>
                    {summary.error && connected && (
                        <div className="notice" role="status">
                            {summary.error}{" "}
                            {s &&
                                "Showing the last observation at " +
                                    utc(s.as_of_us, "day") +
                                    " UTC."}
                            <button onClick={retry}>Retry overview</button>
                        </div>
                    )}
                    {!!s?.excluded && (
                        <p>{s.excluded} catalog entries excluded.</p>
                    )}
                    <div className="grid">
                        <Activity data={s} period={period} select={setPeriod} />
                        <NewRun open={() => navigate("composer")} />
                        <section
                            className="recent card"
                            id="runs"
                            tabIndex={-1}
                        >
                            <div className="cardhead">
                                <h2>Recent runs</h2>
                                <button
                                    className="iconbtn"
                                    aria-label="Refresh dashboard"
                                    onClick={retry}
                                >
                                    <RefreshCw />
                                </button>
                            </div>
                            {connected && runs.data ? (
                                <table>
                                    <thead>
                                        <tr>
                                            <th>Run</th>
                                            <th>Started · UTC</th>
                                            <th>Status</th>
                                        </tr>
                                    </thead>
                                    <tbody>
                                        {runs.data.items.map((r) => (
                                            <tr key={r.key}>
                                                <td>
                                                    <button
                                                        className="runname"
                                                        onClick={() =>
                                                            navigate(
                                                                "run:" + r.key,
                                                            )
                                                        }
                                                    >
                                                        <Terminal />
                                                        {r.goal}
                                                    </button>
                                                </td>
                                                <td>
                                                    {utc(r.created_us, "week")}
                                                </td>
                                                <td>
                                                    <span
                                                        className={
                                                            "badge " + r.status
                                                        }
                                                    >
                                                        {r.status}
                                                    </span>
                                                    <RunControls
                                                        history
                                                        run={r}
                                                        fresh={
                                                            !runs.error &&
                                                            connected
                                                        }
                                                        expired={expired}
                                                        refresh={retry}
                                                        onChanged={() =>
                                                            navigate(
                                                                "run:" + r.key,
                                                            )
                                                        }
                                                    />
                                                </td>
                                            </tr>
                                        ))}
                                    </tbody>
                                </table>
                            ) : (
                                <p>
                                    {(connected && runs.error) ||
                                        (connected ||
                                        connection === "connecting"
                                            ? "Loading recent runs…"
                                            : "Connect to view runs.")}
                                </p>
                            )}
                            {connected && runs.data?.items.length === 0 && (
                                <p>No runs yet. Use New run to create one.</p>
                            )}
                            {connected &&
                                (historyCursor || runs.data?.next) && (
                                    <nav
                                        className="history-nav"
                                        aria-label="Run history pages"
                                    >
                                        {historyCursor && (
                                            <button onClick={retry}>
                                                Latest runs
                                            </button>
                                        )}
                                        {runs.data?.next && (
                                            <button
                                                onClick={() => {
                                                    setHistoryCursor(
                                                        runs.data!.next!,
                                                    );
                                                    setRuns({});
                                                }}
                                            >
                                                Earlier runs
                                            </button>
                                        )}
                                    </nav>
                                )}
                        </section>
                        <section
                            className="providers card"
                            id="providers"
                            tabIndex={-1}
                        >
                            <div className="cardhead">
                                <h2>Provider health</h2>
                                <Cpu />
                            </div>
                            {connected && p ? (
                                <>
                                    <dl>
                                        {(
                                            [
                                                ["Local Ollama", p.ollama, Cpu],
                                                [
                                                    "Run storage",
                                                    p.storage,
                                                    HardDrive,
                                                ],
                                                ["Docker", p.docker, Box],
                                            ] as const
                                        ).map(([name, state, Icon]) => (
                                            <div key={name}>
                                                <dt>
                                                    <Icon />
                                                    {name}
                                                </dt>
                                                <dd>
                                                    <i
                                                        className={
                                                            state ===
                                                            "available"
                                                                ? "online"
                                                                : ""
                                                        }
                                                    />
                                                    {state}
                                                </dd>
                                            </div>
                                        ))}
                                    </dl>
                                    <small>
                                        Checked {utc(p.observed_us, "day")} UTC
                                    </small>
                                </>
                            ) : (
                                <p>
                                    {(connected && provider.error) ||
                                        "Awaiting local health check."}
                                </p>
                            )}
                            {provider.error && connected && (
                                <button onClick={retry}>
                                    Retry health check
                                </button>
                            )}
                        </section>
                    </div>
                </>
            )}
        </Shell>
    );
}
