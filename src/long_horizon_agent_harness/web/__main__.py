"""One local ASGI process. Launcher secrets are written only to its controlling TTY."""

import argparse
import os
import signal
import socket
from pathlib import Path

import uvicorn

from .api import create_app


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--max-runs", type=int, default=500)
    parser.add_argument(
        "--allow-tool", action="append", help="Repeat to narrow the launch tool ceiling"
    )
    parser.add_argument(
        "--ui", type=Path, help="Trusted Horizon static export directory"
    )
    args = parser.parse_args()
    os.umask(0o077)
    allowed = frozenset(args.allow_tool) if args.allow_tool else None
    with socket.socket() as sock, open("/dev/tty", "w", encoding="utf-8") as tty:
        sock.bind(("127.0.0.1", args.port))
        port = sock.getsockname()[1]
        app = create_app(
            args.root, port, allowed=allowed, max_runs=args.max_runs, ui=args.ui
        )

        def issue(*_: object) -> None:
            print(
                f"{app.state.gate.origin}/#ticket={app.state.gate.issue()}",
                file=tty,
                flush=True,
            )

        issue()
        signal.signal(signal.SIGUSR1, issue)
        config = uvicorn.Config(
            app,
            host="127.0.0.1",
            port=port,
            proxy_headers=False,
            access_log=False,
            workers=1,
            limit_concurrency=32,
            timeout_graceful_shutdown=5,
        )
        uvicorn.Server(config).run(sockets=[sock])


if __name__ == "__main__":
    main()
