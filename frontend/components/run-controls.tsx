"use client";
import { useEffect, useRef, useState } from "react";
import {
    ShieldCheck,
    RotateCcw,
    Square,
    History,
    ChevronRight,
} from "lucide-react";
import { Modal, useRunCommands } from "./shell";
import {
    ApiProblem,
    SessionExpired,
    operatorCommand,
    requestReplay,
    replayStatus,
} from "../lib/client";
import {
    eligible,
    commandBody,
    type Command,
    type Proposal,
} from "../lib/controls";
import type { Wire } from "../lib/model";

type Run = Wire["RunView"];
type Approval = Wire["ApprovalView"];
type Expiry = (e: unknown) => void;

export function ReplayStatus({
    run,
    expired,
    expanded = false,
    jump,
    anchor = "replay-status",
}: {
    run: Run;
    expired: Expiry;
    expanded?: boolean;
    anchor?: string;
    jump?: (seq: number) => void;
}) {
    const [job, setJob] = useState<Wire["JobRef"]>(),
        [status, setStatus] = useState<Wire["JobView"]>(),
        [message, setMessage] = useState(""),
        [busy, setBusy] = useState(false);
    const lock = useRef(false);
    useEffect(() => {
        if (!job) return;
        const c = new AbortController();
        let timer: ReturnType<typeof setTimeout>;
        async function poll() {
            try {
                const s = await replayStatus(job!.job, c.signal);
                if (c.signal.aborted) return;
                setStatus(s);
                if (["queued", "running"].includes(s.state))
                    timer = setTimeout(() => void poll(), 750);
                else {
                    setBusy(false);
                    lock.current = false;
                }
            } catch (e) {
                if (c.signal.aborted) return;
                if (e instanceof SessionExpired) expired(e);
                else
                    setMessage(
                        "Job status unavailable. Refresh the status of this job.",
                    );
                setBusy(false);
                lock.current = false;
            }
        }
        void poll();
        return () => {
            c.abort();
            clearTimeout(timer);
        };
    }, [job, expired]);
    async function inspect() {
        if (lock.current) return;
        lock.current = true;
        setBusy(true);
        setMessage("");
        try {
            setJob(await requestReplay(run.key, run.revision));
            setStatus(undefined);
        } catch (e) {
            if (e instanceof SessionExpired) expired(e);
            else
                setMessage(
                    e instanceof ApiProblem
                        ? e.status === 413
                            ? "Replay unavailable: this journal exceeds the inspection limit."
                            : e.message
                        : "Replay admission unconfirmed. Check the current revision and local service.",
                );
            setBusy(false);
            lock.current = false;
        }
    }
    return (
        <details
            className="replay-status"
            id={anchor}
            open={expanded || undefined}
        >
            <summary>
                <History size={16} />
                Offline replay status
            </summary>
            <p>
                Verify the recorded journal at revision {run.revision}. The
                backend checks snapshot limits before accepting the job.
            </p>
            <button disabled={busy} onClick={() => void inspect()}>
                Verify recorded run
            </button>
            {job && (
                <p role="status">
                    Revision {job.revision} · {status?.state ?? "Job accepted"}
                    {status?.events != null
                        ? " · " + status.events + " events"
                        : ""}
                    {status?.diagnostic &&
                        " · " + status.diagnostic.slice(0, 1024)}
                    {status?.first_seq != null
                        ? " · first difference at " + status.first_seq
                        : ""}
                </p>
            )}
            {jump && status?.first_seq != null && (
                <button onClick={() => jump(status.first_seq!)}>
                    Inspect first differing event
                </button>
            )}
            {message && (
                <p role="alert">
                    {message}
                    {job && (
                        <button
                            onClick={() => {
                                setMessage("");
                                setBusy(true);
                                lock.current = true;
                                setJob({ ...job });
                            }}
                        >
                            Refresh job status
                        </button>
                    )}
                </p>
            )}
        </details>
    );
}

export function RunControls({
    run,
    approvals = [],
    attempts = [],
    fresh,
    expired,
    refresh,
    history = false,
    commandsOnly = false,
    onChanged,
}: {
    run: Run;
    approvals?: Approval[];
    attempts?: Wire["AttemptView"][];
    fresh: boolean;
    expired: Expiry;
    refresh: () => void;
    history?: boolean;
    commandsOnly?: boolean;
    onChanged?: () => void;
}) {
    const [proposal, setProposal] = useState<Proposal>(),
        [sending, setSending] = useState(false),
        [notice, setNotice] = useState(""),
        [accepted, setAccepted] = useState<number>(),
        [deadlinePassed, setDeadlinePassed] = useState(false);
    const latch = useRef(false);
    const due = Number(BigInt(run.budget.deadline_us) / 1000n);
    useEffect(() => {
        if (!approvals.some((a) => a.status === "pending")) return;
        const timer = setTimeout(
            () => setDeadlinePassed(true),
            Math.min(2147483647, Math.max(0, due - Date.now())),
        );
        return () => clearTimeout(timer);
    }, [due, approvals]);
    const current = fresh && !sending && accepted !== run.revision;
    const allowed = (action: Command) =>
        current &&
        !!proposal &&
        eligible(proposal, run, approvals, action) &&
        !((action === "approve" || action === "deny") && deadlinePassed);
    async function send(action: Command, now: number) {
        if (
            latch.current ||
            !proposal ||
            !allowed(action) ||
            !eligible(proposal, run, approvals, action, now)
        )
            return;
        latch.current = true;
        setSending(true);
        setNotice("");
        try {
            await operatorCommand(
                proposal,
                action,
                commandBody(proposal, action),
            );
            setAccepted(proposal.run.revision);
            setNotice("Request accepted. Awaiting the committed outcome.");
            onChanged?.();
        } catch (e) {
            if (e instanceof SessionExpired) {
                expired(e);
                return;
            }
            setNotice(
                e instanceof ApiProblem && e.status === 409
                    ? "Action refused. The run changed or another operator holds the lock. Review the latest state."
                    : e instanceof ApiProblem && e.status === 403
                      ? "The local security policy refused this action."
                      : "Outcome unconfirmed. Inspect the refreshed run before making another decision.",
            );
        } finally {
            setSending(false);
            setProposal(undefined);
            latch.current = false;
            refresh();
        }
    }
    const actions = run.selectable_actions,
        pending = approvals.filter((a) => a.status === "pending"),
        prior = approvals.filter((a) => a.status !== "pending"),
        last = attempts.at(-1);
    const unknown = last?.status === "unknown",
        unrepeatable =
            unknown &&
            (["edit_file", "run_shell", "run_tests", "run_python"].includes(
                last.name,
            ) ||
                approvals.some((a) => a.operation_id === last.operation_id));
    const recovering =
        run.phase !== "await_approval" &&
        (run.status === "paused" ||
            (run.status === "running" && run.owner === "unknown"));
    function review(kind: Proposal["kind"], approval?: Approval) {
        setAccepted(undefined);
        setNotice("");
        setProposal({ kind, run, approval });
    }
    const prefix = run.key + ":" + run.revision + ":";
    const entries = [];
    if (current && !run.inspect_only) {
        if (actions.includes("cancel"))
            entries.push({
                id: prefix + "cancel",
                label: "Cancel run · " + run.goal,
                review: () => review("cancel"),
            });
        if (
            !history &&
            recovering &&
            !unrepeatable &&
            actions.includes("resume")
        )
            entries.push({
                id: prefix + "resume",
                label: "Resume run · " + run.goal,
                review: () => review("resume"),
            });
        if (!history && !deadlinePassed)
            for (const approval of pending) {
                for (const decision of ["approve", "deny"] as const) {
                    const selection = {
                        kind: "decision",
                        run,
                        approval,
                    } as const;
                    if (eligible(selection, run, approvals, decision))
                        entries.push({
                            id: prefix + decision + ":" + approval.binding,
                            label:
                                (decision === "approve" ? "Approve" : "Deny") +
                                " " +
                                approval.tool +
                                " · attempt " +
                                approval.ordinal,
                            review: () => review("decision", approval),
                        });
                }
            }
    }
    useRunCommands(entries);
    return (
        <div
            className={
                commandsOnly
                    ? undefined
                    : history
                      ? "row-control"
                      : "run-controls"
            }
        >
            {!commandsOnly && (
                <>
                    {!history &&
                        pending.map((a) => (
                            <section className="approval-card" key={a.id}>
                                <div className="control-icon">
                                    <ShieldCheck />
                                </div>
                                <div>
                                    <h3>Approval required</h3>
                                    <p>
                                        <strong>{a.tool}</strong> · attempt{" "}
                                        {a.ordinal} · {a.task_id}
                                    </p>
                                    <p>
                                        Run policy requires your decision before
                                        this tool can execute.
                                    </p>
                                    {!a.decidable || deadlinePassed ? (
                                        <p>
                                            {deadlinePassed
                                                ? "Decision deadline elapsed."
                                                : "Decision unavailable. Refresh to check ownership and eligibility."}
                                        </p>
                                    ) : null}
                                    <button
                                        onClick={() => review("decision", a)}
                                    >
                                        {a.decidable &&
                                        current &&
                                        !deadlinePassed
                                            ? "Review action"
                                            : "Inspect proposal"}{" "}
                                        <ChevronRight size={15} />
                                    </button>
                                </div>
                            </section>
                        ))}
                    {!history && prior.length > 0 && (
                        <details className="approval-history">
                            <summary>Approval records ({prior.length})</summary>
                            {prior.map((a) => (
                                <p key={a.id}>
                                    {a.tool} · attempt {a.ordinal} · {a.status}
                                </p>
                            ))}
                        </details>
                    )}
                    {!history && recovering && (
                        <section className="recovery-card">
                            <RotateCcw />
                            <div>
                                <h3>
                                    {run.status === "running"
                                        ? "Check interrupted execution"
                                        : "Recovery review"}
                                </h3>
                                <p>
                                    {run.owner === "web"
                                        ? "The local execution worker holds this run."
                                        : "No web worker is registered. The backend checks exclusive ownership before recovery."}
                                </p>
                                {unknown && (
                                    <p>
                                        Attempt {last.step} has an uncertain
                                        outcome.{" "}
                                        {unrepeatable
                                            ? "Automatic repetition is unavailable. Inspect the committed evidence."
                                            : "Recovery must verify the recorded preconditions."}
                                    </p>
                                )}
                                {run.phase === "intent" && (
                                    <p>
                                        An unsettled intent requires
                                        reconciliation before execution can
                                        continue.
                                    </p>
                                )}
                                {actions.includes("resume") &&
                                    !unrepeatable && (
                                        <button
                                            onClick={() => review("resume")}
                                            disabled={!current}
                                        >
                                            Review recovery
                                        </button>
                                    )}
                                <a
                                    href="#replay-status"
                                    onClick={() =>
                                        document
                                            .getElementById("replay-status")
                                            ?.setAttribute("open", "")
                                    }
                                >
                                    Inspect replay status
                                </a>
                            </div>
                        </section>
                    )}
                    {!history && run.owner === "web" && !recovering && (
                        <p className="ownership">
                            Local worker owns execution.
                        </p>
                    )}
                    {actions.includes("cancel") && (
                        <button
                            className="cancel-control"
                            aria-label={
                                history ? "Cancel " + run.goal : "Cancel run"
                            }
                            disabled={!current}
                            onClick={() => review("cancel")}
                        >
                            <Square size={14} />
                            Cancel run
                        </button>
                    )}
                    {!history && <ReplayStatus run={run} expired={expired} />}
                </>
            )}
            {notice && (
                <p role="status">
                    {accepted !== undefined && accepted !== run.revision
                        ? "Latest committed status: " + run.status + "."
                        : notice}
                </p>
            )}
            {proposal && (
                <Modal
                    title={
                        proposal.kind === "decision"
                            ? "Review exact action"
                            : proposal.kind === "cancel"
                              ? "Cancel this run?"
                              : "Resume from persisted state?"
                    }
                    close={() => {
                        if (!latch.current) setProposal(undefined);
                    }}
                >
                    <div className="control-sheet">
                        <p>{proposal.run.goal}</p>
                        <p className="review-id">
                            Run {proposal.run.id} · revision{" "}
                            {proposal.run.revision}
                        </p>
                        {proposal.approval && (
                            <>
                                <h3 tabIndex={-1} data-review-intro>
                                    {proposal.approval.tool} · attempt{" "}
                                    {proposal.approval.ordinal}
                                </h3>
                                <p>
                                    Approval permits this exact tool call once.
                                    Denial stops the run.
                                </p>
                                <h4>Proposed arguments</h4>
                                <pre
                                    tabIndex={0}
                                    aria-label="Exact tool arguments"
                                >
                                    {JSON.stringify(
                                        proposal.approval.arguments,
                                        null,
                                        2,
                                    )}
                                </pre>
                                <details className="binding-record">
                                    <summary>
                                        Attempt identity and policy
                                    </summary>
                                    <dl>
                                        {Object.entries({
                                            Task: proposal.approval.task_id,
                                            Operation:
                                                proposal.approval.operation_id,
                                            Approval: proposal.approval.id,
                                            Manifest:
                                                proposal.approval.manifest,
                                            Policy: proposal.approval
                                                .policy_version,
                                            "Decision binding":
                                                proposal.approval.binding,
                                        }).map(([k, v]) => (
                                            <div key={k}>
                                                <dt>{k}</dt>
                                                <dd>{v}</dd>
                                            </div>
                                        ))}
                                    </dl>
                                </details>
                            </>
                        )}
                        {proposal.kind === "cancel" && (
                            <p>
                                The worker stops at a safe boundary. Completed
                                actions and spent budgets remain recorded. A run
                                may finish before cancellation takes effect.
                            </p>
                        )}
                        {proposal.kind === "resume" && (
                            <p>
                                Recovery checks ownership, committed artifacts
                                and outstanding attempts. Existing deadlines and
                                spent budgets still apply. Uncertain work may
                                remain paused.
                            </p>
                        )}
                        {!allowed(
                            proposal.kind === "decision"
                                ? "approve"
                                : proposal.kind,
                        ) && (
                            <p role="status">
                                This review is no longer actionable. Close it
                                and inspect the latest state.
                            </p>
                        )}
                        <div className="sheet-actions">
                            {(proposal.kind === "decision"
                                ? (["deny", "approve"] as const)
                                : ([proposal.kind] as const)
                            ).map((action) => (
                                <button
                                    key={action}
                                    className={
                                        action === "deny" ? "" : "confirm-btn"
                                    }
                                    disabled={!allowed(action)}
                                    onClick={() => void send(action, Date.now())}
                                >
                                    {sending
                                        ? "Submitting…"
                                        : {
                                              approve: "Approve exact action",
                                              deny: "Deny action",
                                              cancel: "Confirm cancellation",
                                              resume: "Confirm resume",
                                          }[action]}
                                </button>
                            ))}
                        </div>
                    </div>
                </Modal>
            )}
        </div>
    );
}
