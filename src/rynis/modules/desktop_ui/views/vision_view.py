"""Dedicated RYNIS Vision Control Center (Step 5 — privacy-first live vision)."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from rynis.modules.desktop_ui.controllers.app_controller import AppController
from rynis.modules.desktop_ui.widgets.glass_panel import GlassPanel, StatusBadge
from rynis.modules.screen_vision.contracts import (
    CaptureFrame,
    VisionAction,
    VisionAnalysisRecord,
    VisionStatus,
    WindowInfo,
)


class _WindowPickerDialog(QDialog):
    """Modal picker listing real visible Windows 11 application windows."""

    def __init__(self, windows: list[WindowInfo], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Select Window to Capture")
        self.resize(560, 400)
        self._windows = windows
        self.selected_window: WindowInfo | None = None

        layout = QVBoxLayout(self)
        note = QLabel("Choose a visible window. Sensitive windows are flagged before capture.")
        note.setObjectName("MutedLabel")
        layout.addWidget(note)

        self._list = QListWidget()
        for win in windows:
            tag = " [SENSITIVE]" if win.is_sensitive else ""
            proc = f" ({win.process_name})" if win.process_name else ""
            item = QListWidgetItem(f"{win.title}{proc} — {win.width}x{win.height}{tag}")
            item.setData(Qt.ItemDataRole.UserRole, win)
            self._list.addItem(item)
        if windows:
            self._list.setCurrentRow(0)
        self._list.itemDoubleClicked.connect(self._accept_selected)
        layout.addWidget(self._list, stretch=1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._accept_selected)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _accept_selected(self) -> None:
        item = self._list.currentItem()
        if item is not None:
            self.selected_window = item.data(Qt.ItemDataRole.UserRole)
            self.accept()


class _ScaledPreviewLabel(QLabel):
    """Displays an in-memory QPixmap cleanly scaled inside the preview viewport."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._pixmap: QPixmap | None = None
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumHeight(230)
        self.setText("No screenshot captured yet.\nClick Capture Screen, Select Window, or Select Region.")
        self.setStyleSheet("color: #7A8CA8; font-size: 12.5px;")

    def set_frame_pixmap(self, pixmap: QPixmap | None) -> None:
        self._pixmap = pixmap
        if pixmap is None or pixmap.isNull():
            self.clear()
            self.setText("No screenshot captured yet.\nClick Capture Screen, Select Window, or Select Region.")
            return
        self._rescale()

    def _rescale(self) -> None:
        if self._pixmap is None or self._pixmap.isNull():
            return
        scaled = self._pixmap.scaled(
            max(100, self.width() - 12),
            max(100, self.height() - 12),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self.setPixmap(scaled)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._rescale()


class VisionControlCenterView(QWidget):
    """Full Vision Control Center with multi-monitor capture, OCR & AI analysis."""

    def __init__(self, controller: AppController, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._controller = controller
        self._history_records: list[VisionAnalysisRecord] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(12)

        # Header
        hdr = QHBoxLayout()
        tbox = QVBoxLayout()
        tbox.setSpacing(2)
        title = QLabel("VISION CONTROL CENTER")
        title.setStyleSheet("font-size: 18px; font-weight: 700; letter-spacing: 2px;")
        sub = QLabel(
            "Explicit opt-in screen capture only — screenshots stay in memory and are never saved permanently."
        )
        sub.setObjectName("MutedLabel")
        tbox.addWidget(title)
        tbox.addWidget(sub)
        hdr.addLayout(tbox, stretch=1)

        hdr.addWidget(StatusBadge("OPT-IN • IN-MEMORY", "#34D399"))
        self._status_badge = StatusBadge("IDLE", "#7A8CA8")
        hdr.addWidget(self._status_badge)
        root.addLayout(hdr)

        # Capture toolbar
        bar = GlassPanel(padding=10)
        bar_row = QHBoxLayout()
        bar_row.setSpacing(8)

        bar_row.addWidget(QLabel("Display:"))
        self._display_combo = QComboBox()
        self._display_combo.setMinimumWidth(210)
        bar_row.addWidget(self._display_combo)

        ref_disp_btn = QPushButton("Refresh")
        ref_disp_btn.clicked.connect(self._populate_displays)
        bar_row.addWidget(ref_disp_btn)

        cap_btn = QPushButton("Capture Screen")
        cap_btn.setProperty("accent", True)
        cap_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cap_btn.clicked.connect(self._capture_screen)
        bar_row.addWidget(cap_btn)

        win_btn = QPushButton("Select Window")
        win_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        win_btn.clicked.connect(self._capture_window)
        bar_row.addWidget(win_btn)

        reg_btn = QPushButton("Select Region")
        reg_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        reg_btn.clicked.connect(self._capture_region)
        bar_row.addWidget(reg_btn)

        discard_btn = QPushButton("Discard")
        discard_btn.setToolTip("Wipe the in-memory screenshot immediately")
        discard_btn.clicked.connect(self._controller.discard_vision_capture)
        bar_row.addWidget(discard_btn)
        bar.add_layout(bar_row)
        root.addWidget(bar)

        # Main split: Left (Preview + Smart Actions) | Right (Analysis/OCR + History)
        body = QHBoxLayout()
        body.setSpacing(12)

        # Left column
        left_col = QVBoxLayout()
        left_col.setSpacing(12)

        preview_panel = GlassPanel(
            title="Screenshot Preview",
            badge="NOT SAVED",
            badge_color="#38BDF8",
        )
        preview_box = QFrame()
        preview_box.setObjectName("SubCard")
        pl = QVBoxLayout(preview_box)
        pl.setContentsMargins(6, 6, 6, 6)
        self._preview_lbl = _ScaledPreviewLabel()
        pl.addWidget(self._preview_lbl, stretch=1)
        preview_panel.add_widget(preview_box, stretch=1)

        self._meta_lbl = QLabel("Active app & resolution will appear here after capture.")
        self._meta_lbl.setWordWrap(True)
        self._meta_lbl.setObjectName("MutedLabel")
        preview_panel.add_widget(self._meta_lbl)
        left_col.addWidget(preview_panel, stretch=3)

        # Smart Vision Actions panel
        actions_panel = GlassPanel(
            title="Smart AI Vision Actions",
            badge="GEMINI MULTIMODAL",
            badge_color="#A78BFA",
        )
        chip_row = QHBoxLayout()
        chip_row.setSpacing(6)
        for label, action in (
            ("Analyze Screen", VisionAction.ANALYZE),
            ("Extract OCR", VisionAction.OCR),
            ("Explain Errors", VisionAction.EXPLAIN_ERRORS),
            ("Summarize", VisionAction.SUMMARIZE),
            ("UI Guide", VisionAction.UI_GUIDE),
        ):
            btn = QPushButton(label)
            btn.setStyleSheet("padding: 5px 9px; font-size: 11px;")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            if action == VisionAction.ANALYZE:
                btn.setProperty("accent", True)
            btn.clicked.connect(lambda _=False, a=action: self._trigger_analysis(a))
            chip_row.addWidget(btn)
        actions_panel.add_layout(chip_row)

        ask_row = QHBoxLayout()
        ask_row.setSpacing(8)
        self._ask_input = QLineEdit()
        self._ask_input.setPlaceholderText("Ask a question about this screenshot (English, Hindi, Hinglish)...")
        self._ask_input.returnPressed.connect(lambda: self._trigger_analysis(VisionAction.ASK))
        ask_row.addWidget(self._ask_input, stretch=1)

        self._ask_btn = QPushButton("Ask")
        self._ask_btn.setProperty("accent", True)
        self._ask_btn.clicked.connect(lambda: self._trigger_analysis(VisionAction.ASK))
        ask_row.addWidget(self._ask_btn)

        self._cancel_btn = QPushButton("Cancel")
        self._cancel_btn.setEnabled(False)
        self._cancel_btn.clicked.connect(self._controller.cancel_vision_analysis)
        ask_row.addWidget(self._cancel_btn)
        actions_panel.add_layout(ask_row)
        left_col.addWidget(actions_panel)

        left_w = QWidget()
        left_w.setLayout(left_col)
        body.addWidget(left_w, stretch=6)

        # Right column: Analysis / OCR tabs + Recent History
        right_col = QVBoxLayout()
        right_col.setSpacing(12)

        out_panel = GlassPanel(
            title="Vision Intelligence Output",
            badge="REAL GEMINI",
            badge_color="#22E6F5",
        )
        self._tabs = QTabWidget()
        self._analysis_edit = QPlainTextEdit()
        self._analysis_edit.setReadOnly(True)
        self._analysis_edit.setPlaceholderText("AI Vision analysis of your captured screenshot will appear here.")
        self._tabs.addTab(self._analysis_edit, "AI Vision Analysis")

        self._ocr_edit = QPlainTextEdit()
        self._ocr_edit.setReadOnly(True)
        self._ocr_edit.setPlaceholderText("Click 'Extract OCR' to read visible text from the screenshot.")
        self._tabs.addTab(self._ocr_edit, "OCR Text")
        out_panel.add_widget(self._tabs, stretch=1)
        right_col.addWidget(out_panel, stretch=3)

        hist_panel = GlassPanel(title="Recent Analysis History", badge="SESSION ONLY", badge_color="#7A8CA8")
        if hist_panel.header_layout is not None:
            clear_btn = QPushButton("Clear History")
            clear_btn.setFixedHeight(24)
            clear_btn.setStyleSheet("padding: 2px 10px; font-size: 10.5px;")
            clear_btn.clicked.connect(self._controller.clear_vision_history)
            hist_panel.header_layout.addWidget(clear_btn)

        self._hist_list = QListWidget()
        self._hist_list.setMinimumHeight(110)
        self._hist_list.itemClicked.connect(self._on_history_clicked)
        hist_panel.add_widget(self._hist_list, stretch=1)
        right_col.addWidget(hist_panel, stretch=2)

        right_w = QWidget()
        right_w.setLayout(right_col)
        body.addWidget(right_w, stretch=5)
        root.addLayout(body, stretch=1)

        self._populate_displays()
        controller.visionFrameChanged.connect(self._on_frame_changed)
        controller.visionStatusChanged.connect(self._on_status_changed)
        controller.visionResultReady.connect(self._on_result_ready)
        controller.visionHistoryUpdated.connect(self._rebuild_history)
        self._on_status_changed(controller.vision_status)
        self._rebuild_history()

    def _populate_displays(self) -> None:
        self._display_combo.clear()
        for disp in self._controller.list_displays():
            prim = " (Primary)" if disp.is_primary else ""
            self._display_combo.addItem(
                f"Display {disp.index + 1}: {disp.name} — {disp.width}x{disp.height}{prim}",
                disp.index,
            )

    def _selected_display_index(self) -> int:
        data = self._display_combo.currentData()
        return int(data) if data is not None else 0

    def _capture_screen(self) -> None:
        self._controller.capture_display(self._selected_display_index())

    def _capture_window(self) -> None:
        windows = self._controller.list_capture_windows()
        if not windows:
            QMessageBox.information(self, "No Windows", "No visible application windows were found.")
            return
        dlg = _WindowPickerDialog(windows, self)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.selected_window is not None:
            win = dlg.selected_window
            if win.is_sensitive:
                reply = QMessageBox.warning(
                    self,
                    "Sensitive Window Warning",
                    f"{win.sensitive_reason}\n\n"
                    "Capture this window anyway? Screenshots stay in memory only and are never saved.",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                    QMessageBox.StandardButton.Cancel,
                )
                if reply != QMessageBox.StandardButton.Yes:
                    return
            self._controller.capture_window(win)

    def _capture_region(self) -> None:
        self._controller.capture_region_interactive(self._selected_display_index())

    def _trigger_analysis(self, action: VisionAction) -> None:
        frame = self._controller.current_vision_frame
        if frame is None:
            self._capture_screen()
            frame = self._controller.current_vision_frame
        if frame is None:
            return
        if frame.is_sensitive:
            reply = QMessageBox.warning(
                self,
                "Privacy Check",
                f"{frame.sensitive_reason}\n\n"
                "Send this in-memory screenshot to Gemini Vision API?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return
        question = self._ask_input.text().strip()
        if action == VisionAction.ASK and not question:
            question = "Describe what is visible on this screen and highlight key elements."
        self._controller.analyze_vision_frame(action, question)

    def _on_frame_changed(self, frame: CaptureFrame | None) -> None:
        if frame is None or not frame.png_bytes:
            self._preview_lbl.set_frame_pixmap(None)
            self._meta_lbl.setText("Screenshot discarded from memory.")
            return
        pix = QPixmap()
        pix.loadFromData(frame.png_bytes, "PNG")
        self._preview_lbl.set_frame_pixmap(pix)
        warn = f"  •  ⚠ {frame.sensitive_reason}" if frame.is_sensitive else ""
        win_txt = f"  •  Window: {frame.window_title}" if frame.window_title else ""
        app_txt = f" ({frame.active_app})" if frame.active_app else ""
        self._meta_lbl.setText(
            f"{frame.source_label} — {frame.width}x{frame.height} px{win_txt}{app_txt}{warn}"
        )

    def _on_status_changed(self, status: VisionStatus) -> None:
        meta = {
            VisionStatus.IDLE: ("IDLE", "#7A8CA8"),
            VisionStatus.CAPTURED: ("CAPTURED", "#38BDF8"),
            VisionStatus.ANALYZING: ("ANALYZING...", "#A78BFA"),
            VisionStatus.COMPLETE: ("COMPLETE", "#34D399"),
            VisionStatus.CANCELLED: ("CANCELLED", "#FBBF24"),
            VisionStatus.ERROR: ("ERROR", "#FB7185"),
        }[status]
        self._status_badge.setText(meta[0])
        self._status_badge.set_color(meta[1])
        analyzing = status == VisionStatus.ANALYZING
        self._cancel_btn.setEnabled(analyzing)
        self._ask_btn.setEnabled(not analyzing)

    def _on_result_ready(self, record: VisionAnalysisRecord) -> None:
        if record.action == VisionAction.OCR:
            self._ocr_edit.setPlainText(record.ocr_text or "(No readable text detected)")
            self._tabs.setCurrentIndex(1)
        else:
            header = f"[{record.model} • {record.latency_ms} ms • {record.source_label}]\n\n"
            self._analysis_edit.setPlainText(header + record.response_text)
            self._tabs.setCurrentIndex(0)

    def _rebuild_history(self) -> None:
        self._history_records = self._controller.vision_history
        self._hist_list.clear()
        for rec in self._history_records:
            ts = rec.timestamp.astimezone().strftime("%H:%M:%S")
            label = f"{ts}  [{rec.action.value.upper()}]  {rec.prompt[:46]}"
            self._hist_list.addItem(label)

    def _on_history_clicked(self, item: QListWidgetItem) -> None:
        row = self._hist_list.row(item)
        if 0 <= row < len(self._history_records):
            rec = self._history_records[row]
            if rec.ocr_text:
                self._ocr_edit.setPlainText(rec.ocr_text)
                self._tabs.setCurrentIndex(1)
            else:
                self._analysis_edit.setPlainText(rec.response_text)
                self._tabs.setCurrentIndex(0)
