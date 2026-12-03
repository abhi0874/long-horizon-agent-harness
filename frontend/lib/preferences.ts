export const sidebarKey = "horizon.sidebar";
export function compactPreference(value: string | null) {
    return value === "compact";
}
export function budgetValue(value: string, ceiling: number) {
    if (!/^\d+$/.test(value)) return null;
    const n = Number(value);
    return Number.isSafeInteger(n) && n > 0 && n <= ceiling ? n : null;
}
