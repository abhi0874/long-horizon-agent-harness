import type { ComponentProps } from "react";

const buttonClass =
    "inline-flex shrink-0 items-center justify-center gap-2 rounded-md text-sm font-medium " +
    "whitespace-nowrap transition-all outline-none disabled:pointer-events-none disabled:opacity-50 " +
    "[&_svg]:pointer-events-none [&_svg]:shrink-0 [&_svg:not([class*='size-'])]:size-4 " +
    "h-9 px-4 py-2 has-[>svg]:px-3";

export function Button(props: Omit<ComponentProps<"button">, "className">) {
    return <button type="button" className={buttonClass} {...props} />;
}
