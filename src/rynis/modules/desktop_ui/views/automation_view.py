"""Premium Live Autonomous AI Task Automation Dashboard (Step 8).

Works 100% via typed instructions (No Microphone Mode supported).
Every multi-step plan is shown for review, editing, approval, or cancellation
before ANY desktop automation action executes.
"""

from __future__ import annotations

import json

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from rynis.modules.desktop_ui.controllers.app_controller import AppController
from rynis.modules.desktop_ui.widgets.glass_panel import GlassPanel, StatusBadge
from rynis.modules.task_automation.contracts import (
    AutomationStep,
    AutomationTask,
    StepStatus,
    TaskStatus,
)

_STEP_META: dict[StepStatus, tuple[str, str]] = {
    StepStatus.PENDING: ("PENDING", "#7A8CA8"),
    StepStatus.RUNNING: ("RUNNING", "#22E6F5"),
    StepStatus.RETRYING: ("RETRYING", "#FBBF24"),
    StepStatus.WAITING_CONFIRMATION: ("CONFIRM", "#F472B6"),
    StepStatus.COMPLETED: ("DONE", "#34D399"),
    StepStatus.FAILED: ("FAILED", "#FB7185"),
    StepStatus.SKIPPED: ("SKIPPED", "#94A3B8"),
    StepStatus.CANCELLED: ("CANCELLED", "#FB7185"),
}

_TASK_META: dict[TaskStatus, tuple[str, str]] = {
    TaskStatus.DRAFT: ("PLAN REVIEW", "#A78BFA"),
    TaskStatus.APPROVED: ("STARTING", "#22E6F5"),
    TaskStatus.RUNNING: ("EXECUTING", "#22E6F5"),
    TaskStatus.PAUSED: ("PAUSED", "#FBBF24"),
    TaskStatus.COMPLETED: ("COMPLETED", "#34D399"),
    TaskStatus.FAILED: ("FAILED", "#FB7185"),
    TaskStatus.CANCELLED: ("CANCELLED", "#FB7185"),
}


def _clear_layout_widgets(layout) -> None:
    while layout.count() > 0:
        item = layout.takeAt(0)
        w = item.widget()
        if w is not None:
            w.hide()
            w.setParent(None)
            w.deleteLater()


class _EditStepDialog(QDialog):
    """Modal editor to adjust a draft step's description and JSON arguments."""

    def __init__(self, step: AutomationStep, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Edit Step — {step.tool_name}")
        self.setMinimumWidth(460)
        layout = QVBoxLayout(self)
        layout.setSpacing(8)

        layout.addWidget(QLabel(f"Approved Tool: {step.tool_name}"))
        layout.addWidget(QLabel("Description:"))
        self._desc = QLineEdit(step.description)
        layout.addWidget(self._desc)

        layout.addWidget(QLabel("Arguments (JSON object):"))
        self._args = QTextEdit()
        self._args.setPlainText(json.dumps(step.args, indent=2, ensure_ascii=False))
        self._args.setFixedHeight(140)
        self._args.setStyleSheet("font-family: Consolas, monospace;")
        layout.addWidget(self._args)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)

    def values(self) -> tuple[str, dict | None, str]:
        try:
            parsed = json.loads(self._args.toPlainText().strip() or "{}")
            if not isinstance(parsed, dict):
                return self._desc.text().strip(), None, "Arguments must be a JSON object ({...})."
        except Exception as exc:
            return self._desc.text().strip(), None, f"Invalid JSON: {exc}"
        return self._desc.text().strip(), parsed, ""


class AutomationDashboardView(QWidget):
    """Live Autonomous AI Task Planner, Executor & Recovery Dashboard."""

    def __init__(self, controller: AppController, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._controller = controller

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)

        # Header
        hdr = QHBoxLayout()
        tbox = QVBoxLayout()
        tbox.setSpacing(2)
        title = QLabel("AUTONOMOUS TASK AUTOMATION")
        title.setStyleSheet("font-size: 18px; font-weight: 700; letter-spacing: 2px;")
        sub = QLabel(
            "Typed multi-step planning with review/edit/approve gates, live Pause/Resume, "
            "verified recovery & Safety Gate enforcement (No Microphone required)."
        )
        sub.setObjectName("MutedLabel")
        sub.setWordWrap(True)
        tbox.addWidget(title)
        tbox.addWidget(sub)
        hdr.addLayout(tbox, stretch=1)

        self._status_badge = StatusBadge("IDLE", "#7A8CA8")
        hdr.addWidget(self._status_badge)

        self._estop_btn = QPushButton("EMERGENCY STOP")
        self._estop_btn.setObjectName("KillSwitchBtn")
        self._estop_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._estop_btn.setToolTip("Immediately halt any running autonomous task and PC Control")
        self._estop_btn.clicked.connect(self._controller.emergency_stop_automation)
        hdr.addWidget(self._estop_btn)
        root.addLayout(hdr)

        # Goal Input & Plan Builder
        plan_panel = GlassPanel(
            title="New Autonomous Goal (Typed — No Mic Needed)",
            badge="PLAN BEFORE RUN",
            badge_color="#A78BFA",
        )
        input_row = QHBoxLayout()
        input_row.setSpacing(8)
        self._goal_input = QLineEdit()
        self._goal_input.setPlaceholderText(
            "e.g., Open Notepad and type Hello from RYNIS  |  Create folder rynis_test in documents and file note.txt with Hello"
        )
        self._goal_input.setMinimumHeight(38)
        self._goal_input.returnPressed.connect(self._on_generate_plan)
        input_row.addWidget(self._goal_input, stretch=1)

        self._gen_btn = QPushButton("Generate Plan")
        self._gen_btn.setProperty("accent", True)
        self._gen_btn.setFixedHeight(38)
        self._gen_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._gen_btn.clicked.connect(self._on_generate_plan)
        input_row.addWidget(self._gen_btn)
        plan_panel.add_layout(input_row)

        # Quick workflow preset buttons
        chips_row = QHBoxLayout()
        chips_row.setSpacing(6)
        presets = (
            ("Notepad + Text", "Open Notepad and type Hello from RYNIS"),
            ("Calc 25*4", "Open Calculator and calculate 25*4"),
            ("Folder + File", "Create folder rynis_test in documents and file hello.txt with Hello from RYNIS"),
            ("Find PDF", "Find pdf in downloads"),
            ("Chrome + Web", "Open Chrome and navigate to https://www.google.com"),
        )
        for label, prompt in presets:
            b = QPushButton(label)
            b.setProperty("pill", True)
            b.setStyleSheet("padding: 3px 9px; font-size: 10.5px;")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, p=prompt: (self._goal_input.setText(p), self._on_generate_plan()))
            chips_row.addWidget(b)
        chips_row.addStretch(1)
        plan_panel.add_layout(chips_row)

        self._planner_msg = QLabel("")
        self._planner_msg.setWordWrap(True)
        self._planner_msg.setStyleSheet("font-size: 11.5px; color: #FBBF24;")
        self._planner_msg.setVisible(False)
        plan_panel.add_widget(self._planner_msg)
        root.addWidget(plan_panel)

        # Split main body: Current/Draft Task (left) + Task History (right)
        body = QHBoxLayout()
        body.setSpacing(12)

        # Left: Draft / Live Task Execution Panel
        self._exec_panel = GlassPanel(
            title="Current Task & Step Timeline",
            badge="READY",
            badge_color="#22E6F5",
        )
        self._goal_lbl = QLabel("No active or drafted task. Enter a goal above and click Generate Plan.")
        self._goal_lbl.setWordWrap(True)
        self._goal_lbl.setStyleSheet("font-size: 13px; font-weight: 600;")
        self._exec_panel.add_widget(self._goal_lbl)

        # Memory context hint
        self._mem_lbl = QLabel("")
        self._mem_lbl.setWordWrap(True)
        self._mem_lbl.setObjectName("MutedLabel")
        self._mem_lbl.setStyleSheet("font-size: 10.5px;")
        self._mem_lbl.setVisible(False)
        self._exec_panel.add_widget(self._mem_lbl)

        # Progress bar + counters
        prog_row = QHBoxLayout()
        self._progress = QProgressBar()
        self._progress.setRange(0, 100)
        self._progress.setValue(0)
        prog_row.addWidget(self._progress, stretch=1)
        self._counts_lbl = QLabel("0 planned • 0 done • 0 failed")
        self._counts_lbl.setObjectName("MutedLabel")
        self._counts_lbl.setStyleSheet("font-size: 11px;")
        prog_row.addWidget(self._counts_lbl)
        self._exec_panel.add_layout(prog_row)

        # Action controls row
        ctrl_row = QHBoxLayout()
        ctrl_row.setSpacing(6)
        self._approve_btn = QPushButton("Approve && Run")
        self._approve_btn.setProperty("accent", True)
        self._approve_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._approve_btn.clicked.connect(self._controller.approve_automation_draft)
        ctrl_row.addWidget(self._approve_btn)

        self._cancel_draft_btn = QPushButton("Cancel Plan")
        self._cancel_draft_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._cancel_draft_btn.clicked.connect(self._controller.cancel_automation_draft)
        ctrl_row.addWidget(self._cancel_draft_btn)

        self._pause_btn = QPushButton("Pause")
        self._pause_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._pause_btn.clicked.connect(self._controller.pause_automation)
        ctrl_row.addWidget(self._pause_btn)

        self._resume_btn = QPushButton("Resume")
        self._resume_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._resume_btn.clicked.connect(self._controller.resume_automation)
        ctrl_row.addWidget(self._resume_btn)

        self._save_mem_btn = QPushButton("Save Context")
        self._save_mem_btn.setToolTip("Save this task goal as an approved project note in Long-term Memory")
        self._save_mem_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._save_mem_btn.clicked.connect(self._on_save_to_memory)
        ctrl_row.addWidget(self._save_mem_btn)
        ctrl_row.addStretch(1)
        self._exec_panel.add_layout(ctrl_row)

        # Scrollable steps list
        self._steps_scroll = QScrollArea()
        self._steps_scroll.setWidgetResizable(True)
        self._steps_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._steps_scroll.setStyleSheet("QScrollArea { background-color: rgba(5, 9, 20, 0.35); border-radius: 9px; }")
        self._steps_scroll.viewport().setStyleSheet("background-color: rgba(5, 9, 20, 0.35);")
        self._steps_container = QWidget()
        self._steps_container.setStyleSheet("background-color: transparent;")
        self._steps_layout = QVBoxLayout(self._steps_container)
        self._steps_layout.setContentsMargins(8, 8, 8, 8)
        self._steps_layout.setSpacing(7)
        self._steps_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self._steps_scroll.setWidget(self._steps_container)
        self._exec_panel.add_widget(self._steps_scroll, stretch=1)

        body.addWidget(self._exec_panel, stretch=3)

        # Right: Task History Panel
        hist_panel = GlassPanel(title="Task History", badge="PERSISTED", badge_color="#38BDF8")
        if hist_panel.header_layout is not None:
            clr_btn = QPushButton("Clear")
            clr_btn.setFixedHeight(22)
            clr_btn.setStyleSheet("padding: 1px 8px; font-size: 10.5px;")
            clr_btn.clicked.connect(self._on_clear_history)
            hist_panel.header_layout.addWidget(clr_btn)

        self._hist_scroll = QScrollArea()
        self._hist_scroll.setWidgetResizable(True)
        self._hist_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._hist_scroll.setStyleSheet("QScrollArea { background-color: rgba(5, 9, 20, 0.35); border-radius: 9px; }")
        self._hist_scroll.viewport().setStyleSheet("background-color: rgba(5, 9, 20, 0.35);")
        self._hist_container = QWidget()
        self._hist_container.setStyleSheet("background-color: transparent;")
        self._hist_layout = QVBoxLayout(self._hist_container)
        self._hist_layout.setContentsMargins(6, 6, 6, 6)
        self._hist_layout.setSpacing(6)
        self._hist_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self._hist_scroll.setWidget(self._hist_container)
        hist_panel.add_widget(self._hist_scroll, stretch=1)
        body.addWidget(hist_panel, stretch=2)

        root.addLayout(body, stretch=1)

        # Signals
        self._controller.automationDraftChanged.connect(lambda _t: self._refresh())
        self._controller.automationUpdated.connect(lambda _t: self._refresh())
        self._controller.automationFinished.connect(lambda _t: self._refresh())
        self._controller.automationPlanningChanged.connect(self._on_planning_busy)
        self._controller.automationError.connect(self._on_planner_error)
        self._refresh()

    # ------------------------------------------------------------------
    # Handlers
    # ------------------------------------------------------------------
    def _on_generate_plan(self) -> None:
        goal = self._goal_input.text().strip()
        if not goal:
            return
        self._planner_msg.setVisible(False)
        self._controller.draft_automation_task(goal)

    def _on_planning_busy(self, busy: bool) -> None:
        self._gen_btn.setEnabled(not busy)
        self._gen_btn.setText("Planning..." if busy else "Generate Plan")

    def _on_planner_error(self, msg: str) -> None:
        self._planner_msg.setText(msg)
        self._planner_msg.setVisible(bool(msg))

    def _on_edit_step(self, step: AutomationStep) -> None:
        dlg = _EditStepDialog(step, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        desc, args, err = dlg.values()
        if err:
            QMessageBox.warning(self, "Invalid Step Arguments", err)
            return
        self._controller.update_automation_draft_step(step.step_id, description=desc, args=args)

    def _on_save_to_memory(self) -> None:
        task = self._current_display_task()
        if task is None or not task.goal:
            return
        reply = QMessageBox.question(
            self,
            "Save Project Context?",
            f"Save this task goal as an approved workflow memory?\n\n\"{task.goal}\"",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if reply == QMessageBox.StandardButton.Yes:
            ok, msg = self._controller.add_memory(task.goal, category="workflow", source="automation")
            self._planner_msg.setText(msg)
            self._planner_msg.setStyleSheet(f"font-size: 11.5px; color: {'#34D399' if ok else '#FB7185'};")
            self._planner_msg.setVisible(True)

    def _on_clear_history(self) -> None:
        self._controller.clear_automation_history()
        self._rebuild_history()

    def _current_display_task(self) -> AutomationTask | None:
        eng = self._controller.backend.automation_engine
        return eng.draft_task or eng.active_task

    # ------------------------------------------------------------------
    # Rendering
    # ------------------------------------------------------------------
    def _refresh(self) -> None:
        task = self._current_display_task()
        eng = self._controller.backend.automation_engine
        is_draft = task is not None and task.status == TaskStatus.DRAFT
        is_running = eng.is_running and not eng.is_paused
        is_paused = eng.is_paused

        self._approve_btn.setEnabled(is_draft and bool(task and task.steps and not task.blocked_reason))
        self._cancel_draft_btn.setEnabled(is_draft)
        self._pause_btn.setEnabled(is_running)
        self._resume_btn.setEnabled(is_paused)
        self._save_mem_btn.setEnabled(task is not None and bool(task.goal))

        if task is None:
            self._status_badge.setText("IDLE")
            self._status_badge.set_color("#7A8CA8")
            self._goal_lbl.setText("No active or drafted task. Enter a goal above and click Generate Plan.")
            self._mem_lbl.setVisible(False)
            self._progress.setValue(0)
            self._counts_lbl.setText("0 planned • 0 done • 0 failed")
            _clear_layout_widgets(self._steps_layout)
        else:
            lbl, col = _TASK_META[task.status]
            self._status_badge.setText(lbl)
            self._status_badge.set_color(col)
            src_tag = "Gemini Planner" if task.planner_source == "gemini" else "Offline Planner"
            self._goal_lbl.setText(f"{task.goal}  ({src_tag})")
            if task.memory_context:
                self._mem_lbl.setText("Using relevant approved memories for context.")
                self._mem_lbl.setVisible(True)
            else:
                self._mem_lbl.setVisible(False)
            self._progress.setValue(task.progress_percent)
            self._counts_lbl.setText(
                f"{task.total_steps} planned • {task.completed_count} done • {task.failed_count} failed"
            )
            if task.blocked_reason:
                self._planner_msg.setText(task.blocked_reason)
                self._planner_msg.setVisible(True)
            self._rebuild_steps(task, editable=is_draft)

        self._rebuild_history()

    def _rebuild_steps(self, task: AutomationTask, *, editable: bool) -> None:
        _clear_layout_widgets(self._steps_layout)
        for idx, step in enumerate(task.steps, start=1):
            card = QFrame()
            card.setObjectName("SubCard")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(10, 8, 10, 8)
            cl.setSpacing(4)

            top = QHBoxLayout()
            num_lbl = QLabel(f"{idx}. {step.description}")
            num_lbl.setStyleSheet("font-weight: 600; font-size: 12px;")
            top.addWidget(num_lbl, stretch=1)

            st_lbl, st_col = _STEP_META[step.status]
            if step.status == StepStatus.COMPLETED and step.verified:
                st_lbl = "VERIFIED"
            top.addWidget(StatusBadge(st_lbl, st_col))

            if editable:
                up_btn = QPushButton("↑")
                up_btn.setFixedSize(24, 22)
                up_btn.clicked.connect(lambda _=False, sid=step.step_id: self._controller.move_automation_draft_step(sid, -1))
                top.addWidget(up_btn)
                dn_btn = QPushButton("↓")
                dn_btn.setFixedSize(24, 22)
                dn_btn.clicked.connect(lambda _=False, sid=step.step_id: self._controller.move_automation_draft_step(sid, 1))
                top.addWidget(dn_btn)
                ed_btn = QPushButton("Edit")
                ed_btn.setFixedHeight(22)
                ed_btn.setStyleSheet("padding: 1px 7px; font-size: 10.5px;")
                ed_btn.clicked.connect(lambda _=False, s=step: self._on_edit_step(s))
                top.addWidget(ed_btn)
                rm_btn = QPushButton("×")
                rm_btn.setFixedSize(24, 22)
                rm_btn.clicked.connect(lambda _=False, sid=step.step_id: self._controller.remove_automation_draft_step(sid))
                top.addWidget(rm_btn)
            cl.addLayout(top)

            args_lbl = QLabel(f"tool: {step.tool_name}  •  args: {json.dumps(step.args, ensure_ascii=False)}")
            args_lbl.setObjectName("MutedLabel")
            args_lbl.setWordWrap(True)
            args_lbl.setStyleSheet("font-family: Consolas, monospace; font-size: 10.5px;")
            cl.addWidget(args_lbl)

            if step.requires_confirmation:
                c_lbl = QLabel(f"⚠ Requires confirmation: {step.confirmation_prompt}")
                c_lbl.setWordWrap(True)
                c_lbl.setStyleSheet("font-size: 10.5px; color: #F472B6;")
                cl.addWidget(c_lbl)

            if step.result_message:
                r_col = "#FB7185" if step.status == StepStatus.FAILED else "#94A3B8"
                r_lbl = QLabel(step.result_message)
                r_lbl.setWordWrap(True)
                r_lbl.setStyleSheet(f"font-size: 11px; color: {r_col};")
                cl.addWidget(r_lbl)

            self._steps_layout.addWidget(card)

    def _rebuild_history(self) -> None:
        _clear_layout_widgets(self._hist_layout)
        items = self._controller.backend.automation_engine.history
        if not items:
            empty = QLabel("No completed automation runs yet.")
            empty.setObjectName("MutedLabel")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setStyleSheet("padding: 18px;")
            self._hist_layout.addWidget(empty)
            return

        for rec in items[:20]:
            card = QFrame()
            card.setObjectName("SubCard")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(9, 7, 9, 7)
            cl.setSpacing(3)

            top = QHBoxLayout()
            goal = str(rec.get("goal") or "Task")
            gl = QLabel(goal[:52] + ("…" if len(goal) > 52 else ""))
            gl.setStyleSheet("font-weight: 600; font-size: 11.5px;")
            top.addWidget(gl, stretch=1)

            st_val = str(rec.get("status") or "completed")
            badge_col = {
                "completed": "#34D399",
                "failed": "#FB7185",
                "cancelled": "#FBBF24",
            }.get(st_val, "#7A8CA8")
            top.addWidget(StatusBadge(st_val.upper(), badge_col))
            cl.addLayout(top)

            sm = QLabel(str(rec.get("summary") or ""))
            sm.setWordWrap(True)
            sm.setObjectName("MutedLabel")
            sm.setStyleSheet("font-size: 10.5px;")
            cl.addWidget(sm)
            self._hist_layout.addWidget(card)
