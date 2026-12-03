"""Exercise Horizon over a real loopback socket with cached local Ollama."""

import hashlib
import json
import socket
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any

import httpx
import uvicorn

from long_horizon_agent_harness.web.api import create_app


def wait(client: httpx.Client, url: str, field: str, value: str) -> dict[str, Any]:
    until = time.monotonic() + 120
    while time.monotonic() < until:
        response = client.get(url)
        response.raise_for_status()
        data: dict[str, Any] = response.json()
        if data[field] == value and data.get("owner") != "web":
            return data
        if data.get("status") in {"failed", "exhausted", "cancelled"} or data.get(
            "state"
        ) in {"error", "diverged"}:
            raise RuntimeError(
                f"Smoke workflow stopped at {data.get('status') or data.get('state')}"
            )
        time.sleep(0.3)
    raise TimeoutError(f"Smoke workflow did not reach {value}")


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp, socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        origin = f"http://127.0.0.1:{port}"
        app = create_app(Path(tmp), port)
        server = uvicorn.Server(
            uvicorn.Config(
                app,
                proxy_headers=False,
                access_log=False,
                log_level="warning",
                timeout_graceful_shutdown=5,
            )
        )
        worker = threading.Thread(target=server.run, kwargs={"sockets": [sock]})
        worker.start()
        try:
            until = time.monotonic() + 10
            while not server.started and worker.is_alive() and time.monotonic() < until:
                time.sleep(0.02)
            assert server.started
            with httpx.Client(
                base_url=origin,
                trust_env=False,
                timeout=15,
                headers={"Origin": origin, "Sec-Fetch-Site": "same-origin"},
            ) as client:
                grant = (
                    client.post(
                        "/api/v1/session", json={"ticket": app.state.gate.issue()}
                    )
                    .raise_for_status()
                    .json()
                )
                client.headers.update(
                    {
                        "Authorization": "Bearer " + grant["bearer"],
                        "X-Horizon-CSRF": grant["csrf"],
                    }
                )
                health = client.get("/api/v1/health").raise_for_status().json()
                assert health["ollama"] == "available"
                expected = b"ORBIT-7"
                checksum = hashlib.sha256(expected).hexdigest()
                response = client.post(
                    "/api/v1/runs",
                    json={
                        "request_id": str(uuid.uuid4()),
                        "goal": "Use write_file to create proof.txt containing exactly ORBIT-7 with no newline.",
                        "target": {"path": "proof.txt", "sha256": checksum},
                        "subtasks": [],
                        "policy": {
                            "allow": ["write_file"],
                            "require_approval": ["write_file"],
                            "fetch_prefix": [],
                            "delegations": [],
                        },
                        "config": {
                            **client.get("/api/v1/settings")
                            .raise_for_status()
                            .json()["defaults"],
                            "provider": "ollama",
                            "model": "qwen3.8:latest",
                            "max_steps": 8,
                            "max_tokens": 32000,
                            "time_limit_s": 120,
                        },
                    },
                ).raise_for_status()
                run = response.headers["location"]
                client.post(
                    run + "/execute",
                    json={"expected_revision": response.json()["revision"]},
                ).raise_for_status()
                paused = wait(client, run, "phase", "await_approval")
                proposal = (
                    client.get(run + "/approvals").raise_for_status().json()["items"][0]
                )
                assert proposal["decidable"] and proposal["tool"] == "write_file"
                args = proposal["arguments"]
                assert (
                    args["path"] == "proof.txt"
                    and args["text"].encode() == expected
                    and args["expected"] is None
                )
                client.post(
                    run + "/approvals/" + proposal["id"] + "/decision",
                    json={
                        "expected_revision": paused["revision"],
                        "binding": proposal["binding"],
                        "decision": "approve",
                    },
                ).raise_for_status()
                final = wait(client, run, "status", "succeeded")
                artifact = (
                    client.get(run + "/artifacts").raise_for_status().json()["items"][0]
                )
                content = (
                    client.get(run + "/artifacts/" + artifact["id"] + "/download")
                    .raise_for_status()
                    .content
                )
                assert (
                    content == expected
                    and hashlib.sha256(content).hexdigest()
                    == artifact["digest"]
                    == checksum
                )
                budget = client.get(run + "/budget").raise_for_status().json()["budget"]
                attempts = (
                    client.get(run + "/attempts").raise_for_status().json()["items"]
                )
                assert (
                    budget["charged_steps"] == len(attempts)
                    and budget["held_tokens"] == 0
                )
                assert budget["charged_tokens"] == sum(
                    (a["input_tokens"] or 0) + (a["output_tokens"] or 0)
                    for a in attempts
                )
                job = (
                    client.post(
                        run + "/replay", json={"expected_revision": final["revision"]}
                    )
                    .raise_for_status()
                    .json()
                )
                replay = wait(client, "/api/v1/jobs/" + job["job"], "state", "matched")
                assert replay["events"] == final["revision"]
                print(
                    json.dumps(
                        {
                            "model": health["model"],
                            "model_digest": health["digest"],
                            "artifact_sha256": checksum,
                            "bytes": len(content),
                            "status": final["status"],
                            "steps": budget["charged_steps"],
                            "reported_input": budget["reported_input"],
                            "reported_output": budget["reported_output"],
                            "charged_tokens": budget["charged_tokens"],
                            "replayed_events": replay["events"],
                        }
                    )
                )
        finally:
            server.should_exit = True
            worker.join()


if __name__ == "__main__":
    main()
