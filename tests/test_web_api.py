"""Transport and process-level checks against the real repository, behind synthetic inference."""

import hashlib
import json
import os
import signal
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, cast

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from long_horizon_agent_harness.adapters import HTTPProvider
from long_horizon_agent_harness.config import (
    GEMINI_BASE,
    GEMINI_MODEL,
    GEMINI_MODELS,
    GeminiModel,
    RunConfig,
)
from long_horizon_agent_harness.ownership import Owner
from long_horizon_agent_harness.providers import (
    ProviderRequest,
    ProviderResponse,
    ToolCall,
    Usage,
)
from long_horizon_agent_harness.safety import Credentials
from long_horizon_agent_harness.web.api import create_app
from long_horizon_agent_harness.web.contracts import LocalConfig
from long_horizon_agent_harness.web.store import Catalog
from long_horizon_agent_harness.web.workers import GeminiFactory

GEMINI_CANARY = "synthetic-gemini-" + "web-canary"
BASE = "http://127.0.0.1:8765"
PREFIX = "/api/v1"


class Proof:
    def generate(self, request: ProviderRequest) -> ProviderResponse:
        return ProviderResponse(
            model=request.model,
            tool_calls=(
                ToolCall(
                    name="write_file",
                    arguments={
                        "path": "proof.txt",
                        "text": "ORBIT-7",
                        "expected": None,
                    },
                ),
            ),
            finish_reason="tool_calls",
            usage=Usage(source="fixture", input_tokens=33, output_tokens=11),
        )


class SlowProof(Proof):
    def generate(self, request: ProviderRequest) -> ProviderResponse:
        time.sleep(1.5)
        return super().generate(request)


def submission() -> dict[str, Any]:
    return {
        "request_id": str(uuid.uuid4()),
        "goal": "Write exactly ORBIT-7 into proof.txt with no newline.",
        "target": {
            "path": "proof.txt",
            "sha256": hashlib.sha256(b"ORBIT-7").hexdigest(),
        },
        "subtasks": [],
        "policy": {
            "allow": ["write_file"],
            "require_approval": ["write_file"],
            "fetch_prefix": [],
            "delegations": [],
        },
        "config": {
            **LocalConfig().model_dump(),
            "provider": "ollama",
            "model": "qwen3.8:latest",
            "max_tokens": 32000,
        },
    }


@contextmanager
def operator(
    root: Path,
    provider: type[Proof] = Proof,
    *,
    enable_gemini: bool = False,
    gemini_model: GeminiModel = GEMINI_MODEL,
    gemini_provider: GeminiFactory | None = None,
) -> Iterator[TestClient]:
    app = create_app(
        root,
        8765,
        provider=provider,
        enable_gemini=enable_gemini,
        gemini_model=gemini_model,
        gemini_provider=gemini_provider,
    )
    with TestClient(
        app,
        base_url=BASE,
        client=("127.0.0.1", 1000),
        headers={"origin": BASE, "sec-fetch-site": "same-origin"},
    ) as client:
        key = app.state.gate.issue()
        r = client.post(PREFIX + "/session", json={"ticket": key})
        assert r.status_code == 200, r.text
        assert client.post(PREFIX + "/session", json={"ticket": key}).status_code == 401
        client.headers.update(
            {
                "authorization": "Bearer " + r.json()["bearer"],
                "x-horizon-csrf": r.json()["csrf"],
            }
        )
        yield client


def wait(client: TestClient, url: str, field: str, value: str) -> dict[str, Any]:
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        r = client.get(url)
        assert r.status_code == 200, r.text
        d: dict[str, Any] = r.json()
        if d[field] == value and (
            value != "await_approval" or "approve" in d["selectable_actions"]
        ):
            return d
        time.sleep(0.15)
    pytest.fail("Timed out awaiting " + value)


def test_api_workflow(tmp_path: Path) -> None:
    with operator(tmp_path) as client:
        payload = submission()
        r = client.post(PREFIX + "/runs", json=payload)
        assert r.status_code == 201, r.text
        url = r.headers["location"]
        assert client.post(PREFIX + "/runs", json=payload).status_code == 200
        assert (
            client.post(
                PREFIX + "/runs", json=payload | {"goal": "new goal"}
            ).status_code
            == 409
        )
        request = {"expected_revision": r.json()["revision"]}
        with Owner(tmp_path / payload["request_id"]).hold():
            assert client.post(url + "/execute", json=request).status_code == 409
        assert client.post(url + "/execute", json=request).status_code == 202
        current = wait(client, url, "phase", "await_approval")
        a = client.get(url + "/approvals").json()["items"][0]
        assert (
            a["arguments"]["expected"] is None and a["ordinal"] == 1 and a["decidable"]
        )
        decision = {
            "binding": a["binding"],
            "expected_revision": current["revision"],
            "decision": "approve",
        }
        endpoint = url + "/approvals/" + a["id"] + "/decision"
        assert (
            client.post(endpoint, json=decision | {"binding": "0" * 64}).status_code
            == 409
        )
        assert client.post(endpoint, json=decision).status_code == 202
        final = wait(client, url, "status", "succeeded")
        assert client.post(endpoint, json=decision).status_code == 409
        assert (
            final["budget"]["charged_steps"] == 2
            and final["budget"]["charged_tokens"] == 44
        )
        art = client.get(url + "/artifacts").json()["items"][0]
        response = client.get(url + "/artifacts/" + art["id"] + "/download")
        assert (
            response.content == b"ORBIT-7"
            and "attachment" in response.headers["content-disposition"]
        )
        assert (
            client.get(url + "/artifacts/" + art["id"]).json()["artifact"]["validation"]
            == "digest_verified"
        )
        req = {"expected_revision": final["revision"]}
        trace = client.post(url + "/trace", json=req)
        assert (
            trace.status_code == 200
            and "attachment" in trace.headers["content-disposition"]
        )
        j = client.post(url + "/replay", json=req)
        assert j.status_code == 202, j.text
        assert (
            wait(client, PREFIX + "/jobs/" + j.json()["job"], "state", "matched")[
                "events"
            ]
            == final["revision"]
        )
        events = client.get(url + "/events").json()["items"]
        assert [x["seq"] for x in events] == list(range(1, final["revision"] + 1))
        stream = client.get(url + "/stream?after=0", headers={"Last-Event-ID": "2"})
        assert [
            int(line[4:])
            for line in stream.text.splitlines()
            if line.startswith("id: ")
        ] == list(range(3, final["revision"] + 1))
        assert "event: reset" in client.get(url + "/stream?after=99999").text
        assert client.get(url + "/events/1").json()["event"]["seq"] == 1
        for name in ("tasks", "attempts", "memories", "delegations"):
            assert client.get(url + "/" + name).status_code == 200
        assert client.get(PREFIX + "/overview").json()["charged_tokens"] == 44
        assert (
            client.get(PREFIX + "/runs?q=ORBIT").json()["items"][0]["key"]
            == final["key"]
        )


class RejectOllama(Proof):
    def generate(self, request: ProviderRequest) -> ProviderResponse:
        raise AssertionError("This workflow must use the Gemini wire adapter")


def gemini_fixture(config: RunConfig, creds: Credentials) -> HTTPProvider:
    def respond(r: httpx.Request) -> httpx.Response:
        assert r.url == f"{GEMINI_BASE}/models/{config.model}:generateContent"
        assert r.headers["x-goog-api-key"] == GEMINI_CANARY
        assert GEMINI_CANARY.encode() not in r.content
        request = json.loads(r.content)
        assert request["generationConfig"]["thinkingConfig"] == {
            "thinkingLevel": "MINIMAL"
        }
        assert request["tools"][0]["functionDeclarations"][0]["name"] == "write_file"
        if "Test provider quota" in request["contents"][0]["parts"][0]["text"]:
            return httpx.Response(429)
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "finishReason": "STOP",
                        "content": {
                            "role": "model",
                            "parts": [
                                {
                                    "functionCall": {
                                        "name": "write_file",
                                        "args": {
                                            "path": "proof.txt",
                                            "text": "ORBIT-7",
                                            "expected": None,
                                        },
                                    }
                                }
                            ],
                        },
                    }
                ],
                "usageMetadata": {"promptTokenCount": 33, "candidatesTokenCount": 11},
            },
        )

    class WireFixture(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            return respond(request)

    return HTTPProvider(config, creds, transport=WireFixture(), allow_gemini=True)


@pytest.mark.parametrize("model", GEMINI_MODELS)
def test_gemini_web_opt_in_and_replay(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    model: GeminiModel,
) -> None:
    monkeypatch.setenv("HARNESS_GEMINI_API_KEY", GEMINI_CANARY)
    payload = submission()
    payload["config"].update(provider="gemini", model=model, gemini_consent=True)
    with operator(tmp_path) as client:
        assert client.get(PREFIX + "/capabilities").json()["gemini_model"] is None
        assert client.post(PREFIX + "/runs", json=payload).status_code == 403
        assert not list(tmp_path.glob("*/state.db"))
    with operator(
        tmp_path,
        RejectOllama,
        enable_gemini=True,
        gemini_provider=gemini_fixture,
        gemini_model=model,
    ) as client:
        caps = client.get(PREFIX + "/capabilities")
        assert GEMINI_CANARY not in caps.text
        assert caps.json()["gemini_model"] == model
        assert caps.json()["default_config"]["provider"] == "ollama"
        for changes in (
            {"gemini_consent": None},
            {"gemini_consent": 1},
            {"model": "other"},
            {"fallback_order": "native,compatible"},
        ):
            invalid = payload | {"config": payload["config"] | changes}
            assert client.post(PREFIX + "/runs", json=invalid).status_code == 422
        other = next(v for v in GEMINI_MODELS if v != model)
        forged = payload | {"config": payload["config"] | {"model": other}}
        assert client.post(PREFIX + "/runs", json=forged).status_code == 403
        r = client.post(PREFIX + "/runs", json=payload)
        assert r.status_code == 201, r.text
        assert GEMINI_CANARY not in r.text
        url = r.headers["location"]
        assert (
            client.post(
                url + "/execute", json={"expected_revision": r.json()["revision"]}
            ).status_code
            == 202
        )
        pending = wait(client, url, "phase", "await_approval")
        approval = client.get(url + "/approvals").json()["items"][0]
        decision = {
            "decision": "approve",
            "binding": approval["binding"],
            "expected_revision": pending["revision"],
        }
        assert (
            client.post(
                url + "/approvals/" + approval["id"] + "/decision", json=decision
            ).status_code
            == 202
        )
        final = wait(client, url, "status", "succeeded")
        assert final["budget"]["charged_steps"] == 2
        assert final["budget"]["charged_tokens"] == 44
        assert final["budget"]["held_tokens"] == 0
        assert client.get(url + "/events").text.find(GEMINI_CANARY) == -1
        artifact = client.get(url + "/artifacts").json()["items"][0]
        assert (
            client.get(url + "/artifacts/" + artifact["id"] + "/download").content
            == b"ORBIT-7"
        )
        history = client.get(PREFIX + "/runs?route=gemini").json()["items"]
        assert [r["key"] for r in history] == [final["key"]]
    with operator(tmp_path) as client:
        trace = client.post(
            url + "/trace", json={"expected_revision": final["revision"]}
        )
        assert trace.status_code == 200 and GEMINI_CANARY not in trace.text
        replay = client.post(
            url + "/replay", json={"expected_revision": final["revision"]}
        )
        assert replay.status_code == 202
        assert (
            wait(client, PREFIX + "/jobs/" + replay.json()["job"], "state", "matched")[
                "events"
            ]
            == final["revision"]
        )
        for p in tmp_path.glob("*/state.db*"):
            assert GEMINI_CANARY.encode() not in p.read_bytes()


def test_gemini_quota_failure_stops_and_charges_reservation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("HARNESS_GEMINI_API_KEY", GEMINI_CANARY)
    payload = submission()
    payload["goal"] = "Test provider quota."
    payload["config"].update(provider="gemini", model=GEMINI_MODEL, gemini_consent=True)
    with operator(
        tmp_path, RejectOllama, enable_gemini=True, gemini_provider=gemini_fixture
    ) as client:
        created = client.post(PREFIX + "/runs", json=payload)
        url = created.headers["location"]
        req = {"expected_revision": created.json()["revision"]}
        assert client.post(url + "/execute", json=req).status_code == 202
        run = wait(client, url, "status", "failed")
        assert run["reason"] == "rate_limit"
        assert run["budget"]["charged_steps"] == 1
        assert (
            run["budget"]["charged_tokens"]
            == 8192 + payload["config"]["max_output_tokens"]
        )
        assert run["budget"]["unknown_usage_attempts"] == 1
        assert run["budget"]["held_tokens"] == 0


def test_gemini_switch_does_not_dispatch_an_existing_run(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("HARNESS_GEMINI_API_KEY", GEMINI_CANARY)
    payload = submission()
    payload["config"].update(provider="gemini", model=GEMINI_MODEL, gemini_consent=True)
    with operator(
        tmp_path, RejectOllama, enable_gemini=True, gemini_provider=gemini_fixture
    ) as client:
        created = client.post(PREFIX + "/runs", json=payload)
        assert created.status_code == 201
        url = created.headers["location"]
    with operator(
        tmp_path,
        RejectOllama,
        enable_gemini=True,
        gemini_model="gemini-3.5-flash-lite",
        gemini_provider=gemini_fixture,
    ) as client:
        run = client.get(url).json()
        assert run["config"]["model"] == GEMINI_MODEL
        assert set(run["selectable_actions"]) == {"cancel"}
        assert (
            client.post(
                url + "/execute", json={"expected_revision": run["revision"]}
            ).status_code
            == 409
        )
        assert client.get(url).json()["budget"]["charged_steps"] == 0


def test_gemini_launcher_requires_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("HARNESS_GEMINI_API_KEY", raising=False)
    with pytest.raises(ValueError, match="Gemini requires HARNESS_GEMINI_API_KEY"):
        create_app(tmp_path, 8765, enable_gemini=True)


@pytest.mark.parametrize(
    "name,value",
    [
        ("host", "elsewhere"),
        ("sec-fetch-site", "cross-site"),
        ("origin", "null"),
        ("forwarded", "for=local"),
        ("authorization", "Bearer invalid"),
        ("x-horizon-csrf", "fake"),
    ],
)
def test_security_headers(tmp_path: Path, name: str, value: str) -> None:
    with operator(tmp_path) as client:
        r = client.post(PREFIX + "/runs", json=submission(), headers={name: value})
        assert r.status_code in (401, 403) and not list(tmp_path.glob("*/state.db"))


def test_validation_and_settings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    canary = "synthetic-horizon-private-value"
    monkeypatch.setenv("HARNESS_GEMINI_API_KEY", canary)
    with operator(tmp_path) as client:
        p = submission()
        for field, value in (
            ("goal", canary),
            ("config", {"provider": "gemini"}),
            ("target", {"path": "../outside", "sha256": "0" * 64}),
            (
                "policy",
                {
                    "allow": ["run_shell"],
                    "require_approval": [],
                    "fetch_prefix": [],
                    "delegations": [],
                },
            ),
        ):
            r = client.post(PREFIX + "/runs", json=p | {field: value})
            assert r.status_code in (422, 403) and canary not in r.text
        assert (
            client.post(
                PREFIX + "/runs",
                content=b'{"x":1,"x":2}',
                headers={"content-type": "application/json"},
            ).status_code
            == 422
        )
        assert (
            client.post(
                PREFIX + "/runs",
                content=b" " * 65537,
                headers={"content-type": "application/json"},
            ).status_code
            == 413
        )
        current = client.get(PREFIX + "/settings").json()
        change = {
            "expected_generation": 0,
            "defaults": current["defaults"] | {"max_steps": 42},
        }
        assert client.patch(PREFIX + "/settings", json=change).json()["generation"] == 1
        assert client.patch(PREFIX + "/settings", json=change).status_code == 409
        assert (
            client.get(PREFIX + "/capabilities").json()["default_config"]["max_steps"]
            == 42
        )


def test_api_cancel_inflight(tmp_path: Path) -> None:
    with operator(tmp_path, SlowProof) as client:
        p = submission()
        p["policy"]["require_approval"] = []
        r = client.post(PREFIX + "/runs", json=p)
        url = r.headers["location"]
        assert (
            client.post(url + "/execute", json={"expected_revision": 1}).status_code
            == 202
        )
        intent = wait(client, url, "phase", "intent")
        assert (
            client.post(
                url + "/resume", json={"expected_revision": intent["revision"]}
            ).status_code
            == 409
        )
        assert (
            client.post(
                url + "/cancel", json={"expected_revision": intent["revision"]}
            ).status_code
            == 202
        )
        done = wait(client, url, "status", "cancelled")
        assert (
            done["budget"]["charged_steps"] == 1 and done["budget"]["held_tokens"] == 0
        )
        assert not client.get(url + "/artifacts").json()["items"]
        j = client.post(
            url + "/replay", json={"expected_revision": done["revision"]}
        ).json()
        assert (
            wait(client, PREFIX + "/jobs/" + j["job"], "state", "matched")["events"]
            == done["revision"]
        )


def test_artifact_directory_substitution(tmp_path: Path) -> None:
    root = tmp_path / "runs"
    with operator(root) as client:
        p = submission()
        r = client.post(PREFIX + "/runs", json=p)
        url = r.headers["location"]
        cat = Catalog(root, Credentials())
        try:
            entry = cat.lookup(r.json()["key"])
            run = root / p["request_id"]
            with cat.opened(entry) as (repo, ws):
                original = repo.run().id
                run.rename(tmp_path / "moved")
                run.symlink_to(tmp_path, target_is_directory=True)
                assert repo.run().id == original
                from long_horizon_agent_harness.state import Artifact

                a = Artifact(
                    path="proof.txt",
                    size=7,
                    media_type="text/plain",
                    digest=p["target"]["sha256"],
                )
                outside = tmp_path / "private"
                outside.write_bytes(b"ORBIT-7")
                (tmp_path / "moved" / "blobs" / a.digest).symlink_to(outside)
                with pytest.raises(OSError):
                    ws.read(a)
            assert client.get(url).status_code == 404
        finally:
            cat.close()


def test_killed_worker_requires_explicit_resume(tmp_path: Path) -> None:
    with operator(tmp_path, SlowProof) as client:
        p = submission()
        p["policy"]["require_approval"] = []
        submitted = client.post(PREFIX + "/runs", json=p)
        url = submitted.headers["location"]
        key = submitted.json()["key"]
        assert (
            client.post(url + "/execute", json={"expected_revision": 1}).status_code
            == 202
        )
        intent = wait(client, url, "phase", "intent")
        supervisor = cast(FastAPI, client.app).state.workers
        os.kill(supervisor.workers[key].process.pid, signal.SIGKILL)
        abandoned = wait(client, url, "owner", "unknown")
        assert abandoned["revision"] == intent["revision"]
        assert abandoned["budget"]["held_tokens"] > 0
    # New launcher, new session, same private root. No implicit continuation.
    with operator(tmp_path) as client:
        assert client.get(url).json()["revision"] == abandoned["revision"]
        assert (
            client.post(
                url + "/resume", json={"expected_revision": abandoned["revision"]}
            ).status_code
            == 202
        )
        final = wait(client, url, "status", "succeeded")
        assert final["budget"]["charged_steps"] == 3
        assert (
            final["budget"]["charged_tokens"] == abandoned["budget"]["held_tokens"] + 44
        )
        assert final["budget"]["unknown_usage_attempts"] == 1
        assert len(client.get(url + "/artifacts").json()["items"]) == 1
        job = client.post(
            url + "/replay", json={"expected_revision": final["revision"]}
        )
        assert (
            wait(client, PREFIX + "/jobs/" + job.json()["job"], "state", "matched")[
                "events"
            ]
            == final["revision"]
        )


def test_schema_matches_documented_routes_and_session_controls(tmp_path: Path) -> None:
    with operator(tmp_path) as client:
        schema = client.get(PREFIX + "/openapi.json").json()
        exported = Path(__file__).resolve().parents[1] / "docs" / "openapi-v1.json"
        assert schema == json.loads(exported.read_text())
        paths = {
            "session",
            "health",
            "capabilities",
            "overview",
            "settings",
            "runs",
            "runs/{key}",
            "jobs/{jid}",
        }
        paths.update(
            "runs/{key}/" + p
            for p in [
                "budget",
                "execute",
                "resume",
                "cancel",
                "approvals",
                "approvals/{aid}/decision",
                "tasks",
                "attempts",
                "events",
                "events/{seq}",
                "stream",
                "memories",
                "delegations",
                "artifacts",
                "artifacts/{aid}",
                "artifacts/{aid}/download",
                "trace",
                "replay",
            ]
        )
        assert set(schema["paths"]) == {PREFIX + "/" + p for p in paths}
        for path, endpoints in schema["paths"].items():
            for method, definition in endpoints.items():
                if path.endswith("/session") and method == "post":
                    assert definition["security"] == []
                else:
                    assert set(definition["security"][0]) == {
                        "LauncherCookie",
                        "OperatorBearer",
                    } | ({"CsrfProof"} if method != "get" else set())


def test_session_expiry_logout_and_session_bound_replay(tmp_path: Path) -> None:
    with operator(tmp_path) as client:
        gate = cast(FastAPI, client.app).state.gate
        old_bearer = client.headers["authorization"]
        key = client.cookies[gate.cookie]
        gate.sessions[key].active -= 1801
        assert client.get(PREFIX + "/session").status_code == 401
        grant = client.post(PREFIX + "/session", json={"ticket": gate.issue()})
        client.headers.update(
            {
                "authorization": "Bearer " + grant.json()["bearer"],
                "x-horizon-csrf": grant.json()["csrf"],
            }
        )
        assert (
            client.get(
                PREFIX + "/openapi.json", headers={"authorization": old_bearer}
            ).status_code
            == 401
        )
        assert client.request("DELETE", PREFIX + "/session", json={}).status_code == 204
        assert client.get(PREFIX + "/runs").status_code == 401


def test_denial_and_revision_bound_paging(tmp_path: Path) -> None:
    with operator(tmp_path) as client:
        payload = submission()
        other = client.post(PREFIX + "/runs", json=submission())
        r = client.post(PREFIX + "/runs", json=payload)
        url = r.headers["location"]
        page = client.get(PREFIX + "/runs?limit=1").json()
        assert page["next"] and page["revision"] is None
        tail = client.get(
            PREFIX + "/runs?limit=1", params={"limit": 1, "cursor": page["next"]}
        ).json()
        assert {tail["items"][0]["key"], page["items"][0]["key"]} == {
            r.json()["key"],
            other.json()["key"],
        }
        assert (
            client.get(
                PREFIX + "/runs", params={"limit": 2, "cursor": page["next"]}
            ).status_code
            == 409
        )
        assert (
            client.post(url + "/execute", json={"expected_revision": 1}).status_code
            == 202
        )
        state = wait(client, url, "phase", "await_approval")
        a = client.get(url + "/approvals").json()["items"][0]
        target = url + "/approvals/" + a["id"] + "/decision"
        decision = {
            "expected_revision": state["revision"],
            "decision": "deny",
            "binding": a["binding"],
        }
        denied = client.post(target, json=decision)
        assert (
            denied.status_code == 200
            and not client.get(url + "/artifacts").json()["items"]
        )
        assert (
            client.post(target, json=decision | {"decision": "approve"}).status_code
            == 409
        )
        assert client.get(url + "/approvals").json()["items"][0]["status"] == "denied"


def test_historical_run_is_read_only_but_replays(tmp_path: Path) -> None:
    from test_engine import setup, write

    root = tmp_path / "historical"
    with setup(root, [write("proof.txt")]) as (engine, repo, _script):
        root.chmod(0o700)
        engine.start()
        revision = repo.run().revision
    with operator(tmp_path) as client:
        entry = client.get(PREFIX + "/runs").json()["items"][0]
        assert entry["inspect_only"] and entry["config"] is None
        url = PREFIX + "/runs/" + entry["key"]
        assert (
            client.post(
                url + "/resume", json={"expected_revision": revision}
            ).status_code
            == 409
        )
        job = client.post(url + "/replay", json={"expected_revision": revision}).json()
        assert (
            wait(client, PREFIX + "/jobs/" + job["job"], "state", "matched")["events"]
            == revision
        )


def test_stream_capacity_and_cli_commits(tmp_path: Path) -> None:
    from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor
    from concurrent.futures import wait as wait_futures

    from long_horizon_agent_harness.command_service import opened, operator_stop

    with operator(tmp_path) as client, ThreadPoolExecutor(max_workers=3) as threads:
        payload = submission()
        run = client.post(PREFIX + "/runs", json=payload)
        url = run.headers["location"]
        futures = [
            threads.submit(client.get, url + "/stream?after=1") for _ in range(3)
        ]
        try:
            finished, _ = wait_futures(futures, timeout=6, return_when=FIRST_COMPLETED)
            assert len(finished) == 1
            rejected = next(iter(finished)).result()
            assert rejected.status_code == 429 and "retry-after" in rejected.headers
        finally:
            with opened(
                tmp_path / payload["request_id"], Credentials(), writer=True
            ) as repo:
                operator_stop(repo, "cancel")
        successes = [f.result(timeout=5) for f in futures if f not in finished]
        assert all(
            r.status_code == 200 and r.text.count("id: 2\n") == 1 for r in successes
        )
        assert client.get(url + "/stream?after=2").text == ""


def test_scoped_blob_download_revalidates_after_manifest_lookup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from long_horizon_agent_harness.state import Artifact
    from long_horizon_agent_harness.workspace import Workspace

    with operator(tmp_path) as client:
        p = submission()
        p["policy"]["require_approval"] = []
        r = client.post(PREFIX + "/runs", json=p)
        other = client.post(PREFIX + "/runs", json=submission()).headers["location"]
        url = r.headers["location"]
        assert (
            client.post(url + "/execute", json={"expected_revision": 1}).status_code
            == 202
        )
        wait(client, url, "status", "succeeded")
        artifact = client.get(url + "/artifacts").json()["items"][0]
        assert (
            client.get(other + "/artifacts/" + artifact["id"] + "/download").status_code
            == 404
        )
        assert (
            client.get(url + "/artifacts/%2E%2E%2Fprivate/download").status_code == 404
        )
        blob = tmp_path / p["request_id"] / "blobs" / artifact["digest"]
        original = Workspace.read
        outside = tmp_path / "outside.txt"
        outside.write_text("synthetic-private-file")

        def swapped(work: Workspace, item: Artifact) -> bytes:
            blob.rename(blob.with_suffix(".saved"))
            blob.symlink_to(outside)
            return original(work, item)

        monkeypatch.setattr(Workspace, "read", swapped)
        response = client.get(url + "/artifacts/" + artifact["id"] + "/download")
        assert (
            response.status_code == 409 and outside.read_bytes() not in response.content
        )


def test_delegation_json_and_external_routes(tmp_path: Path) -> None:
    with operator(tmp_path) as client:
        p = submission()
        p["policy"]["allow"].append("read_file")
        p["policy"]["delegations"] = [
            {
                "name": "reader",
                "objective": "Read an assigned document",
                "permitted_tools": ["read_file"],
                "context_inputs": ["Selected input"],
                "max_steps": 2,
                "max_tokens": 1024,
            }
        ]
        r = client.post(PREFIX + "/runs", json=p)
        assert r.status_code == 201
        child = client.get(r.headers["location"] + "/delegations").json()["items"][0]
        assert (
            child["permitted_tools"] == ["read_file"] and child["state"] == "configured"
        )
        for cfg in (
            {"provider": "ollama", "endpoint": "https://example.invalid"},
            {"provider": "gemini"},
            {"model": "other"},
        ):
            assert (
                client.post(PREFIX + "/runs", json=p | {"config": cfg}).status_code
                == 422
            )


def test_publish_never_overwrites_competing_empty_directory(tmp_path: Path) -> None:
    from long_horizon_agent_harness.ownership import Conflict
    from long_horizon_agent_harness.web.store import publish_directory

    (tmp_path / "staging").mkdir()
    (tmp_path / "existing").mkdir()
    original = (tmp_path / "existing").stat().st_ino
    fd = os.open(tmp_path, os.O_DIRECTORY)
    try:
        with pytest.raises(Conflict):
            publish_directory(fd, "staging", "existing")
    finally:
        os.close(fd)
    assert (tmp_path / "existing").stat().st_ino == original and (
        tmp_path / "staging"
    ).exists()


def test_html_artifact_and_historical_secret_boundaries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from test_engine import setup, write

    canary = "private-synthetic-" + "stored-value"
    content = "<h1>Untrusted example</h1>\n" + canary
    root = tmp_path / "imported"
    with setup(root, [write("proof.txt", content)]) as (engine, repo, _script):
        root.chmod(0o700)
        engine.start()
        revision = repo.run().revision
    monkeypatch.setenv("HARNESS_GEMINI_API_KEY", canary)
    with operator(tmp_path) as client:
        run = client.get(PREFIX + "/runs").json()["items"][0]
        url = PREFIX + "/runs/" + run["key"]
        artifact = client.get(url + "/artifacts").json()["items"][0]
        for suffix in ("", "/download"):
            r = client.get(url + "/artifacts/" + artifact["id"] + suffix)
            assert r.status_code == 403 and canary not in r.text
        r = client.post(url + "/trace", json={"expected_revision": revision})
        assert (
            r.status_code == 200
            and canary not in r.text
            and "<h1>Untrusted example</h1>" not in r.text
        )
        assert "attachment" in r.headers["content-disposition"]
        assert "sandbox" in r.headers["content-security-policy"]
        for suffix in ("/attempts", "/events", "/tasks"):
            assert canary not in client.get(url + suffix).text


def test_workspace_call_metadata_excludes_private_inputs() -> None:
    from long_horizon_agent_harness.web.views import call_fields

    args = {
        "path": "proof.txt",
        "text": "private-input",
        "frozen_request": "private-input",
    }
    assert call_fields({"spec": {"arguments": args}}) == {
        "arguments": {"path": "proof.txt"}
    }
    args["path"] = "/private/input"
    assert call_fields({"spec": {"arguments": args}}) == {"arguments": {}}
    assert call_fields(
        {
            "result": {
                "next_provider": "native",
                "response": {"content": "private-output", "finish_reason": "stop"},
            }
        }
    ) == {"result": {"finish_reason": "stop", "next_provider": "native"}}


def test_expired_decision_cannot_deny_pending_attempt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from long_horizon_agent_harness.web import views

    with operator(tmp_path) as client:
        created = client.post(PREFIX + "/runs", json=submission())
        url = created.headers["location"]
        assert (
            client.post(url + "/execute", json={"expected_revision": 1}).status_code
            == 202
        )
        run = wait(client, url, "phase", "await_approval")
        a = client.get(url + "/approvals").json()["items"][0]
        assert a["decidable"]
        monkeypatch.setattr(views, "wall_us", lambda: int(run["budget"]["deadline_us"]))
        expired = client.get(url + "/approvals").json()["items"][0]
        assert expired["status"] == "pending" and not expired["decidable"]
        response = client.post(
            url + "/approvals/" + a["id"] + "/decision",
            json={
                "decision": "deny",
                "expected_revision": run["revision"],
                "binding": a["binding"],
            },
        )
        assert response.status_code == 409
        assert client.get(url).json()["revision"] == run["revision"]
        assert client.get(url + "/artifacts").json()["items"] == []


def test_memory_citation_matches_recorded_fetch(tmp_path: Path) -> None:
    from test_memory import URL, Driver, engine, opened

    root = tmp_path / "memory"
    root.mkdir(mode=0o700)
    with opened(root) as (repo, blobs):
        engine(repo, blobs, Driver(repo)).start()
        receipt = repo.memories()[0].source.anchors
    with operator(tmp_path) as client:
        key = client.get(PREFIX + "/runs").json()["items"][0]["key"]
        item = client.get(f"{PREFIX}/runs/{key}/memories").json()["items"][0]
        assert item["citations"] == [URL]
        assert item["retrieved_at"] == "2026-01-01T00:00:00Z"
        assert item["source_hash"] == receipt["source_hash"]
        assert item["trust"] == "untrusted"
