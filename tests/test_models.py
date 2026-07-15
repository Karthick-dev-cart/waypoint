from __future__ import annotations

from waypoint.models import ApprovalStepSpec, LLMStepSpec, WorkflowSpec


def test_workflow_spec_parses_discriminated_steps() -> None:
    workflow = WorkflowSpec.model_validate(
        {
            "name": "demo",
            "steps": [
                {"type": "llm", "name": "draft", "prompt": "Write a haiku."},
                {"type": "approval", "name": "review", "message": "Approve the haiku?"},
            ],
        }
    )

    assert isinstance(workflow.steps[0], LLMStepSpec)
    assert isinstance(workflow.steps[1], ApprovalStepSpec)
    assert workflow.steps[0].name == "draft"
    assert workflow.steps[1].message == "Approve the haiku?"
