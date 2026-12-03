// Loaded only into a temporary QA copy of the production bundle by safari.py.
(async () => {
    const { approval, cancel, recovery } = JSON.parse(
        document.querySelector("meta[name=horizon-qa]").content,
    );
    const signal = async (name) => {
        const response = await fetch("/_next/static/qa-" + name + ".js");
        if (!response.ok) throw Error("QA signal unavailable");
    };
    let phase = "dashboard";
    async function wait(read) {
        const deadline = performance.now() + 45000;
        do {
            const result = read();
            if (result) return result;
            await new Promise((r) => setTimeout(r, 100));
        } while (performance.now() < deadline);
        throw Error("UI timeout");
    }
    const visible = (phrase) =>
        wait(() => document.body.innerText.includes(phrase));
    const click = async (label) =>
        (
            await wait(() =>
                [...document.querySelectorAll("button")].find(
                    (b) =>
                        b.offsetWidth &&
                        !b.disabled &&
                        (b.getAttribute("aria-label") || b.innerText.trim()) ===
                            label,
                ),
            )
        ).click();
    function run(key) {
        history.pushState(null, "", "?run=" + key);
        dispatchEvent(new PopStateEvent("popstate"));
    }
    try {
        await visible("Local API connected");
        await click("New run");
        await visible("Task goal");
        phase = "approval";
        run(approval);
        await click("Start execution");
        await click("Review action");
        await click("Approve exact action");
        await wait(() =>
            document.querySelector('.ws-status[data-status="succeeded"]'),
        );
        phase = "inspection";
        await click("Artifact viewer");
        await visible("OK");
        await click("Replay & trace");
        await click("Verify recorded run");
        await visible("matched");
        await click("Run history");
        await visible("Write proof.txt");
        phase = "cancel";
        run(cancel);
        await click("Cancel run");
        await click("Confirm cancellation");
        await wait(() =>
            document.querySelector('.ws-status[data-status="cancelled"]'),
        );
        phase = "recovery";
        await signal("block");
        run(recovery);
        await click("Start execution");
        await visible("generate · reserved");
        await signal("kill");
        await click("Refresh status");
        await click("Review recovery");
        await click("Confirm resume");
        await wait(() =>
            document.querySelector('.ws-status[data-status="succeeded"]'),
        );
        phase = "settings";
        await click("Settings");
        await visible("Authenticated · loopback API v1");
        await click("End local session");
        await visible("Session required");
        await signal("passed");
    } catch {
        await signal("failed-" + phase);
    }
})();
