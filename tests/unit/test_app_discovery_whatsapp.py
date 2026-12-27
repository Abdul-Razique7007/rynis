"""Unit tests for Windows App Discovery, Launch Verification & WhatsApp Automation."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SRC = Path(__file__).resolve().parents[2] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from rynis.modules.computer_control.app_registry import AppRecord, WindowsAppRegistry
from rynis.modules.computer_control.command_parser import parse_control_command
from rynis.modules.computer_control.contracts import ActionType
from rynis.modules.computer_control.engine import PCControlEngine
from rynis.modules.computer_control.tool_registry import ToolRegistry
from rynis.modules.computer_control.whatsapp import WhatsAppController
from rynis.modules.safety.gate import SafetyGate


class TestWindowsAppRegistry(unittest.TestCase):
    def _seeded_registry(self) -> WindowsAppRegistry:
        reg = WindowsAppRegistry()
        reg._records = [
            AppRecord(
                "WhatsApp",
                "uwp",
                "5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App",
                "start_apps",
                ("whatsapp", "wa", "watsapp", "व्हाट्सएप"),
                ("whatsapp",),
            ),
            AppRecord(
                "Google Chrome",
                "exe",
                r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                "app_paths",
                ("chrome", "google chrome", "क्रोम"),
                ("chrome",),
            ),
            AppRecord("Notepad", "exe", "notepad.exe", "builtin", ("notepad", "नोटपैड"), ("notepad",)),
            AppRecord("Calculator", "exe", "calc.exe", "builtin", ("calculator", "calc", "कैलकुलेटर"), ("calculator", "calc")),
        ]
        reg._last_scan = 1e12
        return reg

    def test_multilingual_aliases_match(self) -> None:
        reg = self._seeded_registry()
        for q, expected in (
            ("WhatsApp", "WhatsApp"),
            ("watsapp", "WhatsApp"),
            ("व्हाट्सएप", "WhatsApp"),
            ("Chrome", "Google Chrome"),
            ("क्रोम", "Google Chrome"),
            ("नोटपैड", "Notepad"),
            ("कैलकुलेटर", "Calculator"),
        ):
            hit = reg.find(q)
            self.assertIsNotNone(hit, f"Expected match for '{q}'")
            self.assertEqual(hit.name, expected)

    def test_launch_never_claims_success_without_verified_window(self) -> None:
        reg = self._seeded_registry()
        with (
            patch("rynis.modules.computer_control.app_registry.os.name", "nt"),
            patch("rynis.modules.computer_control.app_registry.subprocess.Popen"),
            patch("rynis.modules.computer_control.app_registry.list_visible_windows", return_value=[]),
        ):
            ok, msg, verified = reg.launch("WhatsApp", verify_timeout_s=0.3)
            self.assertFalse(ok)
            self.assertFalse(verified)
            self.assertIn("no matching window", msg.lower())


class TestWhatsAppController(unittest.TestCase):
    def test_not_installed_offers_web_and_send_requires_confirmation(self) -> None:
        reg = WindowsAppRegistry()
        reg._records = []
        reg._last_scan = 1e12
        wa = WhatsAppController(reg)

        with (
            patch("rynis.modules.computer_control.whatsapp.has_uri_protocol", return_value=False),
            patch("rynis.modules.computer_control.whatsapp.list_visible_windows", return_value=[]),
        ):
            st = wa.detect_status()
            self.assertFalse(st.installed)
            ok, msg, verified = wa.open_whatsapp(allow_web_fallback=False)
            self.assertFalse(ok)
            self.assertFalse(verified)
            self.assertIn("WhatsApp Web", msg)

            draft, err = wa.prepare_message("Rahul", "Hello bhai")
            self.assertIsNotNone(draft)
            self.assertEqual(err, "")
            self.assertIn("Rahul", draft.confirmation_prompt)
            self.assertIn("Hello bhai", draft.confirmation_prompt)

            # Refused without confirmation
            ok_s, msg_s, ver_s = wa.send_prepared_message(draft, confirmed=False)
            self.assertFalse(ok_s)
            self.assertFalse(ver_s)
            self.assertIn("confirmation", msg_s.lower())


class TestHinglishCommandParserAndTools(unittest.TestCase):
    def test_all_prompt_natural_language_examples(self) -> None:
        p1 = parse_control_command("WhatsApp kholo.")
        self.assertIsNotNone(p1)
        self.assertEqual(p1.actions[0].action_type, ActionType.WHATSAPP_OPEN)

        p2 = parse_control_command("Chrome open karo.")
        self.assertIsNotNone(p2)
        self.assertEqual(p2.actions[0].action_type, ActionType.APP_OPEN)
        self.assertEqual(p2.actions[0].params["name"], "chrome")

        p3 = parse_control_command("Notepad mein likho hello.")
        self.assertIsNotNone(p3)
        self.assertEqual([a.action_type for a in p3.actions], [ActionType.APP_OPEN, ActionType.WAIT, ActionType.KEY_TYPE])
        self.assertEqual(p3.actions[2].params["text"], "hello")

        p4 = parse_control_command("WhatsApp par Rahul ko Hello bhai bhejo.")
        self.assertIsNotNone(p4)
        self.assertEqual(p4.actions[0].action_type, ActionType.WHATSAPP_SEND)
        self.assertTrue(p4.actions[0].requires_confirmation)
        self.assertEqual(p4.actions[0].params["contact"], "Rahul")
        self.assertEqual(p4.actions[0].params["message"], "Hello bhai")

        p5 = parse_control_command("Calculator kholo aur 250 + 350 calculate karo.")
        self.assertIsNotNone(p5)
        self.assertEqual(
            [a.action_type for a in p5.actions],
            [ActionType.APP_OPEN, ActionType.WAIT, ActionType.KEY_TYPE, ActionType.KEY_PRESS],
        )
        self.assertEqual(p5.actions[2].params["text"], "250 + 350")

        p6 = parse_control_command("Save file rynis_test.txt on Desktop with Hello from RYNIS")
        self.assertIsNotNone(p6)
        self.assertEqual(p6.actions[0].action_type, ActionType.FILE_CREATE_FILE)
        self.assertEqual(p6.actions[0].params["parent"], "desktop")

    def test_tool_registry_whatsapp_confirmation_gate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            gate = SafetyGate(approved_roots=[Path(tmp)])
            gate.set_control_enabled(True)
            eng = PCControlEngine(gate, project_root=Path(tmp))
            reg = ToolRegistry(eng)

            # Denied without confirmation
            prompts: list[str] = []
            res = reg.execute(
                "send_whatsapp_message",
                {"contact": "Amit", "message": "Hi"},
                confirmation_callback=lambda p: (prompts.append(p), False)[1],
            )
            self.assertFalse(res["ok"])
            self.assertTrue(prompts)
            self.assertIn("Amit", prompts[0])
            self.assertIn("Hi", prompts[0])


if __name__ == "__main__":
    unittest.main()
