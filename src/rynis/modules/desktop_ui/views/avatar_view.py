"""Dedicated RYNIS 3D Human Avatar Selection Studio & Live Interaction View."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from rynis.modules.avatar_3d.config import (
    BACKGROUND_STYLES,
    OUTFIT_STYLES,
    PERSONALITIES,
    QUALITY_PRESETS,
    AvatarConfig,
)
from rynis.modules.desktop_ui.controllers.app_controller import AppController
from rynis.modules.desktop_ui.views.avatar_floating import (
    FloatingAvatarWindow,
    FullscreenAvatarWindow,
)
from rynis.modules.desktop_ui.widgets.avatar_widget import RynisAvatarWidget
from rynis.modules.desktop_ui.widgets.glass_panel import GlassPanel, StatusBadge


class AvatarStudioView(QWidget):
    """Interactive 3D Human Avatar Studio wired to Gemini, Voice Studio, TTS & Memory."""

    def __init__(self, controller: AppController, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._controller = controller
        self._updating = False
        self._floating_win: FloatingAvatarWindow | None = None
        self._fullscreen_win: FullscreenAvatarWindow | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 14, 18, 14)
        root.setSpacing(12)

        # Header
        hdr = QHBoxLayout()
        tbox = QVBoxLayout()
        tbox.setSpacing(2)
        title = QLabel("3D HUMAN AI AVATAR STUDIO")
        title.setStyleSheet("font-size: 18px; font-weight: 700; letter-spacing: 2px;")
        sub = QLabel(
            "Real-time blinking, eye tracking, emotion expressions & Hindi/Hinglish/English viseme lip-sync "
            "connected directly to RYNIS Voice Studio & Gemini."
        )
        sub.setObjectName("MutedLabel")
        sub.setWordWrap(True)
        tbox.addWidget(title)
        tbox.addWidget(sub)
        hdr.addLayout(tbox, stretch=1)

        self._avatar = RynisAvatarWidget(self)
        self._backend_badge = StatusBadge(
            "WEBGL 3D" if "WebGL" in self._avatar.backend_name else "NATIVE 3D FALLBACK",
            "#22E6F5" if "WebGL" in self._avatar.backend_name else "#FBBF24",
        )
        hdr.addWidget(self._backend_badge)

        float_btn = QPushButton("Floating Avatar")
        float_btn.clicked.connect(self._open_floating)
        hdr.addWidget(float_btn)

        fs_btn = QPushButton("Full-Screen Mode")
        fs_btn.setProperty("accent", True)
        fs_btn.clicked.connect(self._open_fullscreen)
        hdr.addWidget(fs_btn)
        root.addLayout(hdr)

        # Main split: Live 3D Avatar Viewport (left) | Studio Controls (right)
        body = QHBoxLayout()
        body.setSpacing(14)

        left_col = QVBoxLayout()
        left_col.setSpacing(10)
        left_col.addWidget(self._avatar, stretch=1)

        # Direct real-time conversation bar (No Microphone compatible!)
        chat_row = QHBoxLayout()
        self._chat_input = QLineEdit()
        self._chat_input.setPlaceholderText("Talk to your avatar in English, Hindi, or Hinglish (Auto-Speak lip-sync)...")
        self._chat_input.setMinimumHeight(38)
        self._chat_input.returnPressed.connect(self._send_to_avatar)
        chat_row.addWidget(self._chat_input, stretch=1)

        send_btn = QPushButton("Ask && Speak")
        send_btn.setProperty("accent", True)
        send_btn.setFixedHeight(38)
        send_btn.clicked.connect(self._send_to_avatar)
        chat_row.addWidget(send_btn)

        stop_btn = QPushButton("Stop")
        stop_btn.setFixedHeight(38)
        stop_btn.clicked.connect(self._controller.stop_speaking)
        chat_row.addWidget(stop_btn)
        left_col.addLayout(chat_row)
        body.addLayout(left_col, stretch=3)

        # Right column: Avatar Selection + Customization
        right_col = QVBoxLayout()
        right_col.setSpacing(10)

        # 1. Instant Male / Female Switcher
        sel_panel = GlassPanel(title="Select Human Avatar", badge="INSTANT SWITCH", badge_color="#34D399")
        sw_row = QHBoxLayout()
        self._female_btn = QPushButton("Female AI (Aanya)")
        self._female_btn.setMinimumHeight(36)
        self._female_btn.clicked.connect(lambda: self._controller.select_avatar_gender("female"))
        sw_row.addWidget(self._female_btn)

        self._male_btn = QPushButton("Male AI (Aryan)")
        self._male_btn.setMinimumHeight(36)
        self._male_btn.clicked.connect(lambda: self._controller.select_avatar_gender("male"))
        sw_row.addWidget(self._male_btn)
        sel_panel.add_layout(sw_row)

        exp_row = QHBoxLayout()
        for label, expr in (("Smile", "happy"), ("Listen", "listening"), ("Think", "thinking"), ("Concern", "concerned")):
            eb = QPushButton(label)
            eb.setStyleSheet("padding: 3px 7px; font-size: 10.5px;")
            eb.clicked.connect(lambda _=False, e=expr: self._controller.preview_avatar_expression(e))
            exp_row.addWidget(eb)
        sel_panel.add_layout(exp_row)

        test_lip_btn = QPushButton("Test Lip-Sync Speech")
        test_lip_btn.clicked.connect(self._controller.test_voice_output)
        sel_panel.add_widget(test_lip_btn)
        right_col.addWidget(sel_panel)

        # 2. Appearance, Quality & Personality
        cust_panel = GlassPanel(title="Customization & Quality", badge="AUTO-SAVED", badge_color="#A78BFA")
        cg = QGridLayout()
        cg.setHorizontalSpacing(10)
        cg.setVerticalSpacing(7)

        cg.addWidget(QLabel("Female Name:"), 0, 0)
        self._fname_edit = QLineEdit()
        self._fname_edit.editingFinished.connect(self._save_names)
        cg.addWidget(self._fname_edit, 0, 1)

        cg.addWidget(QLabel("Male Name:"), 1, 0)
        self._mname_edit = QLineEdit()
        self._mname_edit.editingFinished.connect(self._save_names)
        cg.addWidget(self._mname_edit, 1, 1)

        cg.addWidget(QLabel("Outfit:"), 2, 0)
        self._outfit_combo = QComboBox()
        for o in OUTFIT_STYLES:
            self._outfit_combo.addItem(o.title(), o)
        self._outfit_combo.currentIndexChanged.connect(self._on_cfg_changed)
        cg.addWidget(self._outfit_combo, 2, 1)

        cg.addWidget(QLabel("Background:"), 3, 0)
        self._bg_combo = QComboBox()
        for b in BACKGROUND_STYLES:
            self._bg_combo.addItem(b.replace("_", " ").title(), b)
        self._bg_combo.currentIndexChanged.connect(self._on_cfg_changed)
        cg.addWidget(self._bg_combo, 3, 1)

        cg.addWidget(QLabel("Personality:"), 4, 0)
        self._pers_combo = QComboBox()
        for p in PERSONALITIES:
            self._pers_combo.addItem(p.title(), p)
        self._pers_combo.currentIndexChanged.connect(self._on_cfg_changed)
        cg.addWidget(self._pers_combo, 4, 1)

        cg.addWidget(QLabel("Graphics Quality:"), 5, 0)
        self._qual_combo = QComboBox()
        for q in QUALITY_PRESETS:
            label = {"low": "Low (20 FPS / CPU)", "medium": "Medium (30 FPS)", "hd": "HD 1080p (45 FPS)", "ultra": "Ultra (60 FPS)"}[q]
            self._qual_combo.addItem(label, q)
        self._qual_combo.currentIndexChanged.connect(self._on_cfg_changed)
        cg.addWidget(self._qual_combo, 5, 1)

        cg.addWidget(QLabel("Motion Intensity:"), 6, 0)
        int_row = QHBoxLayout()
        self._int_slider = QSlider(Qt.Orientation.Horizontal)
        self._int_slider.setRange(0, 150)
        self._int_slider.valueChanged.connect(self._on_intensity_changed)
        self._int_lbl = QLabel("100%")
        self._int_lbl.setFixedWidth(40)
        int_row.addWidget(self._int_slider, stretch=1)
        int_row.addWidget(self._int_lbl)
        cg.addLayout(int_row, 6, 1)
        cust_panel.add_layout(cg)

        self._eye_chk = QCheckBox("Eye Contact & Head Tracking")
        self._eye_chk.toggled.connect(self._on_cfg_changed)
        cust_panel.add_widget(self._eye_chk)

        self._blink_chk = QCheckBox("Natural Random Blinking")
        self._blink_chk.toggled.connect(self._on_cfg_changed)
        cust_panel.add_widget(self._blink_chk)

        self._lip_chk = QCheckBox("Real-Time TTS Viseme Lip-Sync")
        self._lip_chk.toggled.connect(self._on_cfg_changed)
        cust_panel.add_widget(self._lip_chk)

        glb_btn = QPushButton("Load Custom Rigged .GLB / .VRM...")
        glb_btn.clicked.connect(self._pick_glb)
        cust_panel.add_widget(glb_btn)

        note = QLabel(
            "Renderer honesty note: Built-in mode uses a live articulated 3D human bust (CPU/iGPU safe, "
            "works offline). For photorealistic MetaHuman-style skin & hair, attach a rigged .GLB/.VRM avatar "
            "with ARKit/Oculus visemes (requires PySide6-WebEngine + local Three.js GLTFLoader)."
        )
        note.setWordWrap(True)
        note.setObjectName("MutedLabel")
        note.setStyleSheet("font-size: 10.5px;")
        cust_panel.add_widget(note)

        right_col.addWidget(cust_panel, stretch=1)
        body.addLayout(right_col, stretch=2)
        root.addLayout(body, stretch=1)

        # Wire live updates
        self._controller.avatarConfigChanged.connect(self._sync_cfg)
        self._controller.avatarStateChanged.connect(self._avatar.apply_state)
        self._sync_cfg(self._controller.avatar_config)

    def _send_to_avatar(self) -> None:
        text = self._chat_input.text().strip()
        if not text:
            return
        self._chat_input.clear()
        self._controller.send_message(text)

    def _open_floating(self) -> None:
        if self._floating_win is None:
            self._floating_win = FloatingAvatarWindow(self._controller)
        self._floating_win.show()
        self._floating_win.raise_()

    def _open_fullscreen(self) -> None:
        if self._fullscreen_win is None:
            self._fullscreen_win = FullscreenAvatarWindow(self._controller)
        self._fullscreen_win.showFullScreen()
        self._fullscreen_win.raise_()

    def _save_names(self) -> None:
        if self._updating:
            return
        self._controller.update_avatar_config(
            female_name=self._fname_edit.text().strip() or "Aanya",
            male_name=self._mname_edit.text().strip() or "Aryan",
        )

    def _on_intensity_changed(self, val: int) -> None:
        self._int_lbl.setText(f"{val}%")
        if not self._updating:
            self._controller.update_avatar_config(animation_intensity=round(val / 100.0, 2))

    def _on_cfg_changed(self) -> None:
        if self._updating:
            return
        self._controller.update_avatar_config(
            outfit_style=str(self._outfit_combo.currentData()),
            background_style=str(self._bg_combo.currentData()),
            personality=str(self._pers_combo.currentData()),
            quality=str(self._qual_combo.currentData()),
            eye_contact_enabled=self._eye_chk.isChecked(),
            auto_blink_enabled=self._blink_chk.isChecked(),
            lip_sync_enabled=self._lip_chk.isChecked(),
        )

    def _pick_glb(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Select Rigged 3D Human Avatar (.glb / .vrm)",
            str(self._controller.backend.data_dir / "avatars"),
            "3D Avatar Models (*.glb *.gltf *.vrm)",
        )
        if not path:
            return
        cfg = self._controller.avatar_config
        if cfg.gender == "male":
            self._controller.update_avatar_config(male_glb_path=path)
        else:
            self._controller.update_avatar_config(female_glb_path=path)

    def _sync_cfg(self, cfg: AvatarConfig) -> None:
        self._updating = True
        try:
            self._avatar.apply_config(cfg)
            self._female_btn.setText(f"Female AI ({cfg.female_name})")
            self._male_btn.setText(f"Male AI ({cfg.male_name})")
            self._female_btn.setProperty("accent", cfg.gender == "female")
            self._male_btn.setProperty("accent", cfg.gender == "male")
            for b in (self._female_btn, self._male_btn):
                b.style().unpolish(b)
                b.style().polish(b)

            self._fname_edit.setText(cfg.female_name)
            self._mname_edit.setText(cfg.male_name)
            self._outfit_combo.setCurrentIndex(max(0, self._outfit_combo.findData(cfg.outfit_style)))
            self._bg_combo.setCurrentIndex(max(0, self._bg_combo.findData(cfg.background_style)))
            self._pers_combo.setCurrentIndex(max(0, self._pers_combo.findData(cfg.personality)))
            self._qual_combo.setCurrentIndex(max(0, self._qual_combo.findData(cfg.quality)))
            pct = int(round(cfg.animation_intensity * 100))
            self._int_slider.setValue(pct)
            self._int_lbl.setText(f"{pct}%")
            self._eye_chk.setChecked(cfg.eye_contact_enabled)
            self._blink_chk.setChecked(cfg.auto_blink_enabled)
            self._lip_chk.setChecked(cfg.lip_sync_enabled)
        finally:
            self._updating = False
