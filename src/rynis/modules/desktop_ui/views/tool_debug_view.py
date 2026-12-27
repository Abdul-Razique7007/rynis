"""Developer Tool Registry Debugger & Execution Inspector Panel."""

from __future__ import annotations

import json

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from rynis.modules.desktop_ui.controllers.app_controller import AppController
from rynis.modules.desktop_ui.widgets.glass_panel import GlassPanel, StatusBadge


class ToolDebuggerView(QWidget):
    """Live developer inspector for CentralToolRegistry & Gemini function calls."""

    def __init__(self, controller: AppController, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._controller = controller

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)

        hdr = QHBoxLayout()
        tbox = QVBoxLayout()
        tbox.setSpacing(2)
        title = QLabel("DEVELOPER TOOL DEBUGGER")
        title.setStyleSheet("font-size: 18px; font-weight: 700; letter-spacing: 2px;")
        sub = QLabel(
            "Inspect every Gemini-callable tool, availability, permission scope, last arguments, "
            "real execution result, errors & verification status."
        )
        sub.setObjectName("MutedLabel")
        tbox.addWidget(title)
        tbox.addWidget(sub)
        hdr.addLayout(tbox, stretch=1)

        self._count_badge = StatusBadge("0 TOOLS", "#22E6F5")
        hdr.addWidget(self._count_badge)

        self._last_badge = StatusBadge("NO CALLS YET", "#7A8CA8")
        hdr.addWidget(self._last_badge)

        ref_btn = QPushButton("Refresh")
        ref_btn.clicked.connect(self.refresh)
        hdr.addWidget(ref_btn)

        pause_btn = QPushButton("Pause")
        pause_btn.clicked.connect(self._controller.pause_automation)
        hdr.addWidget(pause_btn)

        resume_btn = QPushButton("Resume")
        resume_btn.clicked.connect(self._controller.resume_automation)
        hdr.addWidget(resume_btn)

        estop_btn = QPushButton("EMERGENCY STOP")
        estop_btn.setObjectName("KillSwitchBtn")
        estop_btn.clicked.connect(self._controller.emergency_stop_automation)
        hdr.addWidget(estop_btn)
        root.addLayout(hdr)

        # Registered Tools Table
        tbl_panel = GlassPanel(title="Registered Gemini Tools", badge="CENTRAL REGISTRY", badge_color="#34D399")
        self._table = QTableWidget(0, 6)
        self._table.setHorizontalHeaderLabels(["Tool Name", "Category", "Available", "Permission", "Timeout", "Status Note"])
        self._table.horizontalHeader().setStretchLastSection(True)
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        tbl_panel.add_widget(self._table, stretch=1)
        root.addWidget(tbl_panel, stretch=2)

        # Quick live smoke test triggers
        quick_row = QHBoxLayout()
        quick_row.addWidget(QLabel("Quick Live Tool Probes:"))
        for label, tname, args in (
            ("Recording Status", "get_recording_status", {}),
            ("List Recordings", "list_recordings", {}),
            ("System Health", "get_system_health", {}),
            ("WhatsApp Status", "check_whatsapp_status", {}),
            ("Find WhatsApp", "find_application", {"query": "WhatsApp"}),
            ("Find Chrome", "find_application", {"query": "Chrome"}),
        ):
            b = QPushButton(label)
            b.clicked.connect(lambda _=False, tn=tname, a=args: self._run_probe(tn, a))
            quick_row.addWidget(b)
        quick_row.addStretch(1)
        root.addLayout(quick_row)

        # Execution Log Table (Planned -> Executed -> Result -> Verification)
        log_panel = GlassPanel(title="Task Execution Log (Planned -> Executed -> Result -> Verification)", badge="LIVE LOG", badge_color="#38BDF8")
        self._log_table = QTableWidget(0, 5)
        self._log_table.setHorizontalHeaderLabels(["Planned Action", "Executed Action", "Result", "Verification", "Time"])
        self._log_table.horizontalHeader().setStretchLastSection(True)
        self._log_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        log_panel.add_widget(self._log_table, stretch=1)
        root.addWidget(log_panel, stretch=1)

        # Last Tool Execution Inspector
        insp_panel = GlassPanel(title="Last Tool Call Inspector", badge="LIVE TRACE", badge_color="#A78BFA")
        self._last_box = QTextEdit()
        self._last_box.setReadOnly(True)
        self._last_box.setStyleSheet("font-family: Consolas, monospace; font-size: 11.5px;")
        insp_panel.add_widget(self._last_box, stretch=1)
        root.addWidget(insp_panel, stretch=1)

        controller.toolDebugUpdated.connect(self.refresh)
        controller.permissionsChanged.connect(self.refresh)
        self.refresh()

    def _run_probe(self, tool_name: str, args: dict) -> None:
        self._controller.run_debug_tool(tool_name, args)

    def refresh(self) -> None:
        reg = self._controller.central_tools
        specs = reg.list_specs()
        avail_count = 0
        self._table.setRowCount(len(specs))
        pm = self._controller.backend.permission_manager

        for r, spec in enumerate(specs):
            ok, note = spec.is_available()
            if ok:
                avail_count += 1
            perm_lbl = (
                f"{spec.permission_scope.value} ({pm.status(spec.permission_scope).value})"
                if spec.permission_scope is not None
                else "none (read-only)"
            )
            vals = (
                spec.name,
                spec.category,
                "YES" if ok else "NO",
                perm_lbl,
                f"{spec.timeout_seconds:.0f}s",
                note,
            )
            for c, val in enumerate(vals):
                self._table.setItem(r, c, QTableWidgetItem(val))

        self._table.resizeColumnsToContents()
        self._count_badge.setText(f"{avail_count}/{len(specs)} READY")

        # Populate structured Execution Log table
        hist = reg.history
        self._log_table.setRowCount(len(hist))
        for r, rec in enumerate(hist):
            ver_lbl = "VERIFIED" if (rec.ok and rec.verified) else ("OK (UNVERIFIED)" if rec.ok else "FAILED")
            res_msg = str(rec.result.get("message") or rec.error or "")[:90]
            self._log_table.setItem(r, 0, QTableWidgetItem(f"{rec.tool_name}({json.dumps(rec.args, ensure_ascii=False)[:40]})"))
            self._log_table.setItem(r, 1, QTableWidgetItem(rec.tool_name))
            self._log_table.setItem(r, 2, QTableWidgetItem(res_msg))
            self._log_table.setItem(r, 3, QTableWidgetItem(ver_lbl))
            self._log_table.setItem(r, 4, QTableWidgetItem(f"{rec.duration_ms} ms"))
        self._log_table.resizeColumnsToContents()

        last = reg.last_record
        if last is None:
            self._last_badge.setText("NO CALLS YET")
            self._last_badge.set_color("#7A8CA8")
            self._last_box.setPlainText("No tool has been called yet. Ask RYNIS in chat or click a probe button above.")
            return

        if last.ok and last.verified:
            self._last_badge.setText(f"VERIFIED: {last.tool_name}")
            self._last_badge.set_color("#34D399")
        elif last.ok:
            self._last_badge.setText(f"OK (UNVERIFIED): {last.tool_name}")
            self._last_badge.set_color("#FBBF24")
        else:
            self._last_badge.setText(f"FAILED: {last.tool_name}")
            self._last_badge.set_color("#FB7185")

        text = (
            f"Tool:      {last.tool_name}\n"
            f"Timestamp: {last.timestamp}\n"
            f"Duration:  {last.duration_ms} ms\n"
            f"OK:        {last.ok}\n"
            f"Verified:  {last.verified}\n"
            f"Error:     {last.error or '(none)'}\n\n"
            f"Arguments:\n{json.dumps(last.args, indent=2, ensure_ascii=False)}\n\n"
            f"Result:\n{json.dumps(last.result, indent=2, ensure_ascii=False, default=str)}"
        )
        self._last_box.setPlainText(text)
