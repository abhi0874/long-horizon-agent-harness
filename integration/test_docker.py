"""Opt-in Docker acceptance tests. Run with pytest integration/."""

import hashlib
import os
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from pydantic import SecretStr

from long_horizon_agent_harness.safety import Credentials
from long_horizon_agent_harness.sandbox import Sandbox
from long_horizon_agent_harness.workspace import ToolFailure

CANARY = "synthetic-" + "sandbox-private"


@pytest.fixture
def sandbox(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[Sandbox, str]]:
    monkeypatch.setenv("HARNESS_GEMINI_API_KEY", CANARY)
    socket = Path(
        os.environ.get(
            "HARNESS_DOCKER_SOCKET", str(Path.home() / ".docker/run/docker.sock")
        )
    )
    box = Sandbox(socket, Credentials(SecretStr(CANARY)))
    run = uuid.uuid4().hex
    try:
        yield box, run
    finally:
        assert box.cleanup(run) == 0


def key(label: str) -> str:
    return hashlib.sha256(label.encode() + uuid.uuid4().bytes).hexdigest()


def test_python_and_isolation(sandbox: tuple[Sandbox, str]) -> None:
    box, run = sandbox
    source = """import os, socket
from pathlib import Path
assert os.getuid()==os.getgid()==65534
status=Path('/proc/self/status').read_text()
assert 'CapEff:\\t0000000000000000' in status and 'NoNewPrivs:\\t1' in status
assert not Path('/var/run/docker.sock').exists()
assert not os.environ.get('HARNESS_GEMINI_API_KEY')
s=socket.socket()
assert s.connect_ex(('192.0.2.1',80))!=0
for path in ('/rootfs-probe','/input/file'):
    try: Path(path).write_text('x')
    except OSError: pass
    else: raise AssertionError(path)
print(Path('/input/file').read_text())
"""
    result = box.execute(
        run, key("env"), {"file": b"synthetic fixture"}, source, "python", 15
    )
    assert result.status == "ok" and result.stdout.strip() == "synthetic fixture", (
        result
    )
    assert CANARY not in result.model_dump_json()


def test_resources(sandbox: tuple[Sandbox, str]) -> None:
    box, run = sandbox
    source = """import errno, subprocess, time
from pathlib import Path
cg=Path('/sys/fs/cgroup')
def metric(file,key):
    return dict(line.split() for line in (cg/file).read_text().splitlines())[key]
workers=[]
try:
    throttle=int(metric('cpu.stat','nr_throttled'))
    for _ in range(4):
        workers.append(subprocess.Popen(['/bin/sh','-c','while :; do :; done']))
    time.sleep(1.5)
    assert int(metric('cpu.stat','nr_throttled'))>throttle
finally:
    for w in workers: w.kill()
    for w in workers: w.wait()
workers=[]
try:
    for _ in range(70): workers.append(subprocess.Popen(['/bin/sleep','10']))
except OSError as e: assert e.errno==errno.EAGAIN
else: raise AssertionError('PID cap')
finally:
    for w in workers: w.kill()
    for w in workers: w.wait()
assert int(metric('pids.events','max'))>0
try:
    with open('disk','wb') as f:
        for _ in range(34): f.write(b'X'*(1<<20))
except OSError as e: assert e.errno==errno.ENOSPC
else: raise AssertionError('disk cap')
print(Path('disk').stat().st_size)
"""
    result = box.execute(run, key("limits"), {}, source, "python", 20)
    assert result.status == "ok" and result.stdout.strip() == str(32 << 20), result


@pytest.mark.parametrize(
    ("source", "status", "timeout"),
    [
        ("exit 17", "failed", 10),
        ("sleep 10", "timeout", 1),
        ("yes x", "output_limit", 10),
        ("yes x >&2", "output_limit", 10),
        ("exec /usr/local/bin/python -c 'a=bytearray(400*1024*1024)'", "oom", 12),
    ],
)
def test_termination(
    sandbox: tuple[Sandbox, str], source: str, status: str, timeout: int
) -> None:
    box, run = sandbox
    result = box.execute(run, key("end"), {}, source, "shell", timeout)
    assert result.status == status, result
    if status == "failed":
        assert result.exit_code == 17
    if status == "output_limit":
        assert result.truncated and not result.stdout and not result.stderr


def test_secret_input_rejected(sandbox: tuple[Sandbox, str]) -> None:
    box, run = sandbox
    with pytest.raises(ToolFailure, match="Sensitive program"):
        box.execute(run, key("secret"), {}, CANARY, "shell", 10)


def test_command_and_result_secrecy(
    sandbox: tuple[Sandbox, str],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    import subprocess

    box, run = sandbox
    observed: list[list[str]] = []
    cli = box._cli

    def capture(config: str, *args: str) -> list[str]:
        command = cli(config, *args)
        observed.append(command)
        return command

    monkeypatch.setattr(box, "_cli", capture)
    # Construct the synthetic value inside the container to exercise output redaction.
    src = "printf '%s%s' synthetic- sandbox-private; printf '%s%s' synthetic- sandbox-private >&2"
    result = box.execute(run, key("secrecy"), {}, src, "shell", 10)
    assert result.stdout == result.stderr == "[REDACTED]" and result.status == "ok"
    assert all(CANARY not in subprocess.list2cmdline(cmd) for cmd in observed)
    assert CANARY not in caplog.text


def test_run_scoped_orphan_cleanup(
    sandbox: tuple[Sandbox, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    box, run = sandbox
    attempt = key("orphan")
    control = box._control

    def interrupt_removal(config: str, *args: str) -> str:
        if args[0] == "rm":
            raise ToolFailure("simulated owner interruption")
        return control(config, *args)

    with monkeypatch.context() as scoped:
        scoped.setattr(box, "_control", interrupt_removal)
        with pytest.raises(ToolFailure, match="interruption"):
            box.execute(run, attempt, {}, "exit 0", "shell", 10)
    assert box.cleanup("other-" + run) == 0
    with pytest.raises(ToolFailure, match="ownership"):
        box.cleanup(run, set())
    observations = []
    assert box.cleanup(run, {attempt}, inspect=observations.append) == 1
    assert len(observations) == 1
    assert observations[0].attempt == attempt and observations[0].exit_code == 0
    assert box.cleanup(run) == 0
