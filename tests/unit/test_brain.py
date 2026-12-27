"""Unit tests for RYNIS Step 4 AI Brain, Web Research, Planner & error handling."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from rynis.core.backend import RynisBackend
from rynis.core.config import load_config
from rynis.core.models import BrainConfig, BrainStatus
from rynis.modules.ai_brain.brain import AIBrain
from rynis.modules.ai_brain.planner import TaskPlanner
from rynis.modules.ai_brain.providers.base import (
    BrainError,
    BrainResponse,
    ConversationTurn,
    SourceLink,
)
from rynis.modules.ai_brain.providers.gemini_provider import GeminiProvider
from rynis.modules.web_research.service import WebResearchService, is_safe_url


class _StubProvider:
    def __init__(self, configured: bool = True, fail: BrainError | None = None) -> None:
        self.configured = configured
        self.fail = fail
        self.seen_turns: list[list[ConversationTurn]] = []
        self.seen_web_flags: list[bool] = []

    def is_configured(self) -> bool:
        return self.configured

    def generate(
        self,
        *,
        turns: list[ConversationTurn],
        system_instruction: str,
        model: str,
        temperature: float,
        max_output_tokens: int,
        enable_web_search: bool,
        tool_declarations=None,
        tool_executor=None,
        on_tool_event=None,
    ) -> BrainResponse:
        if self.fail is not None:
            raise self.fail
        self.seen_turns.append(list(turns))
        self.seen_web_flags.append(enable_web_search)
        return BrainResponse(
            text=(
                "1. Review project structure\n"
                "2. Configure GEMINI_API_KEY in .env\n"
                "3. Run START_RYNIS.bat"
            ),
            model=model,
            latency_ms=120,
            used_web_search=enable_web_search,
            sources=[SourceLink("Gemini Docs", "https://ai.google.dev/gemini-api/docs")]
            if enable_web_search
            else [],
        )

    def test_connection(self, model: str) -> tuple[bool, str]:
        if self.fail is not None:
            return False, str(self.fail)
        return True, f"Connected to {model}"


class TestAIBrain(unittest.TestCase):
    def test_conversation_context_and_follow_up(self) -> None:
        provider = _StubProvider(configured=True)
        brain = AIBrain(BrainConfig(), provider=provider)
        self.assertEqual(brain.status, BrainStatus.READY)

        r1 = brain.ask("Mera naam Ryan hai, kaise ho?")
        self.assertEqual(brain.status, BrainStatus.CONNECTED)
        self.assertEqual(len(provider.seen_turns[0]), 1)
        self.assertFalse(r1.used_web_search)

        # Follow-up sends previous user + model turn + new prompt
        brain.ask("Mera naam kya hai?")
        self.assertEqual(len(provider.seen_turns[1]), 3)
        self.assertEqual(provider.seen_turns[1][0].role, "user")
        self.assertEqual(provider.seen_turns[1][1].role, "model")

        # Clearing context resets conversation history
        brain.clear_context()
        self.assertEqual(brain.context_turns, 0)

    def test_web_research_intent_and_safe_urls(self) -> None:
        self.assertTrue(WebResearchService.should_ground("latest Python 3.13 news", True))
        self.assertTrue(WebResearchService.should_ground("aaj ka weather batao", True))
        self.assertFalse(WebResearchService.should_ground("latest Python news", False))
        self.assertFalse(WebResearchService.should_ground("explain recursion", True))

        self.assertTrue(is_safe_url("https://ai.google.dev"))
        self.assertFalse(is_safe_url("javascript:alert(1)"))
        self.assertFalse(is_safe_url("file:///C:/Windows/win.ini"))

        normalized = WebResearchService.normalize_sources(
            [
                {"title": "Docs", "url": "https://ai.google.dev/docs"},
                {"title": "Dup", "url": "https://ai.google.dev/docs"},
                {"title": "Bad", "url": "javascript:void(0)"},
            ]
        )
        self.assertEqual(len(normalized), 1)

        provider = _StubProvider(configured=True)
        brain = AIBrain(BrainConfig(), provider=provider)
        res = brain.ask("Give me the latest Gemini release links")
        self.assertTrue(provider.seen_web_flags[0])
        self.assertEqual(len(res.sources), 1)

    def test_task_planner_extracts_steps(self) -> None:
        reply = "1. Install Python\n2. Create virtual environment\n3. Add API key"
        steps = TaskPlanner.extract_steps("Give me a step-by-step plan to setup RYNIS", reply)
        self.assertEqual(len(steps), 3)
        self.assertEqual(TaskPlanner.extract_steps("Tell me a joke", reply), [])

    def test_error_handling_missing_and_api_failure(self) -> None:
        unconf = AIBrain(BrainConfig(), provider=_StubProvider(configured=False, fail=BrainError("missing_key", "Key missing")))
        self.assertEqual(unconf.status, BrainStatus.UNCONFIGURED)
        with self.assertRaises(BrainError):
            unconf.ask("hello")
        self.assertEqual(unconf.status, BrainStatus.UNCONFIGURED)

        failing = AIBrain(BrainConfig(), provider=_StubProvider(configured=True, fail=BrainError("rate_limited", "429", 429)))
        with self.assertRaises(BrainError):
            failing.ask("hello")
        self.assertEqual(failing.status, BrainStatus.ERROR)

        # Ensure unconfigured real GeminiProvider raises clean missing_key error without leaking key
        real_provider = GeminiProvider(key_env_name="RYNIS_NONEXISTENT_TEST_KEY")
        self.assertFalse(real_provider.is_configured())
        ok, msg = real_provider.test_connection()
        self.assertFalse(ok)
        self.assertIn("not configured", msg.lower())

    def test_brain_config_persistence_and_backend_records(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            settings = Path(tmp) / "settings.yaml"
            backend = RynisBackend(settings_path=settings)
            backend.update_brain(
                model="gemini-3.8-flash",
                temperature=0.45,
                max_history_turns=24,
                enable_web_research=False,
            )
            reloaded = load_config(settings_path=settings)
            self.assertEqual(reloaded.brain.model, "gemini-3.8-flash")
            self.assertAlmostEqual(reloaded.brain.temperature, 0.45)
            self.assertEqual(reloaded.brain.max_history_turns, 24)
            self.assertFalse(reloaded.brain.enable_web_research)

            fake_resp = BrainResponse(
                text="Step reply",
                model="gemini-3.5-flash-lite",
                latency_ms=100,
                sources=[SourceLink("Example", "https://example.com")],
                plan_steps=["Do A", "Do B"],
            )
            msg = backend.record_brain_response(fake_resp)
            self.assertEqual(msg.role, "assistant")
            self.assertEqual(len(msg.sources), 1)
            self.assertEqual(len(msg.plan_steps), 2)


if __name__ == "__main__":
    unittest.main()
