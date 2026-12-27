"""Personal Assistant Hub (Daily Briefing, Reminders, Projects, Notifications, Clipboard, Calendar)."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from rynis.modules.desktop_ui.controllers.app_controller import AppController
from rynis.modules.desktop_ui.widgets.glass_panel import GlassPanel, StatusBadge


def _clear_layout_widgets(layout) -> None:
    while layout.count() > 0:
        item = layout.takeAt(0)
        w = item.widget()
        if w is not None:
            w.hide()
            w.setParent(None)
            w.deleteLater()


class PersonalAssistantView(QWidget):
    """Unified Personal Assistant workspace (100% real SQLite persistence)."""

    def __init__(self, controller: AppController, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._controller = controller

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)

        hdr = QHBoxLayout()
        tbox = QVBoxLayout()
        tbox.setSpacing(2)
        title = QLabel("PERSONAL ASSISTANT HUB")
        title.setStyleSheet("font-size: 18px; font-weight: 700; letter-spacing: 2px;")
        sub = QLabel("Daily briefing, reminders, projects, notifications, opt-in clipboard & calendar status.")
        sub.setObjectName("MutedLabel")
        tbox.addWidget(title)
        tbox.addWidget(sub)
        hdr.addLayout(tbox, stretch=1)

        self._notif_badge = StatusBadge("0 UNREAD", "#22E6F5")
        hdr.addWidget(self._notif_badge)
        root.addLayout(hdr)

        self._tabs = QTabWidget()
        self._tabs.addTab(self._build_briefing_tab(), "Daily Briefing")
        self._tabs.addTab(self._build_reminders_tab(), "Reminders && Tasks")
        self._tabs.addTab(self._build_projects_tab(), "Projects")
        self._tabs.addTab(self._build_notifications_tab(), "Notifications")
        self._tabs.addTab(self._build_clipboard_tab(), "Clipboard (Opt-In)")
        root.addWidget(self._tabs, stretch=1)

        self._controller.assistantUpdated.connect(self._refresh_all)
        self._refresh_all()

    # ------------------------------------------------------------------
    # Tabs
    # ------------------------------------------------------------------
    def _build_briefing_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(12)

        panel = GlassPanel(title="Daily System & Personal Briefing", badge="LIVE DATA", badge_color="#34D399")
        self._brief_lbl = QLabel("Loading briefing...")
        self._brief_lbl.setWordWrap(True)
        self._brief_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._brief_lbl.setStyleSheet("font-family: Consolas, monospace; font-size: 12px; color: #E2E8F0;")
        panel.add_widget(self._brief_lbl)

        btn_row = QHBoxLayout()
        gen_btn = QPushButton("Refresh Briefing")
        gen_btn.setProperty("accent", True)
        gen_btn.clicked.connect(self._refresh_briefing)
        btn_row.addWidget(gen_btn)

        speak_btn = QPushButton("Speak Briefing")
        speak_btn.clicked.connect(lambda: self._controller.speak_test_phrase(self._brief_lbl.text()))
        btn_row.addWidget(speak_btn)

        sum_btn = QPushButton("Summarize Chat")
        sum_btn.clicked.connect(self._summarize_chat)
        btn_row.addWidget(sum_btn)
        btn_row.addStretch(1)
        panel.add_layout(btn_row)
        layout.addWidget(panel)

        # Honest Calendar integration card
        cal_panel = GlassPanel(title="Calendar Integration", badge="NOT CONNECTED", badge_color="#7A8CA8")
        cal_msg = QLabel(
            f"{self._controller.backend.assistant_store.calendar.status_message()}\n"
            "Clean CalendarProviderProtocol is ready for Google/Outlook OAuth integration later."
        )
        cal_msg.setWordWrap(True)
        cal_msg.setObjectName("MutedLabel")
        cal_panel.add_widget(cal_msg)
        layout.addWidget(cal_panel)
        layout.addStretch(1)
        return page

    def _build_reminders_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        add_panel = GlassPanel(title="Add Reminder", badge="SQLITE LOCAL", badge_color="#22E6F5")
        row = QHBoxLayout()
        self._rem_title = QLineEdit()
        self._rem_title.setPlaceholderText("Reminder text (e.g. Check backups)...")
        self._rem_title.returnPressed.connect(self._on_add_reminder)
        row.addWidget(self._rem_title, stretch=2)

        self._rem_due = QLineEdit()
        self._rem_due.setPlaceholderText("Optional ISO due (e.g. 2026-12-25T18:00)")
        row.addWidget(self._rem_due, stretch=1)

        self._rem_prio = QComboBox()
        self._rem_prio.addItems(["normal", "high", "low"])
        self._rem_prio.setFixedWidth(92)
        row.addWidget(self._rem_prio)

        add_btn = QPushButton("Add")
        add_btn.setProperty("accent", True)
        add_btn.clicked.connect(self._on_add_reminder)
        row.addWidget(add_btn)
        add_panel.add_layout(row)
        layout.addWidget(add_panel)

        self._rem_scroll, self._rem_layout = self._scroll_list()
        layout.addWidget(self._rem_scroll, stretch=1)
        return page

    def _build_projects_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        add_panel = GlassPanel(title="Add Project", badge="LOCAL DB", badge_color="#A78BFA")
        row = QHBoxLayout()
        self._proj_name = QLineEdit()
        self._proj_name.setPlaceholderText("Project name...")
        row.addWidget(self._proj_name, stretch=1)
        self._proj_notes = QLineEdit()
        self._proj_notes.setPlaceholderText("Short notes or goal...")
        row.addWidget(self._proj_notes, stretch=2)
        add_btn = QPushButton("Create")
        add_btn.setProperty("accent", True)
        add_btn.clicked.connect(self._on_add_project)
        row.addWidget(add_btn)
        add_panel.add_layout(row)
        layout.addWidget(add_panel)

        self._proj_scroll, self._proj_layout = self._scroll_list()
        layout.addWidget(self._proj_scroll, stretch=1)
        return page

    def _build_notifications_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        hdr = QHBoxLayout()
        hdr.addWidget(QLabel("Proactive alerts, due reminders & system notices"))
        hdr.addStretch(1)
        read_btn = QPushButton("Mark All Read")
        read_btn.clicked.connect(self._controller.mark_notifications_read)
        hdr.addWidget(read_btn)
        clr_btn = QPushButton("Clear All")
        clr_btn.clicked.connect(self._controller.clear_notifications)
        hdr.addWidget(clr_btn)
        layout.addLayout(hdr)

        self._notif_scroll, self._notif_layout = self._scroll_list()
        layout.addWidget(self._notif_scroll, stretch=1)
        return page

    def _build_clipboard_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        panel = GlassPanel(title="Opt-In Clipboard Assistant", badge="PRIVACY FIRST", badge_color="#34D399")
        note = QLabel(
            "RYNIS never silently monitors your clipboard. Click 'Read Clipboard' explicitly to inspect, "
            "summarize with Gemini, or save non-sensitive text to Long-term Memory."
        )
        note.setWordWrap(True)
        note.setObjectName("MutedLabel")
        panel.add_widget(note)

        self._clip_box = QTextEdit()
        self._clip_box.setPlaceholderText("Click 'Read Clipboard' to load current clipboard text...")
        panel.add_widget(self._clip_box, stretch=1)

        btns = QHBoxLayout()
        read_btn = QPushButton("Read Clipboard")
        read_btn.setProperty("accent", True)
        read_btn.clicked.connect(self._read_clipboard)
        btns.addWidget(read_btn)

        sum_btn = QPushButton("Summarize with AI")
        sum_btn.clicked.connect(self._summarize_clipboard)
        btns.addWidget(sum_btn)

        save_btn = QPushButton("Save as Memory")
        save_btn.clicked.connect(self._save_clipboard_memory)
        btns.addWidget(save_btn)
        btns.addStretch(1)
        panel.add_layout(btns)

        self._clip_out = QLabel("")
        self._clip_out.setWordWrap(True)
        self._clip_out.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._clip_out.setStyleSheet("font-size: 12px; color: #CBD5E1;")
        panel.add_widget(self._clip_out)
        layout.addWidget(panel, stretch=1)
        return page

    @staticmethod
    def _scroll_list() -> tuple[QScrollArea, QVBoxLayout]:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("QScrollArea { background-color: rgba(5, 9, 20, 0.35); border-radius: 9px; }")
        scroll.viewport().setStyleSheet("background-color: rgba(5, 9, 20, 0.35);")
        cont = QWidget()
        cont.setStyleSheet("background: transparent;")
        vl = QVBoxLayout(cont)
        vl.setContentsMargins(8, 8, 8, 8)
        vl.setSpacing(6)
        vl.setAlignment(Qt.AlignmentFlag.AlignTop)
        scroll.setWidget(cont)
        return scroll, vl

    # ------------------------------------------------------------------
    # Actions & Refresh
    # ------------------------------------------------------------------
    def _on_add_reminder(self) -> None:
        title = self._rem_title.text().strip()
        if not title:
            return
        self._controller.add_reminder(title, self._rem_due.text().strip(), self._rem_prio.currentText())
        self._rem_title.clear()
        self._rem_due.clear()

    def _on_add_project(self) -> None:
        name = self._proj_name.text().strip()
        if not name:
            return
        self._controller.add_project(name, self._proj_notes.text().strip())
        self._proj_name.clear()
        self._proj_notes.clear()

    def _read_clipboard(self) -> None:
        cb = QApplication.clipboard()
        self._clip_box.setPlainText(cb.text() if cb is not None else "")

    def _summarize_clipboard(self) -> None:
        text = self._clip_box.toPlainText().strip()
        if not text:
            self._clip_out.setText("Clipboard text is empty.")
            return
        _ok, msg = self._controller.backend.ai_brain.summarize_text("Clipboard", text)
        self._clip_out.setText(msg)

    def _save_clipboard_memory(self) -> None:
        text = self._clip_box.toPlainText().strip()
        if not text:
            return
        _ok, msg = self._controller.add_memory(text, category="note", source="clipboard")
        self._clip_out.setText(msg)

    def _summarize_chat(self) -> None:
        _ok, msg = self._controller.backend.ai_brain.summarize_conversation()
        self._brief_lbl.setText(msg)

    def _refresh_briefing(self) -> None:
        self._brief_lbl.setText(self._controller.build_daily_briefing())

    def _refresh_all(self) -> None:
        self._refresh_briefing()
        store = self._controller.backend.assistant_store
        unread = store.unread_count()
        self._notif_badge.setText(f"{unread} UNREAD")
        self._notif_badge.set_color("#FBBF24" if unread > 0 else "#34D399")

        # Reminders
        _clear_layout_widgets(self._rem_layout)
        for rem in store.list_reminders(include_completed=True):
            card = QFrame()
            card.setObjectName("SubCard")
            rl = QHBoxLayout(card)
            rl.setContentsMargins(10, 6, 10, 6)
            chk = QCheckBox(rem.title)
            chk.setChecked(rem.completed)
            chk.toggled.connect(
                lambda checked, rid=rem.reminder_id: self._controller.set_reminder_completed(rid, bool(checked))
            )
            rl.addWidget(chk, stretch=1)
            if rem.due_at:
                dl = QLabel(rem.due_at)
                dl.setObjectName("MutedLabel")
                dl.setStyleSheet("font-size: 10.5px;")
                rl.addWidget(dl)
            p_col = "#FB7185" if rem.priority == "high" else "#38BDF8" if rem.priority == "normal" else "#7A8CA8"
            rl.addWidget(StatusBadge(rem.priority.upper(), p_col))
            rm_btn = QPushButton("Delete")
            rm_btn.setFixedHeight(22)
            rm_btn.clicked.connect(lambda _=False, rid=rem.reminder_id: self._controller.delete_reminder(rid))
            rl.addWidget(rm_btn)
            self._rem_layout.addWidget(card)

        # Projects
        _clear_layout_widgets(self._proj_layout)
        for proj in store.list_projects():
            card = QFrame()
            card.setObjectName("SubCard")
            pl = QVBoxLayout(card)
            pl.setContentsMargins(10, 7, 10, 7)
            top = QHBoxLayout()
            nm = QLabel(proj.name)
            nm.setStyleSheet("font-weight: 700; font-size: 12px;")
            top.addWidget(nm, stretch=1)
            top.addWidget(StatusBadge(proj.status.upper(), "#34D399" if proj.status == "active" else "#7A8CA8"))
            d_btn = QPushButton("Delete")
            d_btn.setFixedHeight(22)
            d_btn.clicked.connect(lambda _=False, pid=proj.project_id: self._controller.delete_project(pid))
            top.addWidget(d_btn)
            pl.addLayout(top)
            if proj.notes:
                nl = QLabel(proj.notes)
                nl.setObjectName("MutedLabel")
                nl.setWordWrap(True)
                pl.addWidget(nl)
            self._proj_layout.addWidget(card)

        # Notifications
        _clear_layout_widgets(self._notif_layout)
        for n in store.list_notifications():
            card = QFrame()
            card.setObjectName("SubCard")
            nl = QVBoxLayout(card)
            nl.setContentsMargins(10, 7, 10, 7)
            top = QHBoxLayout()
            tl = QLabel(n.title)
            tl.setStyleSheet("font-weight: 700; font-size: 12px;")
            top.addWidget(tl, stretch=1)
            col = "#FB7185" if n.level == "alert" else "#FBBF24" if n.level == "warning" else "#22E6F5"
            top.addWidget(StatusBadge(n.level.upper() if not n.read else "READ", col))
            nl.addLayout(top)
            ml = QLabel(n.message)
            ml.setWordWrap(True)
            ml.setObjectName("MutedLabel")
            nl.addWidget(ml)
            self._notif_layout.addWidget(card)
