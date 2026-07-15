from __future__ import annotations

import pytest

from waypoint.engine import NotAwaitingApprovalError, UnknownRunError, WorkflowEngine
from waypoint.models import ApprovalStepSpec, LLMStepSpec, RunStatus, StepStatus, WorkflowSpec


def _workflow(*steps) -> WorkflowSpec:  # type: ignore[no-untyped-def]
    return WorkflowSpec(name="demo", steps=list(steps))


def test_simple_llm_workflow_completes(store, claude) -> None:
    workflow = _workflow(
        LLMStepSpec(name="draft", prompt="Write about {{steps.topic}}"),
    )
    engine = WorkflowEngine(store, claude)

    run_id = engine.start(workflow)
    run = store.load_run(run_id)

    assert run is not None
    assert run.status == RunStatus.COMPLETED
    assert run.results["draft"].status == StepStatus.COMPLETED
    assert claude.calls[0][0] == "Write about {{steps.topic}}"


def test_steps_chain_via_template_substitution(store, claude) -> None:
    claude.responses = {"draft prompt": "DRAFT OUTPUT"}
    workflow = _workflow(
        LLMStepSpec(name="draft", prompt="draft prompt"),
        LLMStepSpec(name="polish", prompt="Polish this: {{steps.draft.output}}"),
    )
    engine = WorkflowEngine(store, claude)

    run_id = engine.start(workflow)

    assert claude.calls[1][0] == "Polish this: DRAFT OUTPUT"
    run = store.load_run(run_id)
    assert run.results["polish"].status == StepStatus.COMPLETED


def test_approval_gate_pauses_run(store, claude) -> None:
    workflow = _workflow(
        LLMStepSpec(name="draft", prompt="draft"),
        ApprovalStepSpec(name="review", message="Approve?"),
        LLMStepSpec(name="publish", prompt="publish {{steps.draft.output}}"),
    )
    engine = WorkflowEngine(store, claude)

    run_id = engine.start(workflow)
    run = store.load_run(run_id)

    assert run.status == RunStatus.AWAITING_APPROVAL
    assert run.results["review"].status == StepStatus.AWAITING_APPROVAL
    assert "publish" not in run.results
    assert len(claude.calls) == 1  # publish step must not have run yet


def test_approving_resumes_the_run(store, claude) -> None:
    workflow = _workflow(
        LLMStepSpec(name="draft", prompt="draft"),
        ApprovalStepSpec(name="review", message="Approve?"),
        LLMStepSpec(name="publish", prompt="publish {{steps.draft.output}}"),
    )
    engine = WorkflowEngine(store, claude)
    run_id = engine.start(workflow)

    run = engine.approve(workflow, run_id, approved=True)

    assert run.status == RunStatus.COMPLETED
    assert run.results["publish"].status == StepStatus.COMPLETED
    assert len(claude.calls) == 2


def test_rejecting_fails_the_run_without_running_later_steps(store, claude) -> None:
    workflow = _workflow(
        LLMStepSpec(name="draft", prompt="draft"),
        ApprovalStepSpec(name="review", message="Approve?"),
        LLMStepSpec(name="publish", prompt="publish"),
    )
    engine = WorkflowEngine(store, claude)
    run_id = engine.start(workflow)

    run = engine.approve(workflow, run_id, approved=False, note="not good enough")

    assert run.status == RunStatus.FAILED
    assert run.results["review"].status == StepStatus.REJECTED
    assert "publish" not in run.results
    events = store.get_audit_log(run_id)
    assert any(e.event_type == "approval_denied" and e.detail == "not good enough" for e in events)


def test_approve_when_not_awaiting_raises(store, claude) -> None:
    workflow = _workflow(LLMStepSpec(name="draft", prompt="draft"))
    engine = WorkflowEngine(store, claude)
    run_id = engine.start(workflow)

    with pytest.raises(NotAwaitingApprovalError):
        engine.approve(workflow, run_id, approved=True)


def test_resume_skips_already_completed_steps(store, claude) -> None:
    workflow = _workflow(
        LLMStepSpec(name="draft", prompt="draft"),
        ApprovalStepSpec(name="review", message="Approve?"),
        LLMStepSpec(name="publish", prompt="publish"),
    )
    engine = WorkflowEngine(store, claude)
    run_id = engine.start(workflow)

    # Simulate a fresh process: new engine instance, same durable store.
    new_engine = WorkflowEngine(store, claude)
    new_engine.resume(workflow, run_id)

    # draft should not be re-run since it was already checkpointed as completed
    assert len(claude.calls) == 1
    assert claude.calls[0][0] == "draft"


def test_step_failure_marks_run_failed_and_stops(store, claude) -> None:
    claude.responses = {"boom": "n/a"}
    claude.fail_on = {"boom"}
    workflow = _workflow(
        LLMStepSpec(name="explode", prompt="boom"),
        LLMStepSpec(name="never", prompt="never runs"),
    )
    engine = WorkflowEngine(store, claude)

    run_id = engine.start(workflow)
    run = store.load_run(run_id)

    assert run.status == RunStatus.FAILED
    assert run.results["explode"].status == StepStatus.FAILED
    assert "never" not in run.results


def test_resume_unknown_run_raises(store, claude) -> None:
    workflow = _workflow(LLMStepSpec(name="draft", prompt="draft"))
    engine = WorkflowEngine(store, claude)

    with pytest.raises(UnknownRunError):
        engine.resume(workflow, "does-not-exist")


def test_audit_trail_records_full_lifecycle(store, claude) -> None:
    workflow = _workflow(
        LLMStepSpec(name="draft", prompt="draft"),
        ApprovalStepSpec(name="review", message="Approve?"),
    )
    engine = WorkflowEngine(store, claude)
    run_id = engine.start(workflow)
    engine.approve(workflow, run_id, approved=True)

    event_types = [e.event_type for e in store.get_audit_log(run_id)]
    assert event_types == [
        "run_started",
        "step_started",
        "step_completed",
        "approval_requested",
        "approval_granted",
        "run_completed",
    ]


def test_template_referencing_missing_step_raises(store, claude) -> None:
    workflow = _workflow(LLMStepSpec(name="only", prompt="{{steps.nope.output}}"))
    engine = WorkflowEngine(store, claude)

    with pytest.raises(KeyError):
        engine.start(workflow)
