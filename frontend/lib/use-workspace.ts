"use client";
import { useCallback, useEffect, useState } from "react";
import {
    eventHistory,
    getRun,
    health,
    openStream,
    runRows,
    SessionExpired,
} from "./client";
import { commits, Frames, StreamReset, terminal } from "./workspace";
import type { JournalEvent } from "./workspace";
import type { Wire } from "./model";

async function snapshot(key: string, signal: AbortSignal) {
    const [run, tasks, attempts, approvals, children] = await Promise.all([
        getRun(key, signal),
        runRows(key, "tasks", signal),
        runRows(key, "attempts", signal),
        runRows(key, "approvals", signal),
        runRows(key, "delegations", signal),
    ]);
    if (
        [tasks, attempts, approvals, children].some(
            (p) => p.revision !== run.revision,
        )
    )
        throw new Error("Snapshot changed");
    return {
        run,
        tasks: tasks.items,
        attempts: attempts.items,
        approvals: approvals.items,
        children: children.items,
    };
}
export function useWorkspace(key: string, expired: (e: unknown) => void) {
    const [data, setData] = useState<Awaited<ReturnType<typeof snapshot>>>(),
        [rows, setRows] = useState<JournalEvent[]>([]),
        [probe, setProbe] = useState<Wire["HealthView"]>(),
        [connection, setConnection] = useState("Connecting"),
        [generation, bump] = useState(0);
    const refresh = useCallback(() => {
        setProbe(undefined);
        setConnection("Connecting");
        bump((v) => v + 1);
    }, []);
    useEffect(() => {
        const stop = new AbortController(),
            signal = stop.signal;
        let retry: ReturnType<typeof setTimeout>,
            backoff = 300,
            after = 0,
            list: JournalEvent[] = [],
            initialized = false;
        function unauthorized(e: unknown) {
            if (e instanceof SessionExpired && !signal.aborted) {
                stop.abort();
                expired(e);
                return true;
            }
            return false;
        }
        void health(signal)
            .then((h) => {
                if (!signal.aborted) setProbe(h);
            })
            .catch((e) => {
                if (!unauthorized(e) && !signal.aborted) setProbe(undefined);
            });
        async function follow() {
            const stream = new AbortController(),
                both = AbortSignal.any([signal, stream.signal]);
            let idle: ReturnType<typeof setTimeout> | undefined;
            const watch = () => {
                clearTimeout(idle);
                idle = setTimeout(() => stream.abort(), 35000);
            };
            try {
                const current = await snapshot(key, signal);
                if (
                    !initialized ||
                    after > current.run.revision ||
                    current.run.revision - after > 1024
                ) {
                    const base = Math.max(0, current.run.revision - 100);
                    const page = await eventHistory(key, base, 100, signal);
                    if (page.revision !== current.run.revision)
                        throw new StreamReset();
                    list = commits([], page.items, key, base);
                    after = list.at(-1)?.seq ?? base;
                    if (after !== current.run.revision) throw new StreamReset();
                    initialized = true;
                }
                signal.throwIfAborted();
                setRows(list);
                setData(current);
                if (
                    terminal(current.run.status) &&
                    after === current.run.revision
                ) {
                    setConnection("Journal complete");
                    return;
                }
                setConnection("Opening stream");
                watch();
                const response = await openStream(key, after, both);
                if (
                    !response.body ||
                    !response.headers
                        .get("content-type")
                        ?.startsWith("text/event-stream")
                )
                    throw new StreamReset();
                const reader = response.body
                    .pipeThrough(new TextDecoderStream())
                    .getReader();
                const frames = new Frames(key);
                setConnection("Live");
                for (;;) {
                    watch();
                    const { done, value } = await reader.read();
                    if (done) break;
                    const batch = frames.push(value);
                    if (!batch.length) {
                        // Ownership and approval eligibility can change without a journal revision.
                        if (value.includes(": heartbeat")) {
                            const next = await snapshot(key, signal);
                            signal.throwIfAborted();
                            setData(next);
                        }
                        continue;
                    }
                    list = commits(list, batch, key, after);
                    after = list.at(-1)?.seq ?? after;
                    signal.throwIfAborted();
                    setRows(list);
                    const next = await snapshot(key, signal);
                    signal.throwIfAborted();
                    setData(next);
                    backoff = 300;
                    if (
                        terminal(next.run.status) &&
                        next.run.revision === after
                    ) {
                        setConnection("Journal complete");
                        return;
                    }
                }
            } catch (e) {
                if (unauthorized(e)) return;
                if (e instanceof StreamReset) initialized = false;
            } finally {
                clearTimeout(idle);
                stream.abort();
            }
            if (signal.aborted) return;
            setConnection("Reconnecting");
            retry = setTimeout(() => void follow(), backoff);
            backoff = Math.min(backoff * 2, 5000);
        }
        void follow();
        window.addEventListener("focus", refresh);
        return () => {
            stop.abort();
            clearTimeout(retry);
            window.removeEventListener("focus", refresh);
        };
    }, [key, generation, expired, refresh]);
    return { data, rows, probe, connection, refresh };
}
