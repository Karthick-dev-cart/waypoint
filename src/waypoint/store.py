from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Protocol

from waypoint.models import AuditEvent, RunState


class StateStore(Protocol):
    """Durable storage for run state and the audit trail.

    `save_run` is called after every step as a checkpoint, so a run can be
    resumed from exactly where it left off after a crash or restart.
    """

    def save_run(self, run: RunState) -> None: ...

    def load_run(self, run_id: str) -> RunState | None: ...

    def list_runs(self) -> list[RunState]: ...

    def append_audit(self, event: AuditEvent) -> None: ...

    def get_audit_log(self, run_id: str) -> list[AuditEvent]: ...


_SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    state_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    event_json TEXT NOT NULL
);
"""


class SQLiteStateStore:
    """Default StateStore backed by a local SQLite file."""

    def __init__(self, db_path: Path) -> None:
        self._db_path = db_path
        db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = self._connect()
        try:
            conn.executescript(_SCHEMA)
            conn.commit()
        finally:
            conn.close()

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self._db_path)

    def save_run(self, run: RunState) -> None:
        conn = self._connect()
        try:
            conn.execute(
                "INSERT INTO runs (run_id, state_json) VALUES (?, ?) "
                "ON CONFLICT(run_id) DO UPDATE SET state_json = excluded.state_json",
                (run.run_id, run.model_dump_json()),
            )
            conn.commit()
        finally:
            conn.close()

    def load_run(self, run_id: str) -> RunState | None:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT state_json FROM runs WHERE run_id = ?", (run_id,)
            ).fetchone()
        finally:
            conn.close()
        if row is None:
            return None
        return RunState.model_validate_json(row[0])

    def list_runs(self) -> list[RunState]:
        conn = self._connect()
        try:
            rows = conn.execute("SELECT state_json FROM runs").fetchall()
        finally:
            conn.close()
        return [RunState.model_validate_json(r[0]) for r in rows]

    def append_audit(self, event: AuditEvent) -> None:
        conn = self._connect()
        try:
            conn.execute(
                "INSERT INTO audit_log (run_id, event_json) VALUES (?, ?)",
                (event.run_id, event.model_dump_json()),
            )
            conn.commit()
        finally:
            conn.close()

    def get_audit_log(self, run_id: str) -> list[AuditEvent]:
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT event_json FROM audit_log WHERE run_id = ? ORDER BY id",
                (run_id,),
            ).fetchall()
        finally:
            conn.close()
        return [AuditEvent.model_validate_json(r[0]) for r in rows]


class InMemoryStateStore:
    """A StateStore for tests: no filesystem, no sqlite."""

    def __init__(self) -> None:
        self._runs: dict[str, RunState] = {}
        self._audit: list[AuditEvent] = []

    def save_run(self, run: RunState) -> None:
        self._runs[run.run_id] = run.model_copy(deep=True)

    def load_run(self, run_id: str) -> RunState | None:
        run = self._runs.get(run_id)
        return run.model_copy(deep=True) if run else None

    def list_runs(self) -> list[RunState]:
        return [r.model_copy(deep=True) for r in self._runs.values()]

    def append_audit(self, event: AuditEvent) -> None:
        self._audit.append(event)

    def get_audit_log(self, run_id: str) -> list[AuditEvent]:
        return [e for e in self._audit if e.run_id == run_id]
