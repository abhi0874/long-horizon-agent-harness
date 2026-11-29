import hashlib
import os
import time
from contextlib import closing
from pathlib import Path
from unittest.mock import create_autospec, patch

import pytest
from pydantic import JsonValue, SecretStr, ValidationError

from long_horizon_agent_harness.config import RunConfig
from long_horizon_agent_harness.repository import Repository
from long_horizon_agent_harness.research import Research
from long_horizon_agent_harness.safety import Credentials
from long_horizon_agent_harness.sandbox import Execution, Sandbox
from long_horizon_agent_harness.state import (
    Artifact,
    Metadata,
    Operation,
    Outcome,
    RunStatus,
    TaskSpec,
)
from long_horizon_agent_harness.tools import Registry
from long_horizon_agent_harness.workspace import ToolFailure, Workspace, parts


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


@pytest.mark.parametrize(
    "path",
    [
        "/tmp/a",
        "../outside",
        "a/../b",
        "a//b",
        "a\\b",
        ".git/config",
        ".env",
        "./file",
        "C:/x",
        "a\x00b",
    ],
)
def test_invalid_path(path: str) -> None:
    with pytest.raises(ToolFailure):
        parts(path)


def test_blob_links_root_swap_and_interruption(tmp_path: Path) -> None:
    root = tmp_path / "store"
    root.mkdir(mode=0o700)
    workspace = Workspace(root)
    try:
        outside = tmp_path / "outside"
        outside.write_bytes(b"private")
        file = Artifact(
            path="file", digest=sha("private"), size=7, media_type="text/plain"
        )
        blob = root / file.digest
        blob.symlink_to(outside)
        with pytest.raises(OSError):
            workspace.read(file)
        blob.unlink()
        os.link(outside, blob)
        with pytest.raises(ToolFailure):
            workspace.read(file)
        blob.unlink()
        root.rename(tmp_path / "moved")
        root.symlink_to(tmp_path)
        with (
            patch("os.replace", side_effect=OSError("injected")),
            pytest.raises(OSError),
        ):
            workspace.publish("dir/file", b"new", None, [])
        assert list((tmp_path / "moved").iterdir()) == []
        a = workspace.publish("dir/file", b"new", None, [])
        assert workspace.read(a) == b"new" and not (tmp_path / a.digest).exists()
        assert workspace.publish(a.path, b"new", None, [a]) == a
        with pytest.raises(ToolFailure):
            workspace.publish(a.path, b"changed", None, [a])
        with (
            patch("long_horizon_agent_harness.workspace.WORKSPACE_LIMIT", 5),
            pytest.raises(ToolFailure, match="storage"),
        ):
            workspace.publish("other", b"abc", None, [])
        assert outside.read_bytes() == b"private"
    finally:
        workspace.close()


def test_registry_through_repository(tmp_path: Path) -> None:
    now = time.time_ns() // 1000
    secret = "synthetic-" + "private-value"
    creds = Credentials(SecretStr(secret))
    repo = Repository(tmp_path / "state.db", creds)
    root = tmp_path / "store"
    root.mkdir(mode=0o700)
    work = Workspace(root)
    box = create_autospec(Sandbox, instance=True)
    try:
        repo.create(
            "run",
            "write",
            TaskSpec(id="t", description="write", acceptance="checked"),
            RunConfig(),
            Metadata(),
            now=now,
        )
        repo.transition(1, RunStatus.RUNNING, now=now)
        tools = Registry(
            repo, work, creds, frozenset(Registry.specs), box, Research(creds)
        )
        assert {t.name for t in tools.definitions()} == Registry.specs.keys()
        with pytest.raises(ToolFailure):
            tools.validate("unknown", {})
        with pytest.raises(ToolFailure):
            Registry(repo, work, creds, frozenset()).validate(
                "read_file", {"path": "allowed"}
            )
        with pytest.raises(ValidationError):
            tools.validate("read_file", {"path": 1, "extra": True})
        with pytest.raises(ToolFailure):
            tools.validate("run_shell", {"program": secret})

        def reserve(
            name: str, arguments: dict[str, JsonValue], approved: bool = False
        ) -> str:
            run = repo.run()
            spec = Operation(
                task_id="t",
                proposal_seq=run.revision,
                name=name,
                kind="tool",
                arguments=arguments,
                manifest=run.manifest,
                retry=Registry.specs[name][1],
                policy_version="v1",
                requires_approval=approved,
            )
            if approved:
                approval = repo.request_approval(run.revision, spec, now=now)
                repo.decide(repo.run().revision, approval, grant=True, now=now)
            attempt = repo.reserve(repo.run().revision, spec, tokens=0, now=now)
            assert attempt
            return attempt.id

        args: dict[str, JsonValue] = {
            "path": "dir/note",
            "text": "one",
            "expected": None,
        }
        mutations: list[tuple[str, dict[str, JsonValue]]] = [
            ("write_file", args),
            (
                "edit_file",
                {
                    "path": "dir/note",
                    "expected": sha("one"),
                    "desired": sha("two"),
                    "old": "one",
                    "new": "two",
                },
            ),
        ]
        for name, arguments in mutations:
            key = reserve(name, arguments)
            result = tools.dispatch(key)
            assert work.read(result.artifacts[0]) in (b"one", b"two")
            assert repo.artifacts() != list(result.artifacts)
            repo.settle(
                repo.run().revision,
                key,
                Outcome.SUCCEEDED,
                now=now,
                fields={},
                artifacts=result.artifacts,
            )
        key = reserve("list_directory", {"directory": "dir"})
        assert tools.dispatch(key).entries == ("note",)
        repo.settle(repo.run().revision, key, Outcome.SUCCEEDED, now=now, fields={})
        key = reserve("read_file", {"path": "dir/note"})
        assert tools.dispatch(key).content == "two"
        repo.settle(repo.run().revision, key, Outcome.SUCCEEDED, now=now, fields={})
        key = reserve("run_shell", {"program": "true"})
        with pytest.raises(ToolFailure, match="approval"):
            tools.dispatch(key)
        assert not box.execute.called
        repo.settle(repo.run().revision, key, Outcome.FAILED, now=now, fields={})
        key = reserve(
            "run_python", {"program": "print(1)", "inputs": ["dir/note"]}, True
        )
        box.execute.return_value = Execution(
            status="ok", exit_code=0, stdout="1", stderr=""
        )
        with closing(Repository(tmp_path / "state.db", creds)) as other:
            with pytest.raises(ToolFailure, match="owner"):
                Registry(other, work, creds, tools.allowed, box).dispatch(key)
        box.execute.assert_not_called()
        assert tools.dispatch(key).status == "ok"
        assert box.execute.call_args.args[2] == {"dir/note": b"two"}
        with pytest.raises(ToolFailure, match="already"):
            tools.dispatch(key)
        with pytest.raises(ToolFailure, match="already"):
            Registry(repo, work, creds, tools.allowed, box).dispatch(key)
        box.execute.assert_called_once()
    finally:
        work.close()
        repo.close()
