"""Independent unit tests for RYNIS No Microphone Mode.

Tests:
1. VoiceEngine pauses wake word & prevents fake LISTENING when mic is absent.
2. Speaker TTS controls (speak/pause/resume/stop) remain operational with no mic.
3. Reconnecting a microphone automatically re-enables voice input.
4. AppController keeps typed AI chat, auto-speak, persistent memory, and typed
   PC Control working seamlessly in No Microphone Mode with accurate UI indicators.
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

SRC = Path(__file__).resolve().parents[2] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from PySide6.QtWidgets import QApplication

from rynis.core.backend import RynisBackend
from rynis.core.models import CoreState, VoiceConfig
from rynis.modules.ai_brain.providers.base import BrainResponse
from rynis.modules.desktop_ui.app import create_desktop_session
from rynis.modules.memory import MemoryStore
from rynis.modules.voice_engine.engine import VoiceCallbacks, VoiceEngine


class _FakePlayer:
    def __init__(self) -> None:
        self.playing = False
        self.paused = False
        self.stopped_count = 0

    def play_file(self, path, on_finished=None, on_error=None, on_progress=None) -> None:
        self.playing = True
        self.paused = False

    def pause(self) -> None:
        self.paused = True

    def resume(self) -> None:
        self.paused = False

    def stop(self) -> None:
        self.playing = False
        self.paused = False
        self.stopped_count += 1

    def is_playing(self) -> bool:
        return self.playing

    def is_paused(self) -> bool:
        return self.paused


class _FakeBrainProvider:
    def is_configured(self) -> bool:
        return True

    def generate(self, turns, system_instruction, **kwargs) -> BrainResponse:
        return BrainResponse(
            text="Hello from RYNIS text chat in No Microphone Mode.",
            model="fake-gemini",
            latency_ms=10,
        )

    def test_connection(self, model: str) -> tuple[bool, str]:
        return True, "OK"


class TestVoiceEngineNoMicMode(unittest.TestCase):
    def test_no_fake_listening_and_graceful_wake_pause(self) -> None:
        states: list[CoreState] = []
        statuses: list[str] = []
        errors: list[tuple[str, str]] = []
        cfg = VoiceConfig(wake_word_enabled=True, auto_speak=True)
        engine = VoiceEngine(
            config=cfg,
            player=_FakePlayer(),
            callbacks=VoiceCallbacks(
                on_state=lambda s, _r: states.append(s),
                on_status=lambda msg: statuses.append(msg),
                on_error=lambda c, m: errors.append((c, m)),
            ),
        )

        engine.set_mic_available(False)
        self.assertFalse(engine.mic_available)
        self.assertFalse(engine.is_wake_active)

        engine.listen_once()
        engine.start_conversation_mode()
        engine.start_wake_word()

        self.assertNotIn(CoreState.LISTENING, states)
        self.assertFalse(engine.is_listening)
        self.assertFalse(engine.is_conversation_active)
        self.assertFalse(engine.is_wake_active)
        self.assertEqual(errors, [])
        self.assertTrue(any("Microphone not detected" in s for s in statuses))

    def test_tts_controls_and_auto_reconnect(self) -> None:
        player = _FakePlayer()
        engine = VoiceEngine(config=VoiceConfig(wake_word_enabled=False, auto_speak=True), player=player)
        engine.set_mic_available(False)

        # Pause/Resume/Stop work without raising even with no microphone
        engine._is_speaking = True
        engine.pause_speaking()
        self.assertTrue(engine.is_paused)
        engine.resume_speaking()
        self.assertFalse(engine.is_paused)
        engine.stop_speaking()
        self.assertFalse(engine.is_speaking)

        # Reconnecting mic restores availability cleanly
        engine.set_mic_available(True, "USB Condenser Mic")
        self.assertTrue(engine.mic_available)


class TestAppNoMicModeIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def test_chat_memory_pc_control_and_ui_indicators_without_mic(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            settings_path = Path(tmp) / "settings.yaml"
            backend = RynisBackend(settings_path=settings_path)
            test_db = Path(tmp) / "memory" / "rynis_memory.db"
            backend.memory_store = MemoryStore(test_db)
            backend.ai_brain._memory_context_provider = backend.memory_store.format_context_block
            backend.ai_brain._provider = _FakeBrainProvider()
            backend.ai_brain.refresh_configuration_status()

            with patch(
                "rynis.modules.desktop_ui.controllers.app_controller.AppController._probe_qt_microphone",
                return_value=(False, "Microphone not detected"),
            ):
                _b, controller, window = create_desktop_session(backend)
                try:
                    window.show()
                    self.app.processEvents()

                    # 1. Accurate UI indicators (NO fake Listening status)
                    self.assertFalse(controller.mic_available)
                    self.assertEqual(window._mic_pill.text(), "NO MIC")
                    self.assertIn("Microphone not detected", controller.voice_status)
                    self.assertEqual(window.voice_studio_view._mic_mode_badge.text(), "MIC NOT DETECTED")
                    self.assertEqual(window.memory_page._wake_badge.text(), "NO MIC (PAUSED)")
                    self.assertFalse(window.memory_page._listen_btn.isEnabled())

                    # Clicking mic / conv mode never fakes listening or crashes
                    controller.request_microphone()
                    controller.toggle_conversation_mode()
                    self.app.processEvents()
                    self.assertNotEqual(controller.core_state, CoreState.LISTENING)
                    self.assertFalse(controller.is_listening)

                    # 2. Persistent Long-Term Memory works independently
                    ok, _msg = controller.add_memory("User prefers Hinglish explanations.", category="preference")
                    self.assertTrue(ok)
                    reopened = MemoryStore(test_db)
                    self.assertEqual(reopened.count(), 1)

                    # 3. Typed PC Control command parsing works independently
                    plan = backend.pc_control.parse_command("open calculator")
                    self.assertIsNotNone(plan)
                    self.assertEqual(len(plan.actions), 1)

                    # 4. Typed AI conversation triggers real auto-speak request
                    spoken_calls: list[str] = []
                    with patch.object(
                        controller.voice_engine,
                        "speak_async",
                        side_effect=lambda text, **kwargs: (spoken_calls.append(text), True)[1],
                    ):
                        controller.update_voice(auto_speak=True)
                        controller.send_message("Hello RYNIS")
                        # Wait briefly for daemon brain worker thread to complete
                        import time

                        deadline = time.monotonic() + 3.0
                        while controller.is_brain_thinking and time.monotonic() < deadline:
                            self.app.processEvents()
                            time.sleep(0.02)
                        self.app.processEvents()

                    self.assertTrue(
                        any("No Microphone Mode" in m.text for m in backend.chat_history if m.role == "assistant")
                    )
                    self.assertTrue(spoken_calls, "Expected auto-speak to speak typed AI reply on speakers")

                    # 5. Hot-plugging a microphone later automatically re-enables voice input
                    with patch(
                        "rynis.modules.desktop_ui.controllers.app_controller.AppController._probe_qt_microphone",
                        return_value=(True, "USB Studio Mic"),
                    ):
                        avail, label = controller.refresh_audio_availability(notify=True)
                        self.app.processEvents()
                        self.assertTrue(avail)
                        self.assertEqual(label, "USB Studio Mic")
                        self.assertEqual(window._mic_pill.text(), "MIC: READY")
                        self.assertTrue(window.memory_page._listen_btn.isEnabled())
                        self.assertEqual(window.voice_studio_view._mic_mode_badge.text(), "MIC READY")

                    window.close()
                finally:
                    controller.stop()


if __name__ == "__main__":
    unittest.main()
