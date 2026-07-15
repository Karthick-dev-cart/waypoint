from __future__ import annotations

from typing import Any, Protocol

import anthropic


class ClaudeClient(Protocol):
    """Runs a single LLM step: render a prompt, return Claude's text response."""

    def run_step(self, *, prompt: str, system: str | None = None) -> str: ...


class AnthropicStepRunner:
    """Default ClaudeClient backed by the real Anthropic API.

    Uses adaptive thinking and streaming (via `get_final_message`), per the
    current API guidance for anything beyond a trivial single call.
    """

    def __init__(self, model: str = "claude-opus-4-8", max_tokens: int = 4096) -> None:
        self._client = anthropic.Anthropic()
        self._model = model
        self._max_tokens = max_tokens

    def run_step(self, *, prompt: str, system: str | None = None) -> str:
        kwargs: dict[str, Any] = {
            "model": self._model,
            "max_tokens": self._max_tokens,
            "thinking": {"type": "adaptive"},
            "messages": [{"role": "user", "content": prompt}],
        }
        if system:
            kwargs["system"] = system

        with self._client.messages.stream(**kwargs) as stream:
            message = stream.get_final_message()

        return next((block.text for block in message.content if block.type == "text"), "")
