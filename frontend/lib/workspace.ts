import type { Wire } from "./model";
export type JournalEvent = Wire["Event"];
export function terminal(s: Wire["RunView"]["status"]) {
    return ["succeeded", "failed", "cancelled", "exhausted"].includes(s);
}
export function remaining(
    limit: number | string,
    charged: number | string,
    held: number | string = 0,
) {
    const available = BigInt(limit) - BigInt(charged) - BigInt(held);
    return (available > 0n ? available : 0n).toString();
}
export function validEvent(v: unknown, key: string): v is JournalEvent {
    if (!v || typeof v !== "object") return false;
    const e = v as Record<string, unknown>;
    return (
        e.run === key &&
        Number.isSafeInteger(e.seq) &&
        Number(e.seq) > 0 &&
        typeof e.at_us === "string" &&
        /^\d{1,16}$/.test(e.at_us) &&
        ["kind", "summary", "group"].every((k) => typeof e[k] === "string") &&
        ["task", "attempt"].every(
            (k) => e[k] === null || typeof e[k] === "string",
        ) &&
        typeof e.truncated === "boolean"
    );
}
export class StreamReset extends Error {}
export function commits(
    rows: JournalEvent[],
    incoming: JournalEvent[],
    key: string,
    after: number,
) {
    const additions = [];
    for (const e of incoming) {
        if (!validEvent(e, key)) throw new StreamReset();
        if (e.seq <= after) continue;
        if (e.seq !== after + 1) throw new StreamReset();
        additions.push(e);
        after = e.seq;
    }
    return [...rows, ...additions].slice(-100);
}
// The API emits one bounded JSON data line per committed journal row.
export class Frames {
    private pending = "";
    private readonly key: string;
    constructor(key: string) {
        this.key = key;
    }
    push(chunk: string) {
        this.pending += chunk;
        const parts = this.pending.split(/\r?\n\r?\n/);
        this.pending = parts.pop()!;
        if (this.pending.length > 8192) throw new StreamReset();
        const out: JournalEvent[] = [];
        for (const part of parts) {
            if (part.length > 8192) throw new StreamReset();
            const fields = part
                .split(/\r?\n/)
                .filter((s) => s && !s.startsWith(":"));
            if (!fields.length) continue;
            const field = (name: string) =>
                fields
                    .filter((line) => line.startsWith(name + ":"))
                    .map((line) => line.slice(name.length + 1).trimStart());
            const [kind] = field("event"),
                ids = field("id"),
                data = field("data");
            if (
                kind !== "commit" ||
                fields.length !== 3 ||
                ids.length !== 1 ||
                data.length !== 1
            )
                throw new StreamReset();
            let e: unknown;
            try {
                e = JSON.parse(data[0]);
            } catch {
                throw new StreamReset();
            }
            if (!validEvent(e, this.key) || String(e.seq) !== ids[0])
                throw new StreamReset();
            out.push(e);
        }
        return out;
    }
}
