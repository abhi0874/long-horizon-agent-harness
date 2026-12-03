import type { Wire } from "./model";
export type Decision = "approve" | "deny";
export type Command = Decision | "cancel" | "resume";
export type Proposal = {
    run: Wire["RunView"];
    approval?: Wire["ApprovalView"];
    kind: "decision" | "cancel" | "resume";
};
export function eligible(
    p: Proposal,
    current: Wire["RunView"],
    approvals: Wire["ApprovalView"][],
    command: Command,
    now?: number,
) {
    if (
        p.run.key !== current.key ||
        p.run.revision !== current.revision ||
        current.inspect_only ||
        !current.selectable_actions.some((a) => a === command)
    )
        return false;
    if (command === "cancel" || command === "resume") return p.kind === command;
    const a = p.approval;
    return (
        p.kind === "decision" &&
        !!a &&
        a.decidable &&
        a.status === "pending" &&
        (now === undefined ||
            BigInt(current.budget.deadline_us) > BigInt(now) * 1000n) &&
        current.manifest === a.manifest &&
        approvals.some(
            (row) =>
                row.id === a.id &&
                row.binding === a.binding &&
                row.ordinal === a.ordinal &&
                row.operation_id === a.operation_id &&
                row.decidable &&
                row.status === "pending",
        )
    );
}
export function commandBody(p: Proposal, command: Command) {
    const revision = { expected_revision: p.run.revision };
    if (command === "cancel" || command === "resume") return revision;
    if (p.kind !== "decision" || !p.approval)
        throw new Error("Missing approval binding");
    return { ...revision, binding: p.approval.binding, decision: command };
}
