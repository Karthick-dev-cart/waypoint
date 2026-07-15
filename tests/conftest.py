from __future__ import annotations

import pytest

from waypoint.store import InMemoryStateStore


class FakeClaudeClient:
    """A ClaudeClient that returns canned responses without hitting the API."""

    def __init__(self, responses: dict[str, str] | None = None) -> None:
        self.responses = responses or {}
        self.calls: list[tuple[str, str | None]] = []
        self.fail_on: set[str] = set()

    def run_step(self, *, prompt: str, system: str | None = None) -> str:
        self.calls.append((prompt, system))
        for marker, _ in self.responses.items():
            if marker in prompt and marker in self.fail_on:
                raise RuntimeError(f"simulated failure for {marker}")
        for marker, response in self.responses.items():
            if marker in prompt:
                return response
        return f"response to: {prompt}"


@pytest.fixture
def store() -> InMemoryStateStore:
    return InMemoryStateStore()


@pytest.fixture
def claude() -> FakeClaudeClient:
    return FakeClaudeClient()
