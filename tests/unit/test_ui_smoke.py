"""PySide6 smoke tests verifying all 4 modes, 6 states, persistence & resizing."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

SRC = Path(__file__).resolve().parents[2] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from PySide6.QtWidgets import QApplication

from rynis.core.backend import RynisBackend
from rynis.core.models import (
    AnimationIntensity,
    BackgroundStyle,
    CoreState,
    InterfaceMode,
)
from rynis.modules.desktop_ui.app import create_desktop_session


class TestRynisUISmoke(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def test_modes_states_persistence_and_resize(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            settings_path = Path(tmp) / "settings.yaml"
            backend = RynisBackend(settings_path=settings_path)
            _backend, controller, window = create_desktop_session(backend)

            try:
                window.show()
                self.app.processEvents()

                # Record a real chat message and verify it persists across all 4 modes
                backend.record_user_prompt("Verify state persistence")
                controller.chatUpdated.emit()
                msg_count = len(backend.chat_history)
                task_count = len(backend.tasks)

                for mode in InterfaceMode:
                    controller.set_mode(mode)
                    self.app.processEvents()
                    self.assertEqual(window._stack.currentWidget(), window._mode_widgets[mode])
                    self.assertEqual(len(backend.chat_history), msg_count)
                    self.assertEqual(len(backend.tasks), task_count)

                # Test all 6 distinct AI core states
                for state in CoreState:
                    controller.set_core_state(state, "smoke test")
                    self.app.processEvents()
                    self.assertEqual(controller.core_state, state)

                # Test live theme customization (no restart)
                controller.update_appearance(
                    mode=InterfaceMode.COMMAND,
                    accent_color="#2DD4BF",
                    background_style=BackgroundStyle.OBSIDIAN,
                    animation_intensity=AnimationIntensity.OFF,
                    glass_opacity=0.80,
                    show_grid_overlay=False,
                )
                self.app.processEvents()

                # Test navigation to all utility/settings pages
                for page in ("avatar", "assistant", "pc_intel", "intel_hub", "recording", "tool_debug", "voice_studio", "control", "automation", "memory", "vision", "launcher", "security", "settings", "home"):
                    window.navigate(page)
                    self.app.processEvents()

                # Test responsive resizing (desktop wide, medium, compact minimal)
                for w, h in ((1440, 900), (1024, 720), (540, 680)):
                    window.resize(w, h)
                    self.app.processEvents()
                    self.assertEqual(window.width(), w)

                # Verify compact width hides nav rail cleanly
                self.assertFalse(window._nav_rail.isVisible())
                window.resize(1280, 800)
                self.app.processEvents()
                self.assertTrue(window._nav_rail.isVisible())

                window.close()
                self.app.processEvents()

                # Simulate restart and confirm persisted mode + accent + size
                backend2 = RynisBackend(settings_path=settings_path)
                _b2, c2, w2 = create_desktop_session(backend2)
                try:
                    self.assertEqual(c2.appearance.mode, InterfaceMode.COMMAND)
                    self.assertEqual(c2.appearance.accent_color, "#2DD4BF")
                    self.assertEqual(c2.appearance.background_style, BackgroundStyle.OBSIDIAN)
                    self.assertEqual(c2.appearance.animation_intensity, AnimationIntensity.OFF)
                    self.assertEqual(c2.appearance.window_width, 1280)
                    w2.close()
                finally:
                    c2.stop()
            finally:
                controller.stop()


if __name__ == "__main__":
    unittest.main()
