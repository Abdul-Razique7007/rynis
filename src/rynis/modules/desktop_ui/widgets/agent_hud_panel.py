"""Compact live JARVIS Command Center HUD panel reading real subsystem states."""

from __future__ import annotations

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QGridLayout, QLabel, QWidget

from rynis.modules.desktop_ui.controllers.app_controller import AppController
from rynis.modules.desktop_ui.widgets.glass_panel import GlassPanel
from rynis.modules.screen_vision.windows_inspector import get_active_window


class LiveAgentHUDPanel(GlassPanel):
    """Live telemetry strip showing AI, Vision, Orchestrator, Recording, Input & Recovery."""

    def __init__(self, controller: AppController, parent: QWidget | None = None) -> None:
        super().__init__(
            title="Live Agent Telemetry",
            badge="ORCHESTRATOR",
            badge_color="#22E6F5",
            padding=10,
            parent=parent,
        )
        self._controller = controller
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(4)

        self._fields: dict[str, QLabel] = {}
        labels = (
            ("ai", "AI Thinking"),
            ("task", "Current Task"),
            ("app", "Active App"),
            ("vision", "Visual Engine"),
            ("input", "Mouse / Keyboard"),
            ("rec", "Recording"),
            ("perm", "Permissions"),
            ("prog", "Progress"),
            ("action", "Current Action"),
            ("recov", "Errors / Recovery"),
            ("done", "Completed"),
        )
        for idx, (key, title) in enumerate(labels):
            k_lbl = QLabel(f"{title}:")
            k_lbl.setObjectName("MutedLabel")
            k_lbl.setStyleSheet("font-size: 10.5px; font-weight: 700;")
            v_lbl = QLabel("--")
            v_lbl.setStyleSheet("font-size: 10.5px; color: #E2E8F0;")
            v_lbl.setWordWrap(True)
            row = idx // 2
            col = (idx % 2) * 2
            grid.addWidget(k_lbl, row, col)
            grid.addWidget(v_lbl, row, col + 1)
            self._fields[key] = v_lbl
        self.add_layout(grid)

        self._timer = QTimer(self)
        self._timer.setInterval(1200)
        self._timer.timeout.connect(self._refresh)
        self._timer.start()
        self._refresh()

    def _refresh(self) -> None:
        if not self.isVisible():
            return
        c = self._controller
        be = c.backend
        orch = be.task_orchestrator
        auto = be.automation_engine.active_task
        rec = be.screen_recorder
        fg = get_active_window()

        self._fields["ai"].setText("Thinking..." if c.is_brain_thinking else c.brain_status.value.title())
        self._fields["task"].setText(auto.goal[:32] if auto else orch.active_owner)
        self._fields["app"].setText((fg.process_name or fg.title)[:26] if fg else "None")
        self._fields["vision"].setText(c.vision_status.value.title())
        x, y = be.pc_control.cursor_position()
        self._fields["input"].setText(f"({x},{y}) • {be.pc_control.last_key_event}")
        self._fields["rec"].setText(
            f"{'PAUSED' if rec.is_paused else 'REC'} {rec.formatted_timer()}" if rec.is_recording else "OFF"
        )
        self._fields["perm"].setText(be.permission_manager.profile.value.replace("_", " ").title())
        self._fields["prog"].setText(f"{auto.progress_percent}%" if auto else "Idle")
        self._fields["action"].setText(be.pc_control.current_action[:30])
        self._fields["recov"].setText(orch.last_recovery[:32] if orch.last_recovery else "None")
        self._fields["done"].setText(f"{auto.completed_count}/{auto.total_steps}" if auto else f"{len(be.automation_engine.history)} run(s)")
