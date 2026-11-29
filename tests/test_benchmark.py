import hashlib
import json
from collections import Counter
from io import StringIO
from pathlib import Path
from unittest.mock import create_autospec, patch

import pytest
from pydantic import SecretStr

from long_horizon_agent_harness.evaluation.catalog import benchmark_tasks
from long_horizon_agent_harness.evaluation.runner import MockHarness, evaluate
from long_horizon_agent_harness.evaluation.spec import (
    DocumentRules,
    ResearchRules,
    SiteRules,
    TaskSpec,
)
from long_horizon_agent_harness.evaluation.tasks import initial_tasks, write
from long_horizon_agent_harness.evaluation.validators import (
    check_document,
    check_report,
    check_site,
)
from long_horizon_agent_harness.providers import ProviderRequest, ProviderResponse
from long_horizon_agent_harness.research import Corpus
from long_horizon_agent_harness.safety import Credentials
from long_horizon_agent_harness.sandbox import Sandbox

ROOT = Path(__file__).resolve().parents[1]
TASKS = {t.public.id: t for t in benchmark_tasks(ROOT / "fixtures")}


def output(task: TaskSpec, path: str) -> str:
    for response in task.fixture.responses:
        for call in response.tool_calls:
            if call.name == "write_file" and call.arguments.get("path") == path:
                value = call.arguments["text"]
                assert isinstance(value, str)
                return value
    raise AssertionError("missing fixture artifact")


def test_catalog_coverage_pins_and_historical_contracts() -> None:
    assert Counter(t.public.category for t in TASKS.values()) == {
        "research": 5,
        "coding": 5,
        "document": 3,
        "website": 3,
    }
    assert {t.public.difficulty for t in TASKS.values()} == {
        "standard",
        "intermediate",
        "advanced",
    }
    for history in initial_tasks(ROOT / "fixtures/research-v1.json"):
        current = TASKS[history.public.id]
        if history.public.id == "ledger-report":
            assert current.public.prompt.startswith(history.public.prompt)
            assert (
                "every nonblank line must be a cited blockquote"
                in current.public.prompt
            )
            assert isinstance(current.rules, ResearchRules)
            assert current.rules.required_quote not in current.public.prompt
            current = current.model_copy(
                update={
                    "public": current.public.model_copy(
                        update={"prompt": history.public.prompt}
                    )
                }
            )
        assert current == history
    for task in TASKS.values():
        if task.public.category == "research":
            assert task.fixture.corpus
            assert (
                hashlib.sha256(task.fixture.corpus.read_bytes()).hexdigest()
                == task.fixture.corpus_hash
            )


def test_paired_mock_history_reproducibility_and_shared_policy() -> None:
    task = TASKS["orchard-change"]
    requests: dict[str, list[ProviderRequest]] = {"naive": [], "harness": []}
    original = MockHarness.generate

    def capture(self: MockHarness, request: ProviderRequest) -> ProviderResponse:
        requests[self.arm].append(request)
        return original(self, request)

    log = StringIO()
    with (
        patch.object(MockHarness, "generate", capture),
        patch("socket.socket", side_effect=AssertionError),
    ):
        report = json.loads(
            evaluate(
                [task],
                ROOT,
                Credentials(),
                None,
                arms=("harness", "naive"),
                repetitions=2,
                trial_log=log,
            )
        )
    assert report["passed"] == 4 and report["failed"] == 0
    assert (
        report["by_arm"]["naive"]
        == report["by_arm"]["harness"]
        == {"passed": 2, "failed": 0, "artifact_correct": 2}
    )
    naive, full = requests["naive"], requests["harness"]
    assert len(naive) == len(full) == 8
    for a, b in zip(naive, full, strict=True):
        assert a.messages[0] == b.messages[0]
        assert a.tools == b.tools and a.model == b.model
        assert (
            a.max_output_tokens == b.max_output_tokens
            and a.deadline_utc_us == b.deadline_utc_us
        )
        assert (
            json.loads(a.messages[1].content)["goal"]
            == json.loads(b.messages[1].content)["goal"]
            == task.public.prompt
        )
    assert [m.role for m in naive[1].messages] == [
        "system",
        "user",
        "assistant",
        "user",
    ]
    observation = json.loads(naive[1].messages[-1].content)
    assert (
        observation["tool"] == "fetch_url"
        and "orchard-spring" in observation["untrusted_tool_result"]
    )
    assert output(task, "report.md") not in naive[0].messages[1].content
    assert "summary_patterns" not in naive[0].model_dump_json()
    assert all(len(req.messages) == 2 for req in full)
    assert [r["driver"] for r in report["results"]] == [
        "harness",
        "naive",
        "naive",
        "harness",
    ]
    for arm in ("naive", "harness"):
        one, two = [r for r in report["results"] if r["driver"] == arm]
        for key in ["duration_ms", "repetition"]:
            one.pop(key)
            two.pop(key)
        assert one == two
    entries = [json.loads(line) for line in log.getvalue().splitlines()]
    assert entries[0]["event"] == "schedule" and len(entries[0]["trials"]) == 4
    assert [r["event"] for r in entries[1:]] == ["started", "finished"] * 4


def test_correct_artifact_at_step_limit_fails_both_arms() -> None:
    task = TASKS["fleet-dispatch"]
    low = task.public.budget.model_copy(update={"max_steps": 2})
    task = task.model_copy(
        update={"public": task.public.model_copy(update={"budget": low})}
    )
    suite = json.loads(
        evaluate([task], ROOT, Credentials(), None, arms=("harness", "naive"))
    )
    assert (suite["passed"], suite["failed"], suite["artifact_correct"]) == (0, 2, 2)
    for row in suite["results"]:
        assert row["run_status"] == "exhausted" and row["steps"] == 2
        assert "step" in row["termination_reason"].lower() and row["artifacts"]


@pytest.mark.parametrize(
    "fault",
    [
        "absent-receipt",
        "fabricated-citation",
        "wrong-direction",
        "contradiction",
        "wrong-quote",
    ],
)
def test_multi_source_evidence_requires_supported_calculation(fault: str) -> None:
    spec = TASKS["orchard-change"]
    rules = spec.rules
    assert isinstance(rules, ResearchRules) and spec.fixture.corpus
    records = Corpus.model_validate_json(spec.fixture.corpus.read_bytes()).records
    bodies = {
        r.hop.url: r.body for r in records if r.hop.url in spec.public.fetch_scope
    }
    receipts = tuple(
        (
            "fetch_url",
            url,
            {
                "url": url,
                "fetch_log_ref": url,
                "text": body,
                "source_hash": hashlib.sha256(body.encode()).hexdigest(),
                "classification": "untrusted",
            },
        )
        for url, body in bodies.items()
    )
    report = output(spec, "report.md")
    assert not check_report(report, rules, receipts, bodies)
    if fault == "absent-receipt":
        receipts = receipts[:1]
    elif fault == "fabricated-citation":
        report = report.replace(rules.url, "https://example.org/missing")
    elif fault == "wrong-direction":
        report = report.replace("9 boxes", "-9 boxes")
    elif fault == "contradiction":
        report = report.replace("9 boxes", "9 boxes or 3 boxes")
    else:
        report = report.replace(
            rules.required_quote, "The spring survey counted 51 occupied nest boxes."
        )
    assert check_report(report, rules, receipts, bodies)


def test_reject_invalid_derived_fields_and_missing_site_content() -> None:
    doc = TASKS["event-capacity"]
    assert isinstance(doc.rules, DocumentRules)
    assert check_document(
        output(doc, "handoff.json").replace('"free":21', '"free":29'), doc.rules
    )
    site = TASKS["trail-directory"]
    assert isinstance(site.rules, SiteRules)
    files = {p: output(site, p).encode() for p in site.public.artifacts}
    sandbox = create_autospec(Sandbox, instance=True)
    files["north.html"] = files["north.html"].replace(
        b"Distance 4 km", b"Distance 9 km"
    )
    assert check_site(files, site.rules, sandbox) == (
        "required page content missing in north.html",
    )
    sandbox.execute.assert_not_called()


def test_sensitive_fixture_excluded_from_aggregate_and_trial_log() -> None:
    secret = "synthetic-" + "paired-eval-canary"
    doc = TASKS["event-capacity"]
    bad = doc.model_copy(
        update={
            "fixture": doc.fixture.model_copy(
                update={"responses": (write("handoff.json", secret),)}
            )
        }
    )
    log = StringIO()
    report = evaluate(
        [bad],
        ROOT,
        Credentials(SecretStr(secret)),
        None,
        arms=("harness", "naive"),
        trial_log=log,
    )
    assert json.loads(report)["failed"] == 2
    assert secret not in report + log.getvalue()
    assert all(row["steps"] == 0 for row in json.loads(report)["results"])


def test_denied_shell_request_never_reaches_evaluator_sandbox() -> None:
    from long_horizon_agent_harness.evaluation.tasks import action

    task = TASKS["fleet-dispatch"]
    response = action("run_shell", {"source": "true"})
    responses = (response,) * (task.public.budget.max_retries + 3)
    bad = task.model_copy(
        update={"fixture": task.fixture.model_copy(update={"responses": responses})}
    )
    sandbox = create_autospec(Sandbox, instance=True)
    report = json.loads(
        evaluate([bad], ROOT, Credentials(), sandbox, arms=("harness", "naive"))
    )
    assert report["failed"] == 2 and report["artifact_correct"] == 0
    for row in report["results"]:
        assert row["artifacts"] == {} and row["steps"] == len(row["request_hashes"])
    sandbox.execute.assert_not_called()


def test_interrupt_preserves_scheduled_and_started_trial() -> None:
    log = StringIO()
    with patch(
        "long_horizon_agent_harness.evaluation.runner.trial",
        side_effect=KeyboardInterrupt,
    ):
        with pytest.raises(KeyboardInterrupt):
            evaluate(
                [TASKS["event-capacity"]],
                ROOT,
                Credentials(),
                None,
                arms=("harness", "naive"),
                repetitions=3,
                trial_log=log,
            )
    schedule, started = [json.loads(line) for line in log.getvalue().splitlines()]
    assert len(schedule["trials"]) == 6
    assert started == {
        "event": "started",
        "task": "event-capacity",
        "driver": "harness",
        "repetition": 1,
    }


def test_submission_progress_follows_committed_paths_in_both_arms() -> None:
    observed: dict[str, list[list[str]]] = {"harness": [], "naive": []}
    original = MockHarness.generate

    def capture(self: MockHarness, request: ProviderRequest) -> ProviderResponse:
        context = json.loads(request.messages[1].content)
        observed[self.arm].append(context["missing_deliverables"])
        assert "## for the named sections" in request.messages[0].content
        assert request.submission_review == (not context["missing_deliverables"])
        if not context["missing_deliverables"]:
            assert '{"action":"complete"}' in context["submission_status"]
        return original(self, request)

    with patch.object(MockHarness, "generate", capture):
        evaluate(
            [TASKS["ledger-code"]], ROOT, Credentials(), None, arms=("harness", "naive")
        )
    assert (
        observed["harness"]
        == observed["naive"]
        == [["ledger.py", "README.md"], ["README.md"], []]
    )


def test_native_call_cardinality_and_chronological_repair() -> None:
    task = TASKS["workshop-document"]
    valid = task.fixture.responses[0]
    batch = valid.model_copy(update={"tool_calls": valid.tool_calls * 2})
    fixture = task.fixture.model_copy(
        update={"responses": (batch, *task.fixture.responses)}
    )
    seen: dict[str, list[ProviderRequest]] = {"naive": [], "harness": []}
    original = MockHarness.generate

    def capture(self: MockHarness, request: ProviderRequest) -> ProviderResponse:
        seen[self.arm].append(request)
        return original(self, request)

    with patch.object(MockHarness, "generate", capture):
        report = json.loads(
            evaluate(
                [task.model_copy(update={"fixture": fixture})],
                ROOT,
                Credentials(),
                None,
                arms=("harness", "naive"),
            )
        )
    assert report["passed"] == 2
    for requests in seen.values():
        assert "exactly one native tool call" in requests[0].messages[0].content
        assert len(requests) == 3
    assert seen["naive"][1].messages[-1].role == "user"
    assert "Invalid proposal" in seen["naive"][1].messages[-1].content
    assert all(r["steps"] == 4 for r in report["results"])


def test_archived_naive_success_replays_from_its_own_context(tmp_path: Path) -> None:
    from contextlib import closing

    from long_horizon_agent_harness.replay import replay
    from long_horizon_agent_harness.repository import Repository
    from long_horizon_agent_harness.tools import Registry
    from long_horizon_agent_harness.workspace import Workspace

    creds = Credentials()
    report = json.loads(
        evaluate(
            [TASKS["workshop-document"]],
            ROOT,
            creds,
            None,
            arms=("naive",),
            archive=tmp_path,
        )
    )
    assert report["passed"] == 1
    root = tmp_path / "1-naive-workshop-document"
    with (
        closing(Repository(root / "state.db", creds, readonly=True)) as repo,
        closing(Workspace(root / "blobs")) as work,
        patch.object(MockHarness, "generate", side_effect=AssertionError),
        patch.object(Registry, "dispatch", side_effect=AssertionError),
        patch("socket.socket", side_effect=AssertionError),
    ):
        assert replay(repo, work, creds) == repo.run().revision
        assert repo.state_hash() == report["results"][0]["state_hash"]


def test_review_can_revise_committed_file_before_submission() -> None:
    doc = TASKS["workshop-document"]
    draft = "unfinished"
    correction = doc.fixture.responses[0]
    call = correction.tool_calls[0]
    updated = call.model_copy(
        update={
            "arguments": {
                **call.arguments,
                "expected": hashlib.sha256(draft.encode()).hexdigest(),
            }
        }
    )
    tape = (
        write("handoff.json", draft),
        correction.model_copy(update={"tool_calls": (updated,)}),
        doc.fixture.responses[-1],
    )
    candidate = doc.model_copy(
        update={"fixture": doc.fixture.model_copy(update={"responses": tape})}
    )
    observed: dict[str, list[bool]] = {"naive": [], "harness": []}
    original = MockHarness.generate

    def capture(self: MockHarness, request: ProviderRequest) -> ProviderResponse:
        observed[self.arm].append(request.submission_review)
        return original(self, request)

    with patch.object(MockHarness, "generate", capture):
        suite = json.loads(
            evaluate([candidate], ROOT, Credentials(), None, arms=("harness", "naive"))
        )
    assert suite["passed"] == 2 and all(r["steps"] == 5 for r in suite["results"])
    assert observed["harness"] == observed["naive"] == [False, True, True]


@pytest.mark.parametrize("repair_succeeds", [True, False])
def test_premature_submission_consumes_bounded_repair(repair_succeeds: bool) -> None:
    doc = TASKS["workshop-document"]
    complete = doc.fixture.responses[-1]
    tape = (
        (complete, *doc.fixture.responses) if repair_succeeds else (complete, complete)
    )
    spec = doc.model_copy(
        update={"fixture": doc.fixture.model_copy(update={"responses": tape})}
    )
    suite = json.loads(
        evaluate([spec], ROOT, Credentials(), None, arms=("harness", "naive"))
    )
    assert suite["passed"] == (2 if repair_succeeds else 0)
    for r in suite["results"]:
        assert r["artifact_correct"] == repair_succeeds
        assert r["steps"] == (4 if repair_succeeds else 2)
        if not repair_succeeds:
            assert not r["artifacts"] and "repair exhausted" in r["termination_reason"]


@pytest.mark.parametrize("sensitive_call", [True, False])
def test_live_sensitive_output_is_rejected_before_recording(
    tmp_path: Path, sensitive_call: bool
) -> None:
    from contextlib import closing

    from long_horizon_agent_harness.providers import Usage
    from long_horizon_agent_harness.replay import replay
    from long_horizon_agent_harness.repository import Repository
    from long_horizon_agent_harness.workspace import Workspace

    canary = "private-" + "pilot-canary"
    creds = Credentials(SecretStr(canary))
    doc = TASKS["workshop-document"]

    # Replace the first admitted response at the provider boundary; the fixture
    # itself contains only safe input and must pass normal admission.
    tape = (doc.fixture.responses[0], *doc.fixture.responses)
    spec = doc.model_copy(
        update={"fixture": doc.fixture.model_copy(update={"responses": tape})}
    )
    original = MockHarness.generate

    def generate(self: MockHarness, request: ProviderRequest) -> ProviderResponse:
        first = self.unused == len(tape)
        response = original(self, request)
        if not first:
            return response
        if sensitive_call:
            return write("handoff.json", canary)
        return ProviderResponse(
            model=request.model,
            finish_reason="stop",
            content=canary,
            usage=Usage(source="fixture", input_tokens=13, output_tokens=8),
        )

    with patch.object(MockHarness, "generate", generate):
        report = json.loads(evaluate([spec], ROOT, creds, None, archive=tmp_path))
    r = report["results"][0]
    assert r["passed"] == (not sensitive_call)
    root = tmp_path / "1-harness-workshop-document"
    with (
        closing(Repository(root / "state.db", creds, readonly=True)) as repo,
        closing(Workspace(root / "blobs")) as work,
    ):
        attempt = repo.attempts()[0]
        assert attempt.result == {
            "error": "redacted_action" if sensitive_call else "redacted_decision"
        }
        assert (attempt.input_tokens, attempt.output_tokens) == (
            (32, 32) if sensitive_call else (13, 8)
        )
        assert (
            canary not in json.dumps(repo.journal())
            and canary.encode() not in (root / "state.db").read_bytes()
        )
        assert replay(repo, work, creds) == repo.run().revision
