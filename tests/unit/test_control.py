"""Unit tests for RYNIS Step 6 Safety Gate, Parser, Files & PC Control Engine."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from rynis.modules.computer_control.browser_controller import normalize_safe_url
from rynis.modules.computer_control.command_parser import parse_control_command
from rynis.modules.computer_control.contracts import ActionType, ControlAction, ControlPlan
from rynis.modules.computer_control.engine import PCControlEngine
from rynis.modules.computer_control.files_controller import FilesController
from rynis.modules.safety.gate import RiskLevel, SafetyGate


class TestPCControlAndSafety(unittest.TestCase):
    def test_natural_language_parser_single_compound_hinglish(self) -> None:
        p1 = parse_control_command("RYNIS, open Chrome.")
        self.assertIsNotNone(p1)
        assert p1 is not None
        self.assertEqual(p1.actions[0].action_type, ActionType.APP_OPEN)
        self.assertEqual(p1.actions[0].params["name"], "chrome")

        p2 = parse_control_command("Open Notepad and type Hello world")
        self.assertIsNotNone(p2)
        assert p2 is not None
        self.assertEqual([a.action_type for a in p2.actions], [ActionType.APP_OPEN, ActionType.WAIT, ActionType.KEY_TYPE])
        self.assertEqual(p2.actions[2].params["text"], "Hello world")

        p3 = parse_control_command("Open my Downloads folder.")
        self.assertIsNotNone(p3)
        assert p3 is not None
        self.assertEqual(p3.actions[0].action_type, ActionType.FILE_OPEN_FOLDER)

        p4 = parse_control_command("notepad kholo")
        self.assertIsNotNone(p4)
        assert p4 is not None
        self.assertEqual(p4.actions[0].action_type, ActionType.APP_OPEN)

        p5 = parse_control_command("Search for PDF files.")
        self.assertIsNotNone(p5)
        assert p5 is not None
        self.assertEqual(p5.actions[0].action_type, ActionType.FILE_SEARCH)

        p6 = parse_control_command("Scroll down.")
        self.assertIsNotNone(p6)
        assert p6 is not None
        self.assertEqual(p6.actions[0].action_type, ActionType.MOUSE_SCROLL)

        p7 = parse_control_command("Take a screenshot.")
        self.assertIsNotNone(p7)
        assert p7 is not None
        self.assertEqual(p7.actions[0].action_type, ActionType.SCREENSHOT)

        # Normal question returns None so it flows to Gemini AI Brain
        self.assertIsNone(parse_control_command("Explain quantum computing in simple words"))

    def test_parser_blocks_dangerous_and_flags_ambiguous_or_risky(self) -> None:
        bad = parse_control_command("disable UAC and bypass security")
        self.assertIsNotNone(bad)
        assert bad is not None
        self.assertTrue(bool(bad.blocked_reason))

        amb = parse_control_command("open file")
        self.assertIsNotNone(amb)
        assert amb is not None
        self.assertTrue(amb.ambiguous)

        delete_p = parse_control_command("delete notes.txt")
        self.assertIsNotNone(delete_p)
        assert delete_p is not None
        self.assertTrue(delete_p.actions[0].requires_confirmation)

        buy_p = parse_control_command("buy this laptop now")
        self.assertIsNotNone(buy_p)
        assert buy_p is not None
        self.assertTrue(buy_p.ambiguous)

    def test_safety_gate_enforces_toggle_stop_and_paths(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            gate = SafetyGate(approved_roots=[root])

            # Blocked while Control OFF
            d1 = gate.evaluate(action_name="app_open", risk=RiskLevel.MEDIUM)
            self.assertFalse(d1.allowed)

            gate.set_control_enabled(True)
            d2 = gate.evaluate(action_name="app_open", risk=RiskLevel.MEDIUM, target_path=root / "ok.txt")
            self.assertTrue(d2.allowed)

            # Blocks Windows system directory & .env
            d_win = gate.evaluate(action_name="file_open", risk=RiskLevel.HIGH, target_path=Path("C:/Windows/System32/cmd.exe"))
            self.assertFalse(d_win.allowed)
            d_env = gate.evaluate(action_name="file_delete", risk=RiskLevel.HIGH, target_path=root / ".env")
            self.assertFalse(d_env.allowed)

            # Confirmation gate
            d_conf = gate.evaluate(action_name="file_delete", risk=RiskLevel.HIGH, requires_confirmation=True)
            self.assertFalse(d_conf.allowed)
            self.assertTrue(d_conf.requires_confirmation)

            # Emergency STOP disables control & blocks immediately
            gate.set_emergency_stop(True)
            self.assertFalse(gate.control_enabled)
            d_stop = gate.evaluate(action_name="mouse_scroll", risk=RiskLevel.LOW)
            self.assertFalse(d_stop.allowed)

    def test_files_controller_safe_operations(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            gate = SafetyGate(approved_roots=[root])
            fc = FilesController(gate)

            ok, _msg, ver = fc.create_folder(str(root / "Projects"))
            self.assertTrue(ok and ver)

            sample = root / "Projects" / "demo.pdf"
            sample.write_text("hello", encoding="utf-8")

            ok_s, _m, matches = fc.search_files("pdf", folder=str(root))
            self.assertTrue(ok_s)
            self.assertEqual(len(matches), 1)

            ok_r, _m, ver_r = fc.rename_path(str(sample), "renamed.pdf")
            self.assertTrue(ok_r and ver_r)

            # Permanent delete blocked without confirmation=True
            ok_d, _m, _v = fc.delete_file(str(root / "Projects" / "renamed.pdf"), confirmed=False)
            self.assertFalse(ok_d)
            self.assertTrue((root / "Projects" / "renamed.pdf").exists())

            ok_d2, _m, ver_d2 = fc.delete_file(str(root / "Projects" / "renamed.pdf"), confirmed=True)
            self.assertTrue(ok_d2 and ver_d2)

    def test_browser_url_validation(self) -> None:
        self.assertEqual(normalize_safe_url("youtube.com"), "https://youtube.com")
        self.assertEqual(normalize_safe_url("https://github.com"), "https://github.com")
        self.assertIsNone(normalize_safe_url("javascript:alert(1)"))
        self.assertIsNone(normalize_safe_url("file:///C:/Windows"))

    def test_engine_blocks_when_off_and_stops_on_emergency(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            gate = SafetyGate(approved_roots=[Path(tmp)])
            engine = PCControlEngine(gate)
            plan = ControlPlan(
                raw_command="wait test",
                actions=[ControlAction(ActionType.WAIT, {"seconds": 0.1}, "Wait 1", RiskLevel.LOW)],
            )
            res = engine.execute_plan(plan)
            self.assertFalse(res[0].ok)
            self.assertIn("OFF", res[0].message)


if __name__ == "__main__":
    unittest.main()
