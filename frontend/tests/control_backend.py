"""Private test pipe for creating, stopping and independently inspecting fixture runs."""

import hashlib
import json
import socket
import sys
import threading
from contextlib import ExitStack
from functools import partial
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import uvicorn
from backend import Proof

from long_horizon_agent_harness.ollama import MODEL, MODEL_DIGEST, Ollama
from long_horizon_agent_harness.ownership import Owner
from long_horizon_agent_harness.web.api import create_app
from long_horizon_agent_harness.web.contracts import Create, LocalConfig
from long_horizon_agent_harness.web.store import Catalog


def serve(root: Path, live: bool) -> None:
    release = root / "release"
    root = root / "runs"
    root.mkdir(mode=0o700, exist_ok=True)
    release.touch()
    expected = b"ORBIT-7" if live else b"OK"
    with socket.socket() as sock, ExitStack() as stack:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        if not live:
            stack.enter_context(
                patch(
                    "long_horizon_agent_harness.web.api._local",
                    return_value={"models": [{"name": MODEL, "digest": MODEL_DIGEST}]},
                )
            )
        app = create_app(
            root,
            port,
            ui=Path("out"),
            provider=Ollama if live else partial(Proof, release),
        )
        cat: Catalog = app.state.catalog
        server = uvicorn.Server(
            uvicorn.Config(
                app, access_log=False, proxy_headers=False, log_level="warning"
            )
        )
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]})
        thread.start()
        print(json.dumps({"port": port}), flush=True)
        try:
            with ExitStack() as locks:
                for line in sys.stdin:
                    cmd, *args = line.strip().split()
                    value: object = True
                    if cmd == "ticket":
                        value = app.state.gate.issue()
                    elif cmd == "seed":
                        request = Create.model_validate(
                            {
                                "request_id": str(uuid4()),
                                "goal": "Write proof.txt containing exactly "
                                + expected.decode()
                                + " with no newline.",
                                "target": {
                                    "path": "proof.txt",
                                    "sha256": hashlib.sha256(expected).hexdigest(),
                                },
                                "subtasks": [],
                                "policy": {
                                    "allow": ["write_file"],
                                    "require_approval": ["write_file"]
                                    if args[0] == "approval"
                                    else [],
                                    "fetch_prefix": [],
                                    "delegations": [],
                                },
                                "config": LocalConfig(
                                    max_tokens=48000, time_limit_s=300, timeout_s=120
                                ).model_dump(),
                            }
                        )
                        entry, _ = cat.submit(request)
                        value = entry.key
                    elif cmd == "inspection" and not live:
                        from inspection_fixture import inspection_runs

                        inspection_runs(root)
                        value = {
                            name: cat.identify(name).key
                            for name in ("memory", "report")
                        }
                    elif cmd == "block":
                        release.unlink(missing_ok=True)
                    elif cmd == "kill":
                        child = app.state.workers.workers[args[0]].process
                        child.kill()
                        child.join(5)
                        assert not child.is_alive()
                        release.touch()
                    elif cmd == "lock":
                        locks.enter_context(
                            Owner(root / cat.lookup(args[0]).name).hold()
                        )
                    elif cmd == "unlock":
                        locks.close()
                    elif cmd == "expire":
                        for session in app.state.gate.sessions.values():
                            session.active -= 1801
                    elif cmd == "inspect":
                        with cat.opened(cat.lookup(args[0])) as (repo, workspace):
                            run = repo.run()
                            artifacts = repo.artifacts()
                            value = {
                                "status": run.status,
                                "revision": run.revision,
                                "steps": run.budget.steps,
                                "tokens": run.budget.tokens,
                                "held": run.budget.held,
                                "phase": run.phase,
                                "approvals": [a.status for a in repo.approvals()],
                                "artifacts": len(artifacts),
                                "digest": artifacts[0].digest if artifacts else None,
                                "valid": len(artifacts) == 1
                                and workspace.read(artifacts[0]) == expected,
                            }
                    else:
                        raise ValueError("Unexpected test command")
                    print(json.dumps(value), flush=True)
        finally:
            server.should_exit = True
            thread.join()


if __name__ == "__main__":
    serve(Path(sys.argv[1]), "--live" in sys.argv)
