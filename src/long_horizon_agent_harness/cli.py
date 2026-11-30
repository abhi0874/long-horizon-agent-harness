"""Local single-owner commands. Execute, safely resume or replay a private run."""

import os
import stat
import uuid
from collections.abc import Iterator
from contextlib import ExitStack, closing, contextmanager, nullcontext
from pathlib import Path
from typing import Annotated

import typer

from .adapters import HTTPProvider
from .config import RunConfig, container_mode, load_config
from .engine import POLICY, Engine, Target, wall_us
from .ollama import MODEL, MODEL_DIGEST, Ollama
from .ownership import Owner
from .providers import ProviderError, ProviderRequest, ProviderResponse
from .replay import operator_decision
from .replay import replay as replay_run
from .repository import Conflict, Repository
from .research import Research
from .safety import Credentials
from .sandbox import Sandbox
from .state import Delegation, Metadata, RunStatus, TaskSpec, canonical, digest
from .tools import Registry
from .trace import export as export_trace
from .workspace import Workspace, parts

app = typer.Typer(pretty_exceptions_enable=False, no_args_is_help=True)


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


@app.command()
def submit(
    directory: Path,
    goal: str,
    path: str,
    sha256: str,
    allow: Annotated[list[str] | None, typer.Option()] = None,
    subtask: Annotated[
        list[str] | None, typer.Option(help="Additional authorized path=sha256")
    ] = None,
    delegation: Annotated[
        list[Path] | None, typer.Option(help="Operator-scoped delegation JSON file")
    ] = None,
    fetch_prefix: Annotated[list[str] | None, typer.Option()] = None,
    require_approval: Annotated[list[str] | None, typer.Option()] = None,
) -> None:
    """Create a new private run with an operator-defined exact artifact validator."""
    config, creds = load_config()
    if config.provider == "mock" or (
        config.provider == "ollama" and config.model != MODEL
    ):
        raise typer.BadParameter("Select a supported execution provider and model")
    target = Target(path=path, sha256=sha256)
    parts(path)
    allowed = sorted(set(allow or ["write_file"]))
    approval = sorted(set(require_approval or []))
    if (
        not set(allowed) <= Registry.specs.keys()
        or not set(approval) <= set(allowed)
        or ("fetch_url" in allowed and not fetch_prefix)
    ):
        raise typer.BadParameter("Invalid tool policy")
    try:
        check_container_policy(config.provider, set(allowed))
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from None
    if creds.scrub_text(goal) != goal or creds.scrub_text(path) != path:
        raise typer.BadParameter("Sensitive task")
    targets = []
    for entry in subtask or []:
        child, _, checksum = entry.partition("=")
        parts(child)
        targets.append(Target(path=child, sha256=checksum).model_dump_json())
    scope = tuple(fetch_prefix or ())
    Research(creds, scope)
    if creds.redact(targets + list(scope)) != targets + list(scope):
        raise typer.BadParameter("Sensitive policy")
    jobs: list[Delegation] = []
    for file in delegation or ():
        try:
            with file.open("rb") as stream:
                payload = stream.read(65537)
            if len(payload) > 65536:
                raise ValueError
            job = Delegation.model_validate_json(payload)
            public = job.model_dump(mode="json")
            if (
                creds.redact(public) != public
                or not set(job.permitted_tools) <= set(allowed)
                or any(j.name == job.name for j in jobs)
                or len(jobs) >= 16
            ):
                raise ValueError
            jobs.append(job)
        except (OSError, ValueError):
            raise typer.BadParameter("Invalid delegation contract") from None
    directory.mkdir(mode=0o700)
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
        typer.echo("ready")


def report(repo: Repository) -> None:
    run = repo.run()
    typer.echo(
        canonical(
            {
                "state": run.status.value,
                "reason": run.reason,
                "budget": run.budget.model_dump(),
                "tasks": [t.model_dump(mode="json") for t in repo.tasks()],
                "artifacts": [a.model_dump() for a in repo.artifacts()],
                "pending": [
                    {
                        "id": a.id,
                        "operation": repo.operation(a.operation_id).model_dump(
                            mode="json"
                        ),
                    }
                    for a in repo.approvals()
                    if a.status == "pending"
                ],
            }
        )
    )


@contextmanager
def session(
    directory: Path, writer: bool = True
) -> Iterator[tuple[Repository, Credentials]]:
    _, creds = load_config()
    if not (directory / "state.db").is_file():
        raise typer.BadParameter("Run database missing")
    try:
        with opened(directory, creds, writer=writer) as repo:
            yield repo, creds
    except (ValueError, OSError, ProviderError) as exc:
        raise typer.BadParameter(
            str(exc)
            if isinstance(exc, (Conflict, ProviderError))
            else "Invalid run or local service configuration"
        ) from None


class LocalProvider:
    def generate(self, request: ProviderRequest) -> ProviderResponse:
        return Ollama().generate(request)


def drive(
    directory: Path, approval: str | None = None, *, recovering: bool = False
) -> None:
    with session(directory) as (repo, creds), ExitStack() as stack:
        run = repo.run()
        if not recovering and approval is None and run.status != RunStatus.READY:
            raise Conflict("Execution requires a fresh ready run")
        frozen = RunConfig.model_validate(run.config)
        allowed = frozenset(run.metadata.allowed_tools)
        check_container_policy(frozen.provider, allowed)
        if container_mode() == "offline":
            raise Conflict("Execution requires the local Ollama Compose override")
        provider: LocalProvider | HTTPProvider
        if frozen.provider in {"gemini", "openai_compatible"}:
            selected, _ = load_config()
            if (selected.provider, selected.endpoint, selected.model) != (
                frozen.provider,
                frozen.endpoint,
                frozen.model,
            ):
                raise Conflict("Provider selection differs from submission")
            provider = HTTPProvider(frozen, creds)
        elif (
            frozen.provider == "ollama"
            and run.metadata.model_digest == MODEL_DIGEST
            and frozen.model == MODEL
        ):
            provider = LocalProvider()
        else:
            raise Conflict("Unsupported run model")
        workspace = Workspace(directory / "blobs")
        stack.callback(workspace.close)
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
        if recovering:
            engine.resume()
        elif approval is None:
            engine.start()
        else:
            engine.decide(approval, True)
        report(repo)
        if repo.run().status in {RunStatus.FAILED, RunStatus.EXHAUSTED}:
            raise typer.Exit(1)


@app.command()
def execute(directory: Path) -> None:
    """Execute a ready run under exclusive local ownership."""
    drive(directory)


@app.command()
def resume(directory: Path) -> None:
    """Reconcile a crashed run under exclusive ownership and continue eligible work."""
    drive(directory, recovering=True)


@app.command()
def replay(directory: Path) -> None:
    """Compare recorded decisions in an isolated offline database."""
    with (
        session(directory, False) as (repo, creds),
        closing(Workspace(directory / "blobs")) as blobs,
    ):
        count = replay_run(repo, blobs, creds)
        typer.echo(f"Replay matched {count} committed events")


@app.command()
def trace(directory: Path, output: Path) -> None:
    """Export a private offline HTML view to a new file outside the run."""
    with session(directory, writer=False) as (repo, creds):
        try:
            export_trace(directory, output, repo, creds)
        except FileExistsError:
            raise typer.BadParameter("Trace output already exists") from None
        except ValueError:
            raise typer.BadParameter("Invalid trace output or recorded data") from None
    typer.echo("Trace exported")


@app.command()
def status(directory: Path) -> None:
    with session(directory, False) as (repo, _):
        report(repo)


@app.command()
def cancel(directory: Path) -> None:
    with session(directory) as (repo, _):
        now = wall_us()
        repo.record("session", {"command": "cancel", "approval": "", "now": now})
        operator_decision(repo, "cancel", "", now)
        report(repo)


@app.command()
def approve(directory: Path, approval_id: str) -> None:
    """Grant the exact pending proposal and continue under the same owner."""
    drive(directory, approval_id)


@app.command()
def deny(directory: Path, approval_id: str) -> None:
    with session(directory) as (repo, _):
        now = wall_us()
        repo.record("session", {"command": "deny", "approval": approval_id, "now": now})
        operator_decision(repo, "deny", approval_id, now)
        report(repo)
