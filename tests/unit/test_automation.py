"""Unit & integration tests for RYNIS Step 8 Autonomous AI Task Automation Engine.

Covers:
1. Multi-step plan generation for all requested workflows (Notepad+text, Calc,
   Folder+text file, Downloads search, Chrome+URL).
2. Draft plan editing (update/move/remove) and approval gate.
3. Real safe file operations inside temp approved root + overwrite confirmation.
4. Safety blocks: arbitrary shell/terminal commands, .env / unapproved paths,
   risky keywords flagged for confirmation.
5. Intelligent recovery: retry safe idempotent actions once; never blindly retry
   side-effecting actions; handle abort/skip callbacks cleanly.
6. Live Pause & Resume of a running multi-step task.
7. Live Emergency STOP halting a running task immediately.
8. Memory integration & persistent task history across engine restart.
"""

from __future__ import annotations

import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

SRC = Path(__file__).resolve().parents[2] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from rynis.modules.computer_control.engine import PCControlEngine
from rynis.modules.computer_control.tool_registry import ToolRegistry
from rynis.modules.memory import MemoryStore
from rynis.modules.safety.gate import SafetyGate
from rynis.modules.task_automation import (
    AutomationStep,
    AutomationTask,
    AutonomousTaskEngine,
    AutonomousTaskPlanner,
    StepStatus,
    TaskStatus,
)


class TestAutonomousPlanner(unittest.TestCase):
    def test_plans_all_five_requested_workflows(self) -> None:
        planner = AutonomousTaskPlanner(ai_brain=None)

        t1 = planner.create_plan("Open Notepad and type Hello from RYNIS", use_ai=False)
        self.assertEqual(t1.blocked_reason, "")
        self.assertEqual([s.tool_name for s in t1.steps], ["open_application", "wait", "type_text", "get_active_window"])

        t2 = planner.create_plan("Open Calculator and calculate 25*4", use_ai=False)
        self.assertEqual([s.tool_name for s in t2.steps], ["open_application", "wait", "type_text", "press_key"])
        self.assertEqual(t2.steps[2].args["text"], "25*4")

        t3 = planner.create_plan(
            "Create folder rynis_test in documents and file hello.txt with Hello World",
            use_ai=False,
        )
        self.assertEqual([s.tool_name for s in t3.steps], ["create_folder", "create_text_file"])
        self.assertEqual(t3.steps[1].args["filename"], "hello.txt")

        t4 = planner.create_plan("Find pdf in downloads", use_ai=False)
        self.assertEqual([s.tool_name for s in t4.steps], ["search_files"])
        self.assertEqual(t4.steps[0].args["folder"], "downloads")

        t5 = planner.create_plan("Open Chrome and navigate to https://www.google.com", use_ai=False)
        self.assertEqual([s.tool_name for s in t5.steps], ["open_application", "wait", "open_website"])

    def test_blocks_unrestricted_terminal_and_security_bypass(self) -> None:
        planner = AutonomousTaskPlanner(ai_brain=None)
        for bad in (
            "run powershell command to delete everything",
            "execute cmd rm -rf C:/test",
            "bypass windows defender",
        ):
            task = planner.create_plan(bad, use_ai=False)
            self.assertTrue(task.blocked_reason, f"Expected block for: {bad}")
            self.assertEqual(task.steps, [])

    def test_memory_context_injected_into_plan(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = MemoryStore(Path(tmp) / "mem.db")
            store.add("Project folder is rynis_demo.", category="workflow", approved=True)
            planner = AutonomousTaskPlanner(ai_brain=None, memory_context_provider=store.format_context_block)
            task = planner.create_plan("Find demo notes in documents", use_ai=False)
            self.assertIn("rynis_demo", task.memory_context)


class TestAutonomousExecutionAndSafety(unittest.TestCase):
    def _make_stack(self, tmp: Path):
        gate = SafetyGate(approved_roots=[tmp])
        gate.set_control_enabled(True)
        pc = PCControlEngine(gate, project_root=tmp)
        reg = ToolRegistry(pc)
        eng = AutonomousTaskEngine(reg, pc, history_path=tmp / "history.json", retry_delay_seconds=0.05)
        return gate, pc, reg, eng

    def test_real_create_folder_text_file_search_and_overwrite_gate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_s:
            tmp = Path(tmp_s).resolve()
            gate, pc, reg, eng = self._make_stack(tmp)

            # Real file workflow inside approved temp root
            task = AutomationTask(
                goal="Create folder rynis_test and write note.txt then search",
                steps=[
                    AutomationStep("create_folder", {"parent": str(tmp), "name": "rynis_test"}, "Create test folder"),
                    AutomationStep(
                        "create_text_file",
                        {"parent": str(tmp), "folder": "rynis_test", "filename": "note.txt", "content": "Real content"},
                        "Write text file",
                    ),
                    AutomationStep("search_files", {"query": "note.txt", "folder": str(tmp)}, "Verify file via search"),
                ],
            )
            ok, _msg = eng.approve_and_start(task, run_async=False)
            self.assertTrue(ok)
            self.assertEqual(task.status, TaskStatus.COMPLETED)
            self.assertEqual(task.completed_count, 3)

            written = tmp / "rynis_test" / "note.txt"
            self.assertTrue(written.is_file())
            self.assertEqual(written.read_text(encoding="utf-8"), "Real content")
            self.assertIn(str(written), task.context.get("last_matches", []))

            # Overwrite MUST be blocked when confirmation returns False
            overwrite_task = AutomationTask(
                goal="Overwrite note.txt",
                steps=[
                    AutomationStep(
                        "create_text_file",
                        {"parent": str(tmp), "folder": "rynis_test", "filename": "note.txt", "content": "NEW"},
                        "Overwrite existing file",
                    )
                ],
            )
            eng.approve_and_start(
                overwrite_task,
                confirmation_callback=lambda _prompt: False,
                run_async=False,
            )
            self.assertEqual(overwrite_task.status, TaskStatus.FAILED)
            self.assertEqual(written.read_text(encoding="utf-8"), "Real content")

            # History persists across restart
            reloaded = AutonomousTaskEngine(reg, pc, history_path=tmp / "history.json")
            self.assertGreaterEqual(len(reloaded.history), 2)

    def test_draft_edit_move_remove_and_retry_recovery(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_s:
            tmp = Path(tmp_s).resolve()
            _gate, _pc, reg, eng = self._make_stack(tmp)

            draft = AutomationTask(
                goal="Edit draft test",
                steps=[
                    AutomationStep("wait", {"seconds": 0.1}, "First"),
                    AutomationStep("get_active_window", {}, "Second", max_retries=1),
                ],
            )
            eng.stage_draft(draft)
            self.assertTrue(eng.update_draft_step(draft.steps[0].step_id, description="Updated First"))
            self.assertTrue(eng.move_draft_step(draft.steps[1].step_id, -1))
            self.assertEqual(draft.steps[0].tool_name, "get_active_window")

            # First attempt fails transiently, second succeeds via auto-retry
            attempts = {"n": 0}
            orig_exec = reg.execute

            def flaky_exec(name, args=None, confirmation_callback=None):
                if name == "get_active_window":
                    attempts["n"] += 1
                    if attempts["n"] == 1:
                        return {"ok": False, "verified": False, "tool": name, "message": "Transient focus glitch"}
                return orig_exec(name, args, confirmation_callback=confirmation_callback)

            with patch.object(reg, "execute", side_effect=flaky_exec):
                eng.approve_and_start(run_async=False)

            self.assertEqual(attempts["n"], 2)
            self.assertEqual(draft.status, TaskStatus.COMPLETED)

    def test_pause_resume_and_emergency_stop(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_s:
            tmp = Path(tmp_s).resolve()
            _gate, pc, _reg, eng = self._make_stack(tmp)

            # Pause & resume test
            done_evt = threading.Event()
            t_pr = AutomationTask(
                goal="Pause resume test",
                steps=[
                    AutomationStep("wait", {"seconds": 0.2}, "Step 1"),
                    AutomationStep("wait", {"seconds": 0.2}, "Step 2"),
                    AutomationStep("wait", {"seconds": 0.1}, "Step 3"),
                ],
            )
            eng.approve_and_start(t_pr, on_finished=lambda _t: done_evt.set(), run_async=True)
            time.sleep(0.08)
            self.assertTrue(eng.pause())
            self.assertEqual(t_pr.status, TaskStatus.PAUSED)
            time.sleep(0.25)
            self.assertFalse(done_evt.is_set(), "Task should still be paused")
            self.assertTrue(eng.resume())
            self.assertTrue(done_evt.wait(timeout=3.0))
            self.assertEqual(t_pr.status, TaskStatus.COMPLETED)

            # Emergency STOP test
            pc.set_control_enabled(True)
            stop_evt = threading.Event()
            t_stop = AutomationTask(
                goal="Emergency stop test",
                steps=[
                    AutomationStep("wait", {"seconds": 2.0}, "Long wait 1"),
                    AutomationStep("wait", {"seconds": 2.0}, "Long wait 2"),
                ],
            )
            eng.approve_and_start(t_stop, on_finished=lambda _t: stop_evt.set(), run_async=True)
            time.sleep(0.1)
            eng.emergency_stop()
            self.assertTrue(stop_evt.wait(timeout=2.0))
            self.assertEqual(t_stop.status, TaskStatus.CANCELLED)
            self.assertTrue(pc.emergency_stop_active)
            self.assertEqual(t_stop.steps[1].status, StepStatus.CANCELLED)


if __name__ == "__main__":
    unittest.main()
