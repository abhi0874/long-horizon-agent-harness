import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import create_autospec, patch

import pytest
from pydantic import SecretStr

from long_horizon_agent_harness.evaluation.runner import evaluate, trial
from long_horizon_agent_harness.evaluation.spec import (
    CodeRules,
    DocumentRules,
    PublicTask,
    ResearchRules,
    SiteRules,
    TaskSpec,
)
from long_horizon_agent_harness.evaluation.tasks import initial_tasks, write
from long_horizon_agent_harness.evaluation.validators import (
    check_code,
    check_document,
    check_report,
    check_site,
)
from long_horizon_agent_harness.replay import replay
from long_horizon_agent_harness.repository import Repository
from long_horizon_agent_harness.safety import Credentials
from long_horizon_agent_harness.sandbox import Execution, Sandbox
from long_horizon_agent_harness.state import Metadata, Run
from long_horizon_agent_harness.tools import Registry

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "fixtures/research-v1.json"
SECRET = "synthetic-" + "evaluation-canary"


def artifact(spec: TaskSpec, index: int) -> bytes:
    text = spec.fixture.responses[index].tool_calls[0].arguments["text"]
    assert isinstance(text, str)
    return text.encode()


def ok(stdout: str) -> Execution:
    return Execution(status="ok", exit_code=0, stdout=stdout, stderr="")


def test_repeat_offline_mock_outcomes_and_workspace_isolation() -> None:
    report, _, doc, _ = initial_tasks(CORPUS)
    creds = Credentials(SecretStr(SECRET))
    from long_horizon_agent_harness.evaluation.runner import MockHarness

    originals = MockHarness.__call__
    roots: list[Path] = []

    def isolated(
        self: MockHarness,
        task: PublicTask,
        repo: Repository,
        registry: Registry,
        clock: Callable[[], int],
    ) -> Run:
        assert registry.sandbox is None and not repo.artifacts() and not repo.attempts()
        assert "rules" not in task.model_dump()
        assert SECRET not in task.model_dump_json()
        run = originals(self, task, repo, registry, clock)
        assert replay(repo, registry.workspace, creds) == run.revision
        return run

    def temp_factory(*, prefix: str) -> TemporaryDirectory[str]:
        folder = TemporaryDirectory(prefix=prefix)
        roots.append(Path(folder.name))
        return folder

    with (
        patch("socket.socket", side_effect=AssertionError),
        patch(
            "long_horizon_agent_harness.evaluation.runner.TemporaryDirectory",
            side_effect=temp_factory,
        ) as temporary,
        patch.object(MockHarness, "__call__", isolated),
    ):
        runs = [
            json.loads(evaluate((report, doc), ROOT, creds, None)) for _ in range(2)
        ]
        assert runs[0]["passed"] == runs[1]["passed"] == 2
        assert runs[0]["mode"] == "mock"
        for suite in runs:
            for item in suite["results"]:
                del item["duration_ms"]
                assert item["request_hashes"] and item["state_hash"]
        assert runs[0] == runs[1]
        assert temporary.call_count == 4

    assert SECRET not in json.dumps(runs)
    assert len(set(roots)) == 4 and all(not root.exists() for root in roots)


def test_tainted_fixture_is_reported_without_leaking() -> None:
    doc = initial_tasks(CORPUS)[2]
    bad = doc.model_copy(
        update={
            "fixture": doc.fixture.model_copy(
                update={"responses": (write("handoff.json", SECRET),)}
            )
        }
    )
    raw = evaluate((bad,), ROOT, Credentials(SecretStr(SECRET)), None)
    suite = json.loads(raw)
    assert suite["failed"] == 1 and suite["results"][0]["steps"] == 0
    assert "sensitive data" in suite["results"][0]["failures"][0]
    assert SECRET not in raw


def test_report_requires_fetch_and_exact_citation() -> None:
    spec = initial_tasks(CORPUS)[0]
    rules = spec.rules
    assert isinstance(rules, ResearchRules)
    source = "Synthetic evidence. The research ledger records three observations."
    evidence = {
        "url": rules.url,
        "fetch_log_ref": "a",
        "source_hash": hashlib.sha256(source.encode()).hexdigest(),
        "text": source,
        "classification": "untrusted",
    }
    report = artifact(spec, 1).decode()
    receipts = (("fetch_url", "a", evidence),)
    assert not check_report(report, rules, receipts, source)
    assert check_report(report, rules, (), source)
    assert check_report(report, rules, (("write_file", "a", evidence),), source)
    assert check_report(
        report.replace("three observations", "seven observations"),
        rules,
        receipts,
        source,
    )
    assert check_report(
        report.replace(rules.url, "https://example.com/fake"), rules, receipts, source
    )
    assert check_report(
        report.replace("## Findings", "## Notes"), rules, receipts, source
    )


def test_document_checks_type_sections_and_missing_artifacts() -> None:
    spec = initial_tasks(CORPUS)[2]
    rules = spec.rules
    assert isinstance(rules, DocumentRules)
    text = artifact(spec, 0).decode()
    assert not check_document(text, rules)
    assert check_document(text.replace('"seats":12', '"seats":"12"'), rules)
    assert check_document(text.replace('"confirmed":true', '"confirmed":1'), rules)
    assert check_document(text.replace("Schedule", "Duplicate"), rules)
    missing = spec.model_copy(
        update={
            "fixture": spec.fixture.model_copy(
                update={"responses": spec.fixture.responses[-1:]}
            )
        }
    )
    result = trial(missing, Credentials(), Metadata(), None)
    assert (
        not result.passed
        and "missing or unexpected committed artifact paths" in result.failures
    )


def test_coding_scorer_requires_independent_all_case_results() -> None:
    spec = initial_tasks(CORPUS)[1]
    rules = spec.rules
    assert isinstance(rules, CodeRules)
    sandbox = create_autospec(Sandbox, instance=True)
    files = {"ledger.py": artifact(spec, 0), "test_fake.py": b"print('all passed')"}
    sandbox.execute.return_value = ok(
        "\n".join(json.dumps(c.expected) for c in rules.cases)
    )
    assert not check_code(files, rules, sandbox)
    assert sandbox.execute.call_args.args[2] == {"ledger.py": files["ledger.py"]}
    assert '"sum": -13' not in sandbox.execute.call_args.args[3]
    sandbox.execute.return_value = ok("4 tests passed")
    assert check_code(files, rules, sandbox) == (
        "functional test result count differs",
    )
    sandbox.execute.return_value = ok(
        "\n".join('{"count":0,"sum":0}' for _ in rules.cases)
    )
    assert len(check_code(files, rules, sandbox)) == 3


@pytest.mark.parametrize("rejected", ["href", "fragment", "asset", "html", "css"])
def test_website_rejects_broken_outputs_before_build(rejected: str) -> None:
    spec = initial_tasks(CORPUS)[3]
    rules = spec.rules
    assert isinstance(rules, SiteRules)
    files = {path: artifact(spec, i) for i, path in enumerate(spec.public.artifacts)}
    sandbox = create_autospec(Sandbox, instance=True)
    sandbox.execute.return_value = ok(
        json.dumps({p: hashlib.sha256(b).hexdigest() for p, b in files.items()})
    )
    assert not check_site(files, rules, sandbox)
    sandbox.reset_mock()
    match, wrong = {
        "fragment": (b"#times", b"#missing"),
        "href": (b"schedule.html#times", b"../schedule.html"),
        "asset": (b"assets/site.css", b"assets/missing.css"),
        "html": (b"</head>", b"</body>"),
        "css": (b"navy", b"url(other.css)"),
    }[rejected]
    name = "assets/site.css" if rejected == "css" else "index.html"
    files[name] = files[name].replace(match, wrong)
    assert check_site(files, rules, sandbox)
    sandbox.execute.assert_not_called()
