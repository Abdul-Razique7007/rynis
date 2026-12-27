"""Unit tests for Visual Intelligence, Action Coordination, Recovery, Orchestrator & 10-Scope Permissions."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

SRC = Path(__file__).resolve().parents[2] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from rynis.core.models import BrainConfig
from rynis.modules.safety.permissions import (
    PermissionManager,
    PermissionProfile,
    PermissionScope,
)
from rynis.modules.screen_vision.contracts import WindowInfo
from rynis.modules.visual_agent import (
    FailureRecoveryAdvisor,
    ScreenObservation,
    TaskOrchestrator,
    VisualActionCoordinator,
    VisualStateObserver,
    norm_to_screen_rect,
)


class TestPermissionProfilesAndTenScopes(unittest.TestCase):
    def test_all_ten_scopes_and_four_profiles(self) -> None:
        self.assertEqual(len(PermissionScope), 10)
        pm = PermissionManager()

        # Trusted apps profile allows listed trusted apps for safe scopes only
        pm.set_profile(PermissionProfile.TRUSTED_APPS)
        self.assertTrue(pm.is_allowed(PermissionScope.APP_ACCESS, app_name="notepad"))
        self.assertFalse(pm.is_allowed(PermissionScope.APP_ACCESS, app_name="unknown_app"))
        # External communication ALWAYS requires final confirmation even under trusted profile
        self.assertFalse(pm.is_allowed(PermissionScope.EXTERNAL_COMMUNICATION, app_name="notepad"))

        pm.add_trusted_app("chrome")
        self.assertTrue(pm.is_allowed(PermissionScope.APP_ACCESS, app_name="chrome"))
        pm.remove_trusted_app("chrome")
        self.assertFalse(pm.is_allowed(PermissionScope.APP_ACCESS, app_name="chrome"))

        pm.set_profile(PermissionProfile.REVOKE_ALL)
        self.assertFalse(pm.is_allowed(PermissionScope.APP_ACCESS, app_name="notepad"))


class TestVisualObserverCoordinatorAndRecovery(unittest.TestCase):
    def test_screen_change_detection_and_dpi_coord_calibration(self) -> None:
        x, y, w, h = norm_to_screen_rect(
            x_norm=500, y_norm=500, w_norm=100, h_norm=50,
            origin_x=0, origin_y=0, screen_w=1920, screen_h=1080, dpi_scale=1.25,
        )
        self.assertEqual((x, y, w, h), (960, 540, 192, 54))

        win_a = WindowInfo(1, "Notepad", "notepad.exe", 0, 0, 800, 600, True)
        win_b = WindowInfo(2, "WhatsApp", "WhatsApp.exe", 0, 0, 800, 600, True)
        obs1 = ScreenObservation(win_a, "hash1", 1920, 1080, 1.0)
        obs2 = ScreenObservation(win_a, "hash1", 1920, 1080, 1.0)
        obs3 = ScreenObservation(win_a, "hash2", 1920, 1080, 1.0)
        obs4 = ScreenObservation(win_b, "hash1", 1920, 1080, 1.0)

        self.assertFalse(VisualStateObserver.did_screen_change(obs1, obs2)[0])
        self.assertTrue(VisualStateObserver.did_screen_change(obs1, obs3)[0])
        self.assertTrue(VisualStateObserver.did_screen_change(obs1, obs4)[0])

    def test_coordinator_stops_on_unexpected_window(self) -> None:
        obs = VisualStateObserver(BrainConfig())
        reg = MagicMock()
        coord = VisualActionCoordinator(obs, reg, capture_cb=lambda: (b"frame1", 1280, 720))

        # Mock observe returning Chrome while expecting WhatsApp
        obs.observe = MagicMock(
            return_value=ScreenObservation(
                WindowInfo(1, "Chrome", "chrome.exe", 0, 0, 800, 600, True),
                "aaa", 1280, 720, 1.0,
            )
        )
        report = coord.execute_verified_tool(
            "type_text",
            {"text": "Hi"},
            expected_window_keyword="whatsapp",
        )
        self.assertFalse(report.ok)
        self.assertIsNotNone(report.diagnosis)
        reg.execute.assert_not_called()

    def test_failure_recovery_diagnoses(self) -> None:
        d1 = FailureRecoveryAdvisor.diagnose("Blocked: PC Control is OFF.")
        self.assertEqual(d1.category, "control_disabled")
        self.assertTrue(d1.can_retry)

        d2 = FailureRecoveryAdvisor.diagnose("No MP4 encoder found.")
        self.assertEqual(d2.category, "missing_encoder")
        self.assertIn("imageio[ffmpeg]", d2.user_action)

        d3 = FailureRecoveryAdvisor.diagnose("WhatsApp Desktop is not installed.")
        self.assertEqual(d3.category, "whatsapp_not_installed")
        self.assertIn("WhatsApp Web", d3.alternative)


class TestTaskOrchestrator(unittest.TestCase):
    def test_mutex_lock_and_compound_intent(self) -> None:
        orch = TaskOrchestrator()
        self.assertTrue(orch.try_acquire("task_a"))
        self.assertFalse(orch.try_acquire("task_b"))
        self.assertEqual(orch.active_owner, "task_a")
        orch.release()
        self.assertTrue(orch.try_acquire("task_b"))
        orch.release()

        i1 = orch.detect_compound_intent(
            "RYNIS, screen recording start karo, WhatsApp kholo, mere bhai ko Hi bhejo aur jo recording hui hai woh bhi usko send karo."
        )
        self.assertEqual(i1.kind, "record_whatsapp_send")
        self.assertEqual(i1.contact.lower(), "bhai")
        self.assertEqual(i1.message, "Hi")

        i2 = orch.detect_compound_intent("Screen recording start karo.")
        self.assertEqual(i2.kind, "start_recording")

        i3 = orch.detect_compound_intent("Recording band karo.")
        self.assertEqual(i3.kind, "stop_recording")


if __name__ == "__main__":
    unittest.main()
