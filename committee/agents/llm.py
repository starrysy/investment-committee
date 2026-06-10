"""Single adapter over the OpenAI Agents SDK.

This is the only module in the package that imports ``agents`` directly. Agent
code depends on the :class:`LLMRunner` protocol and the helpers below, so the
underlying SDK can be swapped without touching every agent.
"""
from __future__ import annotations

from typing import Any, Protocol, Sequence, cast

from agents import Agent, Runner, function_tool

__all__ = ["LLMRunner", "DEFAULT_RUNNER", "build_agent", "run_text", "function_tool"]


class LLMRunner(Protocol):
    """Anything that can run an SDK agent synchronously (the real ``Runner`` or a fake)."""

    def run_sync(self, agent: Any, run_input: Any, /, *, max_turns: int) -> Any: ...


# ``Runner`` exposes ``run_sync`` as a classmethod, so the class itself satisfies the
# protocol structurally; cast keeps that explicit for type checkers.
DEFAULT_RUNNER: LLMRunner = cast(LLMRunner, Runner)


def build_agent(name: str, instructions: str, model: str, tools: Sequence[Any] | None = None) -> Agent:
    """Construct an SDK agent, passing ``tools`` only when provided."""
    if tools is None:
        return Agent(name=name, instructions=instructions, model=model)
    return Agent(name=name, instructions=instructions, model=model, tools=list(tools))


def run_text(runner: LLMRunner | None, agent: Any, run_input: Any, max_turns: int = 1) -> str:
    """Run ``agent`` and return its final output as stripped text."""
    active = runner or DEFAULT_RUNNER
    result = active.run_sync(agent, run_input, max_turns=max_turns)
    return str(result.final_output or "").strip()
