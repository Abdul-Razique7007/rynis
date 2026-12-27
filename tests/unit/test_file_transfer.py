"""Unit tests for Universal Drag, Drop & File Transfer Engine + 9 Registered Tools."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from rynis.core.backend import RynisBackend
from rynis.core.tool_bootstrap import build_central_tool_registry
from rynis.modules.file_transfer import (
    FileTransferManager,
    discover_files,
    inspect_file,
)
from rynis.modules.safety.gate import SafetyGate


class TestFileDiscoveryAndInspection(unittest.TestCase):
    def test_search_by_category_extension_date_and_platform_checks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_s:
            tmp = Path(tmp_s).resolve()
            gate = SafetyGate(approved_roots=[tmp])

            img = tmp / "holiday.png"
            vid = tmp / "demo.mp4"
            pdf = tmp / "report.pdf"
            exe = tmp / "installer.exe"
            img.write_bytes(b"\x89PNG" + b"\x00" * 100)
            vid.write_bytes(b"\x00\x00\x00\x18ftypisom" + b"\x00" * 500)
            pdf.write_bytes(b"%PDF-1.4 sample")
            exe.write_bytes(b"MZ" + b"\x00" * 50)

            ok, imgs, _ = discover_files(gate, folder=str(tmp), category="images")
            self.assertTrue(ok)
            self.assertEqual([i.name for i in imgs], ["holiday.png"])

            ok, pdfs, _ = discover_files(gate, folder=str(tmp), extension="pdf", modified_after="today")
            self.assertTrue(ok)
            self.assertEqual([p.name for p in pdfs], ["report.pdf"])

            # Gmail blocks executable attachments
            ok_i, _meta, warns, _msg = inspect_file(gate, str(exe), platform="gmail")
            self.assertTrue(ok_i)
            self.assertTrue(any("blocks executable" in w.lower() for w in warns))

            # Sensitive/unapproved paths blocked
            ok_blk, _, _, msg_blk = inspect_file(gate, r"C:\Windows\win.ini")
            self.assertFalse(ok_blk)
            self.assertTrue(msg_blk)


class TestFileTransferManagerAndRegistry(unittest.TestCase):
    def test_attach_requires_approval_and_cancel_works(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_s:
            tmp = Path(tmp_s).resolve()
            gate = SafetyGate(approved_roots=[tmp])
            pdf = tmp / "doc.pdf"
            pdf.write_bytes(b"%PDF-1.4")

            mgr = FileTransferManager(gate, project_root=tmp)
            res = mgr.attach_files(
                file_paths=[str(pdf)],
                destination_app="gmail",
                copy_files_cb=lambda _ps: True,
                confirm_cb=lambda _prompt: False,  # user denies
                submit_after_attach=False,
            )
            self.assertFalse(res["ok"])
            self.assertIn("denied", res["message"].lower())

            # Cancel recorded job
            ok_c, _msg_c = mgr.cancel_transfer(res["job_id"])
            self.assertTrue(ok_c)

    def test_all_nine_transfer_tools_registered_in_central_registry(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            backend = RynisBackend(settings_path=Path(tmp) / "settings.yaml")
            reg = build_central_tool_registry(
                backend=backend,
                pc_registry=backend.tool_registry,
                confirm_cb=lambda _p: False,
                rec_start_cb=lambda l, r, f: {"ok": True},
                rec_pause_cb=lambda: {"ok": True},
                rec_resume_cb=lambda: {"ok": True},
                rec_stop_cb=lambda: {"ok": True},
                rec_play_cb=lambda fn: {"ok": True},
                capture_screen_cb=lambda idx: {"ok": True},
            )
            names = {d["name"] for d in reg.gemini_declarations()}
            for required in (
                "search_files",
                "inspect_file",
                "preview_file",
                "drag_file",
                "drop_file",
                "attach_file",
                "upload_file",
                "verify_transfer",
                "cancel_transfer",
            ):
                self.assertIn(required, names, f"Missing tool: {required}")


if __name__ == "__main__":
    unittest.main()
