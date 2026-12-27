"""Dedicated RYNIS Voice Studio page — Male, Female & Dual Voice Mode."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from rynis.core.models import (
    TTSProviderType,
    VoiceConfig,
    VoiceLanguage,
    VoiceMode,
    VoiceRole,
)
from rynis.modules.desktop_ui.controllers.app_controller import AppController
from rynis.modules.desktop_ui.widgets.glass_panel import GlassPanel, StatusBadge
from rynis.modules.voice_engine.engine import TEST_VOICE_PHRASE
from rynis.modules.voice_engine.profiles import FEMALE_PROFILES, MALE_PROFILES

_VOICE_MODE_CARDS: tuple[tuple[VoiceMode, str, str, str], ...] = (
    (
        VoiceMode.MALE,
        "MALE VOICE",
        "#38BDF8",
        "Single dedicated male voice for all spoken responses, alerts, and confirmations.",
    ),
    (
        VoiceMode.FEMALE,
        "FEMALE VOICE",
        "#A78BFA",
        "Single dedicated female voice for all spoken responses, greetings, and assistance.",
    ),
    (
        VoiceMode.DUAL,
        "BOTH VOICES (DUAL)",
        "#2DD4BF",
        "Intelligent two-voice switching by response role. Serialized playback — never overlaps.",
    ),
)


class _VoiceModeCard(QFrame):
    def __init__(
        self,
        mode: VoiceMode,
        title: str,
        color: str,
        desc: str,
        on_select,
        on_preview,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.mode = mode
        self._color = color
        self._active = False
        self.setObjectName("GlassPanel")
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)

        hdr = QHBoxLayout()
        t_lbl = QLabel(title)
        t_lbl.setStyleSheet("font-size: 12.5px; font-weight: 700; letter-spacing: 1.2px;")
        hdr.addWidget(t_lbl, stretch=1)
        self._badge = StatusBadge("INACTIVE", "#7A8CA8")
        hdr.addWidget(self._badge)
        layout.addLayout(hdr)

        d_lbl = QLabel(desc)
        d_lbl.setWordWrap(True)
        d_lbl.setObjectName("MutedLabel")
        layout.addWidget(d_lbl, stretch=1)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)
        self._select_btn = QPushButton("Select")
        self._select_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._select_btn.clicked.connect(lambda: on_select(mode))
        btn_row.addWidget(self._select_btn, stretch=1)

        preview_btn = QPushButton("Preview")
        preview_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        preview_btn.clicked.connect(lambda: on_preview(mode))
        btn_row.addWidget(preview_btn)
        layout.addLayout(btn_row)

    def set_active(self, active: bool) -> None:
        self._active = active
        self.setObjectName("GlassPanelAccent" if active else "GlassPanel")
        if active:
            self._badge.setText("ACTIVE")
            self._badge.set_color(self._color)
            self._select_btn.setText("Active")
            self._select_btn.setProperty("accent", True)
        else:
            self._badge.setText("SELECT")
            self._badge.set_color("#7A8CA8")
            self._select_btn.setText("Activate")
            self._select_btn.setProperty("accent", False)
        qc = QColor(self._color)
        if active:
            self.setStyleSheet(
                f"QFrame#GlassPanelAccent {{ border: 1px solid rgba({qc.red()}, {qc.green()}, {qc.blue()}, 0.72); }}"
            )
        else:
            self.setStyleSheet("")
        self.style().unpolish(self)
        self.style().polish(self)
        self._select_btn.style().unpolish(self._select_btn)
        self._select_btn.style().polish(self._select_btn)


class VoiceStudioView(QWidget):
    """Dedicated Voice Studio settings page for Male, Female & Dual Voice Mode."""

    def __init__(self, controller: AppController, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._controller = controller
        self._updating = False
        self._mode_cards: dict[VoiceMode, _VoiceModeCard] = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)

        # Header
        hdr = QHBoxLayout()
        tbox = QVBoxLayout()
        tbox.setSpacing(2)
        title = QLabel("VOICE STUDIO")
        title.setStyleSheet("font-size: 18px; font-weight: 700; letter-spacing: 2px;")
        sub = QLabel(
            "Configure Male, Female, and Dual Voice Mode with instant switching, real previews, "
            "speed/pitch/volume tuning, and spoken commands."
        )
        sub.setObjectName("MutedLabel")
        sub.setWordWrap(True)
        tbox.addWidget(title)
        tbox.addWidget(sub)
        hdr.addLayout(tbox, stretch=1)

        self._mic_mode_badge = StatusBadge("NO MIC", "#FBBF24")
        hdr.addWidget(self._mic_mode_badge)

        self._active_speaker_badge = StatusBadge("STANDBY", "#7A8CA8")
        hdr.addWidget(self._active_speaker_badge)

        reset_btn = QPushButton("Restore Default Voice")
        reset_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        reset_btn.clicked.connect(self._controller.restore_default_voice)
        hdr.addWidget(reset_btn)
        root.addLayout(hdr)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        page = QWidget()
        body = QVBoxLayout(page)
        body.setContentsMargins(4, 4, 8, 8)
        body.setSpacing(14)

        # 1. Three interactive Voice Mode cards
        mode_panel = GlassPanel(
            title="Voice Output Mode",
            badge="INSTANT SWITCH • NO RESTART",
            badge_color="#22E6F5",
        )
        card_row = QHBoxLayout()
        card_row.setSpacing(12)
        for mode, label, color, desc in _VOICE_MODE_CARDS:
            card = _VoiceModeCard(
                mode=mode,
                title=label,
                color=color,
                desc=desc,
                on_select=self._controller.set_voice_mode,
                on_preview=self._preview_mode,
            )
            self._mode_cards[mode] = card
            card_row.addWidget(card, stretch=1)
        mode_panel.add_layout(card_row)
        body.addWidget(mode_panel)

        # 2. Male & Female Voice Profiles side by side
        profiles_row = QHBoxLayout()
        profiles_row.setSpacing(12)

        male_panel = GlassPanel(title="Male Voice Profile", badge="MALE", badge_color="#38BDF8")
        self._male_combo = QComboBox()
        for prof in MALE_PROFILES:
            self._male_combo.addItem(prof.display_label, prof.voice_id)
        self._male_combo.currentIndexChanged.connect(
            lambda idx: None
            if self._updating or idx < 0
            else self._controller.update_voice(male_voice=self._male_combo.itemData(idx))
        )
        male_panel.add_widget(self._male_combo)
        m_btns = QHBoxLayout()
        m_prev = QPushButton("Preview Male")
        m_prev.setProperty("accent", True)
        m_prev.clicked.connect(lambda: self._controller.preview_voice("male"))
        m_use = QPushButton("Use Male Mode")
        m_use.clicked.connect(lambda: self._controller.set_voice_mode(VoiceMode.MALE))
        m_btns.addWidget(m_prev, stretch=1)
        m_btns.addWidget(m_use)
        male_panel.add_layout(m_btns)
        profiles_row.addWidget(male_panel, stretch=1)

        female_panel = GlassPanel(title="Female Voice Profile", badge="FEMALE", badge_color="#A78BFA")
        self._female_combo = QComboBox()
        for prof in FEMALE_PROFILES:
            self._female_combo.addItem(prof.display_label, prof.voice_id)
        self._female_combo.currentIndexChanged.connect(
            lambda idx: None
            if self._updating or idx < 0
            else self._controller.update_voice(female_voice=self._female_combo.itemData(idx))
        )
        female_panel.add_widget(self._female_combo)
        f_btns = QHBoxLayout()
        f_prev = QPushButton("Preview Female")
        f_prev.setProperty("accent", True)
        f_prev.clicked.connect(lambda: self._controller.preview_voice("female"))
        f_use = QPushButton("Use Female Mode")
        f_use.clicked.connect(lambda: self._controller.set_voice_mode(VoiceMode.FEMALE))
        f_btns.addWidget(f_prev, stretch=1)
        f_btns.addWidget(f_use)
        female_panel.add_layout(f_btns)
        profiles_row.addWidget(female_panel, stretch=1)
        body.addLayout(profiles_row)

        # 3. Dual Voice Routing panel
        dual_panel = GlassPanel(
            title="Dual Voice Intelligent Routing",
            badge="SEQUENTIAL • ZERO OVERLAP",
            badge_color="#2DD4BF",
        )
        dual_grid = QGridLayout()
        dual_grid.setHorizontalSpacing(14)
        dual_grid.setVerticalSpacing(6)
        dual_grid.addWidget(QLabel("System / Alerts / Technical Responses:"), 0, 0)
        self._dual_sys_badge = StatusBadge("MALE", "#38BDF8")
        dual_grid.addWidget(self._dual_sys_badge, 0, 1)
        dual_grid.addWidget(QLabel("Conversational / Greetings / Confirmations:"), 1, 0)
        self._dual_conv_badge = StatusBadge("FEMALE", "#A78BFA")
        dual_grid.addWidget(self._dual_conv_badge, 1, 1)
        dual_panel.add_layout(dual_grid)

        dual_btns = QHBoxLayout()
        swap_btn = QPushButton("Swap Dual Roles")
        swap_btn.clicked.connect(self._controller.swap_dual_voice_roles)
        dual_btns.addWidget(swap_btn)
        dual_prev_btn = QPushButton("Preview Dual Dialogue")
        dual_prev_btn.setProperty("accent", True)
        dual_prev_btn.clicked.connect(self._controller.preview_dual_mode)
        dual_btns.addWidget(dual_prev_btn)
        stop_btn = QPushButton("Stop Speaking")
        stop_btn.clicked.connect(self._controller.stop_speaking)
        dual_btns.addWidget(stop_btn)
        dual_btns.addStretch(1)
        dual_panel.add_layout(dual_btns)

        cmd_hint = QLabel(
            'Spoken commands: "male voice", "female voice", "both voices" / "dual mode", '
            '"swap voices"  |  Hinglish/Hindi: "ladke ki aawaz", "ladki ki aawaz", "dono aawaz".'
        )
        cmd_hint.setWordWrap(True)
        cmd_hint.setObjectName("MutedLabel")
        dual_panel.add_widget(cmd_hint)
        body.addWidget(dual_panel)

        # 4. Speed, Pitch, Volume & Language tuning
        tune_panel = GlassPanel(
            title="Voice Tuning & Language",
            badge="AUTO-SAVED",
            badge_color="#34D399",
        )
        tg = QGridLayout()
        tg.setHorizontalSpacing(16)
        tg.setVerticalSpacing(10)

        tg.addWidget(QLabel("Language Profile"), 0, 0)
        self._lang_combo = QComboBox()
        self._lang_combo.addItem("Hinglish (en-IN + hi-IN fallback)", VoiceLanguage.HINGLISH)
        self._lang_combo.addItem("Hindi (hi-IN • Devanagari)", VoiceLanguage.HINDI)
        self._lang_combo.addItem("English — India (en-IN)", VoiceLanguage.ENGLISH_IN)
        self._lang_combo.addItem("English — US (en-US)", VoiceLanguage.ENGLISH_US)
        self._lang_combo.currentIndexChanged.connect(
            lambda idx: None
            if self._updating or idx < 0
            else self._controller.update_voice(language=self._lang_combo.itemData(idx))
        )
        tg.addWidget(self._lang_combo, 0, 1)

        tg.addWidget(QLabel("Speaking Speed"), 1, 0)
        s_row = QHBoxLayout()
        self._speed_slider = QSlider(Qt.Orientation.Horizontal)
        self._speed_slider.setRange(-50, 50)
        self._speed_slider.valueChanged.connect(self._on_speed_changed)
        self._speed_lbl = QLabel("+0%")
        self._speed_lbl.setFixedWidth(48)
        s_row.addWidget(self._speed_slider, stretch=1)
        s_row.addWidget(self._speed_lbl)
        tg.addLayout(s_row, 1, 1)

        tg.addWidget(QLabel("Voice Pitch (Neural)"), 2, 0)
        p_row = QHBoxLayout()
        self._pitch_slider = QSlider(Qt.Orientation.Horizontal)
        self._pitch_slider.setRange(-20, 20)
        self._pitch_slider.valueChanged.connect(self._on_pitch_changed)
        self._pitch_lbl = QLabel("+0 Hz")
        self._pitch_lbl.setFixedWidth(48)
        p_row.addWidget(self._pitch_slider, stretch=1)
        p_row.addWidget(self._pitch_lbl)
        tg.addLayout(p_row, 2, 1)

        tg.addWidget(QLabel("Output Volume"), 3, 0)
        v_row = QHBoxLayout()
        self._vol_slider = QSlider(Qt.Orientation.Horizontal)
        self._vol_slider.setRange(0, 100)
        self._vol_slider.valueChanged.connect(self._on_volume_changed)
        self._vol_lbl = QLabel("95%")
        self._vol_lbl.setFixedWidth(48)
        v_row.addWidget(self._vol_slider, stretch=1)
        v_row.addWidget(self._vol_lbl)
        tg.addLayout(v_row, 3, 1)

        tg.addWidget(QLabel("TTS Engine"), 4, 0)
        self._provider_combo = QComboBox()
        self._provider_combo.addItem("Edge Neural TTS (Online, no key — Hindi/Hinglish/EN)", TTSProviderType.EDGE_NEURAL)
        self._provider_combo.addItem("Windows SAPI (100% Offline local voices)", TTSProviderType.WINDOWS_SAPI)
        self._provider_combo.currentIndexChanged.connect(
            lambda idx: None
            if self._updating or idx < 0
            else self._controller.update_voice(tts_provider=self._provider_combo.itemData(idx))
        )
        tg.addWidget(self._provider_combo, 4, 1)
        # Auto-Speak & formatting sanitizer options
        self._auto_speak_chk = QCheckBox(
            "Auto-Speak all AI responses aloud (typed & voice messages)"
        )
        self._auto_speak_chk.toggled.connect(
            lambda c: None if self._updating else self._controller.update_voice(auto_speak=bool(c))
        )
        tg.addWidget(self._auto_speak_chk, 5, 0, 1, 2)

        self._skip_code_chk = QCheckBox(
            "Skip code blocks & markdown formatting when speaking (keep visible in chat)"
        )
        self._skip_code_chk.toggled.connect(
            lambda c: None if self._updating else self._controller.update_voice(skip_code_in_speech=bool(c))
        )
        tg.addWidget(self._skip_code_chk, 6, 0, 1, 2)
        tune_panel.add_layout(tg)

        # Custom speech test & real Play / Pause / Resume / Stop bar
        custom_row = QHBoxLayout()
        self._custom_input = QLineEdit(TEST_VOICE_PHRASE)
        custom_row.addWidget(self._custom_input, stretch=1)
        test_conv_btn = QPushButton("Play / Test")
        test_conv_btn.setProperty("accent", True)
        test_conv_btn.clicked.connect(
            lambda: self._controller.speak_test_phrase(
                self._custom_input.text(), role=VoiceRole.CONVERSATIONAL
            )
        )
        custom_row.addWidget(test_conv_btn)
        pause_btn = QPushButton("Pause / Resume")
        pause_btn.clicked.connect(self._controller.toggle_pause_resume)
        custom_row.addWidget(pause_btn)
        stop_all_btn = QPushButton("Stop")
        stop_all_btn.clicked.connect(self._controller.stop_speaking)
        custom_row.addWidget(stop_all_btn)
        test_sys_btn = QPushButton("Test as System")
        test_sys_btn.clicked.connect(
            lambda: self._controller.speak_test_phrase(
                self._custom_input.text(), role=VoiceRole.SYSTEM
            )
        )
        custom_row.addWidget(test_sys_btn)
        tune_panel.add_layout(custom_row)
        body.addWidget(tune_panel)

        # 5. Detected local Windows SAPI voices & transparent requirements
        inv_panel = GlassPanel(
            title="Installed Windows Offline Voices",
            badge="SYSTEM DETECTED",
            badge_color="#38BDF8",
        )
        detected = controller.get_installed_sapi_voices()
        if detected:
            grid = QGridLayout()
            grid.setHorizontalSpacing(10)
            grid.setVerticalSpacing(6)
            for idx, v in enumerate(detected):
                row_card = QFrame()
                row_card.setObjectName("SubCard")
                rl = QHBoxLayout(row_card)
                rl.setContentsMargins(10, 6, 10, 6)
                lbl = QLabel(v.name)
                lbl.setStyleSheet("font-weight: 600; font-size: 11.5px;")
                rl.addWidget(lbl, stretch=1)
                g_color = "#38BDF8" if v.gender == "male" else "#A78BFA" if v.gender == "female" else "#7A8CA8"
                rl.addWidget(StatusBadge(v.gender.upper(), g_color))
                grid.addWidget(row_card, idx // 2, idx % 2)
            inv_panel.add_layout(grid)
        else:
            inv_panel.add_widget(QLabel("No offline Windows SAPI voices detected."))

        req_note = QLabel(
            "Note: No API key is needed for Edge Neural TTS (online) or Windows SAPI (offline). "
            "For offline Hindi speech without internet, install the Hindi Speech Pack in "
            "Windows Settings > Time & language > Speech."
        )
        req_note.setWordWrap(True)
        req_note.setObjectName("MutedLabel")
        inv_panel.add_widget(req_note)
        body.addWidget(inv_panel)

        body.addStretch(1)
        scroll.setWidget(page)
        root.addWidget(scroll, stretch=1)

        self._sync(controller.voice)
        self._sync_mic_badge(controller.mic_available, controller.mic_label)
        controller.voiceConfigChanged.connect(self._sync)
        controller.activeSpeakerChanged.connect(self._on_active_speaker)
        controller.micAvailabilityChanged.connect(self._sync_mic_badge)

    def _sync_mic_badge(self, available: bool, label: str) -> None:
        if available:
            self._mic_mode_badge.setText("MIC READY")
            self._mic_mode_badge.set_color("#34D399")
            self._mic_mode_badge.setToolTip(f"Microphone connected: {label}")
        else:
            self._mic_mode_badge.setText("MIC NOT DETECTED")
            self._mic_mode_badge.set_color("#FBBF24")
            self._mic_mode_badge.setToolTip(
                "Microphone not detected — speakers & Text-to-Speech remain fully active."
            )

    def _preview_mode(self, mode: VoiceMode) -> None:
        if mode == VoiceMode.MALE:
            self._controller.preview_voice("male")
        elif mode == VoiceMode.FEMALE:
            self._controller.preview_voice("female")
        else:
            self._controller.preview_dual_mode()

    def _on_active_speaker(self, gender: str, label: str, role: str) -> None:
        if not label:
            self._active_speaker_badge.setText("STANDBY")
            self._active_speaker_badge.set_color("#7A8CA8")
            return
        color = "#38BDF8" if gender == "male" else "#A78BFA"
        self._active_speaker_badge.setText(f"{label} ({role.upper()})")
        self._active_speaker_badge.set_color(color)

    def _sync(self, v: VoiceConfig) -> None:
        self._updating = True
        try:
            for mode, card in self._mode_cards.items():
                card.set_active(mode == v.voice_mode)

            m_idx = self._male_combo.findData(v.male_voice)
            if m_idx >= 0:
                self._male_combo.setCurrentIndex(m_idx)
            f_idx = self._female_combo.findData(v.female_voice)
            if f_idx >= 0:
                self._female_combo.setCurrentIndex(f_idx)

            l_idx = self._lang_combo.findData(v.language)
            if l_idx >= 0:
                self._lang_combo.setCurrentIndex(l_idx)
            p_idx = self._provider_combo.findData(v.tts_provider)
            if p_idx >= 0:
                self._provider_combo.setCurrentIndex(p_idx)

            self._speed_slider.setValue(v.speech_speed)
            self._speed_lbl.setText(f"{v.speech_speed:+d}%")
            self._pitch_slider.setValue(v.speech_pitch)
            self._pitch_lbl.setText(f"{v.speech_pitch:+d} Hz")
            self._vol_slider.setValue(v.speech_volume)
            self._vol_lbl.setText(f"{v.speech_volume}%")
            self._auto_speak_chk.setChecked(v.auto_speak)
            self._skip_code_chk.setChecked(v.skip_code_in_speech)

            sys_g = v.dual_system_gender.upper()
            conv_g = v.dual_conversational_gender.upper()
            self._dual_sys_badge.setText(sys_g)
            self._dual_sys_badge.set_color("#38BDF8" if sys_g == "MALE" else "#A78BFA")
            self._dual_conv_badge.setText(conv_g)
            self._dual_conv_badge.set_color("#A78BFA" if conv_g == "FEMALE" else "#38BDF8")
        finally:
            self._updating = False

    def _on_speed_changed(self, val: int) -> None:
        self._speed_lbl.setText(f"{val:+d}%")
        if not self._updating:
            self._controller.update_voice(speech_speed=val)

    def _on_pitch_changed(self, val: int) -> None:
        self._pitch_lbl.setText(f"{val:+d} Hz")
        if not self._updating:
            self._controller.update_voice(speech_pitch=val)

    def _on_volume_changed(self, val: int) -> None:
        self._vol_lbl.setText(f"{val}%")
        if not self._updating:
            self._controller.update_voice(speech_volume=val)
