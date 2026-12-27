"""Unit tests for RYNIS core backend, config persistence, redaction & telemetry."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from rynis.core.backend import RynisBackend
from rynis.core.config import load_config, save_config
from rynis.core.events import EventBus
from rynis.core.logging_setup import redact_text
from rynis.core.models import (
    AnimationIntensity,
    BackgroundStyle,
    CoreState,
    InterfaceMode,
)


class TestRynisCore(unittest.TestCase):
    def test_secret_redaction(self) -> None:
        sample = "OPENAI_API_KEY=sk-1234567890abcdef1234567890 and token: mysecret999"
        redacted = redact_text(sample)
        self.assertNotIn("sk-1234567890abcdef1234567890", redacted)
        self.assertNotIn("mysecret999", redacted)
        self.assertIn("[REDACTED]", redacted)

    def test_event_bus_isolates_handler_errors(self) -> None:
        bus = EventBus()
        seen: list[str] = []

        def bad(_event):
            raise RuntimeError("boom")

        def good(event):
            seen.append(event.payload["value"])

        bus.subscribe("demo", bad)
        bus.subscribe("demo", good)
        bus.publish("demo", {"value": "ok"})
        self.assertEqual(seen, ["ok"])

    def test_config_persistence_and_restart(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            settings = Path(tmp) / "settings.yaml"
            backend1 = RynisBackend(settings_path=settings)
            backend1.update_appearance(
                mode=InterfaceMode.COMMAND,
                accent_color="#a78bfa",
                background_style=BackgroundStyle.NEBULA_DUSK,
                animation_intensity=AnimationIntensity.BALANCED,
                glass_opacity=0.64,
            )
            backend1.submit_user_message("Hello RYNIS test")
            self.assertEqual(len(backend1.chat_history), 3)

            # Switching modes must never wipe chat or tasks
            task_count = len(backend1.tasks)
            backend1.set_mode(InterfaceMode.ORB)
            self.assertEqual(len(backend1.chat_history), 3)
            self.assertEqual(len(backend1.tasks), task_count)

            # Simulated restart reads persisted settings
            reloaded = load_config(settings_path=settings)
            self.assertEqual(reloaded.appearance.mode, InterfaceMode.ORB)
            self.assertEqual(reloaded.appearance.accent_color, "#A78BFA")
            self.assertEqual(reloaded.appearance.background_style, BackgroundStyle.NEBULA_DUSK)
            self.assertEqual(reloaded.appearance.animation_intensity, AnimationIntensity.BALANCED)
            self.assertAlmostEqual(reloaded.appearance.glass_opacity, 0.64)

            # Restore defaults preserves backend session
            backend1.restore_default_appearance()
            self.assertEqual(backend1.appearance.mode, InterfaceMode.NEURAL)
            self.assertEqual(len(backend1.chat_history), 3)

            # Confirm save_config writes cleanly
            save_config(reloaded, settings_path=settings)
            self.assertTrue(settings.exists())

    def test_kill_switch_blocks_active_states(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            backend = RynisBackend(settings_path=Path(tmp) / "settings.yaml")
            backend.set_core_state(CoreState.THINKING)
            self.assertEqual(backend.core_state, CoreState.THINKING)
            self.assertTrue(backend.toggle_kill_switch())
            self.assertEqual(backend.core_state, CoreState.IDLE)
            backend.set_core_state(CoreState.EXECUTING)
            self.assertEqual(backend.core_state, CoreState.IDLE)
            self.assertFalse(backend.toggle_kill_switch())
            backend.set_core_state(CoreState.LISTENING)
            self.assertEqual(backend.core_state, CoreState.LISTENING)

    def test_real_system_monitor(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            backend = RynisBackend(settings_path=Path(tmp) / "settings.yaml")
            snap = backend.get_system_snapshot()
            self.assertIsNotNone(snap.memory_total_gb)
            self.assertIsNotNone(snap.disk_total_gb)
            self.assertTrue(snap.python_label.startswith("Python "))


if __name__ == "__main__":
    unittest.main()
