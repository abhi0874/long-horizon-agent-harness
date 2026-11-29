import hashlib
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import pytest
from pydantic import JsonValue, SecretStr

from long_horizon_agent_harness.config import RunConfig
from long_horizon_agent_harness.engine import Clock, Engine, Target
from long_horizon_agent_harness.providers import (
    ErrorKind,
    Exchange,
    MockProvider,
    ProviderError,
    ProviderRequest,
    ProviderResponse,
    ToolCall,
    Usage,
)
from long_horizon_agent_harness.repository import Conflict, Repository
from long_horizon_agent_harness.safety import Credentials
from long_horizon_agent_harness.state import (
    Metadata,
    Outcome,
    Phase,
    RunStatus,
    TaskSpec,
    canonical,
)
from long_horizon_agent_harness.tools import Registry
from long_horizon_agent_harness.workspace import ToolFailure, Workspace

NOW = 2100000000000000
SECRET = "synthetic-" + "loop-canary"
CREDS = Credentials(SecretStr(SECRET))
MODEL = "mock-scripted"
USAGE = Usage(source="fixture", input_tokens=4, output_tokens=3)


def target(path: str) -> str:
    return Target(path=path, sha256=hashlib.sha256(b"OK").hexdigest()).model_dump_json()


def task(tid: str, path: str) -> TaskSpec:
    return TaskSpec(id=tid, description="Write OK", acceptance=target(path))


def say(text: str) -> ProviderResponse:
    return ProviderResponse(
        model=MODEL, finish_reason="stop", content=text, usage=USAGE
    )


def call(name: str, args: dict[str, JsonValue]) -> ProviderResponse:
    return ProviderResponse(
        model=MODEL,
        finish_reason="tool_calls",
        tool_calls=(ToolCall(name=name, arguments=args),),
        usage=USAGE,
    )


def write(path: str = "proof.txt", text: str = "OK") -> ProviderResponse:
    return call("write_file", {"path": path, "text": text, "expected": None})


class Script:
    def __init__(
        self, repo: Repository, outputs: Sequence[ProviderResponse | ErrorKind]
    ) -> None:
        self.outputs = iter(outputs)
        self.repo = repo
        self.script: list[Exchange] = []

    def generate(self, request: ProviderRequest) -> ProviderResponse:
        a = self.repo.attempts()[-1]
        assert a.status == Outcome.INTENT and a.reserved == self.repo.run().budget.held
        assert len(self.repo.attempts()) == self.repo.run().budget.steps
        assert SECRET not in request.model_dump_json()
        outcome = next(self.outputs)
        self.script.append(Exchange(request, outcome))
        if isinstance(outcome, ErrorKind):
            raise ProviderError(outcome)
        return outcome


@contextmanager
def setup(
    root: Path,
    outputs: Sequence[ProviderResponse | ErrorKind],
    *,
    config: RunConfig | None = None,
    approval: bool = False,
    window: int = 8192,
) -> Iterator[tuple[Engine, Repository, Script]]:
    root.mkdir()
    store = root / "blobs"
    store.mkdir(mode=0o700)
    repo = Repository(root / "state.db", CREDS)
    work = Workspace(store)
    try:
        allowed = ("write_file", "read_file")
        repo.create(
            "run",
            "Write OK " + SECRET,
            task("main", "proof.txt"),
            config or RunConfig(),
            Metadata(
                allowed_tools=allowed,
                approval_tools=("write_file",) if approval else (),
                subtask_targets=(target("extra.txt"),),
            ),
            now=NOW,
        )
        script = Script(repo, outputs)
        yield (
            Engine(
                repo,
                Registry(repo, work, CREDS, frozenset(allowed)),
                script,
                clock=Clock(lambda: NOW, lambda: 0),
                window=window,
            ),
            repo,
            script,
        )
    finally:
        work.close()
        repo.close()


def test_multistep_script_atomic_plan_and_deterministic_hash(tmp_path: Path) -> None:
    plan = say(
        canonical(
            {
                "action": "plan",
                "version": 1,
                "tasks": [
                    t.model_dump(mode="json")
                    for t in [
                        task("main", "proof.txt"),
                        task("extra", "extra.txt").model_copy(
                            update={"dependencies": ("main",)}
                        ),
                    ]
                ],
            }
        )
    )
    outputs = [plan, write(), write("extra.txt")]
    with setup(tmp_path / "first", outputs) as (engine, repo, driver):
        assert engine.start().status == RunStatus.SUCCEEDED
        assert repo.run().list_version == 2 and len(repo.tasks()) == 2
        assert [a.step for a in repo.attempts()] == list(range(1, 6))
        assert repo.run().budget.tokens == 21
        events = repo.journal()
        assert any(
            e["kind"] == "settled"
            and isinstance(e["payload"], dict)
            and "plan" in e["payload"]
            for e in events
        )
        assert "untrusted" in driver.script[-1].expected.messages[-1].content
        assert all(engine.registry.workspace.read(a) == b"OK" for a in repo.artifacts())
        expected = repo.state_hash()
    with (
        setup(tmp_path / "second", []) as (engine, repo, _),
        patch("socket.socket", side_effect=AssertionError),
    ):
        engine.provider = MockProvider(driver.script)
        assert (
            engine.start().status == RunStatus.SUCCEEDED
            and repo.state_hash() == expected
        )
        assert SECRET not in canonical(repo.journal())
        for path in (tmp_path / "second").glob("state.db*"):
            assert SECRET.encode() not in path.read_bytes()


@pytest.mark.parametrize(
    "first",
    [
        say("{"),
        say('{"action":"complete","action":"pause"}'),
        call("write_file", {"path": 4}),
        say('{"action":"approve"}'),
        ErrorKind.MALFORMED_RESPONSE,
    ],
)
def test_one_charged_repair(
    tmp_path: Path, first: ProviderResponse | ErrorKind
) -> None:
    with setup(tmp_path / "r", [first, write()]) as (engine, repo, driver):
        assert engine.start().status == RunStatus.SUCCEEDED
        assert len(repo.attempts()) == 3 and repo.approvals() == []
        assert "Invalid proposal" in driver.script[1].expected.messages[-1].content


@pytest.mark.parametrize(
    ("outputs", "steps"),
    [
        ([say("bad"), say("bad"), write()], 2),
        ([write("../outside")], 1),
        ([write("elsewhere")], 1),
        ([call("hidden", {})], 1),
        ([say('{"action":"complete"}')], 1),
        ([write(text=SECRET)], 1),
        ([ErrorKind.AUTHENTICATION], 1),
    ],
)
def test_no_dispatch_after_invalid_or_denied(
    tmp_path: Path, outputs: list[ProviderResponse | ErrorKind], steps: int
) -> None:
    with setup(tmp_path / "r", outputs) as (engine, repo, _):
        assert (
            engine.start().status == RunStatus.FAILED
            and repo.run().budget.steps == steps
        )
        assert not repo.artifacts() and not repo.approvals()
        assert all(
            repo.operation(a.operation_id).kind == "model" for a in repo.attempts()
        )
        assert SECRET not in canonical(repo.journal())


@pytest.mark.parametrize("grant", [True, False])
def test_approval_decision_is_exact_and_durable(tmp_path: Path, grant: bool) -> None:
    with setup(tmp_path / "r", [write()], approval=True) as (engine, repo, _):
        assert engine.start().phase == Phase.APPROVAL and repo.run().budget.steps == 1
        key = repo.approvals()[0].id
        with pytest.raises(Conflict):
            engine.decide("unrelated", True)
        assert not repo.artifacts()
        assert engine.decide(key, grant).status == (
            RunStatus.SUCCEEDED if grant else RunStatus.CANCELLED
        )
        assert repo.approvals()[0].status == ("consumed" if grant else "denied")
        with pytest.raises(Conflict):
            engine.start()
        with pytest.raises(Conflict):
            engine.decide(key, True)


@pytest.mark.parametrize(
    ("config", "window", "status", "steps"),
    [
        (RunConfig(max_steps=1), 8192, RunStatus.EXHAUSTED, 1),
        (RunConfig(max_steps=2), 8192, RunStatus.SUCCEEDED, 2),
        (RunConfig(max_tokens=1024), 8192, RunStatus.EXHAUSTED, 0),
        (RunConfig(), 256, RunStatus.PAUSED, 0),
    ],
)
def test_limits(
    tmp_path: Path, config: RunConfig, window: int, status: RunStatus, steps: int
) -> None:
    with setup(tmp_path / "r", [write()], config=config, window=window) as (
        engine,
        repo,
        _,
    ):
        assert engine.start().status == status and repo.run().budget.steps == steps
        assert repo.run().budget.held == 0


@pytest.mark.parametrize(
    "usage",
    [
        None,
        Usage(source="fixture", output_tokens=0),
        Usage(source="fixture", input_tokens=0, output_tokens=0),
    ],
)
def test_unknown_usage_and_zero(tmp_path: Path, usage: Usage | None) -> None:
    with setup(tmp_path / "r", [write().model_copy(update={"usage": usage})]) as (
        engine,
        repo,
        _,
    ):
        assert engine.start().status == RunStatus.SUCCEEDED
        a = repo.attempts()[0]
        assert repo.run().budget.tokens == (
            0 if usage and usage.input_tokens == 0 else a.reserved
        )


def test_transient_retries_keep_identity(tmp_path: Path) -> None:
    with setup(tmp_path / "r", [ErrorKind.UNAVAILABLE, write()]) as (
        engine,
        repo,
        driver,
    ):
        assert engine.start().status == RunStatus.SUCCEEDED
        a, b, _ = repo.attempts()
        assert a.operation_id == b.operation_id and (a.ordinal, b.ordinal) == (1, 2)
        assert driver.script[0].expected == driver.script[1].expected
        assert repo.run().budget.tokens == a.reserved + 7


def test_uncertain_tool_never_runs_twice(tmp_path: Path) -> None:
    with (
        setup(tmp_path / "r", [write()]) as (engine, repo, _),
        patch.object(
            Registry, "dispatch", side_effect=ToolFailure("unknown")
        ) as dispatch,
    ):
        assert engine.start().phase == Phase.RECONCILE
        assert repo.attempts()[-1].status == Outcome.UNKNOWN
        with pytest.raises(Conflict):
            engine.start()
        dispatch.assert_called_once()


def test_late_response_and_keyboard_interrupt(tmp_path: Path) -> None:
    with setup(tmp_path / "late", [write()]) as (engine, repo, script):
        elapsed = 0
        engine.clock = Clock(lambda: NOW, lambda: elapsed)

        def late(req: ProviderRequest) -> ProviderResponse:
            nonlocal elapsed
            elapsed = 700 * 10**9
            return write()

        with patch.object(script, "generate", side_effect=late):
            assert engine.start().status == RunStatus.EXHAUSTED and not repo.artifacts()
    with (
        setup(tmp_path / "cancel", []) as (engine, repo, script),
        patch.object(script, "generate", side_effect=KeyboardInterrupt),
    ):
        assert engine.start().status == RunStatus.CANCELLED
        assert repo.attempts()[0].status == Outcome.UNKNOWN
        assert repo.run().budget.tokens == repo.attempts()[0].reserved


def test_optional_context_truncation_and_prompt_ref(tmp_path: Path) -> None:
    text = "α" * 1500
    final = call(
        "write_file",
        {
            "path": "proof.txt",
            "text": "OK",
            "expected": hashlib.sha256(text.encode()).hexdigest(),
        },
    )
    with setup(
        tmp_path / "r",
        [write(text=text), call("read_file", {"path": "proof.txt"}), final],
    ) as (engine, repo, driver):
        assert engine.start().status == RunStatus.SUCCEEDED
        from long_horizon_agent_harness.ollama import unique_json
        from long_horizon_agent_harness.state import digest

        req = driver.script[-1].expected
        data = unique_json(req.messages[-1].content)
        obs = data["observations"][0]
        assert (
            obs["source"] == "read_file"
            and obs["truncated"]
            and obs["trust"] == "untrusted"
        )
        assert len(obs["excerpt"]) <= 1024 and obs["length"] > len(obs["excerpt"])
        op = repo.operation(repo.attempts()[-2].operation_id)
        assert op.prompt_hash == digest(req.model_dump(mode="json"))
        assert op.arguments["spans"] == [
            {"attempt": obs["attempt"], "characters": len(obs["excerpt"])}
        ]


def test_usage_breach_blocks_proposal(tmp_path: Path) -> None:
    bad = write().model_copy(
        update={"usage": Usage(source="fixture", input_tokens=20000, output_tokens=1)}
    )
    with setup(tmp_path / "r", [bad]) as (engine, repo, _):
        assert (
            engine.start().status == RunStatus.EXHAUSTED
            and repo.run().budget.tokens == 20001
        )
        assert not repo.artifacts()


def test_clock_rollback_pauses_before_effect(tmp_path: Path) -> None:
    with setup(tmp_path / "r", [write()]) as (engine, repo, driver):
        wall = NOW
        engine.clock = Clock(lambda: wall, lambda: 0)

        def regresses(req: ProviderRequest) -> ProviderResponse:
            nonlocal wall
            wall -= 100
            return write()

        with patch.object(driver, "generate", side_effect=regresses):
            assert engine.start().status == RunStatus.PAUSED
        assert repo.run().budget.held == 0 and len(repo.attempts()) == 1
        assert repo.attempts()[0].status == Outcome.UNKNOWN
        assert engine.resume().status == RunStatus.PAUSED


def test_bad_plan_rolls_back_and_charges_repair(tmp_path: Path) -> None:
    main = task("main", "proof.txt")
    bad = say(
        canonical(
            {"action": "plan", "version": 12, "tasks": [main.model_dump(mode="json")]}
        )
    )
    with setup(tmp_path / "r", [bad, write()]) as (engine, repo, _):
        assert engine.start().status == RunStatus.SUCCEEDED
        assert (
            repo.run().list_version == 1 and repo.attempts()[0].status == Outcome.FAILED
        )
        assert repo.run().budget.steps == 3


def test_provider_exceeding_output_cap_stops_without_tools(tmp_path: Path) -> None:
    output = write().model_copy(
        update={"usage": Usage(source="fixture", input_tokens=8, output_tokens=65)}
    )
    with setup(tmp_path / "r", [output], config=RunConfig(max_output_tokens=64)) as (
        engine,
        repo,
        _,
    ):
        assert engine.start().reason == "provider exceeded output cap"
        assert repo.run().budget.tokens == 73 and not repo.artifacts()


def test_no_unaffordable_approval_or_second_dispatch(tmp_path: Path) -> None:
    with setup(
        tmp_path / "r", [write()], approval=True, config=RunConfig(max_steps=1)
    ) as (engine, repo, _):
        assert engine.start().status == RunStatus.EXHAUSTED and repo.approvals() == []


def test_request_timeout_charges_hold_and_keeps_reported_usage(tmp_path: Path) -> None:
    with setup(tmp_path / "r", []) as (engine, repo, driver):
        elapsed = 0
        engine.clock = Clock(lambda: NOW, lambda: elapsed)

        def delayed(req: ProviderRequest) -> ProviderResponse:
            nonlocal elapsed
            elapsed = (req.deadline_utc_us - NOW) * 1000
            return write()

        with patch.object(driver, "generate", side_effect=delayed):
            assert engine.start().status == RunStatus.FAILED
        (attempt,) = repo.attempts()
        assert attempt.status == Outcome.FAILED
        assert (attempt.input_tokens, attempt.output_tokens) == (4, 3)
        assert repo.run().budget.tokens == attempt.reserved
        assert not repo.artifacts()


def test_clock_rollback_during_publication_keeps_old_manifest(tmp_path: Path) -> None:
    from long_horizon_agent_harness.replay import replay
    from long_horizon_agent_harness.tools import ToolResult

    with setup(tmp_path / "r", [write()]) as (engine, repo, _):
        wall = NOW
        engine.clock = Clock(lambda: wall, lambda: 0)
        dispatch = engine.registry.dispatch

        def rollback(attempt_id: str, *, remaining_s: float) -> ToolResult:
            nonlocal wall
            result = dispatch(attempt_id, remaining_s=remaining_s)
            wall -= 1
            return result

        with patch.object(engine.registry, "dispatch", side_effect=rollback):
            after = engine.start()
        assert after.status == RunStatus.PAUSED and after.budget.steps == 2
        assert repo.attempts()[-1].status == Outcome.UNKNOWN
        assert not repo.artifacts()
        assert replay(repo, engine.registry.workspace, CREDS) == after.revision


def test_approval_expiry_at_commit_leaves_request_unconsumed(tmp_path: Path) -> None:
    with setup(tmp_path / "r", [write()], approval=True) as (engine, repo, _):
        assert engine.start().phase == Phase.APPROVAL
        approval = repo.approvals()[0]
        deadline = repo.run().budget.deadline_us
        with patch.object(engine.clock, "now", side_effect=[deadline - 1, deadline]):
            assert engine.decide(approval.id, True).status == RunStatus.EXHAUSTED
        assert repo.approvals()[0].status == "expired"
        assert repo.approvals()[0].attempt_id is None and len(repo.attempts()) == 1


@pytest.mark.parametrize("finish", [True, False], ids=["complete", "cap"])
def test_hundred_step_recovery_and_replay(tmp_path: Path, finish: bool) -> None:
    from contextlib import closing

    from long_horizon_agent_harness.replay import replay
    from long_horizon_agent_harness.tools import ToolResult

    plan = say(
        canonical(
            {
                "action": "plan",
                "version": 1,
                "tasks": [
                    task("main", "proof.txt").model_dump(mode="json"),
                    task("extra", "extra.txt")
                    .model_copy(update={"dependencies": ("main",)})
                    .model_dump(mode="json"),
                ],
            }
        )
    )
    read = call("read_file", {"path": "proof.txt"})
    tape = [plan, write(), *([read] * 47), write("extra.txt") if finish else read]
    root = tmp_path / "endurance"
    with setup(root, tape, config=RunConfig(max_steps=100)) as (engine, repo, driver):
        dispatch = engine.registry.dispatch

        def interrupt(
            attempt_id: str, *, remaining_s: float | None = None
        ) -> ToolResult:
            if repo.attempt(attempt_id).step == 51:
                raise SystemExit("interrupt after admission")
            return dispatch(attempt_id, remaining_s=remaining_s)

        with (
            patch.object(engine.registry, "dispatch", interrupt),
            pytest.raises(SystemExit),
        ):
            engine.start()
        consumed = len(driver.script)
        before = repo.run()
        assert (
            before.budget.steps == 51 and repo.attempts()[-1].status == Outcome.INTENT
        )
        assert [t.status.value for t in repo.tasks()] == ["succeeded", "active"]

    with (
        closing(Repository(root / "state.db", CREDS)) as repo,
        closing(Workspace(root / "blobs")) as blobs,
    ):
        assert repo.run() == before
        script = Script(repo, tape[consumed:])
        engine = Engine(
            repo,
            Registry(repo, blobs, CREDS, frozenset(("read_file", "write_file"))),
            script,
            clock=Clock(lambda: NOW, lambda: 0),
        )
        final = engine.resume()
        assert final.status == (RunStatus.SUCCEEDED if finish else RunStatus.EXHAUSTED)
        assert (
            final.budget.steps == 100
            and final.budget.held == 0
            and final.budget.tokens == 350
        )
        assert final.budget.deadline_us == before.budget.deadline_us
        attempts = repo.attempts()
        assert [a.step for a in attempts] == list(range(1, 101))
        assert (
            sum(repo.operation(a.operation_id).kind == "model" for a in attempts) == 50
        )
        assert attempts[50].status == Outcome.UNKNOWN and attempts[51].ordinal == 2
        assert attempts[50].operation_id == attempts[51].operation_id
        if finish:
            assert all(t.status.value == "succeeded" for t in repo.tasks())
            assert {a.path: blobs.read(a) for a in repo.artifacts()} == {
                "proof.txt": b"OK",
                "extra.txt": b"OK",
            }
        else:
            assert final.reason == "step limit"
        expected = repo.state_hash()

    with (
        closing(Repository(root / "state.db", CREDS, readonly=True)) as repo,
        closing(Workspace(root / "blobs")) as blobs,
        patch.object(Registry, "dispatch", side_effect=AssertionError),
        patch.object(Script, "generate", side_effect=AssertionError),
        patch("socket.socket", side_effect=AssertionError),
    ):
        assert replay(repo, blobs, CREDS) == final.revision
        assert repo.state_hash() == expected
