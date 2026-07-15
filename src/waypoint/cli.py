from __future__ import annotations

from pathlib import Path

import typer
import yaml
from rich.console import Console
from rich.table import Table

from waypoint.claude_client import AnthropicStepRunner
from waypoint.engine import NotAwaitingApprovalError, UnknownRunError, WorkflowEngine
from waypoint.models import RunState, WorkflowSpec
from waypoint.store import SQLiteStateStore

app = typer.Typer(add_completion=False, help="Run durable, checkpointed Claude workflows.")
console = Console()

DEFAULT_DB = Path(".waypoint/state.db")


def _load_workflow(path: Path) -> WorkflowSpec:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    return WorkflowSpec.model_validate(raw)


def _engine(db: Path) -> WorkflowEngine:
    return WorkflowEngine(SQLiteStateStore(db), AnthropicStepRunner())


def _print_run(run: RunState) -> None:
    table = Table(title=f"Run {run.run_id}")
    table.add_column("Step")
    table.add_column("Status")
    table.add_column("Output / Error")
    for name, result in run.results.items():
        detail = result.output or result.error or ""
        if len(detail) > 120:
            detail = detail[:117] + "..."
        table.add_row(name, result.status.value, detail)
    console.print(table)
    console.print(f"[bold]Run status:[/bold] {run.status.value}")


@app.command()
def run(
    workflow_file: Path = typer.Argument(..., help="Path to a workflow YAML file."),
    db: Path = typer.Option(DEFAULT_DB, help="Path to the SQLite state database."),
) -> None:
    """Start a new run of WORKFLOW_FILE."""
    workflow = _load_workflow(workflow_file)
    engine = _engine(db)
    run_id = engine.start(workflow)
    console.print(f"[green]Started run[/green] {run_id}")
    state = SQLiteStateStore(db).load_run(run_id)
    if state is not None:
        _print_run(state)


@app.command()
def resume(
    run_id: str = typer.Argument(...),
    workflow_file: Path = typer.Argument(..., help="Path to the workflow YAML file."),
    db: Path = typer.Option(DEFAULT_DB, help="Path to the SQLite state database."),
) -> None:
    """Resume RUN_ID from its last checkpoint."""
    workflow = _load_workflow(workflow_file)
    engine = _engine(db)
    try:
        state = engine.resume(workflow, run_id)
    except UnknownRunError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(1) from exc
    _print_run(state)


@app.command()
def approve(
    run_id: str = typer.Argument(...),
    workflow_file: Path = typer.Argument(..., help="Path to the workflow YAML file."),
    reject: bool = typer.Option(False, "--reject", help="Reject instead of approve."),
    note: str = typer.Option(None, help="Optional note recorded in the audit log."),
    db: Path = typer.Option(DEFAULT_DB, help="Path to the SQLite state database."),
) -> None:
    """Approve or reject the pending approval gate on RUN_ID, then continue."""
    workflow = _load_workflow(workflow_file)
    engine = _engine(db)
    try:
        state = engine.approve(workflow, run_id, approved=not reject, note=note)
    except (UnknownRunError, NotAwaitingApprovalError) as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(1) from exc
    _print_run(state)


@app.command()
def status(
    run_id: str = typer.Argument(...),
    db: Path = typer.Option(DEFAULT_DB, help="Path to the SQLite state database."),
) -> None:
    """Show the current state of RUN_ID."""
    state = SQLiteStateStore(db).load_run(run_id)
    if state is None:
        console.print(f"[red]No run with id {run_id}[/red]")
        raise typer.Exit(1)
    _print_run(state)


@app.command()
def audit(
    run_id: str = typer.Argument(...),
    db: Path = typer.Option(DEFAULT_DB, help="Path to the SQLite state database."),
) -> None:
    """Print the audit trail for RUN_ID."""
    events = SQLiteStateStore(db).get_audit_log(run_id)
    table = Table(title=f"Audit log for {run_id}")
    table.add_column("Timestamp")
    table.add_column("Event")
    table.add_column("Step")
    table.add_column("Detail")
    for event in events:
        table.add_row(
            event.timestamp.isoformat(),
            event.event_type,
            event.step_name or "",
            event.detail or "",
        )
    console.print(table)


def main() -> None:
    app()


if __name__ == "__main__":
    main()
