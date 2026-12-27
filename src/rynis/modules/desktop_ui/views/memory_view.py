"""Memory Manager & Wake Word quick-control view for RYNIS (Step 7)."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSlider,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from rynis.core.models import VoiceConfig
from rynis.modules.desktop_ui.controllers.app_controller import AppController
from rynis.modules.desktop_ui.widgets.glass_panel import GlassPanel, StatusBadge
from rynis.modules.memory.store import MEMORY_CATEGORIES, MemoryRecord

_CATEGORY_COLORS: dict[str, str] = {
    "profile": "#22E6F5",
    "preference": "#A78BFA",
    "fact": "#34D399",
    "workflow": "#38BDF8",
    "note": "#FBBF24",
}


def _clear_layout_widgets(layout) -> None:
    while layout.count() > 0:
        item = layout.takeAt(0)
        w = item.widget()
        if w is not None:
            w.hide()
            w.setParent(None)
            w.deleteLater()


class _EditMemoryDialog(QDialog):
    """Modal editor for modifying a saved memory entry."""

    def __init__(self, record: MemoryRecord, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Edit Long-Term Memory")
        self.setMinimumWidth(440)
        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        cat_row = QHBoxLayout()
        cat_row.addWidget(QLabel("Category:"))
        self._cat = QComboBox()
        for c in MEMORY_CATEGORIES:
            self._cat.addItem(c.title(), c)
        idx = self._cat.findData(record.category)
        if idx >= 0:
            self._cat.setCurrentIndex(idx)
        cat_row.addWidget(self._cat, stretch=1)
        layout.addLayout(cat_row)

        layout.addWidget(QLabel("Memory Content:"))
        self._text = QTextEdit()
        self._text.setPlainText(record.content)
        self._text.setFixedHeight(100)
        layout.addWidget(self._text)

        note = QLabel("Passwords, API keys, tokens, and card numbers are automatically blocked.")
        note.setObjectName("MutedLabel")
        note.setWordWrap(True)
        note.setStyleSheet("font-size: 11px;")
        layout.addWidget(note)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)

    def values(self) -> tuple[str, str]:
        return str(self._cat.currentData()), self._text.toPlainText().strip()


class MemoryManagerView(QWidget):
    """Full Long-Term Memory Manager & Wake Word quick-control center."""

    def __init__(self, controller: AppController, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._controller = controller
        self._updating = False

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)

        # Header
        hdr = QHBoxLayout()
        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        title = QLabel("LONG-TERM MEMORY & WAKE WORD")
        title.setStyleSheet("font-size: 18px; font-weight: 700; letter-spacing: 2px;")
        sub = QLabel(
            "Local SQLite persistence — only user-approved facts are saved. Secrets & API keys are blocked automatically."
        )
        sub.setObjectName("MutedLabel")
        title_box.addWidget(title)
        title_box.addWidget(sub)
        hdr.addLayout(title_box, stretch=1)

        self._count_badge = StatusBadge("0 SAVED", "#22E6F5")
        hdr.addWidget(self._count_badge)

        clear_btn = QPushButton("Clear All")
        clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        clear_btn.clicked.connect(self._on_clear_all)
        hdr.addWidget(clear_btn)
        root.addLayout(hdr)

        # Wake Word Quick Control Card
        wake_panel = GlassPanel(
            title='Wake Word — "Hey RYNIS"',
            badge="LOCAL VAD",
            badge_color="#A78BFA",
        )
        self._wake_badge = wake_panel.badge_label

        wake_top = QHBoxLayout()
        wake_top.setSpacing(12)
        self._wake_chk = QCheckBox('Enable "Hey RYNIS" wake-word listener')
        self._wake_chk.toggled.connect(self._on_wake_toggled)
        wake_top.addWidget(self._wake_chk)
        wake_top.addStretch(1)

        self._mute_btn = QPushButton("Mute Mic")
        self._mute_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._mute_btn.clicked.connect(self._controller.toggle_mute)
        wake_top.addWidget(self._mute_btn)

        self._listen_btn = QPushButton("Listen Now")
        self._listen_btn.setProperty("accent", True)
        self._listen_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._listen_btn.clicked.connect(self._controller.request_microphone)
        wake_top.addWidget(self._listen_btn)
        wake_panel.add_layout(wake_top)

        sens_row = QHBoxLayout()
        sens_row.setSpacing(10)
        sens_row.addWidget(QLabel("Wake Sensitivity:"))
        self._sens_slider = QSlider(Qt.Orientation.Horizontal)
        self._sens_slider.setRange(50, 98)
        self._sens_slider.valueChanged.connect(self._on_sens_changed)
        self._sens_lbl = QLabel("78%")
        self._sens_lbl.setFixedWidth(44)
        sens_row.addWidget(self._sens_slider, stretch=1)
        sens_row.addWidget(self._sens_lbl)
        wake_panel.add_layout(sens_row)

        self._wake_note = QLabel(
            "Local energy VAD gates audio before STT — zero Gemini API calls for wake detection. "
            "Speaker-to-mic cooldown (0.65s) prevents TTS feedback loops. Disabling or muting the mic stops listening immediately."
        )
        self._wake_note.setObjectName("MutedLabel")
        self._wake_note.setWordWrap(True)
        self._wake_note.setStyleSheet("font-size: 11px;")
        wake_panel.add_widget(self._wake_note)
        root.addWidget(wake_panel)

        # Add Memory Card
        add_panel = GlassPanel(
            title="Add Approved Memory",
            badge="PRIVACY FILTER ON",
            badge_color="#34D399",
        )
        add_row = QHBoxLayout()
        add_row.setSpacing(8)
        self._add_cat = QComboBox()
        for c in MEMORY_CATEGORIES:
            self._add_cat.addItem(c.title(), c)
        self._add_cat.setFixedWidth(130)
        add_row.addWidget(self._add_cat)

        self._add_input = QLineEdit()
        self._add_input.setPlaceholderText("e.g., My name is Alex / I prefer concise Hinglish answers...")
        self._add_input.returnPressed.connect(self._on_add_memory)
        add_row.addWidget(self._add_input, stretch=1)

        save_btn = QPushButton("Save Memory")
        save_btn.setProperty("accent", True)
        save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        save_btn.clicked.connect(self._on_add_memory)
        add_row.addWidget(save_btn)
        add_panel.add_layout(add_row)

        self._feedback_lbl = QLabel("")
        self._feedback_lbl.setWordWrap(True)
        self._feedback_lbl.setStyleSheet("font-size: 11.5px; color: #34D399;")
        self._feedback_lbl.setVisible(False)
        add_panel.add_widget(self._feedback_lbl)
        root.addWidget(add_panel)

        # Search / Filter + Saved Memories List
        list_panel = GlassPanel(
            title="Saved Memories",
            badge="SQLITE LOCAL",
            badge_color="#38BDF8",
        )
        filter_row = QHBoxLayout()
        filter_row.setSpacing(8)
        self._search_input = QLineEdit()
        self._search_input.setPlaceholderText("Search saved memories...")
        self._search_input.textChanged.connect(lambda _t: self._rebuild_list())
        filter_row.addWidget(self._search_input, stretch=1)

        self._filter_cat = QComboBox()
        self._filter_cat.addItem("All Categories", "")
        for c in MEMORY_CATEGORIES:
            self._filter_cat.addItem(c.title(), c)
        self._filter_cat.setFixedWidth(150)
        self._filter_cat.currentIndexChanged.connect(lambda _i: self._rebuild_list())
        filter_row.addWidget(self._filter_cat)

        refresh_btn = QPushButton("Refresh")
        refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        refresh_btn.clicked.connect(self._rebuild_list)
        filter_row.addWidget(refresh_btn)
        list_panel.add_layout(filter_row)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setStyleSheet("QScrollArea { background-color: rgba(5, 9, 20, 0.35); border-radius: 9px; }")
        self._scroll.viewport().setStyleSheet("background-color: rgba(5, 9, 20, 0.35);")
        self._container = QWidget()
        self._container.setStyleSheet("background-color: transparent;")
        self._list_layout = QVBoxLayout(self._container)
        self._list_layout.setContentsMargins(8, 8, 8, 8)
        self._list_layout.setSpacing(8)
        self._list_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self._scroll.setWidget(self._container)
        list_panel.add_widget(self._scroll, stretch=1)
        root.addWidget(list_panel, stretch=1)

        # Wire live updates
        self._controller.memoryUpdated.connect(self._rebuild_list)
        self._controller.voiceConfigChanged.connect(self._sync_wake)
        self._controller.voiceMuteChanged.connect(lambda _m: self._sync_wake(self._controller.voice))
        self._controller.voiceListeningChanged.connect(lambda _l: self._sync_wake(self._controller.voice))
        self._controller.micAvailabilityChanged.connect(lambda _a, _l: self._sync_wake(self._controller.voice))
        self._controller.voiceStatusChanged.connect(self._on_voice_status)
        self._controller.killSwitchChanged.connect(lambda _k: self._sync_wake(self._controller.voice))

        self._sync_wake(self._controller.voice)
        self._rebuild_list()

    # ------------------------------------------------------------------
    # Handlers
    # ------------------------------------------------------------------
    def _set_feedback(self, message: str, *, ok: bool = True) -> None:
        self._feedback_lbl.setText(message)
        self._feedback_lbl.setStyleSheet(
            f"font-size: 11.5px; color: {'#34D399' if ok else '#FB7185'};"
        )
        self._feedback_lbl.setVisible(bool(message))

    def _on_add_memory(self) -> None:
        content = self._add_input.text().strip()
        if not content:
            return
        cat = str(self._add_cat.currentData())
        ok, msg = self._controller.add_memory(content, category=cat, source="user")
        if ok:
            self._add_input.clear()
            self._set_feedback(msg, ok=True)
        else:
            self._set_feedback(msg, ok=False)

    def _on_edit_memory(self, record: MemoryRecord) -> None:
        dlg = _EditMemoryDialog(record, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        new_cat, new_content = dlg.values()
        if not new_content:
            return
        ok, msg = self._controller.update_memory(record.memory_id, new_content, new_cat)
        self._set_feedback(msg, ok=ok)
        if not ok:
            QMessageBox.warning(self, "Memory Privacy Filter", msg)

    def _on_delete_memory(self, record: MemoryRecord) -> None:
        reply = QMessageBox.question(
            self,
            "Delete Memory",
            f"Delete this saved memory?\n\n\"{record.content}\"",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if reply == QMessageBox.StandardButton.Yes:
            ok, msg = self._controller.delete_memory(record.memory_id)
            self._set_feedback(msg, ok=ok)

    def _on_clear_all(self) -> None:
        total = self._controller.backend.memory_store.count()
        if total == 0:
            self._set_feedback("No saved memories to clear.", ok=True)
            return
        reply = QMessageBox.warning(
            self,
            "Clear All Memories",
            f"Permanently delete all {total} saved long-term memories from local storage?\n\nThis cannot be undone.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if reply == QMessageBox.StandardButton.Yes:
            removed = self._controller.clear_all_memories()
            self._set_feedback(f"Cleared {removed} saved memory item(s).", ok=True)

    def _on_wake_toggled(self, checked: bool) -> None:
        if self._updating:
            return
        self._controller.update_voice(wake_word_enabled=bool(checked))

    def _on_sens_changed(self, value: int) -> None:
        self._sens_lbl.setText(f"{value}%")
        if self._updating:
            return
        self._controller.update_voice(wake_sensitivity=round(value / 100.0, 2))

    def _on_voice_status(self, msg: str) -> None:
        if "wake" in msg.lower() or "mic" in msg.lower():
            self._wake_note.setText(msg)

    def _sync_wake(self, voice: VoiceConfig) -> None:
        self._updating = True
        try:
            self._wake_chk.setChecked(voice.wake_word_enabled)
            pct = int(round(voice.wake_sensitivity * 100))
            self._sens_slider.setValue(pct)
            self._sens_lbl.setText(f"{pct}%")
            self._mute_btn.setText("Unmute Mic" if voice.muted else "Mute Mic")
            mic_ok = self._controller.mic_available
            self._mute_btn.setEnabled(mic_ok)
            self._listen_btn.setEnabled(mic_ok and not self._controller.kill_switch_active)
            self._listen_btn.setText("No Mic" if not mic_ok else ("Stop Mic" if self._controller.is_listening else "Listen Now"))
            if self._wake_badge is not None:
                if self._controller.kill_switch_active:
                    self._wake_badge.setText("HALTED")
                    self._wake_badge.set_color("#FB7185")
                elif not mic_ok:
                    self._wake_badge.setText("NO MIC (PAUSED)")
                    self._wake_badge.set_color("#FBBF24")
                    self._wake_note.setText(
                        "Microphone not detected — wake word is paused gracefully. "
                        "Long-term Memory, typed AI chat, PC Control, and speaker TTS remain 100% active. "
                        "Voice input will resume automatically when a microphone is connected."
                    )
                elif voice.muted:
                    self._wake_badge.setText("MIC MUTED")
                    self._wake_badge.set_color("#FB7185")
                elif self._controller.is_listening:
                    self._wake_badge.setText("LISTENING")
                    self._wake_badge.set_color("#38BDF8")
                elif voice.wake_word_enabled:
                    self._wake_badge.setText("WAKE ACTIVE")
                    self._wake_badge.set_color("#34D399")
                else:
                    self._wake_badge.setText("WAKE OFF")
                    self._wake_badge.set_color("#7A8CA8")
        finally:
            self._updating = False

    def _rebuild_list(self) -> None:
        _clear_layout_widgets(self._list_layout)
        total = self._controller.backend.memory_store.count()
        self._count_badge.setText(f"{total} SAVED")

        search = self._search_input.text().strip()
        category = str(self._filter_cat.currentData() or "")
        records = self._controller.list_memories(search=search, category=category)

        if not records:
            empty = QLabel(
                "No memories match your filter."
                if (search or category)
                else "No long-term memories saved yet. Add one above or approve a fact during chat/voice."
            )
            empty.setObjectName("MutedLabel")
            empty.setWordWrap(True)
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setStyleSheet("padding: 24px;")
            self._list_layout.addWidget(empty)
            return

        for rec in records:
            card = QFrame()
            card.setObjectName("SubCard")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(12, 9, 12, 9)
            cl.setSpacing(6)

            top = QHBoxLayout()
            col = _CATEGORY_COLORS.get(rec.category, "#94A3B8")
            top.addWidget(StatusBadge(rec.category.upper(), col))
            src_lbl = QLabel(f"source: {rec.source}")
            src_lbl.setObjectName("MutedLabel")
            src_lbl.setStyleSheet("font-size: 10.5px;")
            top.addWidget(src_lbl)
            top.addStretch(1)

            ts = rec.updated_at.replace("T", " ")[:19] + " UTC"
            time_lbl = QLabel(ts)
            time_lbl.setObjectName("MutedLabel")
            time_lbl.setStyleSheet("font-size: 10.5px;")
            top.addWidget(time_lbl)

            edit_btn = QPushButton("Edit")
            edit_btn.setFixedHeight(24)
            edit_btn.setStyleSheet("padding: 2px 10px; font-size: 11px;")
            edit_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            edit_btn.clicked.connect(lambda _=False, r=rec: self._on_edit_memory(r))
            top.addWidget(edit_btn)

            del_btn = QPushButton("Delete")
            del_btn.setFixedHeight(24)
            del_btn.setStyleSheet("padding: 2px 10px; font-size: 11px;")
            del_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            del_btn.clicked.connect(lambda _=False, r=rec: self._on_delete_memory(r))
            top.addWidget(del_btn)
            cl.addLayout(top)

            body = QLabel(rec.content)
            body.setWordWrap(True)
            body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            body.setStyleSheet("font-size: 12.5px; color: #F1F5F9;")
            cl.addWidget(body)
            self._list_layout.addWidget(card)
