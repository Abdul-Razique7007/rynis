"""Unit tests for Universal Text-to-Speech sanitizer, highlighter & guards."""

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
from rynis.core.models import VoiceConfig
from rynis.modules.voice_engine.engine import VoiceEngine
from rynis.modules.voice_engine.speech_text import (
    active_sentence_index,
    sanitize_for_speech,
    split_into_sentences,
)


class TestUniversalTTS(unittest.TestCase):
    def test_sanitize_skips_code_blocks_and_markdown(self) -> None:
        raw = (
            "### Python Example\n"
            "Here is **how** to print:\n"
            "```python\nprint('secret code')\n```\n"
            "See [Docs](https://ai.google.dev/docs) or `print()`."
        )
        cleaned = sanitize_for_speech(raw, skip_code_blocks=True)
        self.assertNotIn("secret code", cleaned)
        self.assertNotIn("```", cleaned)
        self.assertNotIn("https://", cleaned)
        self.assertNotIn("**", cleaned)
        self.assertIn("Python Example", cleaned)
        self.assertIn("Docs", cleaned)
        self.assertIn("Code is shown on screen", cleaned)

    def test_sanitize_preserves_hindi_and_hinglish(self) -> None:
        hindi = "नमस्ते! मैं रायनिस हूँ। आज मैं आपकी कैसे मदद करूँ?"
        cleaned = sanitize_for_speech(hindi)
        self.assertEqual(cleaned, hindi)

        parts = split_into_sentences(hindi)
        self.assertEqual(len(parts), 3)
        self.assertEqual(active_sentence_index(parts, 0.05), 0)
        self.assertEqual(active_sentence_index(parts, 0.99), 2)

    def test_duplicate_speech_guard(self) -> None:
        engine = VoiceEngine(VoiceConfig())
        # Prevent real audio thread from failing/playing by intercepting _speak_blocking
        calls: list[str] = []
        engine._speak_blocking = lambda text, *a, **kw: calls.append(text)  # type: ignore[method-assign]

        self.assertTrue(engine.speak_async("Hello once", message_id="msg_1"))
        # Same message_id automatically skipped
        self.assertFalse(engine.speak_async("Hello once", message_id="msg_1"))
        # Manual replay explicitly allowed
        self.assertTrue(engine.speak_async("Hello once", message_id="msg_1", allow_repeat=True))
        # Different message_id allowed
        self.assertTrue(engine.speak_async("New message", message_id="msg_2"))

    def test_auto_speak_config_persistence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            settings = Path(tmp) / "settings.yaml"
            backend = RynisBackend(settings_path=settings)
            self.assertTrue(backend.voice.auto_speak)
            self.assertTrue(backend.voice.skip_code_in_speech)
            backend.update_voice(auto_speak=False, skip_code_in_speech=False)
            reloaded = load_config(settings_path=settings)
            self.assertFalse(reloaded.voice.auto_speak)
            self.assertFalse(reloaded.voice.skip_code_in_speech)


if __name__ == "__main__":
    unittest.main()
