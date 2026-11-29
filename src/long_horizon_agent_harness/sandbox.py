"""Restricted local Docker CLI supervisor. Caller provides a private input snapshot."""

import json
import os
import selectors
import shutil
import subprocess
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from .safety import Credentials
from .state import Digest, Record, digest
from .workspace import FILE_LIMIT, HEX, ToolFailure, parts

IMAGE = "python@sha256:7fbad8e4652eae0186429a6f26cf5b23e27e8c6fd7ac4d0cfd7a6988cdeea1e1"
CAP = 65536
LABEL = "io.long-horizon-agent-harness"


class Execution(Record):
    status: Literal["ok", "failed", "timeout", "output_limit", "oom"]
    exit_code: int | None
    stdout: str
    stderr: str
    truncated: bool = False


class ContainerEvidence(Record):
    attempt: Digest
    running: bool
    exit_code: int
    oom: bool


class Sandbox:
    def __init__(self, socket: Path, credentials: Credentials) -> None:
        binary = shutil.which("docker")
        if binary is None or not socket.is_absolute() or not socket.is_socket():
            raise ToolFailure("Local Docker socket unavailable")
        self.binary = binary
        self.socket = socket
        self.credentials = credentials

    def _cli(self, config: str, *args: str) -> list[str]:
        return [
            self.binary,
            "--config",
            config,
            "--host",
            "unix://" + str(self.socket),
            *args,
        ]

    def _control(self, config: str, *args: str) -> str:
        try:
            result = subprocess.run(
                self._cli(config, *args),
                env={"PATH": os.defpath},
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=10,
            )
        except (OSError, subprocess.TimeoutExpired):
            raise ToolFailure("Docker control operation unavailable") from None
        if result.returncode:
            raise ToolFailure("Docker control operation failed")
        return result.stdout.decode().strip()

    def _owned(
        self, config: str, container: str, run: str, attempts: set[str] | None = None
    ) -> dict[str, object]:
        raw = self._control(
            config,
            "inspect",
            "--format",
            "[{{json .Config.Image}},{{json .Config.Labels}},{{json .State}},{{json .Name}}]",
            container,
        )
        image, labels, state, name = json.loads(raw)
        attempt = labels.get(LABEL + ".attempt", "")
        if (
            image != IMAGE
            or labels.get(LABEL + ".run") != run
            or not HEX.fullmatch(attempt)
            or (attempts is not None and attempt not in attempts)
            or name != "/lhah-" + attempt
        ):
            raise ToolFailure("Container ownership mismatch")
        if not isinstance(state, dict):
            raise ToolFailure("Invalid container state")
        return {**state, "owned_attempt": attempt}

    def cleanup(
        self,
        run_id: str,
        attempts: set[str] | None = None,
        *,
        inspect: Callable[[ContainerEvidence], None] | None = None,
    ) -> int:
        run = digest(run_id)
        with tempfile.TemporaryDirectory() as config:
            ids = self._control(
                config,
                "ps",
                "-aq",
                "--no-trunc",
                "--filter",
                f"label={LABEL}.run={run}",
            ).splitlines()
            for container in ids:
                state = self._owned(config, container, run, attempts)
                if inspect is not None:
                    inspect(
                        ContainerEvidence.model_validate(
                            {
                                "attempt": state["owned_attempt"],
                                "running": state["Running"],
                                "oom": state["OOMKilled"],
                                "exit_code": state["ExitCode"],
                            }
                        )
                    )
                self._control(config, "rm", "-f", container)
            if (
                ids
                and self._control(
                    config,
                    "ps",
                    "-aq",
                    "--no-trunc",
                    "--filter",
                    f"label={LABEL}.run={run}",
                ).strip()
            ):
                raise ToolFailure("Incomplete container cleanup")
            return len(ids)

    def execute(
        self,
        run_id: str,
        attempt: str,
        files: dict[str, bytes],
        program: str,
        language: Literal["shell", "python"],
        timeout: float,
    ) -> Execution:
        if (
            len(files) > 256
            or sum(map(len, files.values())) > 16 << 20
            or len(program.encode()) > 65536
        ):
            raise ToolFailure("Input size limit exceeded")
        deadline = time.monotonic() + timeout
        if not 0 < timeout <= 30 or language not in ("shell", "python"):
            raise ToolFailure("Invalid sandbox admission")
        if self.credentials.scrub_text(program) != program:
            raise ToolFailure("Sensitive program")
        with tempfile.TemporaryDirectory() as parent:
            snapshot = Path(parent) / "inputs"
            snapshot.mkdir(mode=0o755)
            for path, data in files.items():
                if self.credentials.scrub_text(path) != path:
                    raise ToolFailure("Sensitive input path")
                target = snapshot.joinpath(*parts(path))
                if len(data) > FILE_LIMIT or self.credentials.scrub_text(
                    data.decode(errors="replace")
                ) != data.decode(errors="replace"):
                    raise ToolFailure("Unsafe input")
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
                target.chmod(0o444)
            script = snapshot / ".program"
            script.write_text(program, encoding="utf-8")
            script.chmod(0o444)
            for directory, _, _ in os.walk(snapshot):
                os.chmod(directory, 0o755)
            return self._execute(
                run_id, attempt, snapshot, language, deadline - time.monotonic()
            )

    def _execute(
        self,
        run_id: str,
        attempt: str,
        inputs: Path,
        language: Literal["shell", "python"],
        timeout: float,
    ) -> Execution:
        if not HEX.fullmatch(attempt) or not 0 < timeout <= 30:
            raise ToolFailure("Invalid sandbox admission")
        deadline = time.monotonic() + timeout
        run = digest(run_id)
        name = "lhah-" + attempt
        # The mount source is generated by the host and contains only approved files.
        if "," in str(inputs):
            raise ToolFailure("Unsupported snapshot location")
        entry = (
            ["/bin/sh", "/input/.program"]
            if language == "shell"
            else ["/usr/local/bin/python", "-I", "-B", "/input/.program"]
        )
        with tempfile.TemporaryDirectory() as config:
            container = self._control(
                config,
                "create",
                "--pull=never",
                "--platform=linux/amd64",
                "--name",
                name,
                "--label",
                f"{LABEL}.run={run}",
                "--label",
                f"{LABEL}.attempt={attempt}",
                "--network=none",
                "--user=65534:65534",
                "--cap-drop=ALL",
                "--security-opt=no-new-privileges",
                "--read-only",
                "--cpus=1",
                "--memory=256m",
                "--memory-swap=256m",
                "--pids-limit=64",
                "--log-driver=none",
                "--shm-size=8m",
                "--tmpfs",
                "/work:rw,nodev,nosuid,noexec,size=32m,mode=1777",
                "--mount",
                f"type=bind,src={inputs},dst=/input,readonly",
                "--workdir=/work",
                "--env",
                "TMPDIR=/work",
                "--entrypoint",
                entry[0],
                IMAGE,
                *entry[1:],
            )
            try:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return Execution(
                        status="timeout", exit_code=None, stdout="", stderr=""
                    )
                return self._attached(config, container, run, remaining)
            finally:
                self._owned(config, container, run)
                self._control(config, "rm", "-f", container)

    def _attached(
        self, config: str, container: str, run: str, timeout: float
    ) -> Execution:
        deadline = time.monotonic() + timeout
        buffers = [bytearray(), bytearray()]
        with subprocess.Popen(
            self._cli(config, "start", "--attach", container),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env={"PATH": os.defpath},
        ) as proc:
            assert proc.stdout and proc.stderr
            try:
                with selectors.DefaultSelector() as poll:
                    for index, pipe in enumerate((proc.stdout, proc.stderr)):
                        poll.register(pipe, selectors.EVENT_READ, index)
                    while poll.get_map():
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            return Execution(
                                status="timeout", exit_code=None, stdout="", stderr=""
                            )
                        for key, _ in poll.select(remaining):
                            chunk = os.read(key.fd, 8192)
                            if not chunk:
                                poll.unregister(key.fd)
                                continue
                            buf = buffers[key.data]
                            if len(buf) + len(chunk) > CAP:
                                return Execution(
                                    status="output_limit",
                                    exit_code=None,
                                    stdout="",
                                    stderr="",
                                    truncated=True,
                                )
                            buf.extend(chunk)
                try:
                    proc.wait(timeout=max(0, deadline - time.monotonic()))
                except subprocess.TimeoutExpired:
                    return Execution(
                        status="timeout", exit_code=None, stdout="", stderr=""
                    )
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
        state = self._owned(config, container, run)
        if state.get("Status") != "exited":
            raise ToolFailure("Container did not exit cleanly")
        code = state["ExitCode"]
        if type(code) is not int:
            raise ToolFailure("Missing exit code")
        return Execution(
            status="oom" if state.get("OOMKilled") else ("failed" if code else "ok"),
            exit_code=code,
            stdout=self.credentials.scrub_text(buffers[0].decode(errors="replace"))[
                :CAP
            ],
            stderr=self.credentials.scrub_text(buffers[1].decode(errors="replace"))[
                :CAP
            ],
        )
