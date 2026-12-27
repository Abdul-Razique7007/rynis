"""Unit tests for CentralToolRegistry, Gemini Tool Exposure & Brain Routing Fix."""

from __future__ import annotations

import sys
import tempfile
import time
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from rynis.core.backend import RynisBackend
from rynis.core.central_tools import CentralToolRegistry, ToolSpec
from rynis.core.tool_bootstrap import build_central_tool_registry
from rynis.modules.ai_brain.brain import AIBrain
from rynis.modules.ai_brain.providers.base import BrainResponse
from rynis.modules.safety.permissions import PermissionScope


class _RecordingProvider:
    def __init__(self) -> None:
        self.last_enable_web_search: bool | None = None

    def is_configured(self) -> bool:
        return True

    def generate(self, turns, system_instruction, enable_web_search=False, **kwargs) -> BrainResponse:
        self.last_enable_web_search = enable_web_search
        return BrainResponse(text="ok", model="fake", latency_ms=1)

    def test_connection(self, model: str) -> tuple[bool, str]:
        return True, "OK"


class TestCentralToolRegistry(unittest.TestCase):
    def test_timeout_error_and_telemetry_tracking(self) -> None:
        reg = CentralToolRegistry()

        def _slow(_a):
            time.sleep(2.0)
            return {"ok": True, "verified": True}

        def _boom(_a):
            raise RuntimeError("boom!")

        reg.register(
            ToolSpec("slow_tool", "Test", "Slow", {"type": "OBJECT", "properties": {}}, None, 1.0, _slow)
        )
        reg.register(
            ToolSpec("boom_tool", "Test", "Boom", {"type": "OBJECT", "properties": {}}, None, 5.0, _boom)
        )
        reg.register(
            ToolSpec(
                "off_tool", "Test", "Off", {"type": "OBJECT", "properties": {}},
                PermissionScope.SCREEN_RECORDING, 5.0,
                lambda _a: {"ok": True},
                availability_check=lambda: (False, "encoder missing"),
            )
        )

        r_timeout = reg.execute("slow_tool")
        self.assertFalse(r_timeout["ok"])
        self.assertIn("timed out", r_timeout["message"].lower())

        r_boom = reg.execute("boom_tool")
        self.assertFalse(r_boom["ok"])
        self.assertIn("boom!", r_boom["message"])

        r_off = reg.execute("off_tool")
        self.assertFalse(r_off["ok"])
        self.assertIn("encoder missing", r_off["message"])

        self.assertEqual(reg.last_record.tool_name, "off_tool")
        self.assertEqual(len(reg.history), 3)

    def test_all_required_recording_and_vision_tools_registered(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            backend = RynisBackend(settings_path=Path(tmp) / "settings.yaml")
            backend.recordings_dir = Path(tmp) / "recordings"
            backend.recordings_dir.mkdir(parents=True, exist_ok=True)
            (backend.recordings_dir / "demo_rec.mp4").write_bytes(b"\x00\x00\x00\x18ftypisom" + b"\x00" * 5000)

            reg = build_central_tool_registry(
                backend=backend,
                pc_registry=backend.tool_registry,
                confirm_cb=lambda _p: False,
                rec_start_cb=lambda l, r, f: {"ok": True, "verified": True, "message": "started"},
                rec_pause_cb=lambda: {"ok": True, "verified": True, "message": "paused"},
                rec_resume_cb=lambda: {"ok": True, "verified": True, "message": "resumed"},
                rec_stop_cb=lambda: {"ok": True, "verified": True, "message": "stopped"},
                rec_play_cb=lambda fn: {"ok": True, "verified": True, "message": f"playing {fn}"},
                capture_screen_cb=lambda idx: {"ok": True, "verified": True, "message": "captured"},
            )
            names = {d["name"] for d in reg.gemini_declarations()}
            for required in (
                "start_recording",
                "pause_recording",
                "resume_recording",
                "stop_recording",
                "get_recording_status",
                "list_recordings",
                "play_recording",
                "open_recordings_folder",
                "capture_screenshot",
                "analyze_screen",
                "locate_ui_element",
                "open_application",
                "find_application",
                "open_whatsapp",
                "send_whatsapp_message",
                "get_system_health",
                "search_memories",
                "get_daily_briefing",
            ):
                self.assertIn(required, names, f"Missing required Gemini tool: {required}")

            res_list = reg.execute("list_recordings")
            self.assertTrue(res_list["ok"])
            self.assertEqual(len(res_list["recordings"]), 1)
            self.assertEqual(res_list["recordings"][0]["name"], "demo_rec.mp4")


class TestBrainToolRoutingFix(unittest.TestCase):
    def test_web_keywords_do_not_suppress_local_tools(self) -> None:
        prov = _RecordingProvider()
        from rynis.core.models import BrainConfig

        brain = AIBrain(BrainConfig(enable_web_research=True), provider=prov)
        for cmd in (
            "Chrome kholo aur website search karo",
            "Meri recording dikhao",
            "Screen recording start karo",
            "Aaj ka daily briefing dikhao",
        ):
            brain.ask(cmd)
            self.assertFalse(prov.last_enable_web_search, f"Local command wrongly disabled tools: {cmd}")

        # Pure web research still enables google_search
        brain.ask("Latest Python news 2026")
        self.assertTrue(prov.last_enable_web_search)


if __name__ == "__main__":
    unittest.main()
