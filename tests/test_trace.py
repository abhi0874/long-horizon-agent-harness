import base64
import hashlib
import re
from pathlib import Path
from stat import S_IMODE
from unittest.mock import patch

from test_engine import CREDS, SECRET, call, setup, write
from typer.testing import CliRunner

from long_horizon_agent_harness.cli import app
from long_horizon_agent_harness.state import RunStatus
from long_horizon_agent_harness.trace import render


def test_trace_cli_exports_settled_values_and_keeps_run_unchanged(
    tmp_path: Path,
) -> None:
    root = tmp_path / "run"
    output = tmp_path / "trace.html"
    runner = CliRunner()
    with setup(root, [write()], approval=True) as (engine, repo, _):
        root.chmod(0o700)
        assert engine.start().status == RunStatus.PAUSED
        assert engine.decide(repo.approvals()[0].id, True).status == RunStatus.SUCCEEDED
        before = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
        with patch("socket.socket", side_effect=AssertionError):
            result = runner.invoke(app, ["trace", str(root), str(output)])
        assert result.exit_code == 0, result.output
        assert before == {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
        run = repo.run()
        assert S_IMODE(output.stat().st_mode) == 0o600
        page = output.read_text()
        assert re.findall(r"<strong>#(\d+) ", page) == [
            str(row["seq"]) for row in repo.journal()
        ]
        for label, value in (
            ("Charged steps", run.budget.steps),
            ("Charged tokens", run.budget.tokens),
            ("Held tokens", run.budget.held),
            ("Status", "succeeded"),
            ("Model", run.config["model"]),
        ):
            assert f"<dt>{label}</dt><dd>{value}</dd>" in page
        for value in (
            "write_file",
            "duration_us",
            "output_tokens",
            "approval decided",
            repo.artifacts()[0].digest,
            "verified_manifest",
        ):
            assert value in page
        assert "frozen_request" not in page and "inputs_v1" not in page
        for destination in (output, root / "state.db", root / "new.html"):
            assert (
                runner.invoke(app, ["trace", str(root), str(destination)]).exit_code
                != 0
            )
        assert output.read_text() == page
        assert not (root / "new.html").exists()


def test_malicious_output_remains_inert_and_secrets_are_filtered(
    tmp_path: Path,
) -> None:
    injection = '</pre><script>alert("test")</script><img src=x>'
    with setup(tmp_path / "run", [write(text=injection)]) as (engine, repo, _):
        assert engine.start().status == RunStatus.FAILED  # Script ends after the write.
        rows = repo.journal()
        payload = rows[-1]["payload"]
        assert isinstance(payload, dict)
        encoded = "".join(f"\\u{ord(c):04x}" for c in SECRET)
        payload["fixture"] = {
            "literal": SECRET,
            "Authorization": "hidden-fixture",
            "encoded_decision": '{"value":"' + encoded + '"}',
        }
        with patch.object(repo, "journal", return_value=rows):
            page = render(repo, CREDS)
        assert (
            SECRET not in page and "hidden-fixture" not in page and encoded not in page
        )
        assert "&lt;/pre&gt;&lt;script&gt;" in page
        assert "<img src=x>" not in page
        scripts = re.findall(r"<script>(.*?)</script>", page, re.S)
        assert len(scripts) == 1
        assert (
            "'sha256-"
            + base64.b64encode(hashlib.sha256(scripts[0].encode()).digest()).decode()
            + "'"
            in page
        )
        assert "default-src 'none'" in page


def test_incomplete_and_legacy_events_show_only_recorded_values(tmp_path: Path) -> None:
    with setup(tmp_path / "run", [call("read_file", {"path": "unavailable"})]) as (
        engine,
        repo,
        _,
    ):
        assert engine.start().status == RunStatus.PAUSED
        legacy = [{"seq": 1, "kind": "legacy_event", "payload": {"note": "historical"}}]
        with patch.object(repo, "journal", return_value=legacy):
            page = render(repo, CREDS)
        assert "#1 legacy event" in page and "historical" in page
        assert "Unavailable" in page and "&quot;input_tokens&quot;: null" in page
        with patch.object(repo, "journal", return_value=[]):
            assert "No committed journal events recorded." in render(repo, CREDS)
