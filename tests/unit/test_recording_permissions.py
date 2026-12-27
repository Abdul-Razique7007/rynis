"""Unit tests for Scoped Permission Manager, MP4 Screen Recorder & WhatsApp Record-and-Send."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SRC = Path(__file__).resolve().parents[2] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from rynis.modules.computer_control.app_registry import WindowsAppRegistry
from rynis.modules.computer_control.whatsapp import WhatsAppController
from rynis.modules.safety.permissions import GrantMode, PermissionManager, PermissionScope
from rynis.modules.screen_vision.recorder import ScreenRecorder, verify_mp4_file


class TestPermissionManager(unittest.TestCase):
    def test_temporary_session_revoke_and_expiry(self) -> None:
        pm = PermissionManager()
        self.assertFalse(pm.is_allowed(PermissionScope.SCREEN_RECORDING))

        # Denied callback blocks access
        ok, msg = pm.require(PermissionScope.SCREEN_RECORDING, "Test", prompt_callback=lambda _s, _r: "deny")
        self.assertFalse(ok)
        self.assertIn("denied", msg.lower())

        # Temporary task grant works & expires cleanly at end_task_scope()
        ok_t, _ = pm.require(PermissionScope.SCREEN_RECORDING, "Notepad Test", prompt_callback=lambda _s, _r: "task")
        self.assertTrue(ok_t)
        self.assertEqual(pm.status(PermissionScope.SCREEN_RECORDING), GrantMode.TEMPORARY_TASK)

        # Session grant survives end_task_scope()
        pm.grant(PermissionScope.FILE_ACCESS, GrantMode.SESSION)
        expired = pm.end_task_scope()
        self.assertEqual(expired, 1)
        self.assertFalse(pm.is_allowed(PermissionScope.SCREEN_RECORDING))
        self.assertTrue(pm.is_allowed(PermissionScope.FILE_ACCESS))

        # Revoke all clears session grants immediately
        pm.revoke_all("Emergency STOP")
        self.assertFalse(pm.is_allowed(PermissionScope.FILE_ACCESS))


class TestScreenRecorderAndVerification(unittest.TestCase):
    def test_refuses_fake_mp4_when_no_encoder(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            rec = ScreenRecorder(Path(tmp), fps=6)
            with patch(
                "rynis.modules.screen_vision.recorder.detect_video_encoder",
                return_value=(None, "No MP4 encoder found."),
            ):
                ok, msg, path = rec.start(640, 480)
                self.assertFalse(ok)
                self.assertIsNone(path)
                self.assertIn("encoder", msg.lower())

    def test_verify_mp4_rejects_corrupt_or_empty_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "fake.mp4"
            p.write_bytes(b"not a real video")
            ok, _sz, msg = verify_mp4_file(p)
            self.assertFalse(ok)
            self.assertIn("small", msg.lower())

            p2 = Path(tmp) / "bad_header.mp4"
            p2.write_bytes(b"\x00" * 8192)
            ok2, _sz2, msg2 = verify_mp4_file(p2)
            self.assertFalse(ok2)
            self.assertIn("ftyp", msg2.lower())

            p3 = Path(tmp) / "valid_header.mp4"
            p3.write_bytes(b"\x00\x00\x00\x18ftypisom" + b"\x00" * 8192)
            ok3, sz3, _msg3 = verify_mp4_file(p3)
            self.assertTrue(ok3)
            self.assertGreater(sz3, 4096)


class TestWhatsAppApprovalGate(unittest.TestCase):
    def test_attach_and_send_blocked_without_final_confirmation(self) -> None:
        reg = WindowsAppRegistry()
        reg._records = []
        reg._last_scan = 1e12
        wa = WhatsAppController(reg)

        ok, msg, ver = wa.attach_and_send_with_approval(
            contact="Brother",
            message="Hi",
            attachment_path="D:/Rynis/data/recordings/test.mp4",
            confirmed=False,
        )
        self.assertFalse(ok)
        self.assertFalse(ver)
        self.assertIn("final send confirmation", msg.lower())


if __name__ == "__main__":
    unittest.main()
