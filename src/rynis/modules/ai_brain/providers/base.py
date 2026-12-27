"""Provider-agnostic AI Brain contracts and response models."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

ToolExecutor = Callable[[str, dict[str, Any]], dict[str, Any]]
ToolEventCallback = Callable[[str, dict[str, Any], dict[str, Any]], None]  # name, args, result


@dataclass(frozen=True)
class SourceLink:
    """Verified citation link returned by web-grounded AI research."""

    title: str
    url: str


@dataclass(frozen=True)
class ConversationTurn:
    """Single normalized turn sent to an AI provider."""

    role: str  # "user" | "model"
    text: str


@dataclass(frozen=True)
class BrainResponse:
    """Structured reply returned by `AIBrain`."""

    text: str
    model: str
    latency_ms: int
    used_web_search: bool = False
    sources: list[SourceLink] = field(default_factory=list)
    plan_steps: list[str] = field(default_factory=list)
    tool_calls: list[dict[str, Any]] = field(default_factory=list)


class BrainError(RuntimeError):
    """Classified, secret-safe error raised by an AI provider."""

    def __init__(self, code: str, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code


class AIProviderProtocol(Protocol):
    """Interface implemented by Gemini and future LLM providers."""

    def is_configured(self) -> bool: ...

    def generate(
        self,
        *,
        turns: list[ConversationTurn],
        system_instruction: str,
        model: str,
        temperature: float,
        max_output_tokens: int,
        enable_web_search: bool,
        tool_declarations: list[dict[str, Any]] | None = None,
        tool_executor: ToolExecutor | None = None,
        on_tool_event: ToolEventCallback | None = None,
    ) -> BrainResponse: ...

    def test_connection(self, model: str) -> tuple[bool, str]: ...
