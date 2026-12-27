"""Unit tests verifying the RYNIS Task Execution Repair (Tasks A–E + auto-prompt)."""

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
from rynis.modules.computer_control.command_parser import parse_control_command
from rynis.modules.computer_control.contracts import ActionType
from rynis.modules.safety.gate import SafetyGate


class TestExecutionRepairTasksAToE(unittest.TestCase):
    def test_command_parser_for_tasks_a_b_c_d(self) -> None:
        p_a = parse_control_command('Open Notepad and type "RYNIS TASK TEST"')
        self.assertIsNotNone(p_a)
        self.assertEqual([a.action_type for a in p_a.actions], [ActionType.APP_OPEN, ActionType.WAIT, ActionType.KEY_TYPE])
        self.assertEqual(p_a.actions[2].params["text"], "RYNIS TASK TEST")

        p_b = parse_control_command("Save a text file named RYNIS_TEST.txt on Desktop.")
        self.assertIsNotNone(p_b)
        self.assertEqual(p_b.actions[0].action_type, ActionType.FILE_CREATE_FILE)
        self.assertEqual(p_b.actions[0].params["parent"], "desktop")
        self.assertEqual(p_b.actions[0].params["filename"], "RYNIS_TEST.txt")

        p_c = parse_control_command("Open Calculator.")
        self.assertIsNotNone(p_c)
        self.assertEqual(p_c.actions[0].action_type, ActionType.APP_OPEN)
        self.assertEqual(p_c.actions[0].params["name"], "calculator")

        p_d = parse_control_command("Create a folder named RYNIS_TEST on Desktop.")
        self.assertIsNotNone(p_d)
        self.assertEqual(p_d.actions[0].action_type, ActionType.FILE_CREATE_FOLDER)
        self.assertEqual(p_d.actions[0].params["parent"], "desktop")
        self.assertEqual(p_d.actions[0].params["name"], "RYNIS_TEST")

    def test_real_file_folder_create_find_and_pc_control_auto_prompt(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_s:
            tmp = Path(tmp_s).resolve()
            backend = RynisBackend(settings_path=tmp / "settings.yaml")
            backend.safety_gate = SafetyGate(approved_roots=[tmp])
            backend.pc_control._safety = backend.safety_gate
            backend.pc_control._files._safety = backend.safety_gate
            backend.pc_control._project_root = tmp
            backend.pc_control._files._project_root = tmp

            prompts: list[str] = []
            allow_holder = {"allow": False}

            def _confirm(msg: str) -> bool:
                prompts.append(msg)
                return allow_holder["allow"]

            reg = build_central_tool_registry(
                backend=backend,
                pc_registry=backend.tool_registry,
                confirm_cb=_confirm,
                rec_start_cb=lambda l, r, f: {"ok": True},
                rec_pause_cb=lambda: {"ok": True},
                rec_resume_cb=lambda: {"ok": True},
                rec_stop_cb=lambda: {"ok": True},
                rec_play_cb=lambda fn: {"ok": True},
                capture_screen_cb=lambda idx: {"ok": True},
            )

            # 1. PC Control starts OFF: denying prompt blocks cleanly
            self.assertFalse(backend.pc_control.control_enabled)
            res_deny = reg.execute("create_folder", {"parent": str(tmp), "name": "RYNIS_TEST"})
            self.assertFalse(res_deny["ok"])
            self.assertTrue(prompts)
            self.assertIn("PC Control is OFF", res_deny["message"])

            # 2. Approving prompt auto-enables PC Control & executes Task D (create folder)
            allow_holder["allow"] = True
            res_d = reg.execute("create_folder", {"parent": str(tmp), "name": "RYNIS_TEST"})
            self.assertTrue(res_d["ok"])
            self.assertTrue(res_d["verified"])
            self.assertTrue(res_d["exists"])
            self.assertTrue(res_d["is_dir"])
            self.assertEqual(Path(res_d["path"]), tmp / "RYNIS_TEST")

            # 3. Task B: create RYNIS_TEST.txt & verify absolute path + bytes
            res_b = reg.execute(
                "create_text_file",
                {"parent": str(tmp), "filename": "RYNIS_TEST.txt", "content": "RYNIS TASK TEST"},
            )
            self.assertTrue(res_b["ok"])
            self.assertTrue(res_b["verified"])
            self.assertTrue(res_b["exists"])
            self.assertTrue(res_b["is_file"])
            self.assertEqual(res_b["size_bytes"], len("RYNIS TASK TEST"))
            self.assertEqual(Path(res_b["path"]).read_text(encoding="utf-8"), "RYNIS TASK TEST")

            # 4. Task E: find the folder RYNIS_TEST and verify it exists
            res_e = reg.execute("search_files", {"query": "RYNIS_TEST", "folder": str(tmp), "include_folders": True})
            self.assertTrue(res_e["ok"])
            folder_hits = [f for f in res_e["files"] if f["category"] == "folder" and f["name"] == "RYNIS_TEST"]
            self.assertEqual(len(folder_hits), 1)
            self.assertEqual(Path(folder_hits[0]["path"]), tmp / "RYNIS_TEST")


if __name__ == "__main__":
    unittest.main()
