"use client";
import { useEffect, useRef, useState } from "react";
import {
    ArrowRight,
    Check,
    FileCheck2,
    FolderLock,
    ListChecks,
    Plus,
    SlidersHorizontal,
    Trash2,
} from "lucide-react";
import {
    ApiProblem,
    capabilities,
    createRun,
    SessionExpired,
} from "../lib/client";
import {
    initialDraft,
    issues,
    lines,
    numericFields,
    type Config,
    type Draft,
    type Limits,
} from "../lib/composer";
import type { Wire } from "../lib/model";
import { Modal } from "./shell";

type Failure = (e: unknown) => void;
export function Composer({
    created,
    expired,
}: {
    created: (key: string) => void;
    expired: Failure;
}) {
    const [caps, setCaps] = useState<Limits>(),
        [error, setError] = useState(""),
        [attempt, retry] = useState(0);
    useEffect(() => {
        const c = new AbortController();
        capabilities(c.signal)
            .then(setCaps)
            .catch((e) => {
                if (!c.signal.aborted) {
                    if (e instanceof SessionExpired) expired(e);
                    else setError("Could not read launcher settings.");
                }
            });
        return () => c.abort();
    }, [attempt, expired]);
    if (!caps)
        return (
            <p role="status">
                {error || "Reading local configuration…"}{" "}
                {error && (
                    <button onClick={() => retry((n) => n + 1)}>Retry</button>
                )}
            </p>
        );
    return <Form caps={caps} created={created} expired={expired} />;
}
function Form({
    caps,
    created,
    expired,
}: {
    caps: Limits;
    created: (key: string) => void;
    expired: Failure;
}) {
    const [d, set] = useState(() => initialDraft(caps)),
        [review, setReview] = useState<Wire["Create"]>(),
        [sending, setSending] = useState(false),
        [uncertain, setUncertain] = useState(false),
        [error, setError] = useState(""),
        [checked, setChecked] = useState(false);
    const [childKeys, setChildKeys] = useState<string[]>([]);
    const unresolved = useRef<Wire["Create"] | undefined>(undefined);
    const busy = useRef(false),
        form = useRef<HTMLFormElement>(null);
    const errs = issues(d, caps),
        p = d.policy,
        cfg = d.config,
        targets = [d.target, ...d.subtasks];
    function policy(v: Partial<Draft["policy"]>) {
        set({ ...d, policy: { ...p, ...v } });
    }
    function config(v: Partial<Config>) {
        set({ ...d, config: { ...cfg, ...v } });
    }
    function replaceTargets(rows: typeof targets) {
        set({ ...d, target: rows[0], subtasks: rows.slice(1) });
    }
    function msg(id: string) {
        return checked && errs[id] ? (
            <small id={id + "-error"} className="invalid">
                {errs[id]}
            </small>
        ) : null;
    }
    function attrs(id: string) {
        return {
            id,
            "aria-invalid": checked && !!errs[id],
            "aria-describedby": checked && errs[id] ? id + "-error" : undefined,
        };
    }
    function prepare() {
        if (unresolved.current) {
            setReview(unresolved.current);
            return;
        }
        setChecked(true);
        const key = Object.keys(errs)[0];
        if (key) {
            const field = document.getElementById(key);
            field?.closest("details")?.setAttribute("open", "");
            field?.focus();
            return;
        }
        setError("");
        setUncertain(false);
        setReview({ ...d, request_id: crypto.randomUUID() });
    }
    async function save() {
        if (!review || busy.current) return;
        busy.current = true;
        setSending(true);
        setError("");
        try {
            const r = await createRun(review);
            created(r.key);
        } catch (e) {
            if (e instanceof SessionExpired) expired(e);
            else {
                const unknown = !(
                    e instanceof ApiProblem &&
                    [403, 409, 413, 422].includes(e.status)
                );
                setUncertain(unknown);
                unresolved.current = unknown ? review : undefined;
                setError(
                    unknown
                        ? "Creation outcome unconfirmed. Check this same submission again."
                        : (e as Error).message,
                );
            }
        } finally {
            busy.current = false;
            setSending(false);
        }
    }
    function number(k: keyof typeof numericFields) {
        return (
            <div className="numeric-field" key={k}>
                <label htmlFor={k}>{numericFields[k]}</label>
                <input
                    {...attrs(k)}
                    type="number"
                    step="1"
                    value={cfg[k] ?? ""}
                    placeholder={
                        k === "compaction_percent" || k === "stuck_threshold"
                            ? "Off"
                            : undefined
                    }
                    onChange={(e) =>
                        config({
                            [k]:
                                e.target.value === ""
                                    ? null
                                    : Number(e.target.value),
                        })
                    }
                />
                {msg(k)}
            </div>
        );
    }
    function toggle(tool: string) {
        const allow = p.allow.includes(tool)
            ? p.allow.filter((t) => t !== tool)
            : [...p.allow, tool];
        policy({
            allow,
            require_approval: allow.filter(
                (t) =>
                    p.require_approval.includes(t) ||
                    caps.approval_required.includes(t),
            ),
            fetch_prefix: allow.includes("fetch_url") ? p.fetch_prefix : [],
        });
    }
    const groups = [
        ["Workspace", caps.tools.filter((t) => /file|directory/.test(t))],
        ["Research", caps.tools.filter((t) => /search|fetch/.test(t))],
        [
            "Execution",
            caps.tools.filter((t) => !/file|directory|search|fetch/.test(t)),
        ],
    ] as const;
    return (
        <div className="compose-layout">
            <form
                ref={form}
                id="run-form"
                noValidate
                onSubmit={(e) => {
                    e.preventDefault();
                    prepare();
                }}
                className="compose-form"
            >
                <fieldset className="form-body" disabled={uncertain}>
                    <section className="compose-card">
                        <div className="section-title">
                            <div className="symbol blue">
                                <FileCheck2 />
                            </div>
                            <h2>Goal & acceptance</h2>
                        </div>
                        <label htmlFor="goal">Task goal</label>
                        <textarea
                            {...attrs("goal")}
                            rows={3}
                            maxLength={4096}
                            placeholder="Describe the work and what a successful result contains."
                            value={d.goal}
                            onChange={(e) =>
                                set({ ...d, goal: e.target.value })
                            }
                        />
                        {msg("goal")}
                        <div className="subhead">
                            <h3>Artifact targets</h3>
                            <span className="validation-tag">
                                SHA-256 validation
                            </span>
                        </div>
                        <p className="help">
                            Each committed file must match its expected digest
                            exactly.
                        </p>
                        {targets.map((t, i) => (
                            <div className="target" key={i}>
                                <label>
                                    Relative path
                                    <input
                                        {...attrs("path" + i)}
                                        placeholder="reports/summary.md"
                                        value={t.path}
                                        onChange={(e) =>
                                            replaceTargets(
                                                targets.map((v, j) =>
                                                    j === i
                                                        ? {
                                                              ...v,
                                                              path: e.target
                                                                  .value,
                                                          }
                                                        : v,
                                                ),
                                            )
                                        }
                                    />
                                    {msg("path" + i)}
                                </label>
                                <label>
                                    Expected SHA-256
                                    <textarea
                                        rows={2}
                                        aria-label={
                                            "Expected SHA-256 for target " +
                                            (i + 1)
                                        }
                                        {...attrs("hash" + i)}
                                        className="mono"
                                        spellCheck={false}
                                        placeholder="64 lowercase hexadecimal characters"
                                        value={t.sha256}
                                        onChange={(e) =>
                                            replaceTargets(
                                                targets.map((v, j) =>
                                                    j === i
                                                        ? {
                                                              ...v,
                                                              sha256: e.target
                                                                  .value,
                                                          }
                                                        : v,
                                                ),
                                            )
                                        }
                                    />
                                    {msg("hash" + i)}
                                </label>
                                {i > 0 && (
                                    <button
                                        type="button"
                                        onClick={() =>
                                            replaceTargets(
                                                targets.filter(
                                                    (_, j) => i !== j,
                                                ),
                                            )
                                        }
                                    >
                                        Remove target {i + 1}
                                    </button>
                                )}
                            </div>
                        ))}
                        <button
                            type="button"
                            className="text-action"
                            disabled={targets.length >= 32}
                            onClick={() =>
                                replaceTargets([
                                    ...targets,
                                    { path: "", sha256: "" },
                                ])
                            }
                        >
                            <Plus />
                            Add target
                        </button>
                    </section>
                    <section className="compose-card">
                        <div className="section-title">
                            <div className="symbol sage">
                                <FolderLock />
                            </div>
                            <h2>Tool permissions</h2>
                        </div>
                        <p className="help">
                            Select the tools this run may use. Required approval
                            gates stay locked.
                        </p>
                        {groups.map(
                            ([name, tools]) =>
                                tools.length > 0 && (
                                    <fieldset key={name}>
                                        <legend>{name}</legend>
                                        <div className="tools">
                                            {tools.map((t) => (
                                                <div key={t} className="tool">
                                                    <label>
                                                        <input
                                                            type="checkbox"
                                                            checked={p.allow.includes(
                                                                t,
                                                            )}
                                                            onChange={() =>
                                                                toggle(t)
                                                            }
                                                        />
                                                        {t}
                                                    </label>
                                                    {p.allow.includes(t) && (
                                                        <label>
                                                            <input
                                                                type="checkbox"
                                                                aria-label={
                                                                    "Require approval for " +
                                                                    t
                                                                }
                                                                disabled={caps.approval_required.includes(
                                                                    t,
                                                                )}
                                                                checked={p.require_approval.includes(
                                                                    t,
                                                                )}
                                                                onChange={() =>
                                                                    policy({
                                                                        require_approval:
                                                                            p.require_approval.includes(
                                                                                t,
                                                                            )
                                                                                ? p.require_approval.filter(
                                                                                      (
                                                                                          a,
                                                                                      ) =>
                                                                                          a !==
                                                                                          t,
                                                                                  )
                                                                                : [
                                                                                      ...p.require_approval,
                                                                                      t,
                                                                                  ],
                                                                    })
                                                                }
                                                            />
                                                            Approval
                                                        </label>
                                                    )}
                                                </div>
                                            ))}
                                        </div>
                                    </fieldset>
                                ),
                        )}
                        {p.allow.includes("fetch_url") && (
                            <label>
                                Permitted URL prefixes (one per line)
                                <textarea
                                    {...attrs("scope")}
                                    defaultValue={p.fetch_prefix.join("\n")}
                                    onChange={(e) =>
                                        policy({
                                            fetch_prefix: lines(e.target.value),
                                        })
                                    }
                                />
                                {msg("scope")}
                            </label>
                        )}
                    </section>
                    <section className="compose-card">
                        <div className="section-title">
                            <div className="symbol cream">
                                <SlidersHorizontal />
                            </div>
                            <h2>Advanced settings</h2>
                        </div>
                        <details>
                            <summary>
                                {caps.gemini_model
                                    ? "Provider & advanced budgets"
                                    : "Local provider & advanced budgets"}
                            </summary>
                            <label>
                                {caps.gemini_model
                                    ? "Inference provider"
                                    : "Local provider"}
                                <select
                                    {...attrs("provider")}
                                    value={cfg.provider}
                                    onChange={(e) => {
                                        if (
                                            e.currentTarget.value ===
                                                "gemini" &&
                                            caps.gemini_model
                                        )
                                            config({
                                                provider: "gemini",
                                                model: caps.gemini_model,
                                                gemini_consent: null,
                                                fallback_order: null,
                                            });
                                        else
                                            config({
                                                provider: "ollama",
                                                model: "qwen3.8:latest",
                                                gemini_consent: null,
                                            });
                                    }}
                                >
                                    <option value="ollama">
                                        Ollama · qwen3.8:latest
                                    </option>
                                    {caps.gemini_model && (
                                        <option value="gemini">
                                            Google Gemini · {caps.gemini_model}
                                        </option>
                                    )}
                                </select>
                                {msg("provider")}
                            </label>
                            {cfg.provider === "gemini" ? (
                                <div>
                                    <label className="inline">
                                        <input
                                            {...attrs("gemini_consent")}
                                            type="checkbox"
                                            checked={
                                                cfg.gemini_consent === true
                                            }
                                            onChange={(e) =>
                                                config({
                                                    gemini_consent: e
                                                        .currentTarget.checked
                                                        ? true
                                                        : null,
                                                })
                                            }
                                        />
                                        Allow this run to send its goal and
                                        relevant tool results to Google.
                                    </label>
                                    <p className="help">
                                        Use public or synthetic data. Google may
                                        review free-tier inputs and outputs.
                                    </p>
                                    {msg("gemini_consent")}
                                </div>
                            ) : (
                                <label>
                                    Provider fallback
                                    <select
                                        {...attrs("fallback_order")}
                                        value={cfg.fallback_order ?? ""}
                                        onChange={(e) =>
                                            config({
                                                fallback_order: (e.target
                                                    .value ||
                                                    null) as Config["fallback_order"],
                                            })
                                        }
                                    >
                                        <option value="">
                                            Off · compatible route
                                        </option>
                                        {[
                                            "native,compatible",
                                            "compatible,native",
                                        ]
                                            .filter((x) =>
                                                x
                                                    .split(",")
                                                    .every((r) =>
                                                        caps.routes.includes(r),
                                                    ),
                                            )
                                            .map((x) => (
                                                <option key={x} value={x}>
                                                    {x.replace(",", " → ")}
                                                </option>
                                            ))}
                                    </select>
                                    {msg("fallback_order")}
                                </label>
                            )}
                            <div className="fields">
                                {number("max_output_tokens")}
                                {number("timeout_s")}
                                {number("max_retries")}
                            </div>
                        </details>
                        <details>
                            <summary>Compaction & stuck detection</summary>
                            <p className="help">
                                Leave thresholds blank to disable. Recovery and
                                compaction use the same run budget.
                            </p>
                            <div className="fields">
                                {number("compaction_percent")}
                                {number("stuck_threshold")}
                                {number("stuck_recoveries")}
                            </div>
                        </details>
                        <details>
                            <summary>
                                Sequential delegation ({p.delegations.length})
                            </summary>
                            <p className="help">
                                Child tasks share the parent budget and can only
                                read explicitly selected evidence.
                            </p>
                            {p.delegations.map((child, i) => (
                                <Child
                                    key={childKeys[i]}
                                    child={child}
                                    allow={p.allow}
                                    error={
                                        checked ? errs["child" + i] : undefined
                                    }
                                    id={"child" + i}
                                    change={(v) =>
                                        policy({
                                            delegations: p.delegations.map(
                                                (x, j) =>
                                                    i === j
                                                        ? { ...x, ...v }
                                                        : x,
                                            ),
                                        })
                                    }
                                    remove={() => {
                                        policy({
                                            delegations: p.delegations.filter(
                                                (_, j) => i !== j,
                                            ),
                                        });
                                        setChildKeys(
                                            childKeys.filter((_, j) => i !== j),
                                        );
                                    }}
                                />
                            ))}
                            <button
                                type="button"
                                className="text-action"
                                disabled={p.delegations.length >= 16}
                                onClick={() => {
                                    setChildKeys([
                                        ...childKeys,
                                        crypto.randomUUID(),
                                    ]);
                                    policy({
                                        delegations: [
                                            ...p.delegations,
                                            {
                                                name: "",
                                                objective: "",
                                                context_inputs: [],
                                                urls: [],
                                                permitted_tools: [],
                                                max_steps: 1,
                                                max_tokens: cfg.max_tokens,
                                                summary_format:
                                                    "summary-artifacts-v1",
                                            },
                                        ],
                                    });
                                }}
                            >
                                <Plus />
                                Add subtask contract
                            </button>
                        </details>
                    </section>
                </fieldset>
            </form>
            <div className="review-column">
                <section className="limit-card">
                    <h2>Execution limits</h2>
                    <p>Hard limits shared by every attempt.</p>
                    <fieldset disabled={uncertain}>
                        {number("max_steps")}
                        {number("max_tokens")}
                        {number("time_limit_s")}
                    </fieldset>
                </section>
                <section className="review-card">
                    <ListChecks />
                    <h2>Run configuration</h2>
                    <p>Review the scope before creating your run.</p>
                    <dl>
                        {[
                            [
                                "Provider",
                                cfg.provider === "gemini"
                                    ? "Google Gemini"
                                    : "Local Ollama",
                            ],
                            ["Model", cfg.model],
                            ["Artifact targets", targets.length],
                            ["Permitted tools", p.allow.length],
                            ["Approval gates", p.require_approval.length],
                        ].map(([a, b]) => (
                            <div key={a}>
                                <dt>{a}</dt>
                                <dd>{b}</dd>
                            </div>
                        ))}
                    </dl>
                    <button className="primary" form="run-form" type="submit">
                        {uncertain
                            ? "Check submission"
                            : "Review configuration"}{" "}
                        <ArrowRight />
                    </button>
                </section>
                <p className="save-note">
                    <Check />
                    Creation saves a ready run. Starting execution is a separate
                    decision.
                </p>
            </div>
            {review && (
                <Modal
                    title="Review configuration"
                    close={() => {
                        if (!busy.current) setReview(undefined);
                    }}
                >
                    <p>{review.goal}</p>
                    {review.config.provider === "gemini" && (
                        <p>
                            Starting this run sends its goal and relevant tool
                            results to Google.
                        </p>
                    )}
                    <dl className="review-list">
                        {targets.map((t) => (
                            <div key={t.path}>
                                <dt>{t.path}</dt>
                                <dd>{t.sha256}</dd>
                            </div>
                        ))}
                        <div>
                            <dt>Tools</dt>
                            <dd>{p.allow.join(", ") || "None"}</dd>
                        </div>
                        <div>
                            <dt>Approval required</dt>
                            <dd>{p.require_approval.join(", ") || "None"}</dd>
                        </div>
                    </dl>
                    <details>
                        <summary>Full configuration and permissions</summary>
                        <pre>
                            {JSON.stringify(
                                { config: cfg, policy: p },
                                null,
                                2,
                            )}
                        </pre>
                    </details>
                    {error && <p role="alert">{error}</p>}
                    <button
                        className="primary dark"
                        disabled={sending}
                        onClick={() => void save()}
                    >
                        {sending
                            ? "Saving…"
                            : uncertain
                              ? "Check submission"
                              : "Create run"}
                    </button>
                </Modal>
            )}
        </div>
    );
}
function Child({
    child: j,
    allow,
    error,
    id,
    change,
    remove,
}: {
    child: Wire["Delegation"];
    allow: string[];
    error?: string;
    id: string;
    change: (v: Partial<Wire["Delegation"]>) => void;
    remove: () => void;
}) {
    return (
        <fieldset className="child">
            <legend>Read-only subtask</legend>
            <label>
                Name
                <input
                    id={id}
                    value={j.name}
                    onChange={(e) => change({ name: e.target.value })}
                />
            </label>
            <label>
                Objective
                <input
                    value={j.objective}
                    onChange={(e) => change({ objective: e.target.value })}
                />
            </label>
            <label>
                Selected context (one passage per line)
                <textarea
                    onChange={(e) =>
                        change({ context_inputs: lines(e.target.value) })
                    }
                />
            </label>
            {(["read_file", "fetch_url"] as const).map((t) => (
                <label key={t} className="inline">
                    <input
                        type="checkbox"
                        disabled={
                            !allow.includes(t) && !j.permitted_tools.includes(t)
                        }
                        checked={j.permitted_tools.includes(t)}
                        onChange={() =>
                            change({
                                permitted_tools: j.permitted_tools.includes(t)
                                    ? j.permitted_tools.filter((x) => x !== t)
                                    : [...j.permitted_tools, t],
                            })
                        }
                    />
                    {t}
                </label>
            ))}
            <label>
                Artifact references (path = SHA-256 per line)
                <textarea
                    onChange={(e) =>
                        change({
                            artifacts: Object.fromEntries(
                                lines(e.target.value).map((row) =>
                                    row.split(/\s*=\s*/),
                                ),
                            ),
                        })
                    }
                />
            </label>
            <label>
                Exact URLs (one per line)
                <textarea
                    onChange={(e) => change({ urls: lines(e.target.value) })}
                />
            </label>
            <div className="fields">
                {(["max_steps", "max_tokens"] as const).map((k) => (
                    <label key={k}>
                        {numericFields[k]}
                        <input
                            type="number"
                            value={j[k] || ""}
                            onChange={(e) =>
                                change({ [k]: Number(e.target.value) })
                            }
                        />
                    </label>
                ))}
            </div>
            <small>Return format · summary-artifacts-v1</small>
            {error && <p role="alert">{error}</p>}
            <button type="button" onClick={remove}>
                <Trash2 />
                Remove subtask
            </button>
        </fieldset>
    );
}
