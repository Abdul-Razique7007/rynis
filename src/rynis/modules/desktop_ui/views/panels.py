"""Shared reusable dashboard panels wired to the single `AppController`.

Every mode composes instances of these panels so state, chat history, tasks,
activity logs, telemetry, and security status stay synchronized everywhere.
"""

from __future__ import annotations

import html

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from rynis.core.models import BrainStatus, CoreState, SystemSnapshot, VoiceMode
from rynis.modules.screen_vision.contracts import CaptureFrame, VisionStatus
from rynis.modules.voice_engine.speech_text import active_sentence_index, split_into_sentences
from rynis.modules.desktop_ui.controllers.app_controller import AppController
from rynis.modules.desktop_ui.theme import STATE_META, make_icon
from rynis.modules.desktop_ui.widgets.glass_panel import (
    GlassPanel,
    SparklineChart,
    StatusBadge,
)
from rynis.modules.desktop_ui.widgets.waveform_widget import WaveformWidget


def _clear_layout_widgets(layout) -> None:
    """Immediately detach and destroy all widgets in a layout."""
    while layout.count() > 0:
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.hide()
            widget.setParent(None)
            widget.deleteLater()


def _opaque_scroll_area(min_height: int) -> QScrollArea:
    """ScrollArea configured cleanly to prevent ghost-text overdraw."""
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setMinimumHeight(min_height)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    scroll.setStyleSheet("QScrollArea { background-color: rgba(5, 9, 20, 0.35); border-radius: 9px; }")
    scroll.viewport().setStyleSheet("background-color: rgba(5, 9, 20, 0.35);")
    return scroll


def _format_uptime(seconds: int | None) -> str:
    if seconds is None:
        return "N/A"
    hrs, rem = divmod(seconds, 3600)
    mins, _ = divmod(rem, 60)
    days, hrs = divmod(hrs, 24)
    if days > 0:
        return f"{days}d {hrs}h {mins}m"
    return f"{hrs}h {mins}m"


_SHORT_STATE_LABELS = {
    CoreState.IDLE: "IDLE",
    CoreState.LISTENING: "LISTEN",
    CoreState.THINKING: "THINK",
    CoreState.SPEAKING: "SPEAK",
    CoreState.EXECUTING: "EXEC",
    CoreState.ERROR: "ERROR",
}


class StatePreviewStrip(QWidget):
    """Compact explicit preview bar to inspect all 6 AI Core visual states."""

    def __init__(
        self,
        controller: AppController,
        compact: bool = False,
        grid: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._controller = controller
        self._buttons: dict[CoreState, QPushButton] = {}

        if grid:
            layout = QGridLayout(self)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setHorizontalSpacing(6)
            layout.setVerticalSpacing(6)
            for idx, state in enumerate(CoreState):
                label, _col, tip = STATE_META[state]
                btn = QPushButton(_SHORT_STATE_LABELS[state])
                btn.setProperty("pill", True)
                btn.setStyleSheet("padding: 4px 10px; font-size: 11px;")
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.setToolTip(f"{label}: {tip}")
                btn.clicked.connect(
                    lambda _=False, s=state: self._controller.set_core_state(s, "UI state preview")
                )
                self._buttons[state] = btn
                layout.addWidget(btn, idx // 3, idx % 3)
        else:
            layout = QHBoxLayout(self)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(4 if compact else 6)

            if not compact:
                tag = QLabel("STATE")
                tag.setObjectName("MutedLabel")
                tag.setStyleSheet("font-size: 10px; font-weight: 700; letter-spacing: 1px;")
                layout.addWidget(tag)

            for state in CoreState:
                label, _col, tip = STATE_META[state]
                btn = QPushButton(_SHORT_STATE_LABELS[state] if compact else label)
                btn.setProperty("pill", True)
                btn.setStyleSheet(
                    "padding: 4px 9px; font-size: 10.5px;" if compact else "padding: 5px 11px; font-size: 11px;"
                )
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.setToolTip(f"{label}: {tip}")
                btn.clicked.connect(
                    lambda _=False, s=state: self._controller.set_core_state(s, "UI state preview")
                )
                self._buttons[state] = btn
                layout.addWidget(btn)

            layout.addStretch(1)

        self._sync_state(controller.core_state)
        controller.coreStateChanged.connect(lambda s, _r: self._sync_state(s))

    def _sync_state(self, active: CoreState) -> None:
        for state, btn in self._buttons.items():
            btn.setProperty("active", state == active)
            btn.style().unpolish(btn)
            btn.style().polish(btn)


class ChatPanel(GlassPanel):
    """Shared interactive chat interface (honest Not Connected backend notice)."""

    def __init__(self, controller: AppController, compact: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(
            title="Conversation Console" if not compact else "RYNIS Chat",
            badge="AI READY",
            badge_color="#34D399",
            padding=12 if compact else 14,
            parent=parent,
        )
        self._controller = controller
        self._thinking = False
        self._think_dots = 0
        self._active_speak_msg_id = ""
        self._active_speak_progress = 0.0
        self._bubble_body_labels: dict[str, tuple[QLabel, list[str], str]] = {}
        self._think_timer = QTimer(self)
        self._think_timer.setInterval(380)
        self._think_timer.timeout.connect(self._tick_thinking)

        if self.header_layout is not None:
            self._auto_speak_btn = QPushButton("Auto-Speak: ON")
            self._auto_speak_btn.setProperty("pill", True)
            self._auto_speak_btn.setFixedHeight(24)
            self._auto_speak_btn.setStyleSheet("padding: 2px 9px; font-size: 10.5px;")
            self._auto_speak_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self._auto_speak_btn.setToolTip("Automatically speak every typed & voice AI response")
            self._auto_speak_btn.clicked.connect(self._controller.toggle_auto_speak)
            self.header_layout.addWidget(self._auto_speak_btn)

            clear_btn = QPushButton("Clear")
            clear_btn.setFixedHeight(24)
            clear_btn.setStyleSheet("padding: 2px 10px; font-size: 11px;")
            clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            clear_btn.clicked.connect(self._controller.clear_chat)
            self.header_layout.addWidget(clear_btn)
        else:
            self._auto_speak_btn = None

        self._scroll = _opaque_scroll_area(92 if compact else 108)
        self._msg_container = QWidget()
        self._msg_container.setStyleSheet("background-color: transparent;")
        self._msg_layout = QVBoxLayout(self._msg_container)
        self._msg_layout.setContentsMargins(6, 6, 8, 6)
        self._msg_layout.setSpacing(8)
        self._msg_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self._msg_layout.setSizeConstraint(QLayout.SizeConstraint.SetMinAndMaxSize)
        self._scroll.setWidget(self._msg_container)
        self.add_widget(self._scroll, stretch=1)

        # Compact live TTS playback bar (Play/Replay, Pause/Resume, Stop, progress)
        tts_bar = QHBoxLayout()
        tts_bar.setSpacing(6)
        self._tts_play_btn = QPushButton("Play")
        self._tts_play_btn.setFixedHeight(24)
        self._tts_play_btn.setStyleSheet("padding: 2px 9px; font-size: 10.5px;")
        self._tts_play_btn.setToolTip("Replay the last spoken AI response")
        self._tts_play_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._tts_play_btn.clicked.connect(self._controller.replay_last_speech)
        tts_bar.addWidget(self._tts_play_btn)

        self._tts_pause_btn = QPushButton("Pause")
        self._tts_pause_btn.setFixedHeight(24)
        self._tts_pause_btn.setStyleSheet("padding: 2px 9px; font-size: 10.5px;")
        self._tts_pause_btn.setEnabled(False)
        self._tts_pause_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._tts_pause_btn.clicked.connect(self._controller.toggle_pause_resume)
        tts_bar.addWidget(self._tts_pause_btn)

        self._tts_stop_btn = QPushButton("Stop")
        self._tts_stop_btn.setFixedHeight(24)
        self._tts_stop_btn.setStyleSheet("padding: 2px 9px; font-size: 10.5px;")
        self._tts_stop_btn.setEnabled(False)
        self._tts_stop_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._tts_stop_btn.clicked.connect(self._controller.stop_speaking)
        tts_bar.addWidget(self._tts_stop_btn)

        self._tts_progress = QProgressBar()
        self._tts_progress.setRange(0, 100)
        self._tts_progress.setValue(0)
        self._tts_progress.setTextVisible(False)
        self._tts_progress.setFixedHeight(6)
        tts_bar.addWidget(self._tts_progress, stretch=1)
        self.add_layout(tts_bar)

        input_row = QHBoxLayout()
        input_row.setSpacing(8)
        self._mic_btn = QPushButton()
        self._mic_btn.setIcon(make_icon("mic", controller.appearance.accent_color, 18))
        self._mic_btn.setFixedSize(38, 38)
        self._mic_btn.setToolTip("Listen on microphone (Hindi / Hinglish / English)")
        self._mic_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._mic_btn.clicked.connect(self._controller.request_microphone)
        input_row.addWidget(self._mic_btn)

        self._input = QLineEdit()
        self._input.setPlaceholderText("Ask RYNIS in English, Hindi, or Hinglish...")
        self._input.setMinimumHeight(38)
        self._input.returnPressed.connect(self._send)
        input_row.addWidget(self._input, stretch=1)

        self._send_btn = QPushButton("Send")
        self._send_btn.setIcon(make_icon("send", "#E2E8F0", 16))
        self._send_btn.setProperty("accent", True)
        self._send_btn.setFixedHeight(38)
        self._send_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._send_btn.clicked.connect(self._send)
        input_row.addWidget(self._send_btn)
        self.add_layout(input_row)

        self._controller.chatUpdated.connect(self._rebuild_messages)
        self._controller.appearanceChanged.connect(self._on_appearance)
        self._controller.voiceListeningChanged.connect(self._sync_mic_btn)
        self._controller.voiceMuteChanged.connect(lambda _m: self._sync_mic_btn(self._controller.is_listening))
        self._controller.micAvailabilityChanged.connect(lambda _a, _l: self._sync_mic_btn(self._controller.is_listening))
        self._controller.voiceConfigChanged.connect(lambda _v: self._sync_auto_speak())
        self._controller.voiceSpeakingChanged.connect(lambda _s: self._sync_tts_bar())
        self._controller.voicePausedChanged.connect(lambda _p: self._sync_tts_bar())
        self._controller.speechProgressChanged.connect(self._on_speech_progress)
        self._controller.brainStatusChanged.connect(self._sync_brain_badge)
        self._controller.brainThinkingChanged.connect(self._on_thinking_changed)
        self._sync_brain_badge(self._controller.brain_status)
        self._sync_mic_btn(self._controller.is_listening)
        self._sync_auto_speak()
        self._sync_tts_bar()
        self._rebuild_messages()

    def _sync_auto_speak(self) -> None:
        if self._auto_speak_btn is None:
            return
        on = self._controller.voice.auto_speak
        self._auto_speak_btn.setText("Auto-Speak: ON" if on else "Auto-Speak: OFF")
        self._auto_speak_btn.setProperty("active", on)
        self._auto_speak_btn.style().unpolish(self._auto_speak_btn)
        self._auto_speak_btn.style().polish(self._auto_speak_btn)

    def _sync_tts_bar(self) -> None:
        speaking = self._controller.is_speaking
        paused = self._controller.is_paused
        self._tts_pause_btn.setEnabled(speaking)
        self._tts_pause_btn.setText("Resume" if paused else "Pause")
        self._tts_stop_btn.setEnabled(speaking)
        if not speaking:
            self._tts_progress.setValue(0)
            self._clear_highlight()

    def _clear_highlight(self) -> None:
        if self._active_speak_msg_id and self._active_speak_msg_id in self._bubble_body_labels:
            lbl, _sents, raw = self._bubble_body_labels[self._active_speak_msg_id]
            try:
                lbl.setTextFormat(Qt.TextFormat.PlainText)
                lbl.setText(raw)
            except RuntimeError:
                pass
        self._active_speak_msg_id = ""
        self._active_speak_progress = 0.0

    def _on_speech_progress(self, message_id: str, progress: float) -> None:
        if progress <= 0.0:
            self._tts_progress.setValue(0)
            self._clear_highlight()
            return
        self._tts_progress.setValue(int(round(progress * 100)))
        if not message_id or message_id not in self._bubble_body_labels:
            return
        self._active_speak_msg_id = message_id
        self._active_speak_progress = progress
        lbl, sentences, _raw = self._bubble_body_labels[message_id]
        idx = active_sentence_index(sentences, progress)
        html_parts: list[str] = []
        for i, sent in enumerate(sentences):
            escaped = html.escape(sent)
            if i == idx:
                html_parts.append(
                    f"<span style='background-color:rgba(34,230,245,0.22); "
                    f"color:#FFFFFF; border-radius:4px;'>{escaped}</span>"
                )
            else:
                html_parts.append(escaped)
        try:
            lbl.setTextFormat(Qt.TextFormat.RichText)
            lbl.setText(" ".join(html_parts))
        except RuntimeError:
            pass

    def _sync_brain_badge(self, status: BrainStatus) -> None:
        if self.badge_label is None:
            return
        meta = {
            BrainStatus.UNCONFIGURED: ("KEY MISSING", "#FBBF24"),
            BrainStatus.READY: ("AI READY", "#22E6F5"),
            BrainStatus.THINKING: ("THINKING...", "#A78BFA"),
            BrainStatus.CONNECTED: ("AI ONLINE", "#34D399"),
            BrainStatus.ERROR: ("API ERROR", "#FB7185"),
        }[status]
        self.badge_label.setText(meta[0])
        self.badge_label.set_color(meta[1])

    def _on_thinking_changed(self, thinking: bool) -> None:
        self._thinking = thinking
        self._send_btn.setEnabled(not thinking)
        if thinking:
            self._think_dots = 0
            self._think_timer.start()
        else:
            self._think_timer.stop()
        self._rebuild_messages()

    def _tick_thinking(self) -> None:
        self._think_dots = (self._think_dots + 1) % 4
        if hasattr(self, "_thinking_lbl") and self._thinking_lbl is not None:
            try:
                self._thinking_lbl.setText("RYNIS is thinking" + ("." * self._think_dots))
            except RuntimeError:
                pass

    def _sync_mic_btn(self, listening: bool) -> None:
        if not self._controller.mic_available:
            self._mic_btn.setIcon(make_icon("mic", "#FBBF24", 18))
            self._mic_btn.setToolTip(
                "Microphone not detected — type your message below (AI responses still play on speakers)"
            )
            self._mic_btn.setProperty("accent", False)
        elif self._controller.voice.muted:
            self._mic_btn.setIcon(make_icon("mic", "#FB7185", 18))
            self._mic_btn.setToolTip("Microphone muted — unmute in Voice panel or Settings")
            self._mic_btn.setProperty("accent", False)
        elif listening:
            self._mic_btn.setIcon(make_icon("mic", "#34D399", 18))
            self._mic_btn.setToolTip("Listening — click to stop")
            self._mic_btn.setProperty("accent", True)
        else:
            self._mic_btn.setIcon(make_icon("mic", self._controller.appearance.accent_color, 18))
            self._mic_btn.setToolTip("Listen on microphone (Hindi / Hinglish / English)")
            self._mic_btn.setProperty("accent", False)
        self._mic_btn.style().unpolish(self._mic_btn)
        self._mic_btn.style().polish(self._mic_btn)

    def _on_appearance(self, appearance) -> None:
        self._sync_mic_btn(self._controller.is_listening)

    def _send(self) -> None:
        text = self._input.text().strip()
        if not text:
            return
        self._input.clear()
        self._controller.send_message(text)

    def _rebuild_messages(self) -> None:
        _clear_layout_widgets(self._msg_layout)
        self._bubble_body_labels.clear()
        self._thinking_lbl = None

        last_bubble: QFrame | None = None
        for msg in self._controller.backend.chat_history:
            bubble = QFrame()
            if msg.role == "user":
                bubble.setObjectName("ChatBubbleUser")
                role_text = "YOU"
                role_color = "#22E6F5"
            elif msg.role == "assistant":
                bubble.setObjectName("ChatBubbleAssistant")
                role_text = f"RYNIS • {msg.model}" if msg.model else "RYNIS"
                role_color = "#A78BFA"
            elif msg.error:
                bubble.setObjectName("ChatBubbleError")
                role_text = "API ERROR"
                role_color = "#FB7185"
            else:
                bubble.setObjectName("ChatBubbleSystem")
                role_text = "SYSTEM NOTICE"
                role_color = "#94A3B8"

            bubble.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
            bl = QVBoxLayout(bubble)
            bl.setContentsMargins(11, 8, 11, 8)
            bl.setSpacing(4)

            meta = QHBoxLayout()
            role_lbl = QLabel(role_text)
            role_lbl.setStyleSheet(
                f"font-size: 10px; font-weight: 700; letter-spacing: 1px; color: {role_color};"
            )
            ts = msg.timestamp.astimezone().strftime("%H:%M:%S")
            time_lbl = QLabel(ts)
            time_lbl.setStyleSheet("font-size: 10px; color: #64748B;")
            meta.addWidget(role_lbl)
            meta.addStretch(1)
            if msg.role == "assistant":
                spk_btn = QPushButton("Speak")
                spk_btn.setFixedHeight(19)
                spk_btn.setStyleSheet("padding: 0px 7px; font-size: 9.5px;")
                spk_btn.setCursor(Qt.CursorShape.PointingHandCursor)
                spk_btn.clicked.connect(
                    lambda _=False, mid=msg.message_id: self._controller.speak_message_by_id(mid)
                )
                meta.addWidget(spk_btn)
            meta.addWidget(time_lbl)
            bl.addLayout(meta)

            body = QLabel(msg.text)
            body.setWordWrap(True)
            body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            body.setStyleSheet("font-size: 12.5px; color: #F1F5F9;")
            bl.addWidget(body)
            if msg.role == "assistant":
                self._bubble_body_labels[msg.message_id] = (
                    body,
                    split_into_sentences(msg.text),
                    msg.text,
                )

            # Clickable verified Web Research source citations
            if msg.sources:
                links_html = " &nbsp;•&nbsp; ".join(
                    f"<a href='{html.escape(s['url'], quote=True)}' "
                    f"style='color:#38BDF8; text-decoration:none;'>"
                    f"{html.escape(s['title'])}</a>"
                    for s in msg.sources
                    if s.get("url")
                )
                if links_html:
                    src_lbl = QLabel(
                        f"<span style='color:#7A8CA8; font-weight:700;'>SOURCES:</span> {links_html}"
                    )
                    src_lbl.setWordWrap(True)
                    src_lbl.setOpenExternalLinks(True)
                    src_lbl.setStyleSheet("font-size: 11px; padding-top: 3px;")
                    bl.addWidget(src_lbl)

            if msg.plan_steps:
                plan_lbl = QLabel(
                    f"Added {len(msg.plan_steps)} step(s) to Task Timeline."
                )
                plan_lbl.setStyleSheet("font-size: 10.5px; color: #34D399; font-weight: 600;")
                bl.addWidget(plan_lbl)

            self._msg_layout.addWidget(bubble)
            last_bubble = bubble

        # Animated typing / thinking bubble while AI Brain responds
        if self._thinking:
            tb = QFrame()
            tb.setObjectName("ChatBubbleAssistant")
            tl = QHBoxLayout(tb)
            tl.setContentsMargins(11, 8, 11, 8)
            lbl = QLabel("RYNIS is thinking" + ("." * self._think_dots))
            lbl.setStyleSheet("font-size: 12px; color: #A78BFA; font-style: italic;")
            tl.addWidget(lbl)
            self._thinking_lbl = lbl
            self._msg_layout.addWidget(tb)
            last_bubble = tb

        self._msg_layout.activate()
        self._msg_container.updateGeometry()
        self._scroll.viewport().update()
        if last_bubble is not None:
            def _ensure(widget=last_bubble) -> None:
                try:
                    self._scroll.ensureWidgetVisible(widget, 0, 8)
                except RuntimeError:
                    pass

            QTimer.singleShot(0, _ensure)


class VoicePanel(GlassPanel):
    """Real Voice Engine control panel with device status, TEST VOICE & MIC TEST."""

    def __init__(self, controller: AppController, bar_count: int = 26, parent: QWidget | None = None) -> None:
        super().__init__(
            title="Voice Channel",
            badge="CHECKING",
            badge_color="#34D399",
            parent=parent,
        )
        self._controller = controller
        self.waveform = WaveformWidget(bar_count=bar_count)
        self.waveform.set_colors(
            controller.appearance.accent_color,
            controller.appearance.secondary_accent,
        )
        self.waveform.set_state(controller.core_state)
        self.waveform.set_animation_intensity(controller.appearance.animation_intensity)
        self.add_widget(self.waveform)

        # Real microphone & speaker connection badges
        dev_grid = QGridLayout()
        dev_grid.setHorizontalSpacing(6)
        dev_grid.setVerticalSpacing(3)
        mic_k = QLabel("MIC")
        mic_k.setObjectName("MutedLabel")
        mic_k.setStyleSheet("font-size: 9.5px; font-weight: 700; letter-spacing: 0.8px;")
        self._mic_status_badge = StatusBadge("...", "#7A8CA8")
        spk_k = QLabel("SPK")
        spk_k.setObjectName("MutedLabel")
        spk_k.setStyleSheet("font-size: 9.5px; font-weight: 700; letter-spacing: 0.8px;")
        self._spk_status_badge = StatusBadge("...", "#7A8CA8")
        dev_grid.addWidget(mic_k, 0, 0)
        dev_grid.addWidget(self._mic_status_badge, 0, 1, Qt.AlignmentFlag.AlignRight)
        dev_grid.addWidget(spk_k, 1, 0)
        dev_grid.addWidget(self._spk_status_badge, 1, 1, Qt.AlignmentFlag.AlignRight)
        self.add_layout(dev_grid)

        # Compact Male | Female | Dual instant voice selector on dashboard
        mode_row = QHBoxLayout()
        mode_row.setSpacing(4)
        self._vmode_btns: dict[VoiceMode, QPushButton] = {}
        for vmode, label in (
            (VoiceMode.MALE, "Male"),
            (VoiceMode.FEMALE, "Female"),
            (VoiceMode.DUAL, "Dual"),
        ):
            vb = QPushButton(label)
            vb.setProperty("pill", True)
            vb.setStyleSheet("padding: 3px 8px; font-size: 10.5px;")
            vb.setCursor(Qt.CursorShape.PointingHandCursor)
            vb.setToolTip(f"Switch instantly to {label} voice mode")
            vb.clicked.connect(lambda _=False, m=vmode: self._controller.set_voice_mode(m))
            self._vmode_btns[vmode] = vb
            mode_row.addWidget(vb, stretch=1)
        self.add_layout(mode_row)

        self._note = QLabel(controller.voice_status)
        self._note.setWordWrap(True)
        self._note.setObjectName("MutedLabel")
        self._note.setStyleSheet("font-size: 10.5px;")
        self.add_widget(self._note)

        # Row 1: Listen / Stop + Mute / Unmute
        row1 = QHBoxLayout()
        row1.setSpacing(6)
        self._listen_btn = QPushButton("Listen")
        self._listen_btn.setIcon(make_icon("mic", controller.appearance.accent_color, 14))
        self._listen_btn.setProperty("accent", True)
        self._listen_btn.setStyleSheet("padding: 5px 8px; font-size: 11px;")
        self._listen_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._listen_btn.clicked.connect(self._controller.request_microphone)
        row1.addWidget(self._listen_btn, stretch=1)

        self._mute_btn = QPushButton("Mute")
        self._mute_btn.setStyleSheet("padding: 5px 8px; font-size: 11px;")
        self._mute_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._mute_btn.clicked.connect(self._controller.toggle_mute)
        row1.addWidget(self._mute_btn)
        self.add_layout(row1)

        # Row 2: TEST VOICE + MIC TEST
        row2 = QHBoxLayout()
        row2.setSpacing(6)
        self._test_voice_btn = QPushButton("TEST VOICE")
        self._test_voice_btn.setToolTip('Speaks: "Hello, I am RYNIS. Your personal AI assistant is ready."')
        self._test_voice_btn.setStyleSheet("padding: 5px 6px; font-size: 10.5px; font-weight: 700;")
        self._test_voice_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._test_voice_btn.clicked.connect(self._controller.test_voice_output)
        row2.addWidget(self._test_voice_btn, stretch=1)

        self._test_mic_btn = QPushButton("MIC TEST")
        self._test_mic_btn.setToolTip("Verify Windows microphone access and measure live RMS level")
        self._test_mic_btn.setStyleSheet("padding: 5px 6px; font-size: 10.5px; font-weight: 700;")
        self._test_mic_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._test_mic_btn.clicked.connect(self._controller.test_microphone)
        row2.addWidget(self._test_mic_btn, stretch=1)
        self.add_layout(row2)

        # Row 3: Conversation Mode + Stop Speaking (Interrupt)
        row3 = QHBoxLayout()
        row3.setSpacing(6)
        self._conv_btn = QPushButton("Conv Mode")
        self._conv_btn.setStyleSheet("padding: 4px 8px; font-size: 10.5px;")
        self._conv_btn.setToolTip("Continuous Listen -> Transcribe -> Confirm loop")
        self._conv_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._conv_btn.clicked.connect(self._controller.toggle_conversation_mode)
        row3.addWidget(self._conv_btn, stretch=1)

        self._stop_btn = QPushButton("Stop TTS")
        self._stop_btn.setStyleSheet("padding: 4px 8px; font-size: 10.5px;")
        self._stop_btn.setToolTip("Interrupt and stop speaking immediately")
        self._stop_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._stop_btn.clicked.connect(self._controller.stop_speaking)
        row3.addWidget(self._stop_btn)
        self.add_layout(row3)

        self._controller.coreStateChanged.connect(lambda s, _r: self.waveform.set_state(s))
        self._controller.voiceLevelChanged.connect(self.waveform.set_live_level)
        self._controller.voiceStatusChanged.connect(self._note.setText)
        self._controller.voiceListeningChanged.connect(lambda _l: self._sync_controls())
        self._controller.voiceSpeakingChanged.connect(lambda _s: self._sync_controls())
        self._controller.voiceMuteChanged.connect(lambda _m: self._sync_controls())
        self._controller.voiceConversationChanged.connect(lambda _c: self._sync_controls())
        self._controller.voiceConfigChanged.connect(lambda _v: self._sync_controls())
        self._controller.activeSpeakerChanged.connect(self._on_active_speaker)
        self._controller.audioDevicesChanged.connect(self._sync_devices)
        self._controller.micAvailabilityChanged.connect(lambda _a, _l: (self._sync_devices(), self._sync_controls()))
        self._controller.killSwitchChanged.connect(self._on_kill_switch)
        self._controller.appearanceChanged.connect(self._on_appearance)
        self._sync_devices()
        self._sync_controls()

    def _on_kill_switch(self, active: bool) -> None:
        self.waveform.set_kill_switch(active)
        self._sync_controls()

    def _sync_devices(self) -> None:
        mic_ok, mic_label, spk_ok, spk_label = self._controller.get_audio_device_summary()
        self._mic_status_badge.setText("READY" if mic_ok else "NOT DETECTED")
        self._mic_status_badge.set_color("#34D399" if mic_ok else "#FBBF24")
        self._mic_status_badge.setToolTip(mic_label if mic_ok else "Microphone not detected — No Microphone Mode active")

        short_spk = spk_label.split("(")[0].strip()[:18] if spk_ok else "NO DEVICE"
        self._spk_status_badge.setText(short_spk if spk_ok else "NO SPEAKER")
        self._spk_status_badge.set_color("#34D399" if spk_ok else "#FB7185")
        self._spk_status_badge.setToolTip(spk_label)

    def _on_active_speaker(self, gender: str, label: str, _role: str) -> None:
        if self.badge_label is None:
            return
        if label:
            self.badge_label.setText(label)
            self.badge_label.set_color("#38BDF8" if gender == "male" else "#A78BFA")
        else:
            self._sync_controls()

    def _sync_controls(self) -> None:
        c = self._controller
        for vmode, vb in self._vmode_btns.items():
            vb.setProperty("active", vmode == c.voice.voice_mode)
            vb.style().unpolish(vb)
            vb.style().polish(vb)

        muted = c.voice.muted
        listening = c.is_listening
        speaking = c.is_speaking
        conv = c.is_conversation_active
        mic_ok = c.mic_available

        self._listen_btn.setEnabled(mic_ok and not c.kill_switch_active)
        self._listen_btn.setText("No Mic" if not mic_ok else ("Stop Mic" if listening else "Listen"))
        self._mute_btn.setEnabled(mic_ok)
        self._mute_btn.setText("Unmute" if muted else "Mute")
        self._conv_btn.setEnabled(mic_ok and not c.kill_switch_active)
        self._conv_btn.setText("End Conv" if conv else "Conv Mode")
        self._conv_btn.setProperty("accent", conv and mic_ok)
        self._stop_btn.setEnabled(speaking)
        self._conv_btn.style().unpolish(self._conv_btn)
        self._conv_btn.style().polish(self._conv_btn)

        if self.badge_label is not None:
            if c.kill_switch_active:
                self.badge_label.setText("HALTED")
                self.badge_label.set_color("#FB7185")
            elif speaking:
                self.badge_label.setText("SPEAKING")
                self.badge_label.set_color("#5EEAD4")
            elif not mic_ok:
                self.badge_label.setText("NO MIC MODE")
                self.badge_label.set_color("#FBBF24")
            elif muted:
                self.badge_label.setText("MUTED")
                self.badge_label.set_color("#FB7185")
            elif listening:
                self.badge_label.setText("LISTENING")
                self.badge_label.set_color("#38BDF8")
            elif conv:
                self.badge_label.setText("CONV ON")
                self.badge_label.set_color("#34D399")
            elif c.voice.wake_word_enabled:
                self.badge_label.setText("HEY RYNIS")
                self.badge_label.set_color("#A78BFA")
            else:
                self.badge_label.setText(c.voice.language.value.upper())
                self.badge_label.set_color("#34D399")

    def _on_appearance(self, appearance) -> None:
        self.waveform.set_colors(appearance.accent_color, appearance.secondary_accent)
        self.waveform.set_animation_intensity(appearance.animation_intensity)
        self._listen_btn.setIcon(make_icon("mic", appearance.accent_color, 14))


class TaskPanel(GlassPanel):
    """Live task execution timeline (real local actions + Milestone 6 status)."""

    def __init__(self, controller: AppController, parent: QWidget | None = None) -> None:
        super().__init__(
            title="Task Timeline",
            badge="M6 SOON",
            badge_color="#8B5CF6",
            parent=parent,
        )
        self._controller = controller
        self._scroll = _opaque_scroll_area(135)
        self._container = QWidget()
        self._container.setStyleSheet("background-color: transparent;")
        self._list_layout = QVBoxLayout(self._container)
        self._list_layout.setContentsMargins(4, 4, 6, 4)
        self._list_layout.setSpacing(6)
        self._list_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self._scroll.setWidget(self._container)
        self.add_widget(self._scroll, stretch=1)

        self._controller.tasksUpdated.connect(self._rebuild)
        self._rebuild()

    def _rebuild(self) -> None:
        _clear_layout_widgets(self._list_layout)

        color_map = {
            "completed": "#34D399",
            "active": "#22E6F5",
            "pending": "#FBBF24",
            "not_connected": "#7A8CA8",
        }
        label_map = {
            "completed": "DONE",
            "active": "ACTIVE",
            "pending": "QUEUED",
            "not_connected": "PENDING",
        }

        for task in self._controller.backend.tasks[:12]:
            row = QFrame()
            row.setObjectName("SubCard")
            rl = QVBoxLayout(row)
            rl.setContentsMargins(10, 7, 10, 7)
            rl.setSpacing(3)

            top = QHBoxLayout()
            t_lbl = QLabel(task.title)
            t_lbl.setStyleSheet("font-weight: 600; font-size: 12px;")
            top.addWidget(t_lbl, stretch=1)
            top.addWidget(
                StatusBadge(
                    label_map.get(task.status, task.status.upper()),
                    color_map.get(task.status, "#7A8CA8"),
                )
            )
            rl.addLayout(top)

            d_lbl = QLabel(task.detail)
            d_lbl.setWordWrap(True)
            d_lbl.setObjectName("MutedLabel")
            d_lbl.setStyleSheet("font-size: 11px;")
            rl.addWidget(d_lbl)
            self._list_layout.addWidget(row)


class SystemStatusPanel(GlassPanel):
    """Real Windows 11 hardware telemetry panel (stdlib ctypes, zero fake data)."""

    def __init__(self, controller: AppController, show_charts: bool = True, parent: QWidget | None = None) -> None:
        super().__init__(
            title="PC System Status",
            badge="LIVE",
            badge_color="#34D399",
            parent=parent,
        )
        self._controller = controller
        self._show_charts = show_charts

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)

        self._cpu_val = QLabel("--%")
        self._cpu_val.setObjectName("MetricValue")
        self._ram_val = QLabel("--%")
        self._ram_val.setObjectName("MetricValue")
        self._disk_val = QLabel("--%")
        self._bat_val = QLabel("N/A")

        cpu_box = self._metric_card("CPU LOAD", self._cpu_val)
        ram_box = self._metric_card("MEMORY", self._ram_val)
        grid.addWidget(cpu_box, 0, 0)
        grid.addWidget(ram_box, 0, 1)
        self.add_layout(grid)

        if show_charts:
            self._cpu_chart = SparklineChart(controller.appearance.accent_color)
            self._ram_chart = SparklineChart(controller.appearance.secondary_accent)
            self.add_widget(self._cpu_chart)
        else:
            self._cpu_chart = None
            self._ram_chart = None

        disk_row = QHBoxLayout()
        disk_lbl = QLabel("SYSTEM DRIVE")
        disk_lbl.setObjectName("MutedLabel")
        disk_row.addWidget(disk_lbl)
        disk_row.addStretch(1)
        disk_row.addWidget(self._disk_val)
        self.add_layout(disk_row)

        self._disk_bar = QProgressBar()
        self._disk_bar.setTextVisible(False)
        self._disk_bar.setRange(0, 100)
        self.add_widget(self._disk_bar)

        meta_grid = QGridLayout()
        meta_grid.setVerticalSpacing(3)
        self._uptime_lbl = QLabel("--")
        self._os_lbl = QLabel("--")
        self._os_lbl.setObjectName("MutedLabel")
        self._bat_val.setStyleSheet("font-size: 12px; font-weight: 600;")
        self._uptime_lbl.setStyleSheet("font-size: 12px; font-weight: 600;")

        k1 = QLabel("POWER")
        k1.setObjectName("MutedLabel")
        k2 = QLabel("UPTIME")
        k2.setObjectName("MutedLabel")
        meta_grid.addWidget(k1, 0, 0)
        meta_grid.addWidget(self._bat_val, 0, 1, Qt.AlignmentFlag.AlignRight)
        meta_grid.addWidget(k2, 1, 0)
        meta_grid.addWidget(self._uptime_lbl, 1, 1, Qt.AlignmentFlag.AlignRight)
        self.add_layout(meta_grid)
        self.add_widget(self._os_lbl)

        self._controller.telemetryUpdated.connect(self._update_snapshot)
        self._controller.appearanceChanged.connect(self._on_appearance)
        if controller.last_snapshot is not None:
            self._update_snapshot(controller.last_snapshot)

    @staticmethod
    def _metric_card(label: str, value_lbl: QLabel) -> QFrame:
        card = QFrame()
        card.setObjectName("SubCard")
        card.setMinimumHeight(56)
        l = QVBoxLayout(card)
        l.setContentsMargins(10, 6, 10, 6)
        l.setSpacing(2)
        k = QLabel(label)
        k.setObjectName("MutedLabel")
        k.setStyleSheet("font-size: 10px; font-weight: 700; letter-spacing: 0.9px;")
        l.addWidget(k)
        l.addWidget(value_lbl)
        return card

    def _on_appearance(self, appearance) -> None:
        if self._cpu_chart is not None:
            self._cpu_chart.set_color(appearance.accent_color)
        if self._ram_chart is not None:
            self._ram_chart.set_color(appearance.secondary_accent)

    def _update_snapshot(self, snap: SystemSnapshot) -> None:
        self._cpu_val.setText(f"{snap.cpu_percent:.0f}%" if snap.cpu_percent is not None else "N/A")
        if snap.memory_percent is not None and snap.memory_used_gb is not None and snap.memory_total_gb is not None:
            self._ram_val.setText(f"{snap.memory_percent:.0f}%")
            self._ram_val.setToolTip(f"{snap.memory_used_gb:.1f} GB / {snap.memory_total_gb:.1f} GB used")
        else:
            self._ram_val.setText("N/A")

        if snap.disk_percent is not None and snap.disk_free_gb is not None:
            self._disk_val.setText(f"{snap.disk_free_gb:.0f} GB free ({snap.disk_percent:.0f}%)")
            self._disk_bar.setValue(int(snap.disk_percent))
        else:
            self._disk_val.setText("N/A")
            self._disk_bar.setValue(0)

        if snap.battery_percent is not None:
            plugged = "AC" if snap.battery_plugged else "Battery"
            self._bat_val.setText(f"{snap.battery_percent:.0f}% ({plugged})")
        else:
            self._bat_val.setText("AC / Desktop")

        self._uptime_lbl.setText(_format_uptime(snap.uptime_seconds))
        self._os_lbl.setWordWrap(True)
        self._os_lbl.setText(f"{snap.os_label} • {snap.python_label}")

        if self._cpu_chart is not None:
            self._cpu_chart.set_values(self._controller.cpu_history)
        if self._ram_chart is not None:
            self._ram_chart.set_values(self._controller.mem_history)


class ScreenVisionPanel(GlassPanel):
    """Compact live Screen Vision preview card (opt-in, in-memory only)."""

    inspectSecurityRequested = Signal()
    openVisionCenterRequested = Signal()

    def __init__(self, controller: AppController, parent: QWidget | None = None) -> None:
        super().__init__(
            title="Screen Vision",
            badge="OPT-IN",
            badge_color="#38BDF8",
            parent=parent,
        )
        self._controller = controller

        viewport = QFrame()
        viewport.setObjectName("SubCard")
        viewport.setMinimumHeight(130)
        vl = QVBoxLayout(viewport)
        vl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        vl.setSpacing(6)

        self._thumb = QLabel()
        self._thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._thumb.setPixmap(make_icon("vision", "#38BDF8", 34).pixmap(34, 34))
        vl.addWidget(self._thumb)

        self._title_lbl = QLabel("Opt-In Capture Ready")
        self._title_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._title_lbl.setStyleSheet("font-weight: 700; font-size: 12.5px; color: #CBD5E1;")
        vl.addWidget(self._title_lbl)

        self._sub_lbl = QLabel("Click Capture Screen or Open Vision Center.\nScreenshots stay in memory only.")
        self._sub_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._sub_lbl.setWordWrap(True)
        self._sub_lbl.setObjectName("MutedLabel")
        vl.addWidget(self._sub_lbl)
        self.add_widget(viewport, stretch=1)

        btn_row = QHBoxLayout()
        cap_btn = QPushButton("Capture")
        cap_btn.setProperty("accent", True)
        cap_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cap_btn.clicked.connect(self._controller.request_screen_vision)
        btn_row.addWidget(cap_btn)

        open_btn = QPushButton("Open Center")
        open_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        open_btn.clicked.connect(self.openVisionCenterRequested.emit)
        btn_row.addWidget(open_btn)

        sec_btn = QPushButton("Policy")
        sec_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        sec_btn.clicked.connect(self.inspectSecurityRequested.emit)
        btn_row.addWidget(sec_btn)
        self.add_layout(btn_row)

        controller.visionFrameChanged.connect(self._on_frame)
        controller.visionStatusChanged.connect(self._on_status)
        if controller.current_vision_frame is not None:
            self._on_frame(controller.current_vision_frame)

    def _on_frame(self, frame: CaptureFrame | None) -> None:
        if frame is None or not frame.png_bytes:
            self._thumb.setPixmap(make_icon("vision", "#38BDF8", 34).pixmap(34, 34))
            self._title_lbl.setText("Opt-In Capture Ready")
            self._sub_lbl.setText("Click Capture Screen or Open Vision Center.\nScreenshots stay in memory only.")
            return
        pix = QPixmap()
        pix.loadFromData(frame.png_bytes, "PNG")
        if not pix.isNull():
            self._thumb.setPixmap(
                pix.scaled(280, 120, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            )
        self._title_lbl.setText(frame.source_label)
        self._sub_lbl.setText(f"{frame.width}x{frame.height} px • In-memory only")

    def _on_status(self, status: VisionStatus) -> None:
        if self.badge_label is None:
            return
        meta = {
            VisionStatus.IDLE: ("OPT-IN", "#38BDF8"),
            VisionStatus.CAPTURED: ("CAPTURED", "#22E6F5"),
            VisionStatus.ANALYZING: ("ANALYZING", "#A78BFA"),
            VisionStatus.COMPLETE: ("ANALYZED", "#34D399"),
            VisionStatus.CANCELLED: ("CANCELLED", "#FBBF24"),
            VisionStatus.ERROR: ("ERROR", "#FB7185"),
        }[status]
        self.badge_label.setText(meta[0])
        self.badge_label.set_color(meta[1])


class MemoryActivityPanel(GlassPanel):
    """Real session Activity Log + live Long-term Memory preview."""

    openMemoryRequested = Signal()

    def __init__(self, controller: AppController, parent: QWidget | None = None) -> None:
        super().__init__(
            title="Memory & Activity",
            badge="LOCAL DB",
            badge_color="#22E6F5",
            parent=parent,
        )
        self._controller = controller
        self._tabs = QTabWidget()

        # Tab 1: Real session activity feed
        act_widget = QWidget()
        act_layout = QVBoxLayout(act_widget)
        act_layout.setContentsMargins(8, 8, 8, 8)
        act_layout.setSpacing(6)

        act_hdr = QHBoxLayout()
        act_info = QLabel("Live backend events")
        act_info.setObjectName("MutedLabel")
        clear_btn = QPushButton("Clear")
        clear_btn.setFixedHeight(24)
        clear_btn.setStyleSheet("padding: 2px 10px; font-size: 11px;")
        clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        clear_btn.clicked.connect(self._controller.clear_activity)
        act_hdr.addWidget(act_info)
        act_hdr.addStretch(1)
        act_hdr.addWidget(clear_btn)
        act_layout.addLayout(act_hdr)

        self._act_scroll = _opaque_scroll_area(125)
        self._act_container = QWidget()
        self._act_container.setStyleSheet("background-color: transparent;")
        self._act_list = QVBoxLayout(self._act_container)
        self._act_list.setContentsMargins(6, 4, 6, 4)
        self._act_list.setSpacing(5)
        self._act_list.setAlignment(Qt.AlignmentFlag.AlignTop)
        self._act_scroll.setWidget(self._act_container)
        act_layout.addWidget(self._act_scroll, stretch=1)
        self._tabs.addTab(act_widget, "Activity")

        # Tab 2: Live Long-term Memory preview
        mem_widget = QWidget()
        ml = QVBoxLayout(mem_widget)
        ml.setContentsMargins(8, 8, 8, 8)
        ml.setSpacing(6)

        mem_hdr = QHBoxLayout()
        self._mem_summary = QLabel("0 saved facts")
        self._mem_summary.setObjectName("MutedLabel")
        self._mem_summary.setStyleSheet("font-size: 11px;")
        mem_hdr.addWidget(self._mem_summary)
        mem_hdr.addStretch(1)
        open_btn = QPushButton("Open Manager")
        open_btn.setFixedHeight(24)
        open_btn.setStyleSheet("padding: 2px 9px; font-size: 10.5px;")
        open_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        open_btn.clicked.connect(self.openMemoryRequested.emit)
        mem_hdr.addWidget(open_btn)
        ml.addLayout(mem_hdr)

        self._mem_scroll = _opaque_scroll_area(110)
        self._mem_container = QWidget()
        self._mem_container.setStyleSheet("background-color: transparent;")
        self._mem_list = QVBoxLayout(self._mem_container)
        self._mem_list.setContentsMargins(6, 4, 6, 4)
        self._mem_list.setSpacing(5)
        self._mem_list.setAlignment(Qt.AlignmentFlag.AlignTop)
        self._mem_scroll.setWidget(self._mem_container)
        ml.addWidget(self._mem_scroll, stretch=1)

        self._tabs.addTab(mem_widget, "Memory (0)")

        self.add_widget(self._tabs, stretch=1)
        self._controller.activityUpdated.connect(self._rebuild)
        self._controller.memoryUpdated.connect(self._rebuild_memory)
        self._rebuild()
        self._rebuild_memory()

    def _rebuild_memory(self) -> None:
        _clear_layout_widgets(self._mem_list)
        records = self._controller.list_memories()
        cnt = len(records)
        self._tabs.setTabText(1, f"Memory ({cnt})")
        self._mem_summary.setText(f"{cnt} approved • secrets blocked")
        if not records:
            empty = QLabel("No memories saved yet. Click 'Open Manager' to add one.")
            empty.setWordWrap(True)
            empty.setObjectName("MutedLabel")
            empty.setStyleSheet("font-size: 11px; padding: 8px 2px;")
            self._mem_list.addWidget(empty)
            return
        for rec in records[:5]:
            lbl = QLabel(
                f"<span style='color:#A78BFA; font-weight:700;'>[{html.escape(rec.category.upper())}]</span> "
                f"<span style='color:#CBD5E1;'>{html.escape(rec.content)}</span>"
            )
            lbl.setWordWrap(True)
            lbl.setStyleSheet("font-size: 11px; padding: 2px 0;")
            self._mem_list.addWidget(lbl)

    def _rebuild(self) -> None:
        _clear_layout_widgets(self._act_list)

        color_map = {
            "info": "#22E6F5",
            "warning": "#FBBF24",
            "error": "#FB7185",
            "security": "#F472B6",
        }
        for entry in list(self._controller.backend.activity_log)[:30]:
            lbl = QLabel()
            ts = entry.timestamp.astimezone().strftime("%H:%M:%S")
            col = color_map.get(entry.level, "#22E6F5")
            lbl.setText(
                f"<span style='color:#64748B;'>{ts}</span> "
                f"<span style='color:{col}; font-weight:700;'>[{entry.category.upper()}]</span> "
                f"<span style='color:#CBD5E1;'>{entry.message}</span>"
            )
            lbl.setWordWrap(True)
            lbl.setStyleSheet("font-size: 11px; padding: 2px 0;")
            self._act_list.addWidget(lbl)


class SecurityPanel(GlassPanel):
    """Real zero-trust permission policy summary & Emergency Kill Switch control."""

    def __init__(self, controller: AppController, parent: QWidget | None = None) -> None:
        super().__init__(
            title="Security Gate",
            badge="ZERO-TRUST",
            badge_color="#34D399",
            parent=parent,
        )
        self._controller = controller
        policy = controller.backend.policy

        tier_colors = {
            "low": "#34D399",
            "medium": "#38BDF8",
            "high": "#FBBF24",
            "critical": "#FB7185",
        }
        for tier in policy.tiers:
            row = QHBoxLayout()
            t_lbl = QLabel(tier.tier.upper())
            t_lbl.setStyleSheet("font-weight: 700; font-size: 11px;")
            row.addWidget(t_lbl)
            row.addStretch(1)
            row.addWidget(StatusBadge(tier.action.upper(), tier_colors.get(tier.tier, "#94A3B8")))
            self.add_layout(row)

        ks_note = QLabel(f"Kill-switch hotkey: {policy.kill_switch_hotkey}")
        ks_note.setObjectName("MutedLabel")
        self.add_widget(ks_note)

        self._ks_btn = QPushButton("Engage Kill Switch")
        self._ks_btn.setObjectName("KillSwitchBtn")
        self._ks_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._ks_btn.clicked.connect(self._controller.toggle_kill_switch)
        self.add_widget(self._ks_btn)

        self._sync_ks(controller.kill_switch_active)
        self._controller.killSwitchChanged.connect(self._sync_ks)

    def _sync_ks(self, active: bool) -> None:
        self._ks_btn.setProperty("engaged", active)
        self._ks_btn.setText("Release Kill Switch (ENGAGED)" if active else "Engage Kill Switch")
        self._ks_btn.style().unpolish(self._ks_btn)
        self._ks_btn.style().polish(self._ks_btn)
        if self.badge_label is not None:
            self.badge_label.setText("HALTED" if active else "ZERO-TRUST")
            self.badge_label.set_color("#FB7185" if active else "#34D399")


class LauncherPanel(GlassPanel):
    """Real safe allowlisted Windows 11 application & folder launcher."""

    def __init__(self, controller: AppController, columns: int = 2, parent: QWidget | None = None) -> None:
        super().__init__(
            title="App Launcher",
            badge="ALLOWLIST",
            badge_color="#38BDF8",
            parent=parent,
        )
        self._controller = controller
        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(8)

        items = controller.get_launcher_items()
        for idx, item in enumerate(items):
            btn = QPushButton(item.label)
            btn.setToolTip(f"{item.subtitle} ({item.target})")
            btn.setStyleSheet("padding: 6px 8px; font-size: 11.5px;")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            btn.setMinimumHeight(34)
            btn.clicked.connect(lambda _=False, k=item.key: self._controller.launch_app(k))
            grid.addWidget(btn, idx // columns, idx % columns)

        self.add_layout(grid)
