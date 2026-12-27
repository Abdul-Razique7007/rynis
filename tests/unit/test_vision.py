"""Unit tests for RYNIS Step 5 Screen Vision module."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from rynis.core.models import BrainConfig
from rynis.modules.ai_brain.providers.base import BrainError, BrainResponse
from rynis.modules.ai_brain.providers.gemini_provider import GeminiProvider
from rynis.modules.screen_vision.analyzer import ScreenVisionAnalyzer
from rynis.modules.screen_vision.contracts import CaptureFrame, VisionAction, VisionStatus
from rynis.modules.screen_vision.privacy import check_sensitive_window
from rynis.modules.screen_vision.prompts import build_vision_prompt
from rynis.modules.screen_vision.windows_inspector import list_visible_windows


class _StubVisionProvider:
    def __init__(self, fail: BrainError | None = None) -> None:
        self.fail = fail
        self.seen_prompts: list[str] = []
        self.seen_contexts: list[list[str]] = []

    def is_configured(self) -> bool:
        return True

    def generate_with_image(
        self,
        *,
        prompt: str,
        image_bytes: bytes,
        mime_type: str,
        system_instruction: str,
        model: str,
        max_output_tokens: int,
        context_notes: list[str] | None = None,
    ) -> BrainResponse:
        if self.fail is not None:
            raise self.fail
        self.seen_prompts.append(prompt)
        self.seen_contexts.append(list(context_notes or []))
        return BrainResponse(
            text="Visible button: Submit. No errors shown.",
            model=model,
            latency_ms=180,
        )


class TestScreenVision(unittest.TestCase):
    def test_privacy_sensitivity_detection(self) -> None:
        sens, reason = check_sensitive_window("Sign in to your account - Chrome", "chrome.exe")
        self.assertTrue(sens)
        self.assertTrue(bool(reason))

        sens_app, _ = check_sensitive_window("Vault", "Bitwarden.exe")
        self.assertTrue(sens_app)

        sens_env, _ = check_sensitive_window(".env - Notepad", "notepad.exe")
        self.assertTrue(sens_env)

        clean, _ = check_sensitive_window("README.md - Visual Studio Code", "Code.exe")
        self.assertFalse(clean)

    def test_prompt_builder_and_capture_wipe(self) -> None:
        ocr_p = build_vision_prompt(VisionAction.OCR)
        self.assertIn("verbatim", ocr_p.lower())
        err_p = build_vision_prompt(VisionAction.EXPLAIN_ERRORS)
        self.assertIn("error", err_p.lower())
        ask_p = build_vision_prompt(VisionAction.ASK, "Which button saves?")
        self.assertEqual(ask_p, "Which button saves?")

        frame = CaptureFrame(
            png_bytes=b"\x89PNG\r\n\x1a\nFAKE",
            width=800,
            height=600,
            source_kind="screen",
            source_label="Display 1",
        )
        frame.wipe()
        self.assertEqual(frame.png_bytes, b"")

    def test_analyzer_ocr_followup_context_and_history(self) -> None:
        stub = _StubVisionProvider()
        analyzer = ScreenVisionAnalyzer(BrainConfig(), provider=stub)
        frame = CaptureFrame(
            png_bytes=b"\x89PNG\r\n\x1a\nBYTES",
            width=1920,
            height=1080,
            source_kind="screen",
            source_label="Display 1",
            window_title="Test App",
            active_app="test.exe",
        )

        rec1 = analyzer.analyze(frame, action=VisionAction.ANALYZE)
        self.assertEqual(analyzer.status, VisionStatus.COMPLETE)
        self.assertTrue(bool(rec1.response_text))
        self.assertEqual(rec1.ocr_text, "")

        # Follow-up ASK receives previous visual context
        analyzer.analyze(frame, action=VisionAction.ASK, custom_question="Where is Submit?")
        self.assertEqual(len(stub.seen_contexts[1]), 1)

        # OCR stores output inside ocr_text field cleanly
        rec_ocr = analyzer.analyze(frame, action=VisionAction.OCR)
        self.assertTrue(bool(rec_ocr.ocr_text))
        self.assertEqual(rec_ocr.response_text, "")
        self.assertEqual(len(analyzer.history), 3)

        analyzer.clear_history()
        self.assertEqual(len(analyzer.history), 0)
        self.assertEqual(analyzer.status, VisionStatus.IDLE)

    def test_analyzer_error_and_unconfigured_gemini(self) -> None:
        analyzer = ScreenVisionAnalyzer(
            BrainConfig(),
            provider=_StubVisionProvider(fail=BrainError("rate_limited", "429 limit", 429)),
        )
        frame = CaptureFrame(
            png_bytes=b"PNG",
            width=100,
            height=100,
            source_kind="region",
            source_label="Region",
        )
        with self.assertRaises(BrainError):
            analyzer.analyze(frame)
        self.assertEqual(analyzer.status, VisionStatus.ERROR)

        # Real provider without key raises missing_key cleanly
        real_provider = GeminiProvider(key_env_name="RYNIS_NONEXISTENT_VISION_KEY")
        with self.assertRaises(BrainError) as ctx:
            real_provider.generate_with_image(
                prompt="Describe",
                image_bytes=b"PNG",
                system_instruction="sys",
            )
        self.assertEqual(ctx.exception.code, "missing_key")

    def test_window_inspector_does_not_crash(self) -> None:
        windows = list_visible_windows()
        self.assertIsInstance(windows, list)


if __name__ == "__main__":
    unittest.main()
