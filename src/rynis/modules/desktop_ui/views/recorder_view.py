"""Advanced Screen Video Recorder, Recording Library & Permissions Center."""

from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from rynis.modules.desktop_ui.controllers.app_controller import AppController
from rynis.modules.desktop_ui.widgets.glass_panel import GlassPanel, StatusBadge
from rynis.modules.safety.permissions import GrantMode, PermissionScope, SCOPE_LABELS
from rynis.modules.screen_vision.recorder import RecordingLibraryItem, detect_video_encoder


def _clear_layout_widgets(layout) -> None:
    while layout.count() > 0:
        item = layout.takeAt(0)
        w = item.widget()
        if w is not None:
            w.hide()
            w.setParent(None)
            w.deleteLater()


class RecordingPermissionsView(QWidget):
    """Complete Screen Video Recorder, Library, Preview & Granular Permissions UI."""

    def __init__(self, controller: AppController, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._controller = controller
        self._perm_badges: dict[PermissionScope, StatusBadge] = {}
        self._updating = False

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)

        # Header
        hdr = QHBoxLayout()
        tbox = QVBoxLayout()
        tbox.setSpacing(2)
        title = QLabel("SCREEN RECORDER & PERMISSIONS")
        title.setStyleSheet("font-size: 18px; font-weight: 700; letter-spacing: 2px;")
        sub = QLabel(
            "Desktop/Window/Region MP4 recording (multi-monitor, cursor overlay, pause/resume/restart), "
            "Recording Library, video preview & scoped permissions."
        )
        sub.setObjectName("MutedLabel")
        sub.setWordWrap(True)
        tbox.addWidget(title)
        tbox.addWidget(sub)
        hdr.addLayout(tbox, stretch=1)

        self._timer_lbl = QLabel("00:00")
        self._timer_lbl.setStyleSheet("font-family: Consolas, monospace; font-size: 18px; font-weight: 700; color: #22E6F5;")
        hdr.addWidget(self._timer_lbl)

        self._rec_badge = StatusBadge("REC OFF", "#7A8CA8")
        hdr.addWidget(self._rec_badge)

        revoke_all_btn = QPushButton("Revoke All")
        revoke_all_btn.clicked.connect(self._controller.revoke_all_permissions)
        hdr.addWidget(revoke_all_btn)

        stop_btn = QPushButton("EMERGENCY STOP")
        stop_btn.setObjectName("KillSwitchBtn")
        stop_btn.clicked.connect(self._controller.emergency_stop_automation)
        hdr.addWidget(stop_btn)
        root.addLayout(hdr)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("QScrollArea { background: transparent; }")
        scroll.viewport().setStyleSheet("background: transparent;")
        content = QWidget()
        body = QVBoxLayout(content)
        body.setContentsMargins(2, 2, 6, 8)
        body.setSpacing(12)

        # 1. Capture Settings & Controls Panel
        rec_panel = GlassPanel(title="Capture Source, Quality & Controls", badge="OPT-IN ONLY", badge_color="#22E6F5")
        enc_key, enc_msg = detect_video_encoder()
        self._enc_lbl = QLabel(f"Encoder: {enc_msg}")
        self._enc_lbl.setWordWrap(True)
        self._enc_lbl.setStyleSheet(f"font-size: 11px; color: {'#34D399' if enc_key else '#FBBF24'};")
        rec_panel.add_widget(self._enc_lbl)

        cfg_grid = QGridLayout()
        cfg_grid.setHorizontalSpacing(10)
        cfg_grid.setVerticalSpacing(6)

        cfg_grid.addWidget(QLabel("Source:"), 0, 0)
        self._mode_combo = QComboBox()
        self._mode_combo.addItem("Entire Desktop", "desktop")
        self._mode_combo.addItem("Application Window", "window")
        self._mode_combo.addItem("Screen Region", "region")
        self._mode_combo.currentIndexChanged.connect(self._on_cfg_changed)
        cfg_grid.addWidget(self._mode_combo, 0, 1)

        cfg_grid.addWidget(QLabel("Monitor:"), 0, 2)
        self._mon_combo = QComboBox()
        self._populate_monitors()
        self._mon_combo.currentIndexChanged.connect(self._on_cfg_changed)
        cfg_grid.addWidget(self._mon_combo, 0, 3)

        cfg_grid.addWidget(QLabel("Window:"), 1, 0)
        win_row = QHBoxLayout()
        self._win_combo = QComboBox()
        self._populate_windows()
        self._win_combo.currentIndexChanged.connect(self._on_cfg_changed)
        win_row.addWidget(self._win_combo, stretch=1)
        win_ref_btn = QPushButton("↻")
        win_ref_btn.setFixedWidth(28)
        win_ref_btn.setToolTip("Refresh open windows")
        win_ref_btn.clicked.connect(self._populate_windows)
        win_row.addWidget(win_ref_btn)
        cfg_grid.addLayout(win_row, 1, 1)

        reg_btn = QPushButton("Select Region...")
        reg_btn.clicked.connect(self._controller.select_recording_region_interactive)
        cfg_grid.addWidget(reg_btn, 1, 2, 1, 2)

        cfg_grid.addWidget(QLabel("Resolution:"), 2, 0)
        self._res_combo = QComboBox()
        self._res_combo.addItem("720p (Balanced / Fast)", "720p")
        self._res_combo.addItem("1080p (Full HD)", "1080p")
        self._res_combo.addItem("Original Screen", "original")
        self._res_combo.currentIndexChanged.connect(self._on_cfg_changed)
        cfg_grid.addWidget(self._res_combo, 2, 1)

        cfg_grid.addWidget(QLabel("FPS:"), 2, 2)
        self._fps_combo = QComboBox()
        self._fps_combo.addItem("15 FPS (Low CPU)", 15)
        self._fps_combo.addItem("30 FPS (Smooth)", 30)
        self._fps_combo.addItem("60 FPS (High CPU)", 60)
        self._fps_combo.currentIndexChanged.connect(self._on_cfg_changed)
        cfg_grid.addWidget(self._fps_combo, 2, 3)

        rec_panel.add_layout(cfg_grid)

        # Checkboxes: Cursor, Mic Audio, System Audio, Auto-record Tasks
        opts_row = QHBoxLayout()
        self._cursor_chk = QCheckBox("Capture Cursor && Clicks")
        self._cursor_chk.setChecked(True)
        self._cursor_chk.toggled.connect(self._on_cfg_changed)
        opts_row.addWidget(self._cursor_chk)

        self._mic_audio_chk = QCheckBox("Mic Audio (No Mic)")
        self._mic_audio_chk.toggled.connect(self._on_cfg_changed)
        opts_row.addWidget(self._mic_audio_chk)

        self._sys_audio_chk = QCheckBox("System Audio (FFmpeg)")
        self._sys_audio_chk.toggled.connect(self._on_cfg_changed)
        opts_row.addWidget(self._sys_audio_chk)

        self._auto_task_chk = QCheckBox("Auto-record Approved Tasks")
        self._auto_task_chk.toggled.connect(self._on_cfg_changed)
        opts_row.addWidget(self._auto_task_chk)
        opts_row.addStretch(1)
        rec_panel.add_layout(opts_row)

        # Save location row
        dir_row = QHBoxLayout()
        dir_row.addWidget(QLabel("Save Folder:"))
        self._dir_lbl = QLabel(str(self._controller.backend.recordings_dir))
        self._dir_lbl.setObjectName("MutedLabel")
        self._dir_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        dir_row.addWidget(self._dir_lbl, stretch=1)
        chg_dir_btn = QPushButton("Change...")
        chg_dir_btn.clicked.connect(self._choose_save_dir)
        dir_row.addWidget(chg_dir_btn)
        open_dir_btn = QPushButton("Open Folder")
        open_dir_btn.clicked.connect(self._open_recordings_dir)
        dir_row.addWidget(open_dir_btn)
        rec_panel.add_layout(dir_row)

        self._rec_status_lbl = QLabel("Idle — ready to record real MP4 video.")
        self._rec_status_lbl.setWordWrap(True)
        rec_panel.add_widget(self._rec_status_lbl)

        btn_row = QHBoxLayout()
        self._start_btn = QPushButton("Start Recording")
        self._start_btn.setProperty("accent", True)
        self._start_btn.clicked.connect(lambda: self._controller.start_screen_recording())
        btn_row.addWidget(self._start_btn)

        self._pause_btn = QPushButton("Pause")
        self._pause_btn.clicked.connect(self._controller.pause_screen_recording)
        btn_row.addWidget(self._pause_btn)

        self._resume_btn = QPushButton("Resume")
        self._resume_btn.clicked.connect(self._controller.resume_screen_recording)
        btn_row.addWidget(self._resume_btn)

        self._restart_btn = QPushButton("Restart")
        self._restart_btn.clicked.connect(self._controller.restart_screen_recording)
        btn_row.addWidget(self._restart_btn)

        self._stop_btn = QPushButton("Stop && Save MP4")
        self._stop_btn.clicked.connect(self._controller.stop_screen_recording)
        btn_row.addWidget(self._stop_btn)
        rec_panel.add_layout(btn_row)
        body.addWidget(rec_panel)

        # 2. Split: Workflows + Video Preview
        mid_row = QHBoxLayout()
        mid_row.setSpacing(12)

        wf_panel = GlassPanel(title="Record + Execute Workflows", badge="APPROVAL GATED", badge_color="#A78BFA")
        self._wf_action_lbl = QLabel("Current Action: Idle")
        self._wf_action_lbl.setWordWrap(True)
        self._wf_action_lbl.setStyleSheet("font-weight: 700; color: #22E6F5;")
        wf_panel.add_widget(self._wf_action_lbl)

        np_btn = QPushButton("Test 1: Record Notepad Workflow")
        np_btn.setProperty("accent", True)
        np_btn.clicked.connect(self._controller.run_recorded_notepad_test)
        wf_panel.add_widget(np_btn)

        wa_form = QGridLayout()
        wa_form.addWidget(QLabel("WhatsApp Recipient:"), 0, 0)
        self._wa_contact = QLineEdit()
        self._wa_contact.setPlaceholderText("e.g., Brother (exact chat name)")
        wa_form.addWidget(self._wa_contact, 0, 1)
        wa_form.addWidget(QLabel("Message:"), 1, 0)
        self._wa_message = QLineEdit("Hi")
        wa_form.addWidget(self._wa_message, 1, 1)
        wf_panel.add_layout(wa_form)

        wa_btn = QPushButton("Test 2: Open WhatsApp, Type && Record (Approve Before Send)")
        wa_btn.clicked.connect(self._run_whatsapp_workflow)
        wf_panel.add_widget(wa_btn)
        mid_row.addWidget(wf_panel, stretch=1)

        prev_panel = GlassPanel(title="Recorded Video Preview", badge="MP4 PLAYER", badge_color="#38BDF8")
        self._video_widget = QVideoWidget()
        self._video_widget.setMinimumHeight(195)
        self._video_widget.setStyleSheet("background: #050914; border-radius: 8px;")
        self._media_player = QMediaPlayer(self)
        self._media_audio = QAudioOutput(self)
        self._media_player.setAudioOutput(self._media_audio)
        self._media_player.setVideoOutput(self._video_widget)
        prev_panel.add_widget(self._video_widget, stretch=1)

        self._prev_path_lbl = QLabel("No recording loaded yet.")
        self._prev_path_lbl.setWordWrap(True)
        self._prev_path_lbl.setObjectName("MutedLabel")
        self._prev_path_lbl.setStyleSheet("font-size: 10.5px;")
        prev_panel.add_widget(self._prev_path_lbl)

        p_btns = QHBoxLayout()
        b_play = QPushButton("Play")
        b_play.clicked.connect(self._media_player.play)
        b_pause = QPushButton("Pause")
        b_pause.clicked.connect(self._media_player.pause)
        b_stop = QPushButton("Stop")
        b_stop.clicked.connect(self._media_player.stop)
        p_btns.addWidget(b_play)
        p_btns.addWidget(b_pause)
        p_btns.addWidget(b_stop)
        prev_panel.add_layout(p_btns)
        mid_row.addWidget(prev_panel, stretch=1)
        body.addLayout(mid_row)

        # 3. Recording Library Panel
        lib_panel = GlassPanel(title="Recording Library", badge="SAVED MP4", badge_color="#34D399")
        if lib_panel.header_layout is not None:
            ref_lib = QPushButton("Refresh")
            ref_lib.setFixedHeight(22)
            ref_lib.clicked.connect(self._rebuild_library)
            lib_panel.header_layout.addWidget(ref_lib)
        self._lib_layout = QVBoxLayout()
        self._lib_layout.setSpacing(6)
        lib_panel.add_layout(self._lib_layout)
        body.addWidget(lib_panel)

        # 4. Granular Permission Matrix
        perm_panel = GlassPanel(title="Permission Manager (Temporary / Session / Revoke)", badge="ZERO-TRUST", badge_color="#34D399")
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)
        for row_idx, scope in enumerate(PermissionScope):
            grid.addWidget(QLabel(f"<b>{SCOPE_LABELS[scope]}</b>"), row_idx, 0)
            badge = StatusBadge("DENIED", "#FB7185")
            self._perm_badges[scope] = badge
            grid.addWidget(badge, row_idx, 1)

            b_task = QPushButton("Allow Task")
            b_task.setFixedHeight(24)
            b_task.clicked.connect(lambda _=False, s=scope: self._controller.grant_permission(s, GrantMode.TEMPORARY_TASK))
            grid.addWidget(b_task, row_idx, 2)

            b_sess = QPushButton("Allow Session")
            b_sess.setFixedHeight(24)
            b_sess.clicked.connect(lambda _=False, s=scope: self._controller.grant_permission(s, GrantMode.SESSION))
            grid.addWidget(b_sess, row_idx, 3)

            b_rev = QPushButton("Revoke")
            b_rev.setFixedHeight(24)
            b_rev.clicked.connect(lambda _=False, s=scope: self._controller.revoke_permission(s))
            grid.addWidget(b_rev, row_idx, 4)
        perm_panel.add_layout(grid)
        body.addWidget(perm_panel)

        body.addStretch(1)
        scroll.setWidget(content)
        root.addWidget(scroll, stretch=1)

        # Wire signals
        self._controller.permissionsChanged.connect(self._sync_permissions)
        self._controller.recordingStateChanged.connect(self._on_recording_state)
        self._controller.recordingTimerChanged.connect(self._timer_lbl.setText)
        self._controller.recordingCompleted.connect(self._on_recording_done)
        self._controller.recordingsLibraryUpdated.connect(self._rebuild_library)
        self._controller.micAvailabilityChanged.connect(lambda _a, _l: self._sync_mic_checkbox())
        self._controller.workflowActionChanged.connect(lambda msg: self._wf_action_lbl.setText(f"Current Action: {msg}"))

        self._sync_mic_checkbox()
        self._sync_permissions()
        self._on_recording_state(False, False, False, "Idle — ready to record real MP4 video.")
        self._rebuild_library()

    # ------------------------------------------------------------------
    # Config Helpers
    # ------------------------------------------------------------------
    def _populate_monitors(self) -> None:
        self._mon_combo.clear()
        for disp in self._controller.list_displays():
            tag = " (Primary)" if disp.is_primary else ""
            self._mon_combo.addItem(f"Display {disp.index + 1}: {disp.width}x{disp.height}{tag}", disp.index)

    def _populate_windows(self) -> None:
        self._win_combo.clear()
        self._win_combo.addItem("Select window...", 0)
        for win in self._controller.list_capture_windows():
            label = f"{win.title[:38]} ({win.process_name})" if win.process_name else win.title[:42]
            self._win_combo.addItem(label, win.hwnd)

    def _sync_mic_checkbox(self) -> None:
        avail = self._controller.mic_available
        self._mic_audio_chk.setEnabled(avail)
        self._mic_audio_chk.setText("Record Mic Audio" if avail else "Mic Audio (No Mic Detected)")
        if not avail:
            self._mic_audio_chk.setChecked(False)

    def _on_cfg_changed(self) -> None:
        if self._updating:
            return
        self._controller.update_recording_config(
            capture_mode=str(self._mode_combo.currentData() or "desktop"),
            monitor_index=int(self._mon_combo.currentData() or 0),
            window_hwnd=int(self._win_combo.currentData() or 0),
            resolution=str(self._res_combo.currentData() or "720p"),
            fps=int(self._fps_combo.currentData() or 15),
            show_cursor=self._cursor_chk.isChecked(),
            record_mic=self._mic_audio_chk.isChecked(),
            record_system_audio=self._sys_audio_chk.isChecked(),
            auto_record_tasks=self._auto_task_chk.isChecked(),
        )

    def _choose_save_dir(self) -> None:
        chosen = QFileDialog.getExistingDirectory(
            self,
            "Choose Recordings Save Folder",
            str(self._controller.backend.recordings_dir),
        )
        if chosen:
            self._controller.set_recordings_dir(chosen)
            self._dir_lbl.setText(chosen)

    def _open_recordings_dir(self) -> None:
        rec_dir = self._controller.backend.recordings_dir
        rec_dir.mkdir(parents=True, exist_ok=True)
        if os.name == "nt":
            os.startfile(str(rec_dir))  # type: ignore[attr-defined]

    def _run_whatsapp_workflow(self) -> None:
        self._controller.run_recorded_whatsapp_workflow(
            self._wa_contact.text().strip(),
            self._wa_message.text().strip(),
        )

    # ------------------------------------------------------------------
    # Library Actions
    # ------------------------------------------------------------------
    def _rebuild_library(self) -> None:
        _clear_layout_widgets(self._lib_layout)
        items = self._controller.list_recordings()
        if not items:
            empty = QLabel("No saved MP4 recordings found in this folder yet.")
            empty.setObjectName("MutedLabel")
            self._lib_layout.addWidget(empty)
            return
        for item in items:
            self._lib_layout.addWidget(self._build_library_row(item))

    def _build_library_row(self, item: RecordingLibraryItem) -> QFrame:
        row = QFrame()
        row.setObjectName("SubCard")
        hl = QHBoxLayout(row)
        hl.setContentsMargins(10, 6, 10, 6)
        hl.setSpacing(8)

        size_str = f"{item.size_bytes / (1024 * 1024):.2f} MB" if item.size_bytes >= 1024 * 1024 else f"{item.size_bytes / 1024:.1f} KB"
        dur_str = f"{item.duration_seconds:.1f}s" if item.duration_seconds is not None else "--"
        info = QLabel(f"<b>{item.name}</b><br><span style='color:#7A8CA8; font-size:10.5px;'>{size_str}  •  {dur_str}  •  {item.created_at}</span>")
        info.setTextFormat(Qt.TextFormat.RichText)
        hl.addWidget(info, stretch=1)

        play_b = QPushButton("Play")
        play_b.setFixedHeight(24)
        play_b.clicked.connect(lambda _=False, p=item.path: self._load_preview(p))
        hl.addWidget(play_b)

        ren_b = QPushButton("Rename")
        ren_b.setFixedHeight(24)
        ren_b.clicked.connect(lambda _=False, p=item.path: self._rename_item(p))
        hl.addWidget(ren_b)

        del_b = QPushButton("Delete")
        del_b.setFixedHeight(24)
        del_b.clicked.connect(lambda _=False, p=item.path: self._delete_item(p))
        hl.addWidget(del_b)
        return row

    def _load_preview(self, path: Path) -> None:
        self._prev_path_lbl.setText(f"Loaded: {path}")
        self._media_player.setSource(QUrl.fromLocalFile(str(path)))
        self._media_player.play()

    def _rename_item(self, path: Path) -> None:
        new_name, ok = QInputDialog.getText(self, "Rename Recording", "New MP4 filename:", text=path.name)
        if not ok or not new_name.strip():
            return
        good, msg = self._controller.rename_recording(path, new_name.strip())
        if not good:
            QMessageBox.warning(self, "Rename Failed", msg)

    def _delete_item(self, path: Path) -> None:
        reply = QMessageBox.warning(
            self,
            "Delete Recording",
            f"Permanently delete '{path.name}'?\n\nThis cannot be undone.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self._controller.delete_recording(path)

    # ------------------------------------------------------------------
    # State Sync
    # ------------------------------------------------------------------
    def _sync_permissions(self) -> None:
        snap = self._controller.backend.permission_manager.snapshot()
        for scope, badge in self._perm_badges.items():
            mode = snap.get(scope, GrantMode.DENIED)
            if mode == GrantMode.SESSION:
                badge.setText("SESSION")
                badge.set_color("#34D399")
            elif mode == GrantMode.TEMPORARY_TASK:
                badge.setText("THIS TASK")
                badge.set_color("#22E6F5")
            else:
                badge.setText("DENIED")
                badge.set_color("#FB7185")

    def _on_recording_state(self, active: bool, paused: bool, privacy_paused: bool, status_text: str) -> None:
        self._start_btn.setEnabled(not active)
        self._pause_btn.setEnabled(active and not paused)
        self._resume_btn.setEnabled(active and paused)
        self._restart_btn.setEnabled(active)
        self._stop_btn.setEnabled(active)
        self._rec_status_lbl.setText(status_text)

        if not active:
            self._rec_badge.setText("REC OFF")
            self._rec_badge.set_color("#7A8CA8")
        elif privacy_paused:
            self._rec_badge.setText("PAUSED (PRIVACY)")
            self._rec_badge.set_color("#FBBF24")
        elif paused:
            self._rec_badge.setText("REC PAUSED")
            self._rec_badge.set_color("#FBBF24")
        else:
            self._rec_badge.setText("● RECORDING")
            self._rec_badge.set_color("#FB7185")

    def _on_recording_done(self, ok: bool, path_str: str, message: str) -> None:
        self._rec_status_lbl.setText(message)
        if ok and path_str and Path(path_str).is_file():
            self._prev_path_lbl.setText(f"Loaded: {path_str}")
            self._media_player.setSource(QUrl.fromLocalFile(path_str))
        else:
            self._prev_path_lbl.setText(message)
