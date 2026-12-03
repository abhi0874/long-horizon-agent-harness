import { chromium, firefox, webkit } from "playwright-core";
export const browserName = process.env.HORIZON_TEST_BROWSER || "chromium";
export const captureScreenshots =
    browserName === "chromium" &&
    process.env.HORIZON_CAPTURE_SCREENSHOTS === "1";

export function launchBrowser() {
    const type = { chromium, firefox, webkit }[browserName];
    if (!type) throw new Error("Unsupported test browser");
    return type.launch(
        browserName === "chromium"
            ? { executablePath: process.env.CHROME_BIN }
            : {},
    );
}

// Check the activation area, including the associated label of native checkboxes.
export async function checkTargets(page) {
    const small = await page.evaluate(() => {
        const root = document.querySelector("dialog[open]") ?? document;
        return Array.from(
            root.querySelectorAll(
                "button,input:not([type=hidden]),select,textarea,summary,a[href]",
            ),
        )
            .filter(
                (el) =>
                    el.checkVisibility({ visibilityProperty: true }) &&
                    !el.closest("details:not([open]) > :not(summary)"),
            )
            .map((el) => {
                const target =
                    el.matches("input[type=checkbox]") && el.labels?.length
                        ? el.labels[0]
                        : el;
                const { width, height } = target.getBoundingClientRect();
                return {
                    control: (
                        el.getAttribute("aria-label") ??
                        el.textContent ??
                        el.tagName
                    )
                        .trim()
                        .slice(0, 40),
                    width,
                    height,
                };
            })
            .filter(({ width, height }) => width < 44 || height < 44);
    });
    if (small.length)
        throw new Error(
            "Targets below 44 CSS pixels: " + JSON.stringify(small),
        );
}
