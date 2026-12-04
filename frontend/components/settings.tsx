"use client";
import { useEffect, useRef, useState } from "react";
import {
    SlidersHorizontal,
    ShieldCheck,
    Cpu,
    Monitor,
    RefreshCw,
    LogOut,
    BookOpen,
} from "lucide-react";
import {
    ApiProblem,
    SessionExpired,
    localSettings,
    sessionStatus,
    capabilities,
    health,
    updateDefaults,
} from "../lib/client";
import type { Wire } from "../lib/model";
import { budgetValue } from "../lib/preferences";
import manifest from "../package.json";

type Exp = (e: unknown) => void;
const fields = {
    max_steps: "Step budget",
    max_tokens: "Token budget",
    time_limit_s: "Time limit (seconds)",
} as const;
function Defaults({
    settings,
    caps,
    expired,
}: {
    settings: Wire["Settings"];
    caps: Wire["Capabilities"];
    expired: Exp;
}) {
    const [base, setBase] = useState(settings);
    const draftOf = (s: Wire["Settings"]) => ({
        max_steps: String(s.defaults.max_steps),
        max_tokens: String(s.defaults.max_tokens),
        time_limit_s: String(s.defaults.time_limit_s),
    });
    const [draft, setDraft] = useState(() => draftOf(settings)),
        [route, setRoute] = useState<
            NonNullable<Wire["LocalConfig"]["fallback_order"]> | ""
        >(settings.defaults.fallback_order ?? ""),
        [busy, setBusy] = useState(false),
        [notice, setNotice] = useState(""),
        [conflict, setConflict] = useState(false);
    const latch = useRef(false);
    const keys = Object.keys(fields) as (keyof typeof fields)[];
    const values = {
        max_steps: budgetValue(draft.max_steps, caps.ceilings.max_steps),
        max_tokens: budgetValue(draft.max_tokens, caps.ceilings.max_tokens),
        time_limit_s: budgetValue(
            draft.time_limit_s,
            caps.ceilings.time_limit_s,
        ),
    };
    function issue(k: keyof typeof fields) {
        const value = values[k];
        if (value === null)
            return (
                "Enter a whole number between 1 and " + caps.ceilings[k] + "."
            );
        if (k === "max_tokens" && value < base.defaults.max_output_tokens)
            return (
                "Must cover the output cap of " +
                base.defaults.max_output_tokens +
                "."
            );
        if (k === "time_limit_s" && value < base.defaults.timeout_s)
            return (
                "Must cover the request timeout of " +
                base.defaults.timeout_s +
                " seconds."
            );
        return "";
    }
    function reset(s: Wire["Settings"]) {
        setBase(s);
        setDraft(draftOf(s));
        setRoute(s.defaults.fallback_order ?? "");
        setConflict(false);
    }
    async function save() {
        if (latch.current || conflict || keys.some((k) => issue(k))) return;
        latch.current = true;
        setBusy(true);
        setNotice("");
        try {
            const s = await updateDefaults(base.generation, {
                ...base.defaults,
                max_steps: values.max_steps!,
                max_tokens: values.max_tokens!,
                time_limit_s: values.time_limit_s!,
                fallback_order: route || null,
            });
            reset(s);
            setNotice("Defaults saved for future runs.");
        } catch (e) {
            if (e instanceof SessionExpired) expired(e);
            else {
                setConflict(true);
                setNotice(
                    e instanceof ApiProblem && e.status === 409
                        ? "Defaults changed in another session. Your draft is preserved."
                        : "Save outcome unconfirmed. Reload the recorded defaults before editing again.",
                );
            }
        } finally {
            latch.current = false;
            setBusy(false);
        }
    }
    async function reload() {
        if (latch.current) return;
        latch.current = true;
        setBusy(true);
        try {
            reset(await localSettings(new AbortController().signal));
            setNotice("Recorded defaults loaded.");
        } catch (e) {
            if (e instanceof SessionExpired) expired(e);
            else setNotice("Defaults unavailable. Try again.");
        } finally {
            latch.current = false;
            setBusy(false);
        }
    }
    return (
        <section className="inspect-panel">
            <h2>
                <SlidersHorizontal />
                Run defaults
            </h2>
            <p>Applied when composing a new run. Revision {base.generation}.</p>
            {settings.generation > base.generation && !conflict && (
                <button disabled={busy} onClick={() => void reload()}>
                    Load newer defaults
                </button>
            )}
            <form
                onSubmit={(e) => {
                    e.preventDefault();
                    void save();
                }}
            >
                <fieldset disabled={busy}>
                    <legend className="sr-only">
                        Default execution limits
                    </legend>
                    <div className="defaults-grid">
                        {keys.map((k) => (
                            <div key={k}>
                                <label htmlFor={"default-" + k}>
                                    {fields[k]}
                                </label>
                                <input
                                    id={"default-" + k}
                                    type="number"
                                    step="1"
                                    min="1"
                                    max={caps.ceilings[k]}
                                    value={draft[k]}
                                    aria-invalid={!!issue(k)}
                                    aria-describedby={"hint-" + k}
                                    onChange={(e) => {
                                        setDraft({
                                            ...draft,
                                            [k]: e.target.value,
                                        });
                                        setNotice("");
                                    }}
                                />
                                <small id={"hint-" + k}>
                                    {issue(k) ||
                                        "Maximum " +
                                            caps.ceilings[k].toLocaleString(
                                                "en-US",
                                            )}
                                </small>
                            </div>
                        ))}
                    </div>
                    <label htmlFor="default-route">Local fallback order</label>
                    <select
                        id="default-route"
                        value={route}
                        onChange={(e) =>
                            setRoute(e.target.value as typeof route)
                        }
                    >
                        <option value="">Single route</option>
                        {caps.routes.includes("native") &&
                            caps.routes.includes("compatible") &&
                            base.defaults.max_retries > 0 && (
                                <>
                                    <option value="native,compatible">
                                        Native, then compatible
                                    </option>
                                    <option value="compatible,native">
                                        Compatible, then native
                                    </option>
                                </>
                            )}
                    </select>
                </fieldset>
                <button
                    className="settings-save"
                    disabled={busy || conflict || keys.some((k) => issue(k))}
                >
                    Save defaults
                </button>
            </form>
            {notice && <p role="status">{notice}</p>}
            {conflict && (
                <button disabled={busy} onClick={() => void reload()}>
                    Discard draft and reload
                </button>
            )}
        </section>
    );
}
export function Settings({
    expired,
    end,
    nav,
}: {
    expired: Exp;
    end: () => void;
    nav: (next: string) => void;
}) {
    const [read, refresh] = useState(0),
        [data, set] = useState<{
            s: Wire["Settings"];
            cap: Wire["Capabilities"];
            session: Wire["SessionInfo"];
        }>(),
        [probe, setProbe] = useState<Wire["HealthView"]>(),
        [probeError, setProbeError] = useState(false),
        [error, fail] = useState(false),
        [reduce, motion] = useState(false);
    useEffect(() => {
        const m = matchMedia("(prefers-reduced-motion: reduce)");
        const change = () => motion(m.matches);
        change();
        m.addEventListener("change", change);
        return () => m.removeEventListener("change", change);
    }, []);
    useEffect(() => {
        const c = new AbortController(),
            sig = c.signal;

        void Promise.all([
            localSettings(sig),
            capabilities(sig),
            sessionStatus(sig),
        ])
            .then(([s, cap, session]) => {
                if (!sig.aborted) set({ s, cap, session });
            })
            .catch((e) => {
                if (!sig.aborted) {
                    if (e instanceof SessionExpired) expired(e);
                    else fail(true);
                }
            });
        void health(sig)
            .then((h) => {
                if (!sig.aborted) setProbe(h);
            })
            .catch((e) => {
                if (!sig.aborted) {
                    if (e instanceof SessionExpired) expired(e);
                    else setProbeError(true);
                }
            });
        return () => c.abort();
    }, [read, expired]);
    return (
        <div className="inspection settings">
            <div className="inspect-hero powder">
                <ShieldCheck />
                <div>
                    <h2>Local workspace</h2>
                    <p>
                        Session access, execution defaults and provider
                        diagnostics.
                    </p>
                </div>
                <button
                    onClick={() => {
                        fail(false);
                        setProbeError(false);
                        setProbe(undefined);
                        refresh((v) => v + 1);
                    }}
                >
                    <RefreshCw size={16} />
                    Refresh settings
                </button>
            </div>
            {error ? (
                <p role="alert">Settings unavailable. Refresh to reconnect.</p>
            ) : !data ? (
                <p role="status">Reading workspace settings…</p>
            ) : (
                <>
                    <div className="inspect-pair">
                        <section className="inspect-panel lilac">
                            <h2>
                                <Cpu />
                                Local provider
                            </h2>
                            <strong>{data.s.defaults.model}</strong>
                            <dl>
                                <dt>Permitted routes</dt>
                                <dd>{data.cap.routes.join(" · ")}</dd>
                                <dt>Ollama health</dt>
                                <dd>
                                    {probe?.ollama ??
                                        (probeError
                                            ? "Probe unavailable"
                                            : "Checking…")}
                                </dd>
                                <dt>Observed model</dt>
                                <dd>{probe?.model ?? "Unavailable"}</dd>
                                {data.cap.gemini_model && (
                                    <>
                                        <dt>Optional cloud model</dt>
                                        <dd>
                                            {data.cap.gemini_model} ·
                                            Configured, requires consent per run
                                        </dd>
                                    </>
                                )}
                            </dl>
                        </section>
                        <section className="inspect-panel sage">
                            <h2>
                                <Monitor />
                                Session
                            </h2>
                            <dl>
                                <dt>API connection</dt>
                                <dd>Authenticated · loopback API v1</dd>
                                <dt>Expiry at last check · UTC</dt>
                                <dd>
                                    {new Date(
                                        Number(
                                            BigInt(data.session.expires_us) /
                                                1000n,
                                        ),
                                    )
                                        .toISOString()
                                        .replace("T", " ")
                                        .slice(0, 19)}
                                </dd>
                                <dt>Command protection</dt>
                                <dd>Local session and CSRF proof required</dd>
                            </dl>
                            <button onClick={end}>
                                <LogOut size={15} />
                                End local session
                            </button>
                        </section>
                    </div>
                    <Defaults
                        settings={data.s}
                        caps={data.cap}
                        expired={expired}
                    />
                    <div className="inspect-pair">
                        <section className="inspect-panel">
                            <h2>Appearance and diagnostics</h2>
                            <dl>
                                <dt>Motion preference</dt>
                                <dd>
                                    {reduce
                                        ? "Reduced motion"
                                        : "System default"}
                                </dd>
                                <dt>Navigation</dt>
                                <dd>
                                    Use the desktop sidebar toggle to save its
                                    width on this origin.
                                </dd>
                                <dt>Dashboard version</dt>
                                <dd>{manifest.version}</dd>
                                <dt>Storage / Docker</dt>
                                <dd>
                                    {probe
                                        ? probe.storage + " / " + probe.docker
                                        : probeError
                                          ? "Probe unavailable"
                                          : "Checking…"}
                                </dd>
                            </dl>
                            {probe && (
                                <small>
                                    Health checked at{" "}
                                    {new Date(
                                        Number(
                                            BigInt(probe.observed_us) / 1000n,
                                        ),
                                    )
                                        .toISOString()
                                        .slice(11, 19)}{" "}
                                    UTC
                                </small>
                            )}
                        </section>
                        <section className="inspect-panel cream">
                            <h2>
                                <BookOpen />
                                Privacy and exports
                            </h2>
                            <p>{data.s.restrictions.join(" · ")}</p>
                            <p>
                                Replay reads the recorded journal offline.
                                Downloaded traces may contain private task
                                content. Ending this session revokes browser
                                access; persisted runs remain available to the
                                local launcher.
                            </p>
                            <button onClick={() => nav("replay")}>
                                Choose a run for replay or export
                            </button>
                        </section>
                    </div>
                </>
            )}
        </div>
    );
}
