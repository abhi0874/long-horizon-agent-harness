import type { components } from "./schema";
export type Wire = components["schemas"];
export type Period = "day" | "week" | "month";
export function successRate(success: number, terminal: number) {
    return terminal
        ? new Intl.NumberFormat("en", {
              style: "percent",
              maximumFractionDigits: 1,
          }).format(success / terminal)
        : "—";
}
export function count(n: number | string) {
    return BigInt(n).toLocaleString("en-US");
}
export function utc(us: string, period: Period) {
    return new Intl.DateTimeFormat(
        "en-GB",
        period === "day"
            ? { hour: "2-digit", minute: "2-digit", timeZone: "UTC" }
            : { day: "numeric", month: "short", timeZone: "UTC" },
    ).format(Number(BigInt(us) / 1000n));
}
