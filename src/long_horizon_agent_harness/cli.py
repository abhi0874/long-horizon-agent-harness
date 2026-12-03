"""Local single-owner commands. Execute, safely resume or replay a private run."""

from collections.abc import Iterator
from contextlib import ExitStack, closing, contextmanager
from pathlib import Path
from typing import Annotated

import typer

from .adapters import HTTPProvider
from .command_service import create_run, execution_engine, operator_stop
from .command_service import opened as opened
from .config import load_config
from .engine import Target
from .ollama import Ollama
from .providers import ProviderError, ProviderRequest, ProviderResponse
from .replay import replay as replay_run
from .repository import Conflict, Repository
from .safety import Credentials
from .state import Delegation, RunStatus, canonical
from .trace import export as export_trace
from .workspace import Workspace

app = typer.Typer(pretty_exceptions_enable=False, no_args_is_help=True)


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
    jobs = []
    try:
        for file in delegation or ():
            with file.open("rb") as stream:
                payload = stream.read(65537)
            if len(payload) > 65536:
                raise ValueError
            jobs.append(Delegation.model_validate_json(payload))
        targets = []
        for entry in subtask or ():
            child, _, checksum = entry.partition("=")
            targets.append(Target(path=child, sha256=checksum))
        create_run(
            directory,
            config,
            creds,
            goal,
            Target(path=path, sha256=sha256),
            allow or ["write_file"],
            require_approval or [],
            targets,
            fetch_prefix or [],
            jobs,
        )
    except Conflict as exc:
        raise typer.BadParameter(str(exc)) from None
    except (ValueError, OSError):
        raise typer.BadParameter("Invalid submission or private directory") from None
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
        workspace = stack.enter_context(closing(Workspace(directory / "blobs")))
        engine = execution_engine(
            repo,
            creds,
            workspace,
            LocalProvider(),
            http_provider=HTTPProvider,
            recovering=recovering,
            approval=approval,
        )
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
        operator_stop(repo, "cancel", "")
        report(repo)


@app.command()
def approve(directory: Path, approval_id: str) -> None:
    """Grant the exact pending proposal and continue under the same owner."""
    drive(directory, approval_id)


@app.command()
def deny(directory: Path, approval_id: str) -> None:
    with session(directory) as (repo, _):
        operator_stop(repo, "deny", approval_id)
        report(repo)
