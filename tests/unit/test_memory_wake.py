"""Unit tests for Step 7: Long-Term Memory, Privacy Filter, Wake Word & Brain Recall."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from rynis.core.models import BrainConfig, VoiceConfig
from rynis.modules.ai_brain.brain import AIBrain
from rynis.modules.ai_brain.providers.base import BrainResponse
from rynis.modules.memory import (
    MemoryStore,
    detect_memory_candidate,
    is_sensitive_memory,
)
from rynis.modules.wake_word.detector import WakeWordDetector


class _CapturingProvider:
    """Minimal fake provider recording the system instruction sent by AIBrain."""

    def __init__(self) -> None:
        self.last_system_instruction = ""

    def is_configured(self) -> bool:
        return True

    def generate(self, turns, system_instruction, **kwargs) -> BrainResponse:
        self.last_system_instruction = system_instruction
        return BrainResponse(text="Okay, noted.", model="test-model", latency_ms=5)

    def test_connection(self, model: str) -> tuple[bool, str]:
        return True, "OK"


class TestMemoryPrivacyAndStore(unittest.TestCase):
    def test_privacy_blocks_secrets(self) -> None:
        samples = [
            "my password is supersecret123",
            "api_key=abcdef1234567890",
            "AIzaSyDUMMYDUMMYDUMMYDUMMYDUMMYDUMMY123",
            "sk-1234567890abcdefghijklmnop",
            "AQ.Ab8RN6DUMMYDUMMYDUMMYDUMMYDUMMY12345",
            "credit card number 4111 1111 1111 1111",
            "my OTP code is 482910",
            "   ",
        ]
        for s in samples:
            sensitive, reason = is_sensitive_memory(s)
            self.assertTrue(sensitive, f"Expected secret to be blocked: {s}")
            self.assertTrue(reason)

    def test_privacy_allows_normal_preferences(self) -> None:
        ok, _ = is_sensitive_memory("User prefers concise Hinglish replies.")
        self.assertFalse(ok)

    def test_crud_dedup_and_restart_persistence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "rynis_memory.db"
            store = MemoryStore(db)

            # Approval gate
            with self.assertRaises(ValueError):
                store.add("Should not save", approved=False)

            # Secret blocking on add & update
            with self.assertRaises(ValueError):
                store.add("password is hidden", approved=True)

            r1 = store.add("User's name is Aarav.", category="profile", source="chat", approved=True)
            r_dup = store.add("user's name is aarav.", category="profile", source="chat", approved=True)
            self.assertEqual(r1.memory_id, r_dup.memory_id)
            self.assertEqual(store.count(), 1)

            r2 = store.add("User prefers concise Hinglish explanations.", category="preference", approved=True)
            self.assertEqual(store.count(), 2)

            # Edit / update
            updated = store.update(r2.memory_id, "User prefers short English & Hinglish replies.", "preference")
            self.assertIn("English", updated.content)

            with self.assertRaises(ValueError):
                store.update(r2.memory_id, "my api key: sk-1234567890abcdef12345")

            # Restart persistence (reopen SQLite file with a brand new instance)
            reopened = MemoryStore(db)
            self.assertEqual(reopened.count(), 2)
            hits = reopened.list_all(search="Hinglish")
            self.assertEqual(len(hits), 1)
            self.assertEqual(hits[0].memory_id, r2.memory_id)

            # Relevance + context block formatting
            block = reopened.format_context_block("Explain in Hinglish please")
            self.assertIn("Aarav", block)
            self.assertIn("Hinglish", block)

            # Delete single memory
            self.assertTrue(reopened.delete(r1.memory_id))
            self.assertEqual(reopened.count(), 1)

            # Clear all requires confirmation=True
            with self.assertRaises(ValueError):
                reopened.clear_all(confirmed=False)
            cleared = reopened.clear_all(confirmed=True)
            self.assertEqual(cleared, 1)
            self.assertEqual(reopened.count(), 0)


class TestMemoryExtractor(unittest.TestCase):
    def test_detects_english_and_hinglish_candidates(self) -> None:
        c1 = detect_memory_candidate("My name is Priya.")
        self.assertIsNotNone(c1)
        self.assertEqual(c1.category, "profile")
        self.assertIn("Priya", c1.content)

        c2 = detect_memory_candidate("mera naam Rohan hai")
        self.assertIsNotNone(c2)
        self.assertEqual(c2.category, "profile")
        self.assertIn("Rohan", c2.content)

        c3 = detect_memory_candidate("Remember that I prefer dark mode")
        self.assertIsNotNone(c3)
        self.assertEqual(c3.category, "preference")

        c4 = detect_memory_candidate("yaad rakhna ki I use VS Code")
        self.assertIsNotNone(c4)
        self.assertEqual(c4.category, "fact")

    def test_skips_questions_and_secrets(self) -> None:
        self.assertIsNone(detect_memory_candidate("What is my name?"))
        self.assertIsNone(detect_memory_candidate("Remember my password is 1234"))
        self.assertIsNone(detect_memory_candidate("Remember api_key=sk-1234567890abcdef"))


class TestWakeWordDetector(unittest.TestCase):
    def test_matches_english_hindi_and_trailing_command(self) -> None:
        det = WakeWordDetector(sensitivity=0.78, cooldown_seconds=2.0)

        m1 = det.detect("Hey RYNIS open Notepad", now=10.0)
        self.assertIsNotNone(m1)
        self.assertEqual(m1.trailing_text, "open notepad")

        # Cooldown prevents duplicate rapid trigger
        self.assertIsNone(det.detect("Hey RYNIS again", now=10.5))

        # Hindi phrase triggers after cooldown
        m2 = det.detect("हे रायनिस समय बताओ", now=15.0)
        self.assertIsNotNone(m2)
        self.assertIn("समय", m2.trailing_text)

    def test_sensitivity_config_and_voice_config_bounds(self) -> None:
        det = WakeWordDetector(sensitivity=0.95, cooldown_seconds=0.5)
        self.assertIsNone(det.detect("hay rynas", now=1.0))
        det.configure(det.phrases, cooldown_seconds=0.5, sensitivity=0.65)
        self.assertIsNotNone(det.detect("hay rynas", now=2.0))

        vc = VoiceConfig(wake_sensitivity=0.82)
        self.assertAlmostEqual(vc.wake_sensitivity, 0.82)


class TestAIBrainMemoryInjection(unittest.TestCase):
    def test_injects_memory_context_into_system_prompt(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = MemoryStore(Path(tmp) / "mem.db")
            store.add("User's name is Kabir.", category="profile", approved=True)

            prov = _CapturingProvider()
            brain = AIBrain(
                BrainConfig(),
                provider=prov,
                memory_context_provider=store.format_context_block,
            )
            brain.ask("Hello RYNIS, greet me")
            self.assertIn("Kabir", prov.last_system_instruction)
            self.assertEqual(brain.context_turns, 2)


if __name__ == "__main__":
    unittest.main()
