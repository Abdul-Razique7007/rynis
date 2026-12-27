"""Unit tests for RYNIS 3D Human Avatar System (Config, Lip-Sync & Emotions)."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from rynis.core.models import CoreState
from rynis.modules.avatar_3d import (
    AvatarConfigStore,
    detect_expression,
    sample_viseme,
    text_to_viseme_sequence,
)


class TestAvatarConfigStore(unittest.TestCase):
    def test_persistence_and_switching(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "avatar_config.json"
            store = AvatarConfigStore(p)
            self.assertEqual(store.config.gender, "female")
            self.assertEqual(store.config.active_name, "Aanya")

            store.update(gender="male", male_name="Rohan", outfit_style="futuristic", quality="ultra")
            reopened = AvatarConfigStore(p)
            self.assertEqual(reopened.config.gender, "male")
            self.assertEqual(reopened.config.active_name, "Rohan")
            self.assertEqual(reopened.config.outfit_style, "futuristic")
            self.assertEqual(reopened.config.quality, "ultra")


class TestVisemeLipSync(unittest.TestCase):
    def test_english_hinglish_and_hindi_sequences(self) -> None:
        seq_en = text_to_viseme_sequence("Hello, I am RYNIS.")
        self.assertTrue(seq_en)
        self.assertIn("aa", seq_en)

        seq_hi = text_to_viseme_sequence("नमस्ते, मैं रायनिस हूँ।")
        self.assertTrue(seq_hi)
        self.assertIn("PP", seq_hi)  # म

        seq_hing = text_to_viseme_sequence("Bahut accha kaam hai.")
        self.assertIn("CH", seq_hing)

    def test_mouth_strictly_closed_when_silent_or_paused(self) -> None:
        seq = text_to_viseme_sequence("Hello world")
        v_sil = sample_viseme(seq, 0.5, is_speaking=False)
        self.assertEqual(v_sil.viseme, "sil")
        self.assertEqual(v_sil.jaw_open, 0.0)

        v_pause = sample_viseme(seq, 0.5, is_speaking=True, is_paused=True)
        self.assertEqual(v_pause.viseme, "sil")
        self.assertEqual(v_pause.jaw_open, 0.0)

        v_end = sample_viseme(seq, 1.0, is_speaking=True)
        self.assertEqual(v_end.viseme, "sil")

        v_mid = sample_viseme(seq, 0.45, is_speaking=True)
        self.assertGreaterEqual(v_mid.jaw_open, 0.0)
        self.assertLessEqual(v_mid.jaw_open, 1.0)


class TestEmotionMapper(unittest.TestCase):
    def test_state_and_multilingual_sentiment_expressions(self) -> None:
        self.assertEqual(detect_expression(CoreState.LISTENING).name, "listening")
        self.assertEqual(detect_expression(CoreState.THINKING).name, "thinking")
        self.assertEqual(detect_expression(CoreState.ERROR).name, "concerned")
        self.assertEqual(detect_expression(CoreState.SPEAKING, "नमस्ते! बहुत बढ़िया").name, "happy")
        self.assertEqual(detect_expression(CoreState.SPEAKING, "Sorry, file not found.").name, "concerned")


if __name__ == "__main__":
    unittest.main()
