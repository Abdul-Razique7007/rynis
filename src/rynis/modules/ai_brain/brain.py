"""Modular AI Brain orchestrator for RYNIS (Gemini-only, no PySide6 imports).

Manages:
- Google Gemini API provider (`GeminiProvider`)
- Multi-turn conversation context window & follow-up continuity
- Grounded Web Research with safe citation links
- Intelligent task-plan step extraction
- Connection status & secret-safe error handling
"""

from __future__ import annotations

import logging
import threading

from collections.abc import Callable
from typing import Any

from rynis.core.models import BrainConfig, BrainStatus
from rynis.modules.ai_brain.planner import TaskPlanner
from rynis.modules.ai_brain.prompts.system_prompt import RYNIS_SYSTEM_INSTRUCTION
from rynis.modules.ai_brain.providers.base import (
    AIProviderProtocol,
    BrainError,
    BrainResponse,
    ConversationTurn,
    ToolEventCallback,
    ToolExecutor,
)
from rynis.modules.ai_brain.providers.gemini_provider import GeminiProvider
from rynis.modules.web_research.service import WebResearchService

_logger = logging.getLogger(__name__)


class AIBrain:
    """Thread-safe intelligent conversation engine powered by Google Gemini."""

    def __init__(
        self,
        config: BrainConfig,
        provider: AIProviderProtocol | None = None,
        tool_declarations: list[dict[str, Any]] | None = None,
        tool_executor: ToolExecutor | None = None,
        memory_context_provider: Callable[[str], str] | None = None,
    ) -> None:
        self._config = config.model_copy(deep=True)
        self._provider: AIProviderProtocol = provider or GeminiProvider()
        self._tool_declarations = tool_declarations
        self._tool_executor = tool_executor
        self._memory_context_provider = memory_context_provider
        self._lock = threading.RLock()
        self._context: list[ConversationTurn] = []
        self._status: BrainStatus = (
            BrainStatus.READY if self._provider.is_configured() else BrainStatus.UNCONFIGURED
        )
        self._last_error: str | None = None

    @property
    def active_provider_name(self) -> str:
        return "gemini"

    @property
    def status(self) -> BrainStatus:
        with self._lock:
            return self._status

    @property
    def last_error(self) -> str | None:
        with self._lock:
            return self._last_error

    @property
    def is_configured(self) -> bool:
        return self._provider.is_configured()

    @property
    def context_turns(self) -> int:
        with self._lock:
            return len(self._context)

    def refresh_configuration_status(self) -> BrainStatus:
        with self._lock:
            if self._status == BrainStatus.THINKING:
                return self._status
            self._status = (
                BrainStatus.READY if self._provider.is_configured() else BrainStatus.UNCONFIGURED
            )
            if self._status == BrainStatus.READY:
                self._last_error = None
            return self._status

    def update_config(self, config: BrainConfig) -> None:
        with self._lock:
            self._config = config.model_copy(deep=True)
            max_items = self._config.max_history_turns * 2
            if len(self._context) > max_items:
                self._context = self._context[-max_items:]
            if self._status != BrainStatus.THINKING:
                self._status = (
                    BrainStatus.READY if self._provider.is_configured() else BrainStatus.UNCONFIGURED
                )

    def clear_context(self) -> None:
        with self._lock:
            self._context.clear()

    def ask(
        self,
        user_text: str,
        *,
        on_tool_event: ToolEventCallback | None = None,
    ) -> BrainResponse:
        """Process a user query with conversation context, real PC tools, web grounding & planning."""
        cleaned = user_text.strip()
        if not cleaned:
            raise BrainError("empty_prompt", "Please enter a message or speak a question.")

        if not self._config.enabled:
            raise BrainError("disabled", "AI Brain is disabled in Settings.")

        with self._lock:
            cfg = self._config.model_copy(deep=True)
            max_items = cfg.max_history_turns * 2
            history_snapshot = (self._context + [ConversationTurn(role="user", text=cleaned)])[-max_items:]
            self._status = BrainStatus.THINKING
            self._last_error = None

        use_web = WebResearchService.should_ground(cleaned, cfg.enable_web_research)
        # Never let google_search grounding suppress local PC/Recording/Vision/Memory tools!
        _local_cues = (
            "open ", "kholo", "chalu", "band karo", "start ", "stop ", "pause ", "resume ",
            "record", "recording", "screenshot", "screen ", "dikhao", "notepad", "calculator",
            "calc", "chrome", "edge", "whatsapp", "folder", "file", "desktop", "downloads",
            "documents", "reminder", "memory", "yaad", "briefing", "health", "cpu", "ram",
            "type ", "likho", "click", "scroll", "switch ", "minimize", "maximize", "save ",
            "bhejo", "locate", "play ", "खोलो", "बंद", "लिखो", "रिकॉर्ड", "स्क्रीन", "भेजो",
            "photo", "video", "pdf", "telegram", "gmail", "attach", "upload", "drag", "drop",
        )
        low_cleaned = cleaned.lower()
        if any(cue in low_cleaned for cue in _local_cues):
            use_web = False
        system_prompt = RYNIS_SYSTEM_INSTRUCTION
        if self._memory_context_provider is not None:
            try:
                mem_block = self._memory_context_provider(cleaned).strip()
                if mem_block:
                    system_prompt = f"{system_prompt}\n\n{mem_block}"
            except Exception:
                _logger.exception("Failed retrieving long-term memory context")
        try:
            response = self._provider.generate(
                turns=history_snapshot,
                system_instruction=system_prompt,
                model=cfg.model,
                temperature=cfg.temperature,
                max_output_tokens=cfg.max_output_tokens,
                enable_web_search=use_web,
                tool_declarations=self._tool_declarations,
                tool_executor=self._tool_executor,
                on_tool_event=on_tool_event,
            )
        except BrainError as exc:
            with self._lock:
                self._status = BrainStatus.UNCONFIGURED if exc.code == "missing_key" else BrainStatus.ERROR
                self._last_error = str(exc)
            _logger.warning("AI Brain error [%s]: %s", exc.code, exc)
            raise
        except Exception as exc:
            msg = f"Unexpected AI Brain error: {exc}"
            with self._lock:
                self._status = BrainStatus.ERROR
                self._last_error = msg
            _logger.exception("Unexpected AI Brain error")
            raise BrainError("unexpected", msg) from exc

        plan_steps = TaskPlanner.extract_steps(cleaned, response.text, enabled=cfg.auto_plan_tasks)
        enriched = BrainResponse(
            text=response.text,
            model=response.model,
            latency_ms=response.latency_ms,
            used_web_search=response.used_web_search,
            sources=response.sources,
            plan_steps=plan_steps,
            tool_calls=list(response.tool_calls),
        )

        with self._lock:
            self._context.append(ConversationTurn(role="user", text=cleaned))
            self._context.append(ConversationTurn(role="model", text=enriched.text))
            max_items = cfg.max_history_turns * 2
            if len(self._context) > max_items:
                self._context = self._context[-max_items:]
            self._status = BrainStatus.CONNECTED
            self._last_error = None

        return enriched

    def test_connection(self) -> tuple[bool, str]:
        with self._lock:
            model = self._config.model
        ok, message = self._provider.test_connection(model)
        with self._lock:
            if ok:
                self._status = BrainStatus.CONNECTED
                self._last_error = None
            else:
                self._status = (
                    BrainStatus.UNCONFIGURED if not self._provider.is_configured() else BrainStatus.ERROR
                )
                self._last_error = message
        return ok, message

    def summarize_conversation(self) -> tuple[bool, str]:
        """Summarize the current short-term conversation context cleanly."""
        with self._lock:
            snapshot = list(self._context)
            model = self._config.model
        if not snapshot:
            return False, "No conversation turns yet to summarize."
        transcript = "\n".join(f"{t.role.upper()}: {t.text}" for t in snapshot[-20:])
        if not self._provider.is_configured():
            # Honest local recap (does not fabricate AI synthesis)
            user_msgs = [t.text for t in snapshot if t.role == "user"]
            return True, f"Local recap ({len(snapshot)} turns; Gemini key not set): " + " | ".join(
                m[:60] for m in user_msgs[-4:]
            )
        return self.summarize_text(
            "Conversation",
            transcript,
            instructions="Summarize key topics, decisions, and open follow-ups in 4 concise bullets.",
            model=model,
        )

    def summarize_text(
        self,
        label: str,
        content: str,
        *,
        instructions: str = "Provide a clear summary distinguishing verified facts from assumptions.",
        model: str | None = None,
    ) -> tuple[bool, str]:
        """Summarize a webpage, document, or clipboard snippet using the active provider."""
        cleaned = content.strip()
        if not cleaned:
            return False, f"Nothing to summarize for {label}."
        if not self._provider.is_configured():
            return False, "GEMINI_API_KEY is not configured. Configure it in .env to summarize with AI."
        with self._lock:
            use_model = model or self._config.model
        prompt = f"Label: {label}\nInstructions: {instructions}\n\nContent:\n{cleaned[:14000]}"
        try:
            resp = self._provider.generate(
                turns=[ConversationTurn(role="user", text=prompt)],
                system_instruction=(
                    "You are RYNIS Summarizer. Be concise, accurate, and honest. "
                    "Clearly separate stated facts from assumptions or uncertainties."
                ),
                model=use_model,
                temperature=0.3,
                max_output_tokens=900,
                enable_web_search=False,
            )
            return True, resp.text
        except Exception as exc:
            return False, f"Summary failed: {exc}"

    def list_available_models(self) -> list[tuple[str, str]]:
        """Return live generateContent models when the active provider supports discovery."""
        lister = getattr(self._provider, "list_available_models", None)
        if callable(lister):
            return list(lister())
        return []
