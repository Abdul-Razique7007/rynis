"""Unit tests for the Advanced Screen Video Recorder Module & Recording Library."""

from __future__ import annotations

import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

SRC = Path(__file__).resolve().parents[2] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from rynis.modules.screen_vision.recorder import (
    RecordingConfig,
    ScreenRecorder,
    check_disk_space_ok,
    compute_target_dimensions,
    delete_recording,
    list_recordings,
    rename_recording,
)
from rynis.modules.task_automation.contracts import AutomationTask


class TestRecorderPresetsAndLibrary(unittest.TestCase):
    def test_resolution_presets_return_even_dimensions(self) -> None:
        self.assertEqual(compute_target_dimensions(1920, 1080, "720p"), (1280, 720))
        self.assertEqual(compute_target_dimensions(2560, 1440, "1080p"), (1920, 1080))
        ow, oh = compute_target_dimensions(1367, 769, "original")
        self.assertEqual(ow % 2, 0)
        self.assertEqual(oh % 2, 0)

    def test_library_list_rename_and_confirmed_delete(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_s:
            tmp = Path(tmp_s)
            f1 = tmp / "rynis_rec_20261225_130000.mp4"
            f1.write_bytes(b"\x00\x00\x00\x18ftypisom" + b"\x00" * 5000)

            items = list_recordings(tmp)
            self.assertEqual(len(items), 1)
            self.assertEqual(items[0].name, f1.name)

            # Reject path traversal
            ok_bad, _msg_bad, _p = rename_recording(f1, "../evil.mp4")
            self.assertFalse(ok_bad)

            # Valid rename
            ok_ren, _msg_r, new_p = rename_recording(f1, "notepad_demo")
            self.assertTrue(ok_ren)
            self.assertIsNotNone(new_p)
            self.assertEqual(new_p.name, "notepad_demo.mp4")

            # Delete blocked without confirmation
            ok_d0, _m0 = delete_recording(new_p, confirmed=False)
            self.assertFalse(ok_d0)
            self.assertTrue(new_p.is_file())

            # Confirmed delete succeeds
            ok_d1, _m1 = delete_recording(new_p, confirmed=True)
            self.assertTrue(ok_d1)
            self.assertFalse(new_p.is_file())

    def test_disk_space_guard_blocks_low_disk(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_s:
            class _FakeUsage:
                free = 50 * 1024 * 1024  # 50 MB

            with patch("rynis.modules.screen_vision.recorder.shutil.disk_usage", return_value=_FakeUsage()):
                ok, free_mb, msg = check_disk_space_ok(Path(tmp_s), min_free_mb=250.0)
                self.assertFalse(ok)
                self.assertLess(free_mb, 100.0)
                self.assertIn("low disk", msg.lower())

    def test_pause_excluded_timer_and_task_history_link(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_s:
            rec = ScreenRecorder(Path(tmp_s), fps=15)
            rec._recording = True
            rec._start_time = time.monotonic() - 2.0
            rec.pause()
            t1 = rec.elapsed_seconds
            time.sleep(0.25)
            t2 = rec.elapsed_seconds
            self.assertAlmostEqual(t1, t2, delta=0.05)
            rec.resume()
            rec._recording = False

            cfg = RecordingConfig(resolution="720p", fps=15, auto_record_tasks=True)
            self.assertTrue(cfg.auto_record_tasks)

            task = AutomationTask(goal="Recorded Notepad task")
            task.context["recording_path"] = str(Path(tmp_s) / "auto_task.mp4")
            summary = task.to_summary_dict()
            self.assertTrue(summary["recording_path"].endswith("auto_task.mp4"))


if __name__ == "__main__":
    unittest.main()
