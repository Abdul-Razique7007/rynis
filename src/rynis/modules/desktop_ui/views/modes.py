"""Four completely distinct switchable RYNIS interface modes.

Every mode binds to the exact same `AppController` and `RynisBackend` instance:
1. NeuralModeView    — Hero neural lattice core + floating telemetry panels.
2. OrbModeView       — Voice-first holographic sphere + minimal controls.
3. CommandCenterView — Tactical multi-panel workstation dashboard.
4. MinimalModeView   — Compact, clean lightweight companion interface.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from rynis.core.models import CoreState, VoiceMode
from rynis.modules.desktop_ui.controllers.app_controller import AppController
from rynis.modules.desktop_ui.theme import STATE_META, make_icon
from rynis.modules.desktop_ui.views.panels import (
    ChatPanel,
    LauncherPanel,
    MemoryActivityPanel,
    ScreenVisionPanel,
    SecurityPanel,
    StatePreviewStrip,
    SystemStatusPanel,
    TaskPanel,
    VoicePanel,
)
from rynis.modules.desktop_ui.widgets.agent_hud_panel import LiveAgentHUDPanel
from rynis.modules.desktop_ui.widgets.ai_core_widget import RynisCoreWidget
from rynis.modules.desktop_ui.widgets.glass_panel import GlassPanel, StatusBadge
from rynis.modules.desktop_ui.widgets.waveform_widget import WaveformWidget


def _cycle_voice_mode(controller: AppController) -> None:
    order = (VoiceMode.MALE, VoiceMode.FEMALE, VoiceMode.DUAL)
    cur = controller.voice.voice_mode
    nxt = order[(order.index(cur) + 1) % len(order)]
    controller.set_voice_mode(nxt)


def _bind_core(core: RynisCoreWidget, controller: AppController) -> None:
    core.set_colors(controller.appearance.accent_color, controller.appearance.secondary_accent)
    core.set_animation_intensity(controller.appearance.animation_intensity)
    core.set_state(controller.core_state)
    core.set_kill_switch(controller.kill_switch_active)

    controller.appearanceChanged.connect(
        lambda a: (
            core.set_colors(a.accent_color, a.secondary_accent),
            core.set_animation_intensity(a.animation_intensity),
        )
    )
    controller.coreStateChanged.connect(lambda s, _r: core.set_state(s))
    controller.killSwitchChanged.connect(core.set_kill_switch)
    controller.voiceLevelChanged.connect(core.set_audio_level)


class NeuralModeView(QWidget):
    """MODE 1: Hero animated neural brain/core flanked by floating panels."""

    openSecurityRequested = Signal()

    def __init__(self, controller: AppController, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._controller = controller

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(12)

        top_row = QHBoxLayout()
        top_row.setSpacing(14)

        # Left floating column
        left_col = QVBoxLayout()
        left_col.setSpacing(12)
        left_col.addWidget(VoicePanel(controller, bar_count=24))
        left_col.addWidget(SystemStatusPanel(controller, show_charts=True))
        left_col.addStretch(1)
        left_wrap = QWidget()
        left_wrap.setLayout(left_col)
        left_wrap.setMinimumWidth(275)
        left_wrap.setMaximumWidth(335)
        top_row.addWidget(left_wrap)

        # Center hero neural lattice core
        center_panel = GlassPanel(padding=16)
        center_layout = center_panel.root_layout
        center_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._state_badge = StatusBadge("IDLE", "#22E6F5")
        center_hdr = QHBoxLayout()
        mode_tag = QLabel("NEURAL INTELLIGENCE CORE")
        mode_tag.setObjectName("SectionTitle")
        center_hdr.addWidget(mode_tag)
        center_hdr.addStretch(1)
        center_hdr.addWidget(self._state_badge)
        center_layout.addLayout(center_hdr)

        self.core = RynisCoreWidget(variant="neural")
        _bind_core(self.core, controller)
        center_layout.addWidget(self.core, stretch=1)

        self._state_caption = QLabel(STATE_META[controller.core_state][2])
        self._state_caption.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._state_caption.setObjectName("MutedLabel")
        center_layout.addWidget(self._state_caption)

        preview_row = QHBoxLayout()
        preview_row.addStretch(1)
        preview_row.addWidget(StatePreviewStrip(controller))
        preview_row.addStretch(1)
        center_layout.addLayout(preview_row)

        top_row.addWidget(center_panel, stretch=1)

        # Right floating column
        right_col = QVBoxLayout()
        right_col.setSpacing(12)
        right_col.addWidget(TaskPanel(controller), stretch=1)
        right_col.addWidget(LauncherPanel(controller, columns=2))
        right_wrap = QWidget()
        right_wrap.setLayout(right_col)
        right_wrap.setMinimumWidth(275)
        right_wrap.setMaximumWidth(335)
        top_row.addWidget(right_wrap)

        root.addLayout(top_row, stretch=3)

        # Bottom docked conversation console
        chat = ChatPanel(controller, compact=False)
        chat.setMinimumHeight(200)
        chat.setMaximumHeight(245)
        root.addWidget(chat, stretch=1)

        controller.coreStateChanged.connect(self._sync_state_labels)
        self._sync_state_labels(controller.core_state, "")

    def _sync_state_labels(self, state: CoreState, _reason: str) -> None:
        label, color, desc = STATE_META[state]
        self._state_badge.setText(label)
        self._state_badge.set_color(color)
        self._state_caption.setText(desc)


class OrbModeView(QWidget):
    """MODE 2: Minimal voice-first sanctuary dominated by holographic energy sphere."""

    def __init__(self, controller: AppController, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._controller = controller

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 18, 24, 20)
        root.setSpacing(12)

        # Minimal floating header
        hdr = QHBoxLayout()
        tag = QLabel("RYNIS • VOICE SANCTUARY")
        tag.setObjectName("SectionTitle")
        hdr.addWidget(tag)
        hdr.addStretch(1)
        self._status = StatusBadge("VOICE READY", "#34D399")
        hdr.addWidget(self._status)
        root.addLayout(hdr)

        # Center holographic sphere
        self.core = RynisCoreWidget(variant="orb")
        _bind_core(self.core, controller)
        root.addWidget(self.core, stretch=1)

        # Floating audio-reactive waveform ribbon
        wave_wrap = QHBoxLayout()
        wave_wrap.addStretch(1)
        self.waveform = WaveformWidget(bar_count=44)
        self.waveform.setMinimumWidth(280)
        self.waveform.setMaximumWidth(640)
        self.waveform.set_colors(
            controller.appearance.accent_color,
            controller.appearance.secondary_accent,
        )
        self.waveform.set_state(controller.core_state)
        self.waveform.set_animation_intensity(controller.appearance.animation_intensity)
        wave_wrap.addWidget(self.waveform, stretch=2)
        wave_wrap.addStretch(1)
        root.addLayout(wave_wrap)

        self._caption = QLabel(STATE_META[controller.core_state][2])
        self._caption.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._caption.setObjectName("MutedLabel")
        root.addWidget(self._caption)

        # Minimal voice-first action dock
        dock_wrap = QHBoxLayout()
        dock_wrap.addStretch(1)

        dock = GlassPanel(padding=10)
        dock_row = QHBoxLayout()
        dock_row.setSpacing(8)

        self._mic_btn = QPushButton("Listen")
        self._mic_btn.setIcon(make_icon("mic", controller.appearance.accent_color, 18))
        self._mic_btn.setProperty("accent", True)
        self._mic_btn.setMinimumHeight(40)
        self._mic_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._mic_btn.clicked.connect(controller.request_microphone)
        dock_row.addWidget(self._mic_btn)

        self._conv_btn = QPushButton("Conv Mode")
        self._conv_btn.setMinimumHeight(40)
        self._conv_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._conv_btn.clicked.connect(controller.toggle_conversation_mode)
        dock_row.addWidget(self._conv_btn)

        self._mute_btn = QPushButton("Mute")
        self._mute_btn.setMinimumHeight(40)
        self._mute_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._mute_btn.clicked.connect(controller.toggle_mute)
        dock_row.addWidget(self._mute_btn)

        self._stop_btn = QPushButton("Stop")
        self._stop_btn.setMinimumHeight(40)
        self._stop_btn.setToolTip("Interrupt / Stop speaking immediately")
        self._stop_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._stop_btn.clicked.connect(controller.stop_speaking)
        dock_row.addWidget(self._stop_btn)

        self._test_btn = QPushButton("Test Voice")
        self._test_btn.setMinimumHeight(40)
        self._test_btn.setToolTip('Speaks: "Hello, I am RYNIS. Your personal AI assistant is ready."')
        self._test_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._test_btn.clicked.connect(controller.test_voice_output)
        dock_row.addWidget(self._test_btn)

        self._vmode_btn = QPushButton("Voice: F")
        self._vmode_btn.setMinimumHeight(40)
        self._vmode_btn.setToolTip("Click to cycle Male -> Female -> Dual Voice Mode")
        self._vmode_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._vmode_btn.clicked.connect(lambda: _cycle_voice_mode(controller))
        dock_row.addWidget(self._vmode_btn)

        self._chat_toggle = QPushButton("Chat")
        self._chat_toggle.setMinimumHeight(40)
        self._chat_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self._chat_toggle.setCheckable(True)
        self._chat_toggle.toggled.connect(self._toggle_chat)
        dock_row.addWidget(self._chat_toggle)

        dock.add_layout(dock_row)
        dock_wrap.addWidget(dock)
        dock_wrap.addStretch(1)
        root.addLayout(dock_wrap)

        # Optional collapsible chat drawer (shared history!)
        self._chat_drawer = ChatPanel(controller, compact=True)
        self._chat_drawer.setMaximumHeight(220)
        self._chat_drawer.setVisible(False)
        root.addWidget(self._chat_drawer)

        controller.coreStateChanged.connect(self._on_state)
        controller.voiceLevelChanged.connect(self.waveform.set_live_level)
        controller.voiceStatusChanged.connect(self._caption.setText)
        controller.voiceListeningChanged.connect(lambda _l: self._sync_voice_ui())
        controller.voiceSpeakingChanged.connect(lambda _s: self._sync_voice_ui())
        controller.voiceMuteChanged.connect(lambda _m: self._sync_voice_ui())
        controller.voiceConversationChanged.connect(lambda _c: self._sync_voice_ui())
        controller.voiceConfigChanged.connect(lambda _v: self._sync_voice_ui())
        controller.micAvailabilityChanged.connect(lambda _a, _l: self._sync_voice_ui())
        controller.killSwitchChanged.connect(self.waveform.set_kill_switch)
        controller.appearanceChanged.connect(self._on_appearance)
        self._sync_voice_ui()

    def _sync_voice_ui(self) -> None:
        c = self._controller
        mic_ok = c.mic_available
        self._mic_btn.setEnabled(mic_ok and not c.kill_switch_active)
        self._mic_btn.setText("No Mic" if not mic_ok else ("Stop Mic" if c.is_listening else "Listen"))
        self._mute_btn.setEnabled(mic_ok)
        self._mute_btn.setText("Unmute" if c.voice.muted else "Mute")
        self._conv_btn.setEnabled(mic_ok and not c.kill_switch_active)
        self._conv_btn.setText("End Conv" if c.is_conversation_active else "Conv Mode")
        self._conv_btn.setProperty("accent", c.is_conversation_active and mic_ok)
        self._stop_btn.setEnabled(c.is_speaking)
        self._vmode_btn.setText(f"Voice: {c.voice.voice_mode.value.title()}")
        self._conv_btn.style().unpolish(self._conv_btn)
        self._conv_btn.style().polish(self._conv_btn)
        if c.is_speaking:
            self._status.setText("SPEAKING")
            self._status.set_color("#5EEAD4")
        elif not mic_ok:
            self._status.setText("MIC NOT DETECTED")
            self._status.set_color("#FBBF24")
        elif c.voice.muted:
            self._status.setText("MIC MUTED")
            self._status.set_color("#FB7185")
        elif c.is_listening:
            self._status.setText("LISTENING")
            self._status.set_color("#38BDF8")
        elif c.is_conversation_active:
            self._status.setText("CONVERSATION ON")
            self._status.set_color("#34D399")
        else:
            self._status.setText(f"VOICE READY ({c.voice.language.value.upper()})")
            self._status.set_color("#34D399")

    def _toggle_chat(self, visible: bool) -> None:
        self._chat_drawer.setVisible(visible)

    def _on_state(self, state: CoreState, _reason: str) -> None:
        self.waveform.set_state(state)
        self._caption.setText(STATE_META[state][2])

    def _on_appearance(self, appearance) -> None:
        self.waveform.set_colors(appearance.accent_color, appearance.secondary_accent)
        self.waveform.set_animation_intensity(appearance.animation_intensity)
        self._mic_btn.setIcon(make_icon("mic", appearance.accent_color, 18))


class CommandCenterView(QWidget):
    """MODE 3: High-density tactical dashboard for telemetry, tasks, vision & safety."""

    openSecurityRequested = Signal()
    openVisionRequested = Signal()
    openMemoryRequested = Signal()

    def __init__(self, controller: AppController, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._controller = controller

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("QScrollArea { background: transparent; }")
        scroll.viewport().setStyleSheet("background: transparent;")
        content = QWidget()
        root = QHBoxLayout(content)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(12)

        # Left column: Tasks + Security + Launcher
        left = QVBoxLayout()
        left.setSpacing(12)
        left.addWidget(TaskPanel(controller), stretch=2)
        left.addWidget(SecurityPanel(controller))
        left.addWidget(LauncherPanel(controller, columns=2))
        left_w = QWidget()
        left_w.setLayout(left)
        left_w.setMinimumWidth(265)
        root.addWidget(left_w, stretch=3)

        # Center column: Compact AI Core strip + Chat + Screen Vision Preview
        center = QVBoxLayout()
        center.setSpacing(12)

        core_bar = GlassPanel(padding=10, accent=True)
        cb_row = QHBoxLayout()
        cb_row.setSpacing(12)
        self.core = RynisCoreWidget(variant="command")
        self.core.setFixedSize(92, 92)
        _bind_core(self.core, controller)
        cb_row.addWidget(self.core)

        info_col = QVBoxLayout()
        info_col.setSpacing(4)
        title = QLabel("COMMAND CENTER")
        title.setStyleSheet("font-size: 14px; font-weight: 700; letter-spacing: 2px;")
        info_col.addWidget(title)
        self._sub = QLabel(STATE_META[controller.core_state][2])
        self._sub.setObjectName("MutedLabel")
        info_col.addWidget(self._sub)
        info_col.addWidget(StatePreviewStrip(controller, compact=True, grid=True))
        cb_row.addLayout(info_col, stretch=1)
        core_bar.add_layout(cb_row)
        center.addWidget(core_bar)
        center.addWidget(LiveAgentHUDPanel(controller))

        center.addWidget(ChatPanel(controller, compact=False), stretch=2)

        vision = ScreenVisionPanel(controller)
        vision.setMinimumHeight(230)
        vision.inspectSecurityRequested.connect(self.openSecurityRequested.emit)
        vision.openVisionCenterRequested.connect(self.openVisionRequested.emit)
        center.addWidget(vision, stretch=1)

        center_w = QWidget()
        center_w.setLayout(center)
        center_w.setMinimumWidth(340)
        root.addWidget(center_w, stretch=5)

        # Right column: Live PC Monitoring + Memory/Activity + Voice
        right = QVBoxLayout()
        right.setSpacing(12)
        right.addWidget(SystemStatusPanel(controller, show_charts=True))
        mem_panel = MemoryActivityPanel(controller)
        mem_panel.openMemoryRequested.connect(self.openMemoryRequested.emit)
        right.addWidget(mem_panel, stretch=2)
        right.addWidget(VoicePanel(controller, bar_count=20))
        right_w = QWidget()
        right_w.setLayout(right)
        right_w.setMinimumWidth(265)
        root.addWidget(right_w, stretch=3)

        scroll.setWidget(content)
        outer.addWidget(scroll)

        controller.coreStateChanged.connect(lambda s, _r: self._sub.setText(STATE_META[s][2]))


class MinimalModeView(QWidget):
    """MODE 4: Clean, lightweight, compact AI assistant interface."""

    openSettingsRequested = Signal()

    def __init__(self, controller: AppController, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._controller = controller

        outer = QHBoxLayout(self)
        outer.setContentsMargins(20, 18, 20, 18)
        outer.addStretch(1)

        column = QWidget()
        column.setMaximumWidth(640)
        column.setMinimumWidth(360)
        col = QVBoxLayout(column)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(14)

        # Compact core header card
        header = GlassPanel(padding=14, accent=True)
        hl = QHBoxLayout()
        hl.setSpacing(14)

        self.core = RynisCoreWidget(variant="minimal")
        self.core.setFixedSize(96, 96)
        _bind_core(self.core, controller)
        hl.addWidget(self.core)

        meta = QVBoxLayout()
        meta.setSpacing(4)
        brand = QLabel("RYNIS")
        brand.setStyleSheet("font-size: 20px; font-weight: 700; letter-spacing: 3px;")
        meta.addWidget(brand)
        self._state_lbl = QLabel(STATE_META[controller.core_state][2])
        self._state_lbl.setWordWrap(True)
        self._state_lbl.setObjectName("MutedLabel")
        meta.addWidget(self._state_lbl)
        hl.addLayout(meta, stretch=1)
        header.add_layout(hl)
        header.add_widget(StatePreviewStrip(controller, compact=True, grid=True))
        col.addWidget(header)

        # Minimal waveform + voice button row
        voice_card = GlassPanel(padding=10)
        vl = QHBoxLayout()
        vl.setSpacing(10)
        self.waveform = WaveformWidget(bar_count=22)
        self.waveform.setMaximumHeight(44)
        self.waveform.set_colors(
            controller.appearance.accent_color,
            controller.appearance.secondary_accent,
        )
        self.waveform.set_state(controller.core_state)
        self.waveform.set_animation_intensity(controller.appearance.animation_intensity)
        vl.addWidget(self.waveform, stretch=1)

        self._mic_btn = QPushButton("Listen")
        self._mic_btn.setIcon(make_icon("mic", controller.appearance.accent_color, 16))
        self._mic_btn.setProperty("accent", True)
        self._mic_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._mic_btn.clicked.connect(controller.request_microphone)
        vl.addWidget(self._mic_btn)

        self._mute_btn = QPushButton("Mute")
        self._mute_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._mute_btn.clicked.connect(controller.toggle_mute)
        vl.addWidget(self._mute_btn)

        self._stop_btn = QPushButton("Stop")
        self._stop_btn.setToolTip("Stop speaking immediately")
        self._stop_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._stop_btn.clicked.connect(controller.stop_speaking)
        vl.addWidget(self._stop_btn)

        test_btn = QPushButton("Test")
        test_btn.setToolTip('Speaks: "Hello, I am RYNIS. Your personal AI assistant is ready."')
        test_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        test_btn.clicked.connect(controller.test_voice_output)
        vl.addWidget(test_btn)

        self._min_vmode_btn = QPushButton(f"{controller.voice.voice_mode.value.title()}")
        self._min_vmode_btn.setToolTip("Click to cycle Male -> Female -> Dual Voice Mode")
        self._min_vmode_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._min_vmode_btn.clicked.connect(lambda: _cycle_voice_mode(controller))
        vl.addWidget(self._min_vmode_btn)

        theme_btn = QPushButton("Themes")
        theme_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        theme_btn.clicked.connect(self.openSettingsRequested.emit)
        vl.addWidget(theme_btn)
        voice_card.add_layout(vl)
        col.addWidget(voice_card)

        # Streamlined chat interface
        col.addWidget(ChatPanel(controller, compact=True), stretch=1)

        outer.addWidget(column, stretch=3)
        outer.addStretch(1)

        controller.coreStateChanged.connect(self._on_state)
        controller.voiceLevelChanged.connect(self.waveform.set_live_level)
        controller.voiceListeningChanged.connect(lambda _l: self._sync_voice())
        controller.voiceSpeakingChanged.connect(lambda _s: self._sync_voice())
        controller.voiceMuteChanged.connect(lambda _m: self._sync_voice())
        controller.voiceConfigChanged.connect(lambda _v: self._sync_voice())
        controller.micAvailabilityChanged.connect(lambda _a, _l: self._sync_voice())
        controller.killSwitchChanged.connect(self.waveform.set_kill_switch)
        controller.appearanceChanged.connect(self._on_appearance)
        self._sync_voice()

    def _sync_voice(self) -> None:
        mic_ok = self._controller.mic_available
        self._mic_btn.setEnabled(mic_ok and not self._controller.kill_switch_active)
        self._mic_btn.setText("No Mic" if not mic_ok else ("Stop Mic" if self._controller.is_listening else "Listen"))
        self._mute_btn.setEnabled(mic_ok)
        self._mute_btn.setText("Unmute" if self._controller.voice.muted else "Mute")
        self._stop_btn.setEnabled(self._controller.is_speaking)
        self._min_vmode_btn.setText(self._controller.voice.voice_mode.value.title())

    def _on_state(self, state: CoreState, _reason: str) -> None:
        self._state_lbl.setText(STATE_META[state][2])
        self.waveform.set_state(state)

    def _on_appearance(self, appearance) -> None:
        self.waveform.set_colors(appearance.accent_color, appearance.secondary_accent)
        self.waveform.set_animation_intensity(appearance.animation_intensity)
        self._mic_btn.setIcon(make_icon("mic", appearance.accent_color, 16))
