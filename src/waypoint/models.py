from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Annotated, Literal

from pydantic import BaseModel, Field


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class StepStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    AWAITING_APPROVAL = "awaiting_approval"
    REJECTED = "rejected"


class RunStatus(str, Enum):
    RUNNING = "running"
    AWAITING_APPROVAL = "awaiting_approval"
    COMPLETED = "completed"
    FAILED = "failed"


class LLMStepSpec(BaseModel):
    """A step that sends a rendered prompt to Claude and stores the text response."""

    type: Literal["llm"] = "llm"
    name: str
    prompt: str
    system: str | None = None


class ApprovalStepSpec(BaseModel):
    """A step that pauses the run until a human calls `approve` or `reject`."""

    type: Literal["approval"] = "approval"
    name: str
    message: str


StepSpec = Annotated[LLMStepSpec | ApprovalStepSpec, Field(discriminator="type")]


class WorkflowSpec(BaseModel):
    name: str
    steps: list[StepSpec]


class StepResult(BaseModel):
    name: str
    status: StepStatus
    output: str | None = None
    error: str | None = None
    started_at: datetime
    completed_at: datetime | None = None


class RunState(BaseModel):
    run_id: str
    workflow_name: str
    status: RunStatus
    results: dict[str, StepResult] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime


class AuditEvent(BaseModel):
    run_id: str
    timestamp: datetime
    event_type: str
    step_name: str | None = None
    detail: str | None = None
