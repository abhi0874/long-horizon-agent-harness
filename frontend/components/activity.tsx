"use client";
import { useState } from "react";
import {
    AreaChart,
    Area,
    CartesianGrid,
    XAxis,
    YAxis,
    Tooltip,
    ResponsiveContainer,
} from "recharts";
import { Table2, ChartNoAxesCombined } from "lucide-react";
import { utc, type Wire, type Period } from "../lib/model";
export function Activity({
    data,
    period,
    select,
}: {
    data?: Wire["Overview"];
    period: Period;
    select: (p: Period) => void;
}) {
    const [table, setTable] = useState(false);
    const points =
        data?.bins.map((b) => ({
            label: utc(b.start_us, period),
            starts: b.starts,
        })) ?? [];
    return (
        <section className="activity card" id="activity" tabIndex={-1}>
            <div className="cardhead">
                <h2>Execution activity</h2>
                <div className="periods" aria-label="Time window">
                    {(["day", "week", "month"] as const).map((p) => (
                        <button
                            key={p}
                            aria-pressed={period === p}
                            onClick={() => select(p)}
                        >
                            {p}
                        </button>
                    ))}
                </div>
            </div>
            <div className="chartmeta">
                <span className="inkdot" />
                Run starts <span>·</span> UTC
            </div>
            {table ? (
                <div
                    className="datatable"
                    tabIndex={0}
                    role="region"
                    aria-label="Run starts by UTC bucket"
                >
                    <table>
                        <caption>Run starts in UTC</caption>
                        <thead>
                            <tr>
                                <th>Time</th>
                                <th>Starts</th>
                            </tr>
                        </thead>
                        <tbody>
                            {points.map((p) => (
                                <tr key={p.label}>
                                    <td>{p.label}</td>
                                    <td>{p.starts}</td>
                                </tr>
                            ))}
                        </tbody>
                    </table>
                </div>
            ) : (
                <div className="plot">
                    {points.length > 0 ? (
                        <ResponsiveContainer width="100%" height="100%">
                            <AreaChart
                                data={points}
                                margin={{
                                    left: 0,
                                    right: 12,
                                    top: 12,
                                    bottom: 0,
                                }}
                            >
                                <CartesianGrid
                                    stroke="var(--border)"
                                    vertical={false}
                                    strokeDasharray="3 5"
                                />
                                <XAxis
                                    dataKey="label"
                                    tickLine={false}
                                    axisLine={false}
                                    minTickGap={24}
                                    tick={{ fontSize: 11, fill: "var(--muted)" }}
                                />
                                <YAxis
                                    width={25}
                                    allowDecimals={false}
                                    domain={[
                                        0,
                                        (max: number) => Math.max(1, max),
                                    ]}
                                    axisLine={false}
                                    tickLine={false}
                                    tick={{ fontSize: 11, fill: "var(--muted)" }}
                                />
                                <Tooltip
                                    labelFormatter={(s) => s + " UTC"}
                                    isAnimationActive={false}
                                />
                                <Area
                                    name="Run starts"
                                    type="linear"
                                    dataKey="starts"
                                    stroke="var(--focus)"
                                    fill="var(--blue)"
                                    fillOpacity={0.75}
                                    strokeWidth={2.2}
                                    dot={{
                                        r: 2.6,
                                        fill: "var(--focus)",
                                        strokeWidth: 0,
                                    }}
                                    isAnimationActive={false}
                                />
                            </AreaChart>
                        </ResponsiveContainer>
                    ) : (
                        <span>Activity unavailable</span>
                    )}
                </div>
            )}
            <button className="chart-toggle" onClick={() => setTable(!table)}>
                {table ? <ChartNoAxesCombined /> : <Table2 />}
                {table ? "Show chart" : "View data table"}
            </button>
        </section>
    );
}
