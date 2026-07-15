from __future__ import annotations

from pathlib import Path

from waypoint.models import AuditEvent, RunState, RunStatus, StepResult, StepStatus, utcnow
from waypoint.store import SQLiteStateStore


def _make_run(run_id: str = "run-1") -> RunState:
    now = utcnow()
    return RunState(
        run_id=run_id,
        workflow_name="demo",
        status=RunStatus.RUNNING,
        results={
            "draft": StepResult(
                name="draft", status=StepStatus.COMPLETED, output="hello", started_at=now
            )
        },
        created_at=now,
        updated_at=now,
    )


def test_save_and_load_round_trips(tmp_path: Path) -> None:
    store = SQLiteStateStore(tmp_path / "state.db")
    run = _make_run()

    store.save_run(run)
    loaded = store.load_run(run.run_id)

    assert loaded is not None
    assert loaded.run_id == run.run_id
    assert loaded.results["draft"].output == "hello"


def test_save_run_upserts_on_conflict(tmp_path: Path) -> None:
    store = SQLiteStateStore(tmp_path / "state.db")
    run = _make_run()
    store.save_run(run)

    run.status = RunStatus.COMPLETED
    store.save_run(run)

    loaded = store.load_run(run.run_id)
    assert loaded is not None
    assert loaded.status == RunStatus.COMPLETED
    assert len(store.list_runs()) == 1


def test_load_missing_run_returns_none(tmp_path: Path) -> None:
    store = SQLiteStateStore(tmp_path / "state.db")
    assert store.load_run("does-not-exist") is None


def test_audit_log_preserves_insertion_order(tmp_path: Path) -> None:
    store = SQLiteStateStore(tmp_path / "state.db")
    run_id = "run-1"
    for i, event_type in enumerate(["run_started", "step_started", "step_completed"]):
        store.append_audit(
            AuditEvent(run_id=run_id, timestamp=utcnow(), event_type=event_type, detail=str(i))
        )

    log = store.get_audit_log(run_id)

    assert [e.event_type for e in log] == ["run_started", "step_started", "step_completed"]


def test_audit_log_is_scoped_to_run(tmp_path: Path) -> None:
    store = SQLiteStateStore(tmp_path / "state.db")
    store.append_audit(AuditEvent(run_id="run-a", timestamp=utcnow(), event_type="run_started"))
    store.append_audit(AuditEvent(run_id="run-b", timestamp=utcnow(), event_type="run_started"))

    assert len(store.get_audit_log("run-a")) == 1
    assert len(store.get_audit_log("run-b")) == 1
