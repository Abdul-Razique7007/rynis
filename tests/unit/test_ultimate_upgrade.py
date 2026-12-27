"""Unit tests for RYNIS Ultimate Upgrade (PC Intel, Assistant, Proactivity, Web & File Intel)."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from rynis.core.models import BrainConfig, SystemSnapshot
from rynis.modules.ai_brain.brain import AIBrain
from rynis.modules.ai_brain.providers.base import BrainResponse
from rynis.modules.file_intelligence import FileIntelligenceService
from rynis.modules.pc_intelligence import DriveInfo, GPUInfo, PCIntelligenceService
from rynis.modules.personal_assistant import PersonalAssistantStore, ProactivityMonitor
from rynis.modules.safety.gate import SafetyGate
from rynis.modules.web_research.reader import fetch_webpage_text, save_research_note


def _snap(cpu: float = 20.0, ram: float = 35.0) -> SystemSnapshot:
    return SystemSnapshot(
        cpu_percent=cpu,
        memory_percent=ram,
        memory_used_gb=22.4,
        memory_total_gb=64.0,
        disk_percent=50.0,
        disk_free_gb=500.0,
        disk_total_gb=1000.0,
        battery_percent=None,
        battery_plugged=None,
        uptime_seconds=3600,
        os_label="Windows 11",
        python_label="Python 3.13",
        hostname="TEST-PC",
    )


class _FakeProvider:
    def is_configured(self) -> bool:
        return True

    def generate(self, turns, system_instruction, **kwargs) -> BrainResponse:
        return BrainResponse(text="- Summary bullet 1", model="fake", latency_ms=5)

    def test_connection(self, model: str) -> tuple[bool, str]:
        return True, "OK"


class TestPCIntelligenceAndProactivity(unittest.TestCase):
    def test_health_score_and_advisories(self) -> None:
        drives = [DriveInfo("C:\\", 1000.0, 940.0, 60.0, 94.0)]
        score, adv = PCIntelligenceService.evaluate_health(
            _snap(cpu=95.0, ram=91.0),
            drives=drives,
            gpu=GPUInfo(False, "No GPU"),
        )
        self.assertLess(score, 50)
        joined = " ".join(adv).lower()
        self.assertIn("cpu", joined)
        self.assertIn("ram", joined)
        self.assertIn("disk", joined)

    def test_proactivity_rate_limit_and_due_reminders(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = PersonalAssistantStore(Path(tmp) / "assistant.db")
            store.add_reminder("Backup docs", due_at="2020-01-01T00:00:00+00:00", priority="high")

            mon = ProactivityMonitor(cooldown_seconds=300.0)
            low_drive = [DriveInfo("C:\\", 500.0, 490.0, 10.0, 98.0)]

            a1 = mon.check(_snap(cpu=95.0, ram=40.0), low_drive, assistant=store, now=100.0)
            titles1 = [a.title for a in a1]
            self.assertIn("Low Disk Space (C:\\)", titles1)
            self.assertIn("Reminder Due", titles1)
            # Single CPU spike should NOT alert immediately
            self.assertNotIn("Sustained High CPU Usage", titles1)

            # Second check within cooldown does not duplicate disk alert or reminder
            a2 = mon.check(_snap(cpu=96.0, ram=40.0), low_drive, assistant=store, now=120.0)
            self.assertEqual(a2, [])

            # Third sustained CPU spike triggers advisory
            a3 = mon.check(_snap(cpu=97.0, ram=40.0), low_drive, assistant=store, now=140.0)
            self.assertTrue(any("Sustained High CPU" in a.title for a in a3))


class TestPersonalAssistantStore(unittest.TestCase):
    def test_crud_briefing_and_calendar_stub(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "assistant.db"
            store = PersonalAssistantStore(db)
            self.assertFalse(store.calendar.is_connected())

            rem = store.add_reminder("Prepare report", priority="high")
            proj = store.add_project("RYNIS Desktop", notes="Windows 11 build")
            store.add_notification("Info", "Test notification", "info")

            brief = store.build_daily_briefing(
                memory_count=4,
                health_score=96,
                advisories=["Optimal"],
                mic_available=False,
            )
            self.assertIn("96/100", brief)
            self.assertIn("Prepare report", brief)
            self.assertIn("RYNIS Desktop", brief)
            self.assertIn("No Microphone Mode", brief)
            self.assertIn("Not Connected", brief)

            # Persistence after reopen
            reopened = PersonalAssistantStore(db)
            self.assertEqual(len(reopened.list_reminders()), 1)
            self.assertEqual(len(reopened.list_projects()), 1)
            self.assertEqual(reopened.unread_count(), 1)
            reopened.mark_all_notifications_read()
            self.assertEqual(reopened.unread_count(), 0)
            self.assertTrue(reopened.set_reminder_completed(rem.reminder_id, True))
            self.assertTrue(reopened.delete_project(proj.project_id))


class TestWebAndFileIntelligence(unittest.TestCase):
    def test_ssrf_block_and_research_note(self) -> None:
        ok, _t, _txt, err = fetch_webpage_text("http://127.0.0.1:8080/admin")
        self.assertFalse(ok)
        self.assertIn("Blocked", err)

        ok2, _t2, _txt2, err2 = fetch_webpage_text("file:///etc/passwd")
        self.assertFalse(ok2)
        self.assertTrue(err2)

        with tempfile.TemporaryDirectory() as tmp:
            saved, _msg, path = save_research_note(Path(tmp), "Test Article", "https://example.com", "Key facts.")
            self.assertTrue(saved)
            self.assertIsNotNone(path)
            self.assertTrue(path.is_file())

    def test_file_intelligence_read_organize_and_report_overwrite_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_s:
            tmp = Path(tmp_s).resolve()
            gate = SafetyGate(approved_roots=[tmp])
            fi = FileIntelligenceService(gate, project_root=tmp)

            sample = tmp / "notes.txt"
            sample.write_text("Hello RYNIS File Intelligence", encoding="utf-8")
            (tmp / "photo.png").write_bytes(b"fake")

            ok, content, _msg = fi.read_document(str(sample))
            self.assertTrue(ok)
            self.assertIn("File Intelligence", content)

            ok_p, moves, _msg_p = fi.preview_organize_folder(str(tmp))
            self.assertTrue(ok_p)
            self.assertEqual(len(moves), 2)

            # Denied without confirmation
            ok_deny, _m_d, moved_0 = fi.apply_organize_moves(moves, confirmed=False)
            self.assertFalse(ok_deny)
            self.assertEqual(moved_0, 0)

            # Approved move succeeds
            ok_mv, _m_mv, moved_n = fi.apply_organize_moves(moves, confirmed=True)
            self.assertTrue(ok_mv)
            self.assertEqual(moved_n, 2)
            self.assertTrue((tmp / "Documents" / "notes.txt").is_file())
            self.assertTrue((tmp / "Images" / "photo.png").is_file())

            # Report overwrite blocked without confirmation
            ok_r1, _m1, rp = fi.save_report(str(tmp), "summary.md", "V1")
            self.assertTrue(ok_r1)
            self.assertIsNotNone(rp)
            ok_r2, msg_r2, _rp2 = fi.save_report(str(tmp), "summary.md", "V2", overwrite=False)
            self.assertFalse(ok_r2)
            self.assertIn("already exists", msg_r2.lower())


class TestConversationSummarizer(unittest.TestCase):
    def test_summarize_conversation_and_text(self) -> None:
        brain = AIBrain(BrainConfig(), provider=_FakeProvider())
        brain.ask("Hello RYNIS")
        ok, summary = brain.summarize_conversation()
        self.assertTrue(ok)
        self.assertIn("Summary bullet 1", summary)


if __name__ == "__main__":
    unittest.main()
