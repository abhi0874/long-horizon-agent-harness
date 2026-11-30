"""Cross-boundary faults in local synthetic runs. No provider network access."""

import errno
import json
import os
import signal
import sqlite3
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import pytest
from test_delegation import FETCH, GO, JOB, SUMMARY, session
from test_engine import CREDS, SECRET, setup, write
from test_memory import offline
from test_repository import START, create, operation, start

from long_horizon_agent_harness.config import RunConfig
from long_horizon_agent_harness.memory import SUMMARY_POLICY
from long_horizon_agent_harness.ollama import MODEL, NativeOllama, Ollama
from long_horizon_agent_harness.providers import (
    ErrorKind,
    ProviderError,
    ProviderRequest,
    ProviderResponse,
    Usage,
)
from long_horizon_agent_harness.repository import Repository
from long_horizon_agent_harness.state import Artifact, Outcome, RunStatus, canonical


@pytest.mark.parametrize(
    "boundary",
    [
        "switch_committed",
        "switch_over_allocation",
        "alternate_inflight",
        "return_in_transaction",
    ],
)
def test_kill_delegated_compaction_fallback(tmp_path: Path, boundary: str) -> None:
    cfg = RunConfig(
        provider="ollama",
        model=MODEL,
        fallback_order="native,compatible",
        compaction_percent=1,
        max_output_tokens=256,
        max_tokens=100000,
    )

    def model(req: ProviderRequest) -> ProviderResponse:
        assert SECRET not in req.model_dump_json()
        if req.messages[0].content == SUMMARY_POLICY:
            assert (
                not req.tools and "parent-only assignment" not in req.model_dump_json()
            )
            source = json.loads(req.messages[-1].content)["untrusted_source"]
            return ProviderResponse(
                model=MODEL,
                finish_reason="stop",
                content=canonical({"labels": ["evidence" for _ in source["excerpts"]]}),
                usage=Usage(source="fixture", input_tokens=3, output_tokens=2),
            )
        return (
            SUMMARY if {t.name for t in req.tools} == {"fetch_url"} else write()
        ).model_copy(update={"model": MODEL})

    child = os.fork()
    if child == 0:
        try:
            job = (
                JOB.model_copy(update={"max_tokens": 16000})
                if boundary == "switch_over_allocation"
                else JOB
            )
            with session(tmp_path, [], config=cfg, jobs=(job,)) as (repo, engine, _):
                sequence = iter([GO, FETCH, FETCH])

                def native(req: ProviderRequest) -> ProviderResponse:
                    if req.messages[0].content == SUMMARY_POLICY:
                        raise ProviderError(ErrorKind.TIMEOUT)
                    return next(sequence).model_copy(update={"model": MODEL})

                def alternate(req: ProviderRequest) -> ProviderResponse:
                    if (
                        boundary == "alternate_inflight"
                        and req.messages[0].content == SUMMARY_POLICY
                    ):
                        os.kill(os.getpid(), signal.SIGKILL)
                    return model(req)

                def committed() -> None:
                    if (
                        boundary in {"switch_committed", "switch_over_allocation"}
                        and (attempts := repo.attempts())
                        and (attempts[-1].result or {}).get("next_provider")
                    ):
                        os.kill(os.getpid(), signal.SIGKILL)

                event = repo._event

                def in_tx(kind: str, payload: object, before: str, now: int) -> None:
                    event(kind, payload, before, now)
                    if (
                        boundary == "return_in_transaction"
                        and kind == "settled"
                        and repo.transfers()[-1]["event"] == "returned"
                    ):
                        os.kill(os.getpid(), signal.SIGKILL)

                with (
                    patch.object(NativeOllama, "generate", side_effect=native),
                    patch.object(Ollama, "generate", side_effect=alternate),
                    patch.object(repo, "committed", committed),
                    patch.object(repo, "_event", in_tx),
                    patch("socket.socket", side_effect=AssertionError),
                ):
                    engine.start()
        finally:
            os._exit(2)
    assert os.waitstatus_to_exitcode(os.waitpid(child, 0)[1]) == -signal.SIGKILL
    with session(tmp_path, [], fresh=False) as (repo, engine, _):
        repo.verify_checkpoint()
        before = repo.run()
        assert len(repo.transfers()) == 1 and len(repo.memories()) == int(
            boundary == "return_in_transaction"
        )
        with (
            patch.object(
                NativeOllama, "generate", side_effect=AssertionError
            ) as primary,
            patch.object(Ollama, "generate", side_effect=model) as alternate,
            patch("socket.socket", side_effect=AssertionError),
        ):
            run = engine.resume()
            assert not primary.called
            if boundary == "switch_committed":
                assert run.status == RunStatus.SUCCEEDED and len(repo.memories()) == 1
                assert repo.memories()[0].trust == "untrusted"
                assert (
                    len(repo.transfers()) == 2
                    and repo.transfers()[-1]["trust"] == "untrusted"
                )
                assert engine.registry.workspace.read(repo.artifacts()[0]) == b"OK"
            else:
                assert run.status == RunStatus.PAUSED and not alternate.called
                assert not repo.artifacts() and len(repo.transfers()) == 1
                assert run.budget.tokens == before.budget.tokens + before.budget.held
                if boundary == "switch_over_allocation":
                    assert run.reason == "delegated allocation exhausted"
                    assert run.budget == before.budget and not repo.memories()
                else:
                    assert before.budget.held > 0
            assert engine.resume() == run
        attempts = repo.attempts()
        assert len(attempts) == run.budget.steps and run.budget.held == 0
        assert before.budget.deadline_us == run.budget.deadline_us
        assert run.budget.tokens == sum(
            a.reserved
            if a.input_tokens is None
            else a.input_tokens + (a.output_tokens or 0)
            for a in attempts
        )
        assert SECRET not in canonical(repo.journal())
        assert offline(tmp_path, engine.registry.workspace) == run.revision


@pytest.mark.parametrize("stage", ["admission", "settlement"])
def test_sqlite_writer_contention_preserves_grant_and_budget(
    tmp_path: Path, stage: str
) -> None:
    path = tmp_path / "run.db"
    with (
        closing(Repository(path, CREDS)) as repo,
        closing(sqlite3.connect(path)) as rival,
    ):
        create(repo)
        start(repo)
        spec = operation(repo, approval=True)
        grant = repo.request_approval(2, spec, now=START)
        repo.decide(3, grant, grant=True, now=START)
        repo._db.execute("PRAGMA busy_timeout=0")
        attempt = (
            repo.reserve(4, spec, tokens=120, now=START)
            if stage == "settlement"
            else None
        )
        state, events = repo.state_hash(), repo.journal()
        rival.execute("BEGIN IMMEDIATE")
        with pytest.raises(sqlite3.OperationalError, match="locked"):
            if attempt:
                repo.settle(
                    5,
                    attempt.id,
                    Outcome.FAILED,
                    fields={"error": "timeout"},
                    now=START,
                )
            else:
                repo.reserve(4, spec, tokens=120, now=START)
        assert repo.state_hash() == state and repo.journal() == events
        rival.rollback()
        if attempt is None:
            assert repo.approvals()[0].status == "granted"
            attempt = repo.reserve(4, spec, tokens=120, now=START)
        assert attempt and repo.approvals()[0].attempt_id == attempt.id
        for _ in range(2):
            repo.settle(
                5, attempt.id, Outcome.FAILED, fields={"error": "timeout"}, now=START
            )
        assert (
            repo.run().budget.tokens == 120
            and repo.run().budget.steps == 1
            and not repo.run().budget.held
        )
        repo.verify_checkpoint()


@pytest.mark.parametrize(
    "stage", ["blob_sync", "receipt_sync", "verify", "final_verify"]
)
def test_publication_io_error_replays(tmp_path: Path, stage: str) -> None:
    root = tmp_path / "run"
    with setup(root, [write()]) as (engine, repo, _):
        ws = engine.registry.workspace
        fsync = os.fsync
        read = ws.read
        syncs = 0

        def disk_sync(fd: int) -> None:
            nonlocal syncs
            syncs += 1
            if (stage, syncs) in {("blob_sync", 1), ("receipt_sync", 3)}:
                raise OSError(errno.ENOSPC, SECRET)
            fsync(fd)

        def verify(artifact: Artifact) -> bytes:
            if stage in {"verify", "final_verify"} and list(
                (root / "blobs").glob(".receipt-*")
            ):
                # receipt.confirm reads once before its directory sync (fourth fsync).
                if syncs >= 4 and bool(repo.artifacts()) == (stage == "final_verify"):
                    raise OSError(errno.EIO, SECRET)
            return read(artifact)

        with (
            patch("os.fsync", side_effect=disk_sync),
            patch.object(ws, "read", side_effect=verify),
        ):
            run = engine.start()
        assert run.status == (
            RunStatus.FAILED if stage == "final_verify" else RunStatus.PAUSED
        )
        assert (
            len(repo.artifacts()) == int(stage == "final_verify")
            and run.budget.steps == 2
            and run.budget.tokens == 7
        )
        assert not list((root / "blobs").glob(".pending-*"))
        assert SECRET not in canonical(repo.journal())
        assert engine.resume() == run
        assert offline(root, ws) == run.revision
