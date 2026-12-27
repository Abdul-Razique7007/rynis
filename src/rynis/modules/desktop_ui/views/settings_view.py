"""Dedicated Appearance / Themes switcher + System / Modules / About view."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSlider,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from rynis.core.models import (
    AnimationIntensity,
    AppearanceConfig,
    BackgroundStyle,
    BrainConfig,
    BrainStatus,
    InterfaceMode,
    STTProviderType,
    TTSProviderType,
    VoiceConfig,
    VoiceLanguage,
)
from rynis.modules.ai_brain.providers.gemini_provider import GEMINI_MODELS
from rynis.modules.desktop_ui.controllers.app_controller import AppController
from rynis.modules.desktop_ui.theme import ACCENT_SWATCHES, BACKGROUND_PRESETS
from rynis.modules.desktop_ui.widgets.glass_panel import GlassPanel, StatusBadge
from rynis.modules.desktop_ui.widgets.mode_preview_card import ModePreviewCard
from rynis.modules.voice_engine.tts.edge_tts_provider import CURATED_VOICES


class SettingsView(QWidget):
    """Full settings workspace with live Appearance / Themes customization."""

    def __init__(self, controller: AppController, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._controller = controller
        self._cards: dict[InterfaceMode, ModePreviewCard] = {}
        self._updating = False

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)

        hdr = QHBoxLayout()
        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        title = QLabel("SETTINGS & APPEARANCE")
        title.setStyleSheet("font-size: 18px; font-weight: 700; letter-spacing: 2px;")
        sub = QLabel(
            "All four interface themes share the same RYNIS backend — switching never resets conversations or tasks."
        )
        sub.setObjectName("MutedLabel")
        title_box.addWidget(title)
        title_box.addWidget(sub)
        hdr.addLayout(title_box, stretch=1)

        restore_btn = QPushButton("Restore Default Appearance")
        restore_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        restore_btn.clicked.connect(self._controller.restore_default_appearance)
        hdr.addWidget(restore_btn)
        root.addLayout(hdr)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_appearance_tab(), "Appearance && Themes")
        self.tabs.addTab(self._build_brain_tab(), "AI Brain (Gemini)")
        self.tabs.addTab(self._build_voice_tab(), "Voice && Wake Word")
        self.tabs.addTab(self._build_system_tab(), "Modules && System")
        self.tabs.addTab(self._build_about_tab(), "About RYNIS")
        root.addWidget(self.tabs, stretch=1)

        self._sync(controller.appearance)
        self._sync_brain(controller.brain)
        self._sync_voice(controller.voice)
        controller.appearanceChanged.connect(self._sync)
        controller.brainConfigChanged.connect(self._sync_brain)
        controller.brainStatusChanged.connect(self._sync_brain_status)
        controller.brainTestFinished.connect(self._on_brain_test_finished)
        controller.brainModelsLoaded.connect(self._on_models_refreshed)
        controller.voiceConfigChanged.connect(self._sync_voice)

    # ------------------------------------------------------------------
    # Tab 1: Appearance & Themes
    # ------------------------------------------------------------------
    def _build_appearance_tab(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(14)

        # Mode switcher preview cards
        cards_panel = GlassPanel(
            title="Interface Mode Switcher",
            badge="INSTANT • NO RESTART",
            badge_color="#22E6F5",
        )
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(12)
        for idx, mode in enumerate(InterfaceMode):
            card = ModePreviewCard(mode)
            card.selected.connect(self._controller.set_mode)
            self._cards[mode] = card
            grid.addWidget(card, idx // 2, idx % 2)
        cards_panel.add_layout(grid)
        layout.addWidget(cards_panel)

        # Customization controls
        custom_panel = GlassPanel(
            title="Theme Customization",
            badge="AUTO-SAVED",
            badge_color="#34D399",
        )

        # Accent swatches + custom picker
        swatch_label = QLabel("ACCENT COLOR PALETTE")
        swatch_label.setObjectName("MutedLabel")
        swatch_label.setStyleSheet("font-size: 11px; font-weight: 700; letter-spacing: 1px;")
        custom_panel.add_widget(swatch_label)

        swatch_row = QHBoxLayout()
        swatch_row.setSpacing(8)
        for name, primary, secondary in ACCENT_SWATCHES:
            btn = QPushButton(name)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            qc = QColor(primary)
            btn.setStyleSheet(
                f"QPushButton {{ border: 1px solid rgba({qc.red()}, {qc.green()}, {qc.blue()}, 0.65); "
                f"background: rgba({qc.red()}, {qc.green()}, {qc.blue()}, 0.14); "
                f"padding: 6px 10px; font-size: 11px; }}"
                f"QPushButton:hover {{ background: rgba({qc.red()}, {qc.green()}, {qc.blue()}, 0.28); }}"
            )
            btn.clicked.connect(
                lambda _=False, p=primary, s=secondary: self._controller.update_appearance(
                    accent_color=p, secondary_accent=s
                )
            )
            swatch_row.addWidget(btn)

        pick_btn = QPushButton("Custom Color...")
        pick_btn.setProperty("accent", True)
        pick_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        pick_btn.clicked.connect(self._pick_custom_accent)
        swatch_row.addWidget(pick_btn)
        swatch_row.addStretch(1)
        custom_panel.add_layout(swatch_row)

        # Dropdowns + Sliders grid
        form = QGridLayout()
        form.setHorizontalSpacing(18)
        form.setVerticalSpacing(12)

        bg_lbl = QLabel("Background Style")
        bg_lbl.setStyleSheet("font-weight: 600;")
        self._bg_combo = QComboBox()
        for style, (label, *_c) in BACKGROUND_PRESETS.items():
            self._bg_combo.addItem(label, style)
        self._bg_combo.currentIndexChanged.connect(self._on_bg_changed)
        form.addWidget(bg_lbl, 0, 0)
        form.addWidget(self._bg_combo, 0, 1)

        anim_lbl = QLabel("Animation Intensity")
        anim_lbl.setStyleSheet("font-weight: 600;")
        self._anim_combo = QComboBox()
        self._anim_combo.addItem("Off — Reduced Motion (0 FPS)", AnimationIntensity.OFF)
        self._anim_combo.addItem("Subtle (15 FPS)", AnimationIntensity.SUBTLE)
        self._anim_combo.addItem("Balanced (30 FPS)", AnimationIntensity.BALANCED)
        self._anim_combo.addItem("Cinematic (60 FPS)", AnimationIntensity.CINEMATIC)
        self._anim_combo.currentIndexChanged.connect(self._on_anim_changed)
        form.addWidget(anim_lbl, 1, 0)
        form.addWidget(self._anim_combo, 1, 1)

        glass_lbl = QLabel("Glass Panel Opacity")
        glass_lbl.setStyleSheet("font-weight: 600;")
        glass_row = QHBoxLayout()
        self._glass_slider = QSlider(Qt.Orientation.Horizontal)
        self._glass_slider.setRange(35, 95)
        self._glass_slider.valueChanged.connect(self._on_glass_changed)
        self._glass_val = QLabel("72%")
        self._glass_val.setFixedWidth(40)
        glass_row.addWidget(self._glass_slider, stretch=1)
        glass_row.addWidget(self._glass_val)
        form.addWidget(glass_lbl, 2, 0)
        form.addLayout(glass_row, 2, 1)

        self._grid_chk = QCheckBox("Show subtle atmospheric lattice grid overlay")
        self._grid_chk.toggled.connect(self._on_grid_toggled)
        form.addWidget(self._grid_chk, 3, 0, 1, 2)

        custom_panel.add_layout(form)
        layout.addWidget(custom_panel)
        layout.addStretch(1)

        scroll.setWidget(page)
        return scroll

    # ------------------------------------------------------------------
    # Tab: AI Brain (Gemini API — zero hardcoded keys)
    # ------------------------------------------------------------------
    def _build_brain_tab(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(14)

        conn_panel = GlassPanel(
            title="Gemini API Connection",
            badge="CHECKING",
            badge_color="#7A8CA8",
        )
        self._brain_badge = conn_panel.badge_label

        is_key_set = bool(self._controller.get_secret_presence().get("GEMINI_API_KEY"))
        key_row = QHBoxLayout()
        key_row.addWidget(QLabel("GEMINI_API_KEY Environment Status:"))
        key_row.addStretch(1)
        self._gemini_key_badge = StatusBadge(
            "CONFIGURED" if is_key_set else "NOT CONFIGURED",
            "#34D399" if is_key_set else "#FBBF24",
        )
        key_row.addWidget(self._gemini_key_badge)
        conn_panel.add_layout(key_row)

        setup_note = QLabel(
            "For security, API keys are never typed into the UI, hardcoded, or logged. "
            "Put GEMINI_API_KEY=your_key in D:\\Rynis\\.env (gitignored) or set it in Windows "
            "environment variables, then click 'Test Gemini Connection'."
        )
        setup_note.setWordWrap(True)
        setup_note.setObjectName("MutedLabel")
        conn_panel.add_widget(setup_note)

        self._brain_test_lbl = QLabel("Click 'Test Gemini Connection' to verify live Gemini API reachability.")
        self._brain_test_lbl.setWordWrap(True)
        self._brain_test_lbl.setObjectName("MutedLabel")
        conn_panel.add_widget(self._brain_test_lbl)

        test_btn = QPushButton("Test Gemini Connection")
        test_btn.setProperty("accent", True)
        test_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        test_btn.clicked.connect(self._run_brain_test)
        conn_panel.add_widget(test_btn)
        layout.addWidget(conn_panel)

        cfg_panel = GlassPanel(
            title="Reasoning, Web Research & Planning",
            badge="AUTO-SAVED",
            badge_color="#34D399",
        )
        fg = QGridLayout()
        fg.setHorizontalSpacing(16)
        fg.setVerticalSpacing(10)

        fg.addWidget(QLabel("Gemini Model"), 0, 0)
        model_row = QHBoxLayout()
        model_row.setSpacing(6)
        self._model_combo = QComboBox()
        for model_id, label in GEMINI_MODELS:
            self._model_combo.addItem(label, model_id)
        self._model_combo.currentIndexChanged.connect(
            lambda idx: None
            if self._updating or idx < 0
            else self._controller.update_brain(model=self._model_combo.itemData(idx))
        )
        model_row.addWidget(self._model_combo, stretch=1)
        ref_models_btn = QPushButton("Refresh Models")
        ref_models_btn.setToolTip("Fetch currently available generateContent models from Gemini API")
        ref_models_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        ref_models_btn.clicked.connect(self._controller.refresh_gemini_models)
        model_row.addWidget(ref_models_btn)
        fg.addLayout(model_row, 0, 1)

        fg.addWidget(QLabel("Creativity (Temperature)"), 1, 0)
        t_row = QHBoxLayout()
        self._temp_slider = QSlider(Qt.Orientation.Horizontal)
        self._temp_slider.setRange(0, 150)  # 0.00..1.50
        self._temp_slider.valueChanged.connect(self._on_temp_changed)
        self._temp_lbl = QLabel("0.70")
        self._temp_lbl.setFixedWidth(42)
        t_row.addWidget(self._temp_slider, stretch=1)
        t_row.addWidget(self._temp_lbl)
        fg.addLayout(t_row, 1, 1)

        fg.addWidget(QLabel("Conversation Context Turns"), 2, 0)
        h_row = QHBoxLayout()
        self._hist_slider = QSlider(Qt.Orientation.Horizontal)
        self._hist_slider.setRange(2, 40)
        self._hist_slider.valueChanged.connect(self._on_hist_changed)
        self._hist_lbl = QLabel("16")
        self._hist_lbl.setFixedWidth(42)
        h_row.addWidget(self._hist_slider, stretch=1)
        h_row.addWidget(self._hist_lbl)
        fg.addLayout(h_row, 2, 1)

        self._web_chk = QCheckBox("Enable Web Research grounding with clickable source links")
        self._web_chk.toggled.connect(
            lambda c: None if self._updating else self._controller.update_brain(enable_web_research=bool(c))
        )
        fg.addWidget(self._web_chk, 3, 0, 1, 2)

        self._plan_chk = QCheckBox("Automatically extract numbered plan steps into Task Timeline")
        self._plan_chk.toggled.connect(
            lambda c: None if self._updating else self._controller.update_brain(auto_plan_tasks=bool(c))
        )
        fg.addWidget(self._plan_chk, 4, 0, 1, 2)

        self._speak_ai_chk = QCheckBox("Speak AI replies automatically when using Voice input (Voice Studio)")
        self._speak_ai_chk.toggled.connect(
            lambda c: None if self._updating else self._controller.update_brain(speak_ai_replies=bool(c))
        )
        fg.addWidget(self._speak_ai_chk, 5, 0, 1, 2)

        cfg_panel.add_layout(fg)
        layout.addWidget(cfg_panel)
        layout.addStretch(1)

        self._sync_brain_status(self._controller.brain_status)
        scroll.setWidget(page)
        return scroll

    def _run_brain_test(self) -> None:
        is_key_set = bool(self._controller.get_secret_presence().get("GEMINI_API_KEY"))
        self._gemini_key_badge.setText("CONFIGURED" if is_key_set else "NOT CONFIGURED")
        self._gemini_key_badge.set_color("#34D399" if is_key_set else "#FBBF24")
        self._brain_test_lbl.setText("Testing connection to Gemini API...")
        self._controller.test_brain_connection()

    def _on_brain_test_finished(self, ok: bool, msg: str) -> None:
        self._brain_test_lbl.setText(("OK — " if ok else "ERROR — ") + msg)

    def _on_models_refreshed(self, models: list[tuple[str, str]]) -> None:
        self._updating = True
        try:
            current_id = self._controller.brain.model
            self._model_combo.clear()
            for model_id, label in models:
                self._model_combo.addItem(label, model_id)
            idx = self._model_combo.findData(current_id)
            if idx >= 0:
                self._model_combo.setCurrentIndex(idx)
            elif self._model_combo.count() > 0:
                self._model_combo.setCurrentIndex(0)
                first_id = self._model_combo.itemData(0)
                if isinstance(first_id, str):
                    self._controller.update_brain(model=first_id)
        finally:
            self._updating = False

    def _sync_brain(self, cfg: BrainConfig) -> None:
        self._updating = True
        try:
            idx = self._model_combo.findData(cfg.model)
            if idx >= 0:
                self._model_combo.setCurrentIndex(idx)
            self._temp_slider.setValue(int(round(cfg.temperature * 100)))
            self._temp_lbl.setText(f"{cfg.temperature:.2f}")
            self._hist_slider.setValue(cfg.max_history_turns)
            self._hist_lbl.setText(str(cfg.max_history_turns))
            self._web_chk.setChecked(cfg.enable_web_research)
            self._plan_chk.setChecked(cfg.auto_plan_tasks)
            self._speak_ai_chk.setChecked(cfg.speak_ai_replies)
        finally:
            self._updating = False

    def _sync_brain_status(self, status: BrainStatus) -> None:
        if self._brain_badge is None:
            return
        meta = {
            BrainStatus.UNCONFIGURED: ("KEY MISSING", "#FBBF24"),
            BrainStatus.READY: ("READY", "#22E6F5"),
            BrainStatus.THINKING: ("THINKING", "#A78BFA"),
            BrainStatus.CONNECTED: ("CONNECTED", "#34D399"),
            BrainStatus.ERROR: ("ERROR", "#FB7185"),
        }[status]
        self._brain_badge.setText(meta[0])
        self._brain_badge.set_color(meta[1])

    def _on_temp_changed(self, val: int) -> None:
        temp = round(val / 100.0, 2)
        self._temp_lbl.setText(f"{temp:.2f}")
        if not self._updating:
            self._controller.update_brain(temperature=temp)

    def _on_hist_changed(self, val: int) -> None:
        self._hist_lbl.setText(str(val))
        if not self._updating:
            self._controller.update_brain(max_history_turns=val)

    # ------------------------------------------------------------------
    # Tab 3: Voice & Wake Word
    # ------------------------------------------------------------------
    def _build_voice_tab(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(14)

        # Speech recognition & language panel
        lang_panel = GlassPanel(
            title="Speech Recognition & Language",
            badge="EXTERNAL ONLINE",
            badge_color="#FBBF24",
        )
        ext_note = QLabel(
            "Default STT (Google Web Speech) and neural TTS (Edge Neural) require internet access "
            "but need NO API keys. Windows SAPI TTS works 100% offline as automatic fallback."
        )
        ext_note.setWordWrap(True)
        ext_note.setObjectName("MutedLabel")
        lang_panel.add_widget(ext_note)

        fg = QGridLayout()
        fg.setHorizontalSpacing(18)
        fg.setVerticalSpacing(10)

        fg.addWidget(QLabel("Language Profile"), 0, 0)
        self._lang_combo = QComboBox()
        self._lang_combo.addItem("Hinglish (en-IN + hi-IN fallback)", VoiceLanguage.HINGLISH)
        self._lang_combo.addItem("Hindi (hi-IN • Devanagari)", VoiceLanguage.HINDI)
        self._lang_combo.addItem("English — India (en-IN)", VoiceLanguage.ENGLISH_IN)
        self._lang_combo.addItem("English — US (en-US)", VoiceLanguage.ENGLISH_US)
        self._lang_combo.currentIndexChanged.connect(self._on_voice_lang_changed)
        fg.addWidget(self._lang_combo, 0, 1)

        fg.addWidget(QLabel("STT Provider"), 1, 0)
        self._stt_combo = QComboBox()
        self._stt_combo.addItem("Google Web Speech (Online, no key)", STTProviderType.GOOGLE_WEB)
        self._stt_combo.addItem("Faster-Whisper Local (Not Installed)", STTProviderType.WHISPER_LOCAL)
        self._stt_combo.currentIndexChanged.connect(self._on_stt_changed)
        fg.addWidget(self._stt_combo, 1, 1)

        fg.addWidget(QLabel("TTS Provider"), 2, 0)
        self._tts_combo = QComboBox()
        self._tts_combo.addItem("Edge Neural TTS (Online, no key)", TTSProviderType.EDGE_NEURAL)
        self._tts_combo.addItem("Windows SAPI (100% Offline)", TTSProviderType.WINDOWS_SAPI)
        self._tts_combo.currentIndexChanged.connect(self._on_tts_changed)
        fg.addWidget(self._tts_combo, 2, 1)

        fg.addWidget(QLabel("Neural Voice"), 3, 0)
        self._voice_combo = QComboBox()
        for voice_id, label, _grp in CURATED_VOICES:
            self._voice_combo.addItem(label, voice_id)
        self._voice_combo.currentIndexChanged.connect(self._on_tts_voice_changed)
        fg.addWidget(self._voice_combo, 3, 1)

        self._confirm_chk = QCheckBox("Speak honest confirmation after transcribing (AI Brain offline)")
        self._confirm_chk.toggled.connect(
            lambda checked: None if self._updating else self._controller.update_voice(speak_confirmations=bool(checked))
        )
        fg.addWidget(self._confirm_chk, 4, 0, 1, 2)
        lang_panel.add_layout(fg)

        # Direct TTS tester
        test_row = QHBoxLayout()
        test_row.setSpacing(8)
        self._tts_test_input = QLineEdit("Hello, I am RYNIS. Your personal AI assistant is ready.")
        test_row.addWidget(self._tts_test_input, stretch=1)
        speak_btn = QPushButton("TEST VOICE")
        speak_btn.setProperty("accent", True)
        speak_btn.clicked.connect(
            lambda: self._controller.speak_test_phrase(self._tts_test_input.text())
        )
        test_row.addWidget(speak_btn)
        sapi_btn = QPushButton("Offline SAPI")
        sapi_btn.clicked.connect(
            lambda: self._controller.speak_test_phrase(
                self._tts_test_input.text(), force_provider=TTSProviderType.WINDOWS_SAPI
            )
        )
        test_row.addWidget(sapi_btn)
        stop_btn = QPushButton("Stop")
        stop_btn.clicked.connect(self._controller.stop_speaking)
        test_row.addWidget(stop_btn)
        lang_panel.add_layout(test_row)
        layout.addWidget(lang_panel)

        # Speaker output & Microphone hardware panel
        mic_panel = GlassPanel(
            title="Speaker Output & Microphone Devices",
            badge="HARDWARE",
            badge_color="#34D399",
        )
        spk_row = QHBoxLayout()
        spk_row.addWidget(QLabel("Speaker:"))
        self._spk_combo = QComboBox()
        self._spk_combo.currentIndexChanged.connect(self._on_speaker_device_changed)
        spk_row.addWidget(self._spk_combo, stretch=1)
        spk_ref_btn = QPushButton("Refresh")
        spk_ref_btn.clicked.connect(self._populate_speakers)
        spk_row.addWidget(spk_ref_btn)
        spk_test_btn = QPushButton("TEST VOICE")
        spk_test_btn.setProperty("accent", True)
        spk_test_btn.clicked.connect(self._controller.test_voice_output)
        spk_row.addWidget(spk_test_btn)
        mic_panel.add_layout(spk_row)

        dev_row = QHBoxLayout()
        dev_row.addWidget(QLabel("Mic:"))
        self._mic_combo = QComboBox()
        self._mic_combo.currentIndexChanged.connect(self._on_mic_device_changed)
        dev_row.addWidget(self._mic_combo, stretch=1)
        refresh_btn = QPushButton("Refresh")
        refresh_btn.clicked.connect(self._populate_microphones)
        dev_row.addWidget(refresh_btn)
        check_btn = QPushButton("Check Permission")
        check_btn.clicked.connect(self._check_mic_permission)
        dev_row.addWidget(check_btn)
        meter_btn = QPushButton("MIC TEST")
        meter_btn.setProperty("accent", True)
        meter_btn.clicked.connect(self._controller.test_microphone)
        dev_row.addWidget(meter_btn)
        mic_panel.add_layout(dev_row)

        self._mic_meter = QProgressBar()
        self._mic_meter.setRange(0, 100)
        self._mic_meter.setValue(0)
        self._mic_meter.setTextVisible(False)
        mic_panel.add_widget(self._mic_meter)

        self._mic_diag_lbl = QLabel("Click 'Check Permission' or 'Test Level' to inspect your microphone.")
        self._mic_diag_lbl.setWordWrap(True)
        self._mic_diag_lbl.setObjectName("MutedLabel")
        mic_panel.add_widget(self._mic_diag_lbl)

        vad_grid = QGridLayout()
        vad_grid.addWidget(QLabel("VAD Sensitivity Threshold"), 0, 0)
        vad_row = QHBoxLayout()
        self._vad_slider = QSlider(Qt.Orientation.Horizontal)
        self._vad_slider.setRange(5, 80)  # maps to 0.005..0.080
        self._vad_slider.valueChanged.connect(self._on_vad_changed)
        self._vad_lbl = QLabel("0.018")
        self._vad_lbl.setFixedWidth(44)
        vad_row.addWidget(self._vad_slider, stretch=1)
        vad_row.addWidget(self._vad_lbl)
        vad_grid.addLayout(vad_row, 0, 1)

        vad_grid.addWidget(QLabel("Silence Stop Delay"), 1, 0)
        sil_row = QHBoxLayout()
        self._sil_slider = QSlider(Qt.Orientation.Horizontal)
        self._sil_slider.setRange(4, 30)  # maps to 0.4s..3.0s
        self._sil_slider.valueChanged.connect(self._on_silence_changed)
        self._sil_lbl = QLabel("1.2s")
        self._sil_lbl.setFixedWidth(44)
        sil_row.addWidget(self._sil_slider, stretch=1)
        sil_row.addWidget(self._sil_lbl)
        vad_grid.addLayout(sil_row, 1, 1)
        mic_panel.add_layout(vad_grid)
        layout.addWidget(mic_panel)

        # Wake word panel
        wake_panel = GlassPanel(
            title='Wake Word — "Hey RYNIS"',
            badge="KEYWORD SPOTTER",
            badge_color="#A78BFA",
        )
        wake_note = QLabel(
            "Uses VAD-gated keyword spotting over STT (works with zero paid keys). "
            "A custom offline neural wake-word model can drop in later."
        )
        wake_note.setWordWrap(True)
        wake_note.setObjectName("MutedLabel")
        wake_panel.add_widget(wake_note)

        self._wake_chk = QCheckBox('Enable background "Hey RYNIS" wake-word listener')
        self._wake_chk.toggled.connect(
            lambda checked: None if self._updating else self._controller.update_voice(wake_word_enabled=bool(checked))
        )
        wake_panel.add_widget(self._wake_chk)

        wsens_row = QHBoxLayout()
        wsens_row.addWidget(QLabel("Wake Word Sensitivity:"))
        self._wake_sens_slider = QSlider(Qt.Orientation.Horizontal)
        self._wake_sens_slider.setRange(50, 98)  # maps to 0.50..0.98
        self._wake_sens_slider.valueChanged.connect(self._on_wake_sens_changed)
        self._wake_sens_lbl = QLabel("78%")
        self._wake_sens_lbl.setFixedWidth(44)
        wsens_row.addWidget(self._wake_sens_slider, stretch=1)
        wsens_row.addWidget(self._wake_sens_lbl)
        wake_panel.add_layout(wsens_row)

        phrase_row = QHBoxLayout()
        phrase_row.addWidget(QLabel("Wake Phrases:"))
        self._phrases_input = QLineEdit()
        self._phrases_input.setPlaceholderText("hey rynis, rynis, हे रायनिस")
        phrase_row.addWidget(self._phrases_input, stretch=1)
        save_phrases_btn = QPushButton("Save Phrases")
        save_phrases_btn.clicked.connect(self._save_wake_phrases)
        phrase_row.addWidget(save_phrases_btn)
        wake_panel.add_layout(phrase_row)
        layout.addWidget(wake_panel)

        layout.addStretch(1)
        self._populate_speakers()
        self._populate_microphones()
        self._controller.voiceLevelChanged.connect(lambda lvl: self._mic_meter.setValue(int(lvl * 100)))
        self._controller.voiceStatusChanged.connect(self._mic_diag_lbl.setText)
        self._controller.micAvailabilityChanged.connect(
            lambda avail, lbl: (
                self._populate_microphones(),
                self._mic_diag_lbl.setText(
                    f"Microphone ready: {lbl}"
                    if avail
                    else "Microphone not detected — No Microphone Mode active (speakers, TTS, typed chat & memory ready)."
                ),
            )
        )
        scroll.setWidget(page)
        return scroll

    def _populate_speakers(self) -> None:
        self._updating = True
        try:
            self._spk_combo.clear()
            self._spk_combo.addItem("System Default Speaker", None)
            for dev in self._controller.list_speakers():
                tag = " (Default)" if dev.is_default else ""
                self._spk_combo.addItem(f"{dev.description}{tag}", dev.device_id)
            idx = self._spk_combo.findData(self._controller.voice.output_device_id)
            self._spk_combo.setCurrentIndex(max(0, idx))
        finally:
            self._updating = False

    def _on_speaker_device_changed(self, idx: int) -> None:
        if self._updating or idx < 0:
            return
        dev_id = self._spk_combo.itemData(idx)
        self._controller.set_speaker_device(dev_id)

    def _populate_microphones(self) -> None:
        self._updating = True
        try:
            self._mic_combo.clear()
            self._mic_combo.addItem("System Default Microphone", None)
            for dev in self._controller.list_microphones():
                tag = " (Default)" if dev.is_default else ""
                self._mic_combo.addItem(f"{dev.name}{tag}", dev.index)
            idx = self._mic_combo.findData(self._controller.voice.input_device_index)
            self._mic_combo.setCurrentIndex(max(0, idx))
        finally:
            self._updating = False

    def _check_mic_permission(self) -> None:
        ok, msg = self._controller.check_microphone()
        prefix = "OK — " if ok else "ERROR — "
        self._mic_diag_lbl.setText(prefix + msg)

    def _sync_voice(self, voice: VoiceConfig) -> None:
        self._updating = True
        try:
            idx = self._lang_combo.findData(voice.language)
            if idx >= 0:
                self._lang_combo.setCurrentIndex(idx)
            s_idx = self._stt_combo.findData(voice.stt_provider)
            if s_idx >= 0:
                self._stt_combo.setCurrentIndex(s_idx)
            t_idx = self._tts_combo.findData(voice.tts_provider)
            if t_idx >= 0:
                self._tts_combo.setCurrentIndex(t_idx)
            v_idx = self._voice_combo.findData(voice.tts_voice)
            if v_idx >= 0:
                self._voice_combo.setCurrentIndex(v_idx)
            self._confirm_chk.setChecked(voice.speak_confirmations)
            self._vad_slider.setValue(int(round(voice.vad_threshold * 1000)))
            self._vad_lbl.setText(f"{voice.vad_threshold:.3f}")
            self._sil_slider.setValue(int(round(voice.silence_seconds * 10)))
            self._sil_lbl.setText(f"{voice.silence_seconds:.1f}s")
            self._wake_chk.setChecked(voice.wake_word_enabled)
            ws_pct = int(round(voice.wake_sensitivity * 100))
            self._wake_sens_slider.setValue(ws_pct)
            self._wake_sens_lbl.setText(f"{ws_pct}%")
            self._phrases_input.setText(", ".join(voice.wake_phrases))
        finally:
            self._updating = False

    def _on_voice_lang_changed(self, idx: int) -> None:
        if self._updating or idx < 0:
            return
        lang = self._lang_combo.itemData(idx)
        if isinstance(lang, VoiceLanguage):
            self._controller.update_voice(language=lang)

    def _on_stt_changed(self, idx: int) -> None:
        if self._updating or idx < 0:
            return
        prov = self._stt_combo.itemData(idx)
        if isinstance(prov, STTProviderType):
            self._controller.update_voice(stt_provider=prov)

    def _on_tts_changed(self, idx: int) -> None:
        if self._updating or idx < 0:
            return
        prov = self._tts_combo.itemData(idx)
        if isinstance(prov, TTSProviderType):
            self._controller.update_voice(tts_provider=prov)

    def _on_tts_voice_changed(self, idx: int) -> None:
        if self._updating or idx < 0:
            return
        vid = self._voice_combo.itemData(idx)
        if isinstance(vid, str):
            self._controller.update_voice(tts_voice=vid)

    def _on_mic_device_changed(self, idx: int) -> None:
        if self._updating or idx < 0:
            return
        dev_idx = self._mic_combo.itemData(idx)
        self._controller.update_voice(input_device_index=dev_idx)

    def _on_vad_changed(self, val: int) -> None:
        thresh = round(val / 1000.0, 3)
        self._vad_lbl.setText(f"{thresh:.3f}")
        if not self._updating:
            self._controller.update_voice(vad_threshold=thresh)

    def _on_silence_changed(self, val: int) -> None:
        secs = round(val / 10.0, 1)
        self._sil_lbl.setText(f"{secs:.1f}s")
        if not self._updating:
            self._controller.update_voice(silence_seconds=secs)

    def _on_wake_sens_changed(self, val: int) -> None:
        self._wake_sens_lbl.setText(f"{val}%")
        if not self._updating:
            self._controller.update_voice(wake_sensitivity=round(val / 100.0, 2))

    def _save_wake_phrases(self) -> None:
        raw = self._phrases_input.text()
        phrases = [p.strip() for p in raw.split(",") if p.strip()]
        if phrases:
            self._controller.update_voice(wake_phrases=phrases)
            self._mic_diag_lbl.setText(f"Saved {len(phrases)} wake phrase(s): {', '.join(phrases)}")

    # ------------------------------------------------------------------
    # Tab 3: Modules & System Diagnostics
    # ------------------------------------------------------------------
    def _build_system_tab(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(14)

        mod_panel = GlassPanel(
            title="Architecture Modules (10)",
            badge="MODULAR KERNEL",
            badge_color="#8B5CF6",
        )
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(8)
        for idx, mod in enumerate(self._controller.get_module_statuses()):
            card = QFrame()
            card.setObjectName("SubCard")
            cl = QHBoxLayout(card)
            cl.setContentsMargins(12, 8, 12, 8)
            txt = QVBoxLayout()
            txt.setSpacing(2)
            name = QLabel(f"{mod.order}. {mod.display_name}")
            name.setStyleSheet("font-weight: 700; font-size: 12px;")
            desc = QLabel(f"{mod.description} • {mod.milestone}")
            desc.setObjectName("MutedLabel")
            desc.setStyleSheet("font-size: 11px;")
            txt.addWidget(name)
            txt.addWidget(desc)
            cl.addLayout(txt, stretch=1)
            col = "#34D399" if mod.connected else "#7A8CA8"
            cl.addWidget(StatusBadge(mod.status_label.upper(), col))
            grid.addWidget(card, idx // 2, idx % 2)
        mod_panel.add_layout(grid)
        layout.addWidget(mod_panel)

        # Read-only secret presence check (NEVER displays key values!)
        sec_panel = GlassPanel(
            title="API Key Hygiene Check",
            badge="VALUES HIDDEN",
            badge_color="#34D399",
        )
        note = QLabel(
            "Displays only whether environment keys are set. Secret values are never loaded into the UI or logs."
        )
        note.setWordWrap(True)
        note.setObjectName("MutedLabel")
        sec_panel.add_widget(note)

        sg = QGridLayout()
        sg.setHorizontalSpacing(14)
        sg.setVerticalSpacing(6)
        for idx, (name, is_set) in enumerate(self._controller.get_secret_presence().items()):
            lbl = QLabel(name)
            lbl.setStyleSheet("font-family: Consolas, monospace; font-size: 11.5px; color: #CBD5E1;")
            sg.addWidget(lbl, idx, 0)
            sg.addWidget(
                StatusBadge("SET" if is_set else "NOT SET", "#34D399" if is_set else "#7A8CA8"),
                idx,
                1,
                Qt.AlignmentFlag.AlignRight,
            )
        sec_panel.add_layout(sg)

        cfg_lbl = QLabel(f"Persisted settings file: {self._controller.backend.settings_path}")
        cfg_lbl.setObjectName("MutedLabel")
        cfg_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        sec_panel.add_widget(cfg_lbl)

        layout.addWidget(sec_panel)
        layout.addStretch(1)
        scroll.setWidget(page)
        return scroll

    # ------------------------------------------------------------------
    # Tab 3: About
    # ------------------------------------------------------------------
    def _build_about_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(14, 14, 14, 14)

        panel = GlassPanel(
            title="RYNIS Desktop Operating Environment",
            badge="STEP 8",
            badge_color="#22E6F5",
        )
        text = QLabel(
            "<b>Version:</b> 0.8.0 (Autonomous AI Task Automation)<br><br>"
            "<b>Architecture:</b> Modular event-driven Python micro-kernel + PySide6 interface.<br>"
            "<b>Design Identity:</b> Obsidian &amp; Midnight Navy glassmorphism with Electric Cyan, "
            "Astral Violet, and Silver accents.<br><br>"
            "<b>Status Transparency:</b><br>"
            "• Desktop UI (4 modes), Voice Engine &amp; Voice Studio (Male/Female/Dual), No Microphone Mode, "
            "Universal TTS, Gemini AI Brain &amp; Web Research grounding, Opt-in Screen Vision, Guarded Windows PC Control, "
            "Local SQLite Long-term Memory, Local VAD Wake Word ('Hey RYNIS'), and Autonomous Task Automation "
            "(plan review/edit/approve, Pause/Resume, Emergency STOP &amp; recovery) are implemented."
        )
        text.setWordWrap(True)
        text.setStyleSheet("line-height: 1.5; color: #CBD5E1;")
        panel.add_widget(text)
        layout.addWidget(panel)
        layout.addStretch(1)
        return page

    # ------------------------------------------------------------------
    # Sync & Handlers
    # ------------------------------------------------------------------
    def _sync(self, appearance: AppearanceConfig) -> None:
        self._updating = True
        try:
            for mode, card in self._cards.items():
                card.set_state(
                    active=(mode == appearance.mode),
                    accent=appearance.accent_color,
                    secondary=appearance.secondary_accent,
                )

            bg_idx = self._bg_combo.findData(appearance.background_style)
            if bg_idx >= 0:
                self._bg_combo.setCurrentIndex(bg_idx)

            anim_idx = self._anim_combo.findData(appearance.animation_intensity)
            if anim_idx >= 0:
                self._anim_combo.setCurrentIndex(anim_idx)

            pct = int(round(appearance.glass_opacity * 100))
            self._glass_slider.setValue(pct)
            self._glass_val.setText(f"{pct}%")
            self._grid_chk.setChecked(appearance.show_grid_overlay)
        finally:
            self._updating = False

    def _pick_custom_accent(self) -> None:
        color = QColorDialog.getColor(
            QColor(self._controller.appearance.accent_color),
            self,
            "Choose RYNIS Accent Color",
        )
        if color.isValid():
            self._controller.update_appearance(accent_color=color.name().upper())

    def _on_bg_changed(self, idx: int) -> None:
        if self._updating or idx < 0:
            return
        style = self._bg_combo.itemData(idx)
        if isinstance(style, BackgroundStyle):
            self._controller.set_background_style(style)

    def _on_anim_changed(self, idx: int) -> None:
        if self._updating or idx < 0:
            return
        intensity = self._anim_combo.itemData(idx)
        if isinstance(intensity, AnimationIntensity):
            self._controller.set_animation_intensity(intensity)

    def _on_glass_changed(self, value: int) -> None:
        self._glass_val.setText(f"{value}%")
        if self._updating:
            return
        self._controller.update_appearance(glass_opacity=round(value / 100.0, 2))

    def _on_grid_toggled(self, checked: bool) -> None:
        if self._updating:
            return
        self._controller.update_appearance(show_grid_overlay=bool(checked))
