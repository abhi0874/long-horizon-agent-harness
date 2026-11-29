"""A process interruption midway through a six-source offline evidence task."""

import hashlib
import json
import os
import signal
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from test_engine import CREDS, MODEL, NOW, call, say, write
from test_memory import offline

from long_horizon_agent_harness.config import RunConfig
from long_horizon_agent_harness.engine import Clock, Engine, Target
from long_horizon_agent_harness.fetch import Hop
from long_horizon_agent_harness.memory import SUMMARY_POLICY
from long_horizon_agent_harness.providers import ProviderRequest, ProviderResponse
from long_horizon_agent_harness.repository import Repository
from long_horizon_agent_harness.research import Corpus, Recording, Research
from long_horizon_agent_harness.state import (
    Metadata,
    Outcome,
    RunStatus,
    TaskSpec,
    digest,
)
from long_horizon_agent_harness.tools import Registry
from long_horizon_agent_harness.workspace import Workspace

URLS = tuple(f"https://example.org/zone/{i}" for i in range(6))
READINGS = ("31", "17", "23", "41", "13", "37")
PAGES = tuple("Reading " + v + "\n" + "Channel steady.\n" * 32 for v in READINGS)
PROOF = "\n".join(f"{u} {v}" for u, v in zip(URLS, READINGS, strict=True))


class Recorder:
    def __init__(self, crash: bool) -> None:
        self.crash = crash

    def generate(self, request: ProviderRequest) -> ProviderResponse:
        assert request.model == MODEL
        data = json.loads(request.messages[-1].content)
        if request.messages[0].content == SUMMARY_POLICY:
            source = data["untrusted_source"]
            if self.crash and source["anchors"]["url"] == URLS[2]:
                os.kill(os.getpid(), signal.SIGKILL)
            return say(json.dumps({"labels": ["evidence"] * len(source["excerpts"])}))
        readings = []
        for obs in data["observations"]:
            if "refs" in obs:
                url = obs["refs"]["url"]
                fact = obs["facts"][0][2]
            else:
                record = obs["result"]["observation"]
                url = record["url"]
                fact = record["text"]
            readings.append(f"{url} {fact.splitlines()[0].removeprefix('Reading ')}")
        if len(readings) < len(URLS):
            return call("fetch_url", {"url": URLS[len(readings)]})
        return write(text="\n".join(readings))


def execute(root: Path, *, crash: bool) -> None:
    corpus = Corpus(
        version=1,
        records=tuple(
            Recording(
                hop=Hop(url=url, params={}, types=("text/plain", "text/html")),
                media="text/plain",
                body=page,
                retrieved_at=datetime(2026, 1, 1, tzinfo=UTC),
            )
            for url, page in zip(URLS, PAGES, strict=True)
        ),
    )
    with (
        closing(Repository(root / "state.db", CREDS)) as repo,
        closing(Workspace(root / "blobs")) as work,
    ):
        if crash:
            repo.create(
                "endurance",
                "Collect all six readings with citations.",
                TaskSpec(
                    id="deliver",
                    description="Publish cited readings.",
                    acceptance=Target(
                        path="proof.txt",
                        sha256=hashlib.sha256(PROOF.encode()).hexdigest(),
                    ).model_dump_json(),
                ),
                RunConfig(
                    compaction_percent=45,
                    max_steps=32,
                    max_tokens=50000,
                    max_output_tokens=256,
                ),
                Metadata(allowed_tools=("fetch_url", "write_file"), fetch_scope=URLS),
                now=NOW,
            )
        engine = Engine(
            repo,
            Registry(
                repo,
                work,
                CREDS,
                frozenset(repo.run().metadata.allowed_tools),
                research=Research(CREDS, URLS, corpus=corpus),
                wall_us=lambda: NOW,
            ),
            Recorder(crash),
            clock=Clock(lambda: NOW, lambda: 0),
        )
        if crash:
            engine.start()
            raise AssertionError("Expected interrupted classification")
        assert len(repo.memories()) == 2
        pending = repo.attempts()[-1]
        assert (
            pending.status == Outcome.INTENT
            and pending.reserved == repo.run().budget.held
        )
        run = engine.resume()
        assert run.status == RunStatus.SUCCEEDED and run.budget.held == 0
        assert run.budget.steps == len(repo.attempts()) == 20
        assert repo.attempt(pending.id).status == Outcome.UNKNOWN
        assert run.budget.tokens == pending.reserved + 7 * 12
        assert work.read(repo.artifacts()[0]).decode() == PROOF
        assert len(repo.memories()) == 5
        for index, memory in enumerate(repo.memories()):
            src = memory.source
            receipt = repo.attempt(src.parent)
            assert (
                src.receipt_hash == digest(receipt.result) and src.step == receipt.step
            )
            assert (
                src.anchors["url"] == URLS[index]
                and src.anchors["fetch_log_ref"] == receipt.id
            )
            assert (
                src.anchors["source_hash"]
                == hashlib.sha256(PAGES[index].encode()).hexdigest()
            )
            assert "".join(p.text * p.copies for p in src.excerpts) == PAGES[index]
            assert memory.trust == "untrusted"
        assert offline(root, work) == run.revision


def test_six_source_recovery_and_cited_artifact(tmp_path: Path) -> None:
    (tmp_path / "blobs").mkdir(mode=0o700)
    pid = os.fork()
    if pid == 0:
        try:
            execute(tmp_path, crash=True)
        finally:
            os._exit(2)
    assert os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]) == -signal.SIGKILL
    execute(tmp_path, crash=False)
