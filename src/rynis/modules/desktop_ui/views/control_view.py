"""Dedicated RYNIS PC Control Dashboard (Step 6 — guarded Windows automation)."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from rynis.modules.desktop_ui.controllers.app_controller import AppController
from rynis.modules.desktop_ui.widgets.glass_panel import GlassPanel, StatusBadge
from rynis.modules.screen_vision.windows_inspector import get_active_window


class PCControlView(QWidget):
    """Premium PC Control dashboard with master toggle, status & Emergency STOP."""

    def __init__(self, controller: AppController, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._controller = controller

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(12)

        # Header + Control ON/OFF + Emergency STOP
        hdr = QHBoxLayout()
        tbox = QVBoxLayout()
        tbox.setSpacing(2)
        title = QLabel("WINDOWS PC CONTROL ENGINE")
        title.setStyleSheet("font-size: 18px; font-weight: 700; letter-spacing: 2px;")
        sub = QLabel(
            "Guarded mouse, keyboard, app, window, file & browser control behind the Zero-Trust Safety Gate."
        )
        sub.setObjectName("MutedLabel")
        tbox.addWidget(title)
        tbox.addWidget(sub)
        hdr.addLayout(tbox, stretch=1)

        self._ctrl_badge = StatusBadge("CONTROL OFF", "#7A8CA8")
        hdr.addWidget(self._ctrl_badge)

        self._toggle_btn = QPushButton("Enable Control")
        self._toggle_btn.setProperty("accent", True)
        self._toggle_btn.setMinimumHeight(36)
        self._toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._toggle_btn.clicked.connect(self._controller.toggle_pc_control)
        hdr.addWidget(self._toggle_btn)

        stop_btn = QPushButton("EMERGENCY STOP")
        stop_btn.setObjectName("KillSwitchBtn")
        stop_btn.setMinimumHeight(36)
        stop_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        stop_btn.setToolTip("Immediately halt all active desktop automation (Ctrl+Shift+Escape)")
        stop_btn.clicked.connect(self._controller.emergency_stop_control)
        hdr.addWidget(stop_btn)
        root.addLayout(hdr)

        # Live telemetry cards row
        cards = QHBoxLayout()
        cards.setSpacing(12)

        self._mouse_lbl = QLabel("X: 0, Y: 0")
        self._mouse_lbl.setStyleSheet("font-size: 14px; font-weight: 700;")
        cards.addWidget(self._status_card("MOUSE STATUS", "SendInput Ready", self._mouse_lbl), stretch=1)

        self._kbd_lbl = QLabel("Last: None")
        self._kbd_lbl.setStyleSheet("font-size: 14px; font-weight: 700;")
        cards.addWidget(self._status_card("KEYBOARD STATUS", "Unicode Ready", self._kbd_lbl), stretch=1)

        self._app_lbl = QLabel("Detecting...")
        self._app_lbl.setWordWrap(True)
        self._app_lbl.setStyleSheet("font-size: 12.5px; font-weight: 600;")
        cards.addWidget(self._status_card("ACTIVE APPLICATION", "WIN32 LIVE", self._app_lbl), stretch=2)

        self._action_lbl = QLabel("Idle")
        self._action_lbl.setWordWrap(True)
        self._action_lbl.setStyleSheet("font-size: 12.5px; font-weight: 700; color: #22E6F5;")
        cards.addWidget(self._status_card("CURRENT ACTION", "EXECUTOR", self._action_lbl), stretch=2)
        root.addLayout(cards)

        # Command box + Quick Safe Actions
        cmd_panel = GlassPanel(
            title="Natural Language Command Executor",
            badge="VALIDATED • NO RAW SHELL",
            badge_color="#34D399",
        )
        cmd_row = QHBoxLayout()
        cmd_row.setSpacing(8)
        self._cmd_input = QLineEdit()
        self._cmd_input.setPlaceholderText(
            'Try: "Open Notepad and type Hello."  •  "Open my Downloads folder"  •  "Scroll down"'
        )
        self._cmd_input.returnPressed.connect(self._run_command)
        cmd_row.addWidget(self._cmd_input, stretch=1)
        run_btn = QPushButton("Execute")
        run_btn.setProperty("accent", True)
        run_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        run_btn.clicked.connect(self._run_command)
        cmd_row.addWidget(run_btn)
        cmd_panel.add_layout(cmd_row)

        quick_row = QHBoxLayout()
        quick_row.setSpacing(8)
        for label, cmd in (
            ("Open Notepad", "Open Notepad"),
            ("Open Calculator", "Open Calculator"),
            ("Downloads Folder", "Open my Downloads folder"),
            ("Previous Window", "Switch to previous window"),
            ("Scroll Down", "Scroll down"),
            ("Scroll Up", "Scroll up"),
            ("Screenshot", "Take a screenshot"),
        ):
            qb = QPushButton(label)
            qb.setStyleSheet("padding: 5px 9px; font-size: 11px;")
            qb.setCursor(Qt.CursorShape.PointingHandCursor)
            qb.clicked.connect(lambda _=False, c=cmd: self._controller.run_control_command(c))
            quick_row.addWidget(qb)
        cmd_panel.add_layout(quick_row)
        root.addWidget(cmd_panel)

        # Bottom split: Execution History | Approved Folders & Safety Rules
        bottom = QHBoxLayout()
        bottom.setSpacing(12)

        hist_panel = GlassPanel(title="Execution History", badge="REAL OUTCOMES", badge_color="#22E6F5")
        if hist_panel.header_layout is not None:
            clr_btn = QPushButton("Clear")
            clr_btn.setFixedHeight(24)
            clr_btn.setStyleSheet("padding: 2px 10px; font-size: 10.5px;")
            clr_btn.clicked.connect(self._controller.clear_control_history)
            hist_panel.header_layout.addWidget(clr_btn)
        self._hist_list = QListWidget()
        hist_panel.add_widget(self._hist_list, stretch=1)
        bottom.addWidget(hist_panel, stretch=3)

        safe_panel = GlassPanel(title="Approved File Locations & Safety", badge="ZERO-TRUST", badge_color="#34D399")
        roots_lbl = QLabel(
            "File & folder actions are strictly restricted to these user-approved locations:\n\n"
            + "\n".join(f"• {p}" for p in controller.backend.safety_gate.approved_roots)
        )
        roots_lbl.setWordWrap(True)
        roots_lbl.setStyleSheet("font-size: 11.5px; color: #CBD5E1; line-height: 1.5;")
        safe_panel.add_widget(roots_lbl)

        rules_lbl = QLabel(
            "\nHard Safety Guarantees:\n"
            "• Never bypasses Windows UAC or security.\n"
            "• Never runs arbitrary AI-generated shell commands.\n"
            "• Permanent file delete, close window, form submit & purchases require explicit confirmation.\n"
            "• C:\\Windows and sensitive files (.env, .key, .pem) are always blocked."
        )
        rules_lbl.setWordWrap(True)
        rules_lbl.setObjectName("MutedLabel")
        rules_lbl.setStyleSheet("font-size: 11px;")
        safe_panel.add_widget(rules_lbl)
        safe_panel.add_widget(QWidget(), stretch=1)
        bottom.addWidget(safe_panel, stretch=2)
        root.addLayout(bottom, stretch=1)

        # Lightweight live cursor / active window poll timer
        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(800)
        self._poll_timer.timeout.connect(self._poll_live_status)
        self._poll_timer.start()

        controller.controlStatusChanged.connect(self._sync_status)
        controller.controlHistoryUpdated.connect(self._rebuild_history)
        controller.killSwitchChanged.connect(lambda _a: self._sync_status())
        self._sync_status()
        self._rebuild_history()
        self._poll_live_status()

    @staticmethod
    def _status_card(title: str, badge: str, value_lbl: QLabel) -> GlassPanel:
        panel = GlassPanel(title=title, badge=badge, badge_color="#38BDF8", padding=10)
        panel.add_widget(value_lbl)
        return panel

    def _run_command(self) -> None:
        text = self._cmd_input.text().strip()
        if not text:
            return
        self._cmd_input.clear()
        self._controller.run_control_command(text)

    def _poll_live_status(self) -> None:
        if not self.isVisible():
            return
        x, y = self._controller.backend.pc_control.cursor_position()
        self._mouse_lbl.setText(f"X: {x}, Y: {y}")
        self._kbd_lbl.setText(f"Last: {self._controller.backend.pc_control.last_key_event}")
        self._action_lbl.setText(self._controller.backend.pc_control.current_action)
        fg = get_active_window()
        if fg is not None:
            proc = f" ({fg.process_name})" if fg.process_name else ""
            self._app_lbl.setText(f"{fg.title[:46]}{proc}")
        else:
            self._app_lbl.setText("No active window detected")

    def _sync_status(self) -> None:
        eng = self._controller.backend.pc_control
        if eng.emergency_stop_active:
            self._ctrl_badge.setText("STOPPED")
            self._ctrl_badge.set_color("#FB7185")
            self._toggle_btn.setText("Enable Control")
        elif eng.control_enabled:
            self._ctrl_badge.setText("CONTROL ON")
            self._ctrl_badge.set_color("#34D399")
            self._toggle_btn.setText("Disable Control")
        else:
            self._ctrl_badge.setText("CONTROL OFF")
            self._ctrl_badge.set_color("#7A8CA8")
            self._toggle_btn.setText("Enable Control")
        self._action_lbl.setText(eng.current_action)

    def _rebuild_history(self) -> None:
        self._hist_list.clear()
        for entry in self._controller.backend.pc_control.history:
            ts = entry.timestamp.astimezone().strftime("%H:%M:%S")
            msg = entry.message.replace("\n", " | ")[:110]
            self._hist_list.addItem(f"{ts}  [{entry.status}]  {entry.description} — {msg}")
