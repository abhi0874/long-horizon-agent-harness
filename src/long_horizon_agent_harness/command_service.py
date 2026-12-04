"""Local single-owner commands. Execute, safely resume or replay a private run."""

import os
import stat
import uuid
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager, nullcontext
from pathlib import Path

from .config import RunConfig, container_mode, load_config
from .engine import POLICY, Engine, Target, wall_us
from .ollama import MODEL, MODEL_DIGEST
from .ownership import Owner
from .providers import Provider
from .replay import operator_decision
from .repository import Conflict, Repository
from .research import Research
from .safety import Credentials
from .sandbox import Sandbox
from .state import Delegation, Metadata, RunStatus, TaskSpec, digest
from .tools import Registry
from .workspace import Workspace, parts


@contextmanager
def opened(
    directory: Path, credentials: Credentials, *, writer: bool
) -> Iterator[Repository]:
    fd = os.open(directory, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o077:
            raise ValueError("Run directory must be private")
        owner = Owner(directory)
        with owner.hold() if writer else nullcontext():
            repo = Repository(
                directory / "state.db", credentials, readonly=not writer, owner=owner
            )
            with closing(repo):
                yield repo
    finally:
        os.close(fd)


def check_container_policy(provider: str, allowed: set[str] | frozenset[str]) -> None:
    if container_mode() is not None and (
        provider != "ollama"
        or not allowed <= {"write_file", "edit_file", "read_file", "list_directory"}
    ):
        raise Conflict("Container operation requires local Ollama and workspace tools")


def create_run(
    directory: Path,
    config: RunConfig,
    creds: Credentials,
    goal: str,
    target: Target,
    allow: list[str],
    require_approval: list[str],
    subtasks: list[Target],
    fetch_prefix: list[str],
    jobs: list[Delegation],
    *,
    staged: bool = False,
) -> None:
    if config.provider == "mock" or (
        config.provider == "ollama" and config.model != MODEL
    ):
        raise ValueError("Select a supported execution provider and model")
    path = target.path
    parts(path)
    allowed = sorted(set(allow))
    approval = sorted(set(require_approval or []))
    if (
        not set(allowed) <= Registry.specs.keys()
        or not set(approval) <= set(allowed)
        or ("fetch_url" in allowed and not fetch_prefix)
    ):
        raise ValueError("Invalid tool policy")
    check_container_policy(config.provider, set(allowed))
    if creds.scrub_text(goal) != goal or creds.scrub_text(path) != path:
        raise ValueError("Sensitive task")
    targets = []
    for item in subtasks:
        parts(item.path)
        targets.append(item.model_dump_json())
    scope = tuple(fetch_prefix or ())
    Research(creds, scope)
    if creds.redact(targets + list(scope)) != targets + list(scope):
        raise ValueError("Sensitive policy")
    if (
        len(jobs) > 16
        or len({job.name for job in jobs}) != len(jobs)
        or any(
            creds.redact(job.model_dump(mode="json")) != job.model_dump(mode="json")
            or not set(job.permitted_tools) <= set(allowed)
            for job in jobs
        )
    ):
        raise ValueError("Invalid delegation contract")
    directory.mkdir(mode=0o700, exist_ok=staged)
    (directory / "blobs").mkdir(mode=0o700)
    metadata = Metadata.for_checkout(
        Path.cwd(),
        model_digest=MODEL_DIGEST if config.provider == "ollama" else None,
        prompt_template_hash=digest(POLICY),
    ).model_copy(
        update={
            "delegations": tuple(jobs),
            "allowed_tools": tuple(allowed),
            "approval_tools": tuple(approval),
            "subtask_targets": tuple(targets),
            "fetch_scope": scope,
        }
    )
    with opened(directory, creds, writer=True) as repo:
        repo.create(
            uuid.uuid4().hex,
            goal,
            TaskSpec(
                id="deliver", description=goal, acceptance=target.model_dump_json()
            ),
            config,
            metadata,
            now=wall_us(),
        )


def execution_engine(
    repo: Repository,
    creds: Credentials,
    workspace: Workspace,
    local_provider: Provider,
    *,
    recovering: bool,
    approval: str | None,
    http_provider: Callable[[RunConfig, Credentials], Provider] | None = None,
    gemini_provider: Callable[[RunConfig, Credentials], Provider] | None = None,
) -> Engine:
    run = repo.run()
    if not recovering and approval is None and run.status != RunStatus.READY:
        raise Conflict("Execution requires a fresh ready run")
    frozen = RunConfig.model_validate(run.config)
    allowed = frozenset(run.metadata.allowed_tools)
    check_container_policy(frozen.provider, allowed)
    if container_mode() == "offline":
        raise Conflict("Execution requires the local Ollama Compose override")
    provider: Provider
    if frozen.provider == "gemini" and frozen.gemini_consent:
        if gemini_provider is None or not creds.gemini_api_key:
            raise Conflict("Gemini is not enabled in this service")
        provider = gemini_provider(frozen, creds)
    elif frozen.provider in {"gemini", "openai_compatible"}:
        if http_provider is None:
            raise Conflict("External adapter unavailable in this service")
        selected, _ = load_config()
        if (selected.provider, selected.endpoint, selected.model) != (
            frozen.provider,
            frozen.endpoint,
            frozen.model,
        ):
            raise Conflict("Provider selection differs from submission")
        provider = http_provider(frozen, creds)
    elif (
        frozen.provider == "ollama"
        and run.metadata.model_digest == MODEL_DIGEST
        and frozen.model == MODEL
    ):
        provider = local_provider
    else:
        raise Conflict("Unsupported run model")
    sandbox = (
        Sandbox(Path.home() / ".docker/run/docker.sock", creds)
        if allowed & {"run_python", "run_shell", "run_tests"}
        else None
    )
    registry = Registry(
        repo,
        workspace,
        creds,
        allowed,
        sandbox,
        Research(creds, run.metadata.fetch_scope),
    )
    engine = Engine(repo, registry, provider)
    return engine


def operator_stop(repo: Repository, action: str, approval: str = "") -> None:
    now = wall_us()
    repo.record("session", {"command": action, "approval": approval, "now": now})
    operator_decision(repo, action, approval, now)
