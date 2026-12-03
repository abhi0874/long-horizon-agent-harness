"""Native Safari DOM smoke in an isolated, instrumented copy of the static export."""

import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any
from unittest.mock import patch

from control_backend import serve
from starlette.responses import Response

from long_horizon_agent_harness.web.bundle import Bundle


def observe(root: Path) -> None:
    original = Bundle.response

    def response(bundle: Bundle, path: str) -> Response:
        if re.fullmatch(r"/_next/static/qa-[a-z-]+\.js", path):
            (root / path.split("qa-")[-1]).touch()
        return original(bundle, path)

    with patch.object(Bundle, "response", response):
        serve(root, False)


def verify(root: Path) -> None:
    source = Path(__file__).resolve()
    shutil.copytree("out", root / "out")
    with subprocess.Popen(
        [sys.executable, str(source), str(root)],
        cwd=root,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as server:
        assert server.stdin and server.stdout
        port = json.loads(server.stdout.readline())["port"]

        def pipe(message: str) -> Any:
            assert server.stdin and server.stdout
            server.stdin.write(message + "\n")
            server.stdin.flush()
            return json.loads(server.stdout.readline())

        try:
            keys = {
                name: pipe("seed " + kind)
                for name, kind in (
                    ("approval", "approval"),
                    ("cancel", "direct"),
                    ("recovery", "direct"),
                )
            }
        finally:
            server.stdin.close()

    # Reopen the seeded catalog. The server snapshots the QA files at startup.
    index = root / "out/index.html"
    index.write_text(
        index.read_text()
        .replace(
            "</head>",
            "<meta name='horizon-qa' content='" + json.dumps(keys) + "'></head>",
        )
        .replace("</body>", '<script src="/_next/static/safari-qa.js"></script></body>')
    )
    static = root / "out/_next/static"
    shutil.copyfile(source.with_name("safari-flow.mjs"), static / "safari-qa.js")
    for label in [
        "block",
        "kill",
        "passed",
        *(
            "failed-" + x
            for x in (
                "dashboard",
                "approval",
                "inspection",
                "cancel",
                "recovery",
                "settings",
            )
        ),
    ]:
        (static / f"qa-{label}.js").write_text("")
    with subprocess.Popen(
        [sys.executable, str(source), str(root)],
        cwd=root,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as server:
        try:
            assert server.stdin and server.stdout
            port = json.loads(server.stdout.readline())["port"]
            url = f"http://127.0.0.1:{port}/#ticket=" + pipe("ticket")
            # Open a dedicated window through Launch Services without printing the ticket.
            subprocess.run(
                ["/usr/bin/osascript"],
                input='tell application "Safari" to open location "' + url + '"',
                text=True,
                stdout=subprocess.DEVNULL,
                check=True,
            )
            deadline = time.monotonic() + 120
            for action in ("block", "kill", "passed"):
                marker = root / (action + ".js")
                while not marker.exists():
                    failures = list(root.glob("failed-*.js"))
                    if failures:
                        raise AssertionError(failures[0].stem)
                    if time.monotonic() > deadline:
                        raise TimeoutError("Safari awaiting " + action)
                    time.sleep(0.1)
                if action == "block":
                    pipe("block")
                if action == "kill":
                    pipe("kill " + keys["recovery"])
            approved = pipe("inspect " + keys["approval"])
            assert approved["valid"] and approved["approvals"] == ["consumed"]
            assert approved["digest"] == hashlib.sha256(b"OK").hexdigest()
            assert pipe("inspect " + keys["cancel"])["status"] == "cancelled"
            recovered = pipe("inspect " + keys["recovery"])
            assert recovered["valid"] and recovered["steps"] == 3
            print(
                "Native Safari verified dashboard, composer, approval, workspace, artifact, history, replay, cancellation, interrupted recovery, settings and logout."
            )
        finally:
            if server.stdin:
                server.stdin.close()


if __name__ == "__main__":
    if len(sys.argv) > 1:
        observe(Path(sys.argv[1]))
    else:
        with tempfile.TemporaryDirectory() as catalog:
            verify(Path(catalog))
