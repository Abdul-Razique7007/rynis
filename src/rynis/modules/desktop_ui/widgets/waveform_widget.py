"""Real-time audio waveform visualizer widget (state-reactive preview)."""

from __future__ import annotations

import math
import time

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QLinearGradient, QPainter
from PySide6.QtWidgets import QSizePolicy, QWidget

from rynis.core.models import AnimationIntensity, CoreState


class WaveformWidget(QWidget):
    """Smooth symmetric capsule-bar waveform visualizer."""

    def __init__(self, bar_count: int = 28, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._bar_count = bar_count
        self._accent = "#22E6F5"
        self._secondary = "#8B5CF6"
        self._state = CoreState.IDLE
        self._intensity = AnimationIntensity.CINEMATIC
        self._kill_switch = False
        self._phase = 0.0
        self._live_level: float | None = None
        self._last_tick = time.monotonic()

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._apply_timer()

        self.setMinimumHeight(44)
        self.setMaximumHeight(76)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_state(self, state: CoreState) -> None:
        self._state = state
        self.update()

    def set_colors(self, accent: str, secondary: str) -> None:
        self._accent = accent
        self._secondary = secondary
        self.update()

    def set_animation_intensity(self, intensity: AnimationIntensity) -> None:
        self._intensity = intensity
        self._apply_timer()
        self.update()

    def set_kill_switch(self, active: bool) -> None:
        self._kill_switch = active
        self._apply_timer()
        self.update()

    def set_live_level(self, level: float) -> None:
        """Feed real normalized microphone RMS energy (0.0..1.0) into waveform."""
        clamped = max(0.0, min(1.0, float(level)))
        self._live_level = clamped if clamped > 0.005 else None
        self.update()

    def _apply_timer(self) -> None:
        fps = self._intensity.fps
        if fps <= 0 or self._kill_switch:
            self._timer.stop()
            return
        self._last_tick = time.monotonic()
        self._timer.start(max(16, int(1000 / min(fps, 45))))

    def _tick(self) -> None:
        now = time.monotonic()
        dt = min(0.08, max(0.001, now - self._last_tick))
        self._last_tick = now
        rate = {
            CoreState.IDLE: 1.5,
            CoreState.LISTENING: 4.2,
            CoreState.THINKING: 5.5,
            CoreState.SPEAKING: 6.4,
            CoreState.EXECUTING: 4.8,
            CoreState.ERROR: 2.2,
        }.get(self._state, 1.8)
        self._phase += dt * rate
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        w = float(self.width())
        h = float(self.height())
        if w < 40 or h < 20:
            painter.end()
            return

        mid_y = h / 2.0
        gap = max(3.0, w / (self._bar_count * 2.15))
        bar_w = max(2.2, (w - gap * (self._bar_count - 1)) / self._bar_count)
        max_bar_h = h * 0.84

        primary = QColor("#FB7185" if self._state == CoreState.ERROR else self._accent)
        secondary = QColor("#F59E0B" if self._state == CoreState.ERROR else self._secondary)
        if self._kill_switch:
            primary = QColor("#475569")
            secondary = QColor("#334155")

        grad = QLinearGradient(0, 0, w, 0)
        grad.setColorAt(0.0, secondary)
        grad.setColorAt(0.5, primary)
        grad.setColorAt(1.0, secondary)

        energy = {
            CoreState.IDLE: 0.16,
            CoreState.LISTENING: 0.42,
            CoreState.THINKING: 0.50,
            CoreState.SPEAKING: 0.90,
            CoreState.EXECUTING: 0.56,
            CoreState.ERROR: 0.34,
        }.get(self._state, 0.18)
        if self._live_level is not None and not self._kill_switch:
            energy = max(0.18, min(1.0, self._live_level * 1.15 + 0.12))
        if self._kill_switch:
            energy = 0.08

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(grad)

        for i in range(self._bar_count):
            norm = (i / max(1, self._bar_count - 1)) * 2.0 - 1.0
            envelope = max(0.18, 1.0 - norm * norm * 0.82)
            wave = (
                0.55
                + 0.30 * math.sin(self._phase + i * 0.58)
                + 0.15 * math.cos(self._phase * 1.65 - i * 0.92)
            )
            bar_h = max(4.0, max_bar_h * envelope * wave * energy)
            x = i * (bar_w + gap)
            rect = QRectF(x, mid_y - bar_h / 2.0, bar_w, bar_h)
            painter.drawRoundedRect(rect, bar_w / 2.0, bar_w / 2.0)

        painter.end()
