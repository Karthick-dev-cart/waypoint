from __future__ import annotations

import re
from uuid import uuid4

from waypoint.claude_client import ClaudeClient
from waypoint.models import (
    ApprovalStepSpec,
    AuditEvent,
    LLMStepSpec,
    RunState,
    RunStatus,
    StepResult,
    StepStatus,
    WorkflowSpec,
    utcnow,
)
from waypoint.store import StateStore

_TEMPLATE_RE = re.compile(r"\{\{\s*steps\.([a-zA-Z0-9_-]+)\.output\s*\}\}")


class UnknownRunError(Exception):
    pass


class NotAwaitingApprovalError(Exception):
    pass


class WorkflowEngine:
    """Executes a WorkflowSpec step by step, checkpointing state after every
    step so a run can be resumed from exactly where it left off, and pausing
    at approval gates until a human explicitly approves or rejects."""

    def __init__(self, store: StateStore, claude: ClaudeClient) -> None:
        self._store = store
        self._claude = claude

    def start(self, workflow: WorkflowSpec) -> str:
        run_id = uuid4().hex
        now = utcnow()
        run = RunState(
            run_id=run_id,
            workflow_name=workflow.name,
            status=RunStatus.RUNNING,
            created_at=now,
            updated_at=now,
        )
        self._store.save_run(run)
        self._audit(run_id, "run_started")
        self._advance(workflow, run)
        return run_id

    def resume(self, workflow: WorkflowSpec, run_id: str) -> RunState:
        run = self._require_run(run_id)
        self._advance(workflow, run)
        return self._require_run(run_id)

    def approve(
        self, workflow: WorkflowSpec, run_id: str, *, approved: bool, note: str | None = None
    ) -> RunState:
        run = self._require_run(run_id)
        pending = self._pending_approval_step(run)
        if pending is None:
            raise NotAwaitingApprovalError(f"run {run_id} is not awaiting approval")

        result = run.results[pending]
        if approved:
            result.status = StepStatus.COMPLETED
            result.completed_at = utcnow()
            run.updated_at = utcnow()
            self._store.save_run(run)
            self._audit(run_id, "approval_granted", pending, note)
            self._advance(workflow, run)
        else:
            result.status = StepStatus.REJECTED
            result.completed_at = utcnow()
            run.status = RunStatus.FAILED
            run.updated_at = utcnow()
            self._store.save_run(run)
            self._audit(run_id, "approval_denied", pending, note)

        return self._require_run(run_id)

    def _advance(self, workflow: WorkflowSpec, run: RunState) -> None:
        for step in workflow.steps:
            existing = run.results.get(step.name)
            if existing is not None and existing.status == StepStatus.COMPLETED:
                continue

            if isinstance(step, ApprovalStepSpec):
                if existing is not None and existing.status == StepStatus.AWAITING_APPROVAL:
                    return  # still waiting on a human
                run.results[step.name] = StepResult(
                    name=step.name, status=StepStatus.AWAITING_APPROVAL, started_at=utcnow()
                )
                run.status = RunStatus.AWAITING_APPROVAL
                run.updated_at = utcnow()
                self._store.save_run(run)
                self._audit(run.run_id, "approval_requested", step.name, step.message)
                return

            assert isinstance(step, LLMStepSpec)
            self._audit(run.run_id, "step_started", step.name)
            prompt = self._render(step.prompt, run)
            try:
                output = self._claude.run_step(prompt=prompt, system=step.system)
            except Exception as exc:  # noqa: BLE001 - any provider failure fails the run, not the process
                run.results[step.name] = StepResult(
                    name=step.name,
                    status=StepStatus.FAILED,
                    error=str(exc),
                    started_at=utcnow(),
                    completed_at=utcnow(),
                )
                run.status = RunStatus.FAILED
                run.updated_at = utcnow()
                self._store.save_run(run)
                self._audit(run.run_id, "step_failed", step.name, str(exc))
                return

            run.results[step.name] = StepResult(
                name=step.name,
                status=StepStatus.COMPLETED,
                output=output,
                started_at=utcnow(),
                completed_at=utcnow(),
            )
            run.updated_at = utcnow()
            self._store.save_run(run)  # checkpoint: safe to crash after this line
            self._audit(run.run_id, "step_completed", step.name)

        run.status = RunStatus.COMPLETED
        run.updated_at = utcnow()
        self._store.save_run(run)
        self._audit(run.run_id, "run_completed")

    def _render(self, template: str, run: RunState) -> str:
        def replace(match: re.Match[str]) -> str:
            step_name = match.group(1)
            result = run.results.get(step_name)
            if result is None or result.output is None:
                raise KeyError(f"step '{step_name}' has no output to reference")
            return result.output

        return _TEMPLATE_RE.sub(replace, template)

    def _pending_approval_step(self, run: RunState) -> str | None:
        for name, result in run.results.items():
            if result.status == StepStatus.AWAITING_APPROVAL:
                return name
        return None

    def _require_run(self, run_id: str) -> RunState:
        run = self._store.load_run(run_id)
        if run is None:
            raise UnknownRunError(f"no run with id {run_id}")
        return run

    def _audit(
        self, run_id: str, event_type: str, step_name: str | None = None, detail: str | None = None
    ) -> None:
        self._store.append_audit(
            AuditEvent(
                run_id=run_id,
                timestamp=utcnow(),
                event_type=event_type,
                step_name=step_name,
                detail=detail,
            )
        )
