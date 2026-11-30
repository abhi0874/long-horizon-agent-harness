import hashlib
import os
import signal
from collections.abc import Iterator, Sequence
from contextlib import closing, contextmanager
from pathlib import Path
from unittest.mock import patch

import pytest
from test_engine import CREDS, NOW, SECRET, Script, call, say, task, write
from test_memory import CORPUS, URL, offline

from long_horizon_agent_harness.config import RunConfig
from long_horizon_agent_harness.engine import Clock, Engine
from long_horizon_agent_harness.ollama import MODEL_DIGEST
from long_horizon_agent_harness.providers import ErrorKind, ProviderResponse
from long_horizon_agent_harness.repository import Repository
from long_horizon_agent_harness.research import Research
from long_horizon_agent_harness.state import Delegation, Metadata, RunStatus, canonical
from long_horizon_agent_harness.tools import Registry
from long_horizon_agent_harness.workspace import Workspace

HASH = hashlib.sha256(b"pending").hexdigest()
GO = call("delegate", {"name": "inspect"})
FETCH = call("fetch_url", {"url": URL})
SUMMARY = say('{"summary":"BLUE","artifacts":{}}')
JOB = Delegation(
    name="inspect",
    objective="Return the station",
    context_inputs=("shared synthetic input",),
    urls=(URL,),
    permitted_tools=("fetch_url",),
    max_steps=12,
    max_tokens=60000,
)


@contextmanager
def session(
    root: Path,
    outputs: Sequence[ProviderResponse | ErrorKind],
    *,
    jobs: tuple[Delegation, ...] = (JOB,),
    approve: bool = False,
    compact: bool = False,
    retries: int = 1,
    fresh: bool = True,
    config: RunConfig | None = None,
) -> Iterator[tuple[Repository, Engine, Script]]:
    if fresh:
        (root / "blobs").mkdir(mode=0o700)
    with (
        closing(Repository(root / "state.db", CREDS)) as repo,
        closing(Workspace(root / "blobs")) as ws,
    ):
        if fresh:
            repo.create(
                "run",
                "parent-only assignment " + SECRET,
                task("main", "proof.txt"),
                config
                or RunConfig(
                    max_tokens=100000,
                    max_retries=retries,
                    max_output_tokens=256,
                    compaction_percent=1 if compact else None,
                ),
                Metadata(
                    model_digest=MODEL_DIGEST
                    if config and config.fallback_order
                    else None,
                    allowed_tools=("write_file", "fetch_url", "read_file"),
                    fetch_scope=(URL,),
                    approval_tools=("fetch_url",) if approve else (),
                    delegations=jobs,
                ),
                now=NOW,
            )
        driver = Script(repo, outputs)
        engine = Engine(
            repo,
            Registry(
                repo,
                ws,
                CREDS,
                frozenset(repo.run().metadata.allowed_tools),
                research=Research(CREDS, (URL,), corpus=CORPUS),
                wall_us=lambda: NOW,
            ),
            driver,
            clock=Clock(lambda: NOW, lambda: 0),
        )
        yield repo, engine, driver


def test_sequential_context_and_approval(tmp_path: Path) -> None:
    other = JOB.model_copy(
        update={
            "name": "review",
            "context_inputs": ("second private input",),
            "permitted_tools": (),
        }
    )
    with session(
        tmp_path,
        [GO, FETCH, SUMMARY, call("delegate", {"name": "review"}), SUMMARY, write()],
        jobs=(JOB, other),
        approve=True,
    ) as (repo, engine, script):
        assert engine.start().status == RunStatus.PAUSED
        assert len(repo.attempts()) == 2
        run = engine.decide(repo.approvals()[0].id, True)
        assert run.status == RunStatus.SUCCEEDED and run.budget.steps == 8
        assert run.budget.tokens == 42 and repo.approvals()[0].status == "consumed"
        reqs = [x.expected for x in script.script]
        for i in (1, 2, 4):
            assert "parent-only assignment" not in reqs[i].model_dump_json()
            assert "delegate" not in {d.name for d in reqs[i].tools}
        assert {d.name for d in reqs[1].tools} == {"fetch_url"} and not reqs[4].tools
        assert "Heartbeat nominal" in reqs[2].messages[-1].content
        for i in (3, 4, 5):
            assert "Heartbeat nominal" not in reqs[i].messages[-1].content
            assert "shared synthetic input" not in reqs[i].messages[-1].content
        assert [t["event"] for t in repo.transfers()] == ["delegated", "returned"] * 2
        assert "untrusted" in reqs[3].messages[-1].content
        assert offline(tmp_path, engine.registry.workspace) == run.revision
        assert SECRET not in canonical(repo.journal())


@pytest.mark.parametrize(
    "bad",
    [
        write(),
        call("read_file", {"path": "other.txt"}),
        call("fetch_url", {"url": "https://example.org/other"}),
        GO,
        say('{"action":"complete"}'),
        say('{"summary":"ok","artifacts":{"other":"' + HASH + '"}}'),
        say('{"summary":"' + SECRET + '","artifacts":{}}'),
        say(
            '{"summary":"'
            + "".join(f"\\u{ord(c):04x}" for c in SECRET)
            + '","artifacts":{}}'
        ),
        ErrorKind.AUTHENTICATION,
    ],
)
def test_child_cannot_expand_scope_or_fake_return(
    tmp_path: Path, bad: ProviderResponse | ErrorKind
) -> None:
    with session(tmp_path, [GO, bad], retries=0) as (repo, engine, _):
        run = engine.start()
        assert run.status == RunStatus.FAILED and run.budget.steps == 2
        assert len(repo.transfers()) == 1 and not repo.artifacts()
        assert offline(tmp_path, engine.registry.workspace) == run.revision
        assert all(
            SECRET.encode() not in p.read_bytes() for p in tmp_path.glob("state.db*")
        )


def test_artifact_reference_and_scoped_read(tmp_path: Path) -> None:
    job = JOB.model_copy(
        update={"permitted_tools": ("read_file",), "artifacts": {"proof.txt": HASH}}
    )
    outputs = [
        write(text="pending"),
        GO,
        call("read_file", {"path": "proof.txt"}),
        say(canonical({"summary": "pending", "artifacts": {"proof.txt": HASH}})),
        call("write_file", {"text": "OK", "path": "proof.txt", "expected": HASH}),
    ]
    with session(tmp_path, outputs, jobs=(job,)) as (repo, engine, _):
        assert engine.start().status == RunStatus.SUCCEEDED
        assert repo.transfers()[-1]["result"] == {
            "summary": "pending",
            "artifacts": {"proof.txt": HASH},
        }
        assert offline(tmp_path, engine.registry.workspace) == repo.run().revision


@pytest.mark.parametrize(
    ("steps", "tokens", "outputs", "charged"),
    [
        (1, 60000, [GO, FETCH], 2),
        (2, 60000, [GO, ErrorKind.UNAVAILABLE, ErrorKind.UNAVAILABLE], 3),
        (4, 1, [GO], 1),
        (1, 60000, [GO, say("{}")], 2),
    ],
)
def test_allocations_and_repairs(
    tmp_path: Path,
    steps: int,
    tokens: int,
    outputs: list[ProviderResponse | ErrorKind],
    charged: int,
) -> None:
    with session(
        tmp_path,
        outputs,
        jobs=(JOB.model_copy(update={"max_steps": steps, "max_tokens": tokens}),),
    ) as (repo, engine, _):
        run = engine.start()
        if len(outputs) > 1 and outputs[-1] == ErrorKind.UNAVAILABLE:
            assert run.status == RunStatus.FAILED and run.reason == "unavailable"
        else:
            assert (
                run.status == RunStatus.PAUSED
                and run.reason == "delegated allocation exhausted"
            )
        assert repo.run().budget.steps == charged and len(repo.attempts()) == charged
        assert not repo.run().budget.held and len(repo.transfers()) == 1
        assert offline(tmp_path, engine.registry.workspace) == repo.run().revision


def test_child_compaction_charged_to_its_allocation(tmp_path: Path) -> None:
    job = JOB.model_copy(update={"max_steps": 5})
    with session(
        tmp_path,
        [GO, FETCH, FETCH, say(canonical({"labels": ["evidence"] * 5}))],
        jobs=(job,),
        compact=True,
    ) as (repo, engine, _):
        run = engine.start()
        assert run.status == RunStatus.PAUSED and run.budget.steps == 6
        assert (
            len(repo.memories()) == 1
            and repo.operation(repo.attempts()[-1].operation_id).name == "compact"
        )
        assert offline(tmp_path, engine.registry.workspace) == run.revision


@pytest.mark.parametrize("boundary", ["delegated", "child_intent", "returned"])
def test_crash_at_handoff_and_resume(tmp_path: Path, boundary: str) -> None:
    child = os.fork()
    if child == 0:
        try:
            with session(tmp_path, [GO, SUMMARY, write()]) as (repo, engine, _):

                def interrupt() -> None:
                    t = repo.transfers()
                    last = repo.attempts()[-1] if repo.attempts() else None
                    if t and (
                        t[-1]["event"] == boundary
                        or (
                            boundary == "child_intent"
                            and last
                            and last.step == 2
                            and last.status == "intent"
                        )
                    ):
                        os.kill(os.getpid(), signal.SIGKILL)

                with patch.object(repo, "committed", interrupt):
                    engine.start()
        finally:
            os._exit(2)
    assert os.waitstatus_to_exitcode(os.waitpid(child, 0)[1]) == -signal.SIGKILL
    with session(
        tmp_path,
        [write()] if boundary == "returned" else [SUMMARY, write()],
        fresh=False,
    ) as (repo, engine, _):
        hold = repo.run().budget.held
        run = engine.resume()
        assert run.status == RunStatus.SUCCEEDED and run.budget.tokens == 21 + hold
        assert len(repo.transfers()) == 2 and run.budget.steps == 4 + int(
            boundary == "child_intent"
        )
        assert offline(tmp_path, engine.registry.workspace) == run.revision


def test_read_permission_requires_selected_digest(tmp_path: Path) -> None:
    with session(
        tmp_path,
        [write(text="pending"), GO, call("read_file", {"path": "proof.txt"})],
        jobs=(JOB.model_copy(update={"permitted_tools": ("read_file",)}),),
    ) as (repo, engine, _):
        assert engine.start().status == RunStatus.FAILED
        assert [repo.operation(a.operation_id).name for a in repo.attempts()] == [
            "generate",
            "write_file",
            "generate",
            "generate",
        ]
        assert offline(tmp_path, engine.registry.workspace) == repo.run().revision


def test_child_fetch_rejects_cached_parent_redirect(tmp_path: Path) -> None:
    from datetime import UTC, datetime

    from long_horizon_agent_harness.fetch import FetchError, Page
    from long_horizon_agent_harness.research import Fetch

    other = URL + "-other"
    research = Research(CREDS, (URL, other))
    stamp = datetime.now(UTC)
    pages = [
        (Page(status=302, location=other), stamp),
        (Page(status=200, body="unrelated", source_hash=HASH), stamp),
        (Page(status=302, location=other), stamp),
    ]
    with patch.object(research, "_get", side_effect=pages) as get:
        assert (
            research.run("fetch_url", Fetch(url=URL), "a" * 64, 5).text == "unrelated"
        )
        with pytest.raises(FetchError):
            research.run(
                "fetch_url", Fetch(url=URL), "b" * 64, 5, delegation_scope="child-test"
            )
        assert get.call_count == 3
