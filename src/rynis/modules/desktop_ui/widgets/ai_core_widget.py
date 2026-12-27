"""Signature RYNIS animated AI Core widget (pure QPainter, DPI-aware).

Features an original Tri-Helix Neural Lattice aesthetic with 4 distinct mode
presentations (`neural`, `orb`, `command`, `minimal`) and 6 distinct visual
states (`IDLE`, `LISTENING`, `THINKING`, `SPEAKING`, `EXECUTING`, `ERROR`).
"""

from __future__ import annotations

import math
import time

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import (
    QColor,
    QConicalGradient,
    QFont,
    QPainter,
    QPen,
    QPolygonF,
    QRadialGradient,
)
from PySide6.QtWidgets import QSizePolicy, QWidget

from rynis.core.models import AnimationIntensity, CoreState
from rynis.modules.desktop_ui.theme import STATE_META, mix_hex


class RynisCoreWidget(QWidget):
    """Animated central intelligence core shared by all four RYNIS modes."""

    def __init__(
        self,
        variant: str = "neural",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._variant = variant  # "neural" | "orb" | "command" | "minimal"
        self._state = CoreState.IDLE
        self._accent = "#22E6F5"
        self._secondary = "#8B5CF6"
        self._intensity = AnimationIntensity.CINEMATIC
        self._kill_switch = False
        self._audio_level = 0.0
        self._phase = 0.0
        self._last_tick = time.monotonic()

        # Precomputed pseudo-3D Fibonacci sphere nodes for neural lattice
        self._nodes: list[tuple[float, float, float]] = []
        node_count = 34 if variant == "neural" else 28
        golden = math.pi * (3.0 - math.sqrt(5.0))
        for i in range(node_count):
            y = 1.0 - (i / float(node_count - 1)) * 2.0
            radius = math.sqrt(max(0.0, 1.0 - y * y))
            theta = golden * i
            self._nodes.append((math.cos(theta) * radius, y, math.sin(theta) * radius))

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._on_tick)
        self._apply_timer_rate()

        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        if variant == "neural":
            self.setMinimumSize(260, 260)
        elif variant == "orb":
            self.setMinimumSize(280, 280)
        elif variant == "command":
            self.setMinimumSize(88, 88)
        else:
            self.setMinimumSize(96, 96)

    def sizeHint(self) -> QSize:
        return {
            "neural": QSize(380, 380),
            "orb": QSize(420, 420),
            "command": QSize(116, 116),
            "minimal": QSize(130, 130),
        }.get(self._variant, QSize(240, 240))

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def set_state(self, state: CoreState) -> None:
        if state != self._state:
            self._state = state
            self.update()

    def set_colors(self, accent: str, secondary: str) -> None:
        self._accent = accent
        self._secondary = secondary
        self.update()

    def set_animation_intensity(self, intensity: AnimationIntensity) -> None:
        self._intensity = intensity
        self._apply_timer_rate()
        self.update()

    def set_kill_switch(self, active: bool) -> None:
        self._kill_switch = active
        self._apply_timer_rate()
        self.update()

    def set_audio_level(self, level: float) -> None:
        """Modulate core aura/orb scale gently with real microphone RMS energy."""
        self._audio_level = max(0.0, min(1.0, float(level)))
        self.update()

    # ------------------------------------------------------------------
    # Animation loop
    # ------------------------------------------------------------------
    def _apply_timer_rate(self) -> None:
        fps = self._intensity.fps
        if fps <= 0 or self._kill_switch:
            self._timer.stop()
            return
        self._last_tick = time.monotonic()
        self._timer.start(max(16, int(1000 / fps)))

    def _on_tick(self) -> None:
        now = time.monotonic()
        dt = min(0.08, max(0.001, now - self._last_tick))
        self._last_tick = now
        speed = {
            CoreState.IDLE: 0.72,
            CoreState.LISTENING: 1.45,
            CoreState.THINKING: 2.35,
            CoreState.SPEAKING: 1.85,
            CoreState.EXECUTING: 2.05,
            CoreState.ERROR: 1.05,
        }.get(self._state, 0.8)
        self._phase += dt * speed
        self.update()

    def _state_palette(self) -> tuple[QColor, QColor, QColor]:
        if self._kill_switch:
            return QColor("#64748B"), QColor("#94A3B8"), QColor("#FB7185")
        if self._state == CoreState.IDLE:
            return QColor(self._accent), QColor(self._secondary), QColor("#CBD5E1")
        if self._state == CoreState.LISTENING:
            return QColor(mix_hex(self._accent, "#38BDF8", 0.45)), QColor("#22E6F5"), QColor("#E0F2FE")
        if self._state == CoreState.THINKING:
            return QColor("#A78BFA"), QColor(self._accent), QColor("#DDD6FE")
        if self._state == CoreState.SPEAKING:
            return QColor("#5EEAD4"), QColor(self._accent), QColor("#E2E8F0")
        if self._state == CoreState.EXECUTING:
            return QColor("#34D399"), QColor(self._accent), QColor("#D1FAE5")
        return QColor("#FB7185"), QColor("#F59E0B"), QColor("#FFE4E6")

    # ------------------------------------------------------------------
    # Painting
    # ------------------------------------------------------------------
    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        w = float(self.width())
        h = float(self.height())
        cx = w / 2.0
        cy = h / 2.0
        radius = min(w, h) * 0.42
        if radius < 18:
            painter.end()
            return

        primary, secondary, silver = self._state_palette()
        t = self._phase

        # Ambient halo backdrop
        halo = QRadialGradient(QPointF(cx, cy), radius * 1.18)
        pulse = 0.08 * math.sin(t * 2.0) + self._audio_level * 0.14
        h_primary = QColor(primary)
        h_primary.setAlphaF(max(0.06, min(0.32, 0.18 + pulse)))
        h_sec = QColor(secondary)
        h_sec.setAlphaF(0.08)
        h_zero = QColor(primary)
        h_zero.setAlphaF(0.0)
        halo.setColorAt(0.0, h_primary)
        halo.setColorAt(0.55, h_sec)
        halo.setColorAt(1.0, h_zero)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(halo)
        painter.drawEllipse(QPointF(cx, cy), radius * 1.18, radius * 1.18)

        if self._variant == "orb":
            self._draw_orb(painter, cx, cy, radius, t, primary, secondary, silver)
        elif self._variant in ("command", "minimal"):
            self._draw_compact(painter, cx, cy, radius, t, primary, secondary, silver)
        else:
            self._draw_neural(painter, cx, cy, radius, t, primary, secondary, silver)

        # Crisp center label only for large hero variants
        if self._variant in ("neural", "orb") and radius >= 95:
            label_text = "HALTED" if self._kill_switch else STATE_META[self._state][0]
            font = QFont("Segoe UI Variable Display", max(9, int(radius * 0.075)))
            font.setBold(True)
            font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 3.0)
            painter.setFont(font)
            text_col = QColor(silver)
            text_col.setAlphaF(0.88)
            painter.setPen(text_col)
            label_rect = QRectF(cx - radius, cy + radius * 0.78, radius * 2.0, 24.0)
            painter.drawText(label_rect, Qt.AlignmentFlag.AlignCenter, label_text)

        painter.end()

    def _draw_neural(
        self,
        p: QPainter,
        cx: float,
        cy: float,
        r: float,
        t: float,
        primary: QColor,
        secondary: QColor,
        silver: QColor,
    ) -> None:
        # Subtle circular futuristic HUD degree dial around core
        dial_ticks = 72
        for i in range(dial_ticks):
            ang = math.radians(i * (360.0 / dial_ticks) + t * 5.0)
            major = (i % 6 == 0)
            tc = QColor(primary if major else silver)
            tc.setAlphaF(0.32 if major else 0.11)
            p.setPen(QPen(tc, 1.4 if major else 0.8))
            inner = r * (1.03 if major else 1.06)
            outer = r * 1.11
            p.drawLine(
                QPointF(cx + math.cos(ang) * inner, cy + math.sin(ang) * inner),
                QPointF(cx + math.cos(ang) * outer, cy + math.sin(ang) * outer),
            )

        # Outer asymmetric filament arcs
        arc_specs = (
            (r * 0.92, t * 28.0, 110, 1.8, primary, 0.55),
            (r * 0.92, t * 28.0 + 180.0, 75, 1.4, secondary, 0.45),
            (r * 0.80, -t * 42.0, 140, 1.2, silver, 0.28),
            (r * 0.72, t * 55.0 + 40.0, 95, 1.5, primary, 0.35),
        )
        for rad, start_deg, span_deg, width, col, alpha in arc_specs:
            c = QColor(col)
            c.setAlphaF(alpha)
            pen = QPen(c, width)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            rect = QRectF(cx - rad, cy - rad, rad * 2.0, rad * 2.0)
            p.drawArc(rect, int(start_deg * 16), int(span_deg * 16))

        # State-specific outer harmonic ripples
        if self._state in (CoreState.LISTENING, CoreState.SPEAKING, CoreState.ERROR):
            wave_count = 3
            for i in range(wave_count):
                prog = (t * 0.65 + i / wave_count) % 1.0
                if self._state == CoreState.LISTENING:
                    prog = 1.0 - prog  # inward ripple when listening
                wave_r = r * (0.48 + prog * 0.56)
                wc = QColor(primary)
                wc.setAlphaF((1.0 - abs(prog * 2.0 - 1.0)) * 0.42)
                p.setPen(QPen(wc, 1.4))
                p.drawEllipse(QPointF(cx, cy), wave_r, wave_r)

        # Executing precision ticks around rim
        if self._state == CoreState.EXECUTING:
            tick_count = 24
            for i in range(tick_count):
                ang = math.radians(i * (360.0 / tick_count) + t * 50.0)
                active = ((i - int(t * 14)) % tick_count) < 6
                tc = QColor(primary if active else silver)
                tc.setAlphaF(0.9 if active else 0.16)
                p.setPen(QPen(tc, 2.2 if active else 1.2))
                inner = r * 0.96
                outer = r * (1.05 if active else 1.01)
                p.drawLine(
                    QPointF(cx + math.cos(ang) * inner, cy + math.sin(ang) * inner),
                    QPointF(cx + math.cos(ang) * outer, cy + math.sin(ang) * outer),
                )

        # Project rotating 3D neural lattice nodes
        rot_y = t * 0.55
        rot_x = math.sin(t * 0.35) * 0.45 + 0.25
        cy_sin, cy_cos = math.sin(rot_y), math.cos(rot_y)
        cx_sin, cx_cos = math.sin(rot_x), math.cos(rot_x)
        shell_r = r * (0.58 + 0.03 * math.sin(t * 2.6))

        projected: list[tuple[float, float, float]] = []
        for nx, ny, nz in self._nodes:
            # Rotate Y
            x1 = nx * cy_cos - nz * cy_sin
            z1 = nx * cy_sin + nz * cy_cos
            # Rotate X
            y2 = ny * cx_cos - z1 * cx_sin
            z2 = ny * cx_sin + z1 * cx_cos
            scale = 1.0 / (2.35 - z2 * 0.68)
            px = cx + x1 * shell_r * scale * 2.15
            py = cy + y2 * shell_r * scale * 2.15
            projected.append((px, py, z2))

        # Neural synapses
        max_dist = r * (0.48 if self._state == CoreState.THINKING else 0.40)
        max_dist_sq = max_dist * max_dist
        for i in range(len(projected)):
            x1, y1, z1 = projected[i]
            for j in range(i + 1, len(projected)):
                x2, y2, z2 = projected[j]
                dx = x2 - x1
                dy = y2 - y1
                dsq = dx * dx + dy * dy
                if dsq < max_dist_sq:
                    strength = 1.0 - math.sqrt(dsq) / max_dist
                    depth = (z1 + z2 + 2.0) / 4.0
                    pulse_syn = 0.7 + 0.3 * math.sin(t * 4.5 + i + j)
                    col = QColor(secondary if (i + j) % 3 == 0 else primary)
                    col.setAlphaF(min(0.85, strength * (0.18 + 0.48 * depth) * pulse_syn))
                    p.setPen(QPen(col, 0.9 + strength * 0.9))
                    p.drawLine(QPointF(x1, y1), QPointF(x2, y2))

        # Neural nodes
        for idx, (px, py, pz) in enumerate(projected):
            depth = max(0.0, min(1.0, (pz + 1.0) / 2.0))
            node_r = (1.8 + depth * 3.0) * (1.18 if self._state == CoreState.THINKING else 1.0)
            nc = QColor(silver if depth > 0.72 else primary)
            nc.setAlphaF(0.28 + depth * 0.72)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(nc)
            p.drawEllipse(QPointF(px, py), node_r, node_r)
            if idx % 5 == 0 and depth > 0.5:
                gc = QColor(secondary)
                gc.setAlphaF(0.26)
                p.setBrush(gc)
                p.drawEllipse(QPointF(px, py), node_r * 2.2, node_r * 2.2)

        # Signature faceted RYNIS inner diamond core
        self._draw_prism_core(p, cx, cy, r * 0.23, t, primary, secondary, silver)

    def _draw_orb(
        self,
        p: QPainter,
        cx: float,
        cy: float,
        r: float,
        t: float,
        primary: QColor,
        secondary: QColor,
        silver: QColor,
    ) -> None:
        breathe = 1.0 + 0.045 * math.sin(t * (3.2 if self._state == CoreState.SPEAKING else 1.9))
        breathe += self._audio_level * 0.14
        orb_r = r * 0.68 * breathe

        # Layered plasma aura
        outer_grad = QRadialGradient(QPointF(cx - orb_r * 0.22, cy - orb_r * 0.22), orb_r * 1.45)
        c0 = QColor(silver)
        c0.setAlphaF(0.92)
        c1 = QColor(primary)
        c1.setAlphaF(0.70)
        c2 = QColor(secondary)
        c2.setAlphaF(0.42)
        c3 = QColor("#050914")
        c3.setAlphaF(0.05)
        outer_grad.setColorAt(0.0, c0)
        outer_grad.setColorAt(0.28, c1)
        outer_grad.setColorAt(0.68, c2)
        outer_grad.setColorAt(1.0, c3)

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(outer_grad)
        p.drawEllipse(QPointF(cx, cy), orb_r, orb_r)

        # Conical holographic swirl shell
        conical = QConicalGradient(QPointF(cx, cy), t * 65.0)
        sw1 = QColor(primary)
        sw1.setAlphaF(0.55)
        sw2 = QColor(secondary)
        sw2.setAlphaF(0.25)
        sw3 = QColor(silver)
        sw3.setAlphaF(0.40)
        conical.setColorAt(0.0, sw1)
        conical.setColorAt(0.35, sw2)
        conical.setColorAt(0.70, sw3)
        conical.setColorAt(1.0, sw1)
        p.setPen(QPen(conical, 2.6))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QPointF(cx, cy), orb_r * 1.02, orb_r * 1.02)

        # Audio-reactive floating latitude ribbons
        ribbon_count = 4
        for i in range(ribbon_count):
            amp = r * (0.045 if self._state == CoreState.IDLE else 0.085)
            phase_off = i * 1.15
            points: list[QPointF] = []
            steps = 64
            base_r = orb_r * (0.86 + i * 0.11)
            for s in range(steps + 1):
                ang = (s / steps) * math.tau
                mod = math.sin(ang * (3 + i) + t * (2.6 + i * 0.4) + phase_off) * amp
                mod += math.cos(ang * 5 - t * 1.9) * (amp * 0.35)
                rr = base_r + mod
                points.append(QPointF(cx + math.cos(ang) * rr, cy + math.sin(ang) * rr))
            rc = QColor(primary if i % 2 == 0 else secondary)
            rc.setAlphaF(max(0.14, 0.50 - i * 0.10))
            p.setPen(QPen(rc, 1.5 - i * 0.2))
            p.drawPolyline(QPolygonF(points))

        # Orbiting tilted energy rings
        for idx, (tilt, speed, col) in enumerate(((-22, 1.1, primary), (28, -0.85, silver))):
            p.save()
            p.translate(cx, cy)
            p.rotate(tilt + math.sin(t * 0.4 + idx) * 8.0)
            rc = QColor(col)
            rc.setAlphaF(0.36)
            p.setPen(QPen(rc, 1.4))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(QPointF(0, 0), orb_r * 1.24, orb_r * 0.40)
            # Orbiting photon dot
            ang = t * speed * 1.8 + idx * 2.1
            px = math.cos(ang) * orb_r * 1.24
            py = math.sin(ang) * orb_r * 0.40
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(silver))
            p.drawEllipse(QPointF(px, py), 3.6, 3.6)
            p.restore()

    def _draw_compact(
        self,
        p: QPainter,
        cx: float,
        cy: float,
        r: float,
        t: float,
        primary: QColor,
        secondary: QColor,
        silver: QColor,
    ) -> None:
        # Clean dual arc rings for Command Center & Minimal Mode
        c1 = QColor(primary)
        c1.setAlphaF(0.75)
        p.setPen(QPen(c1, 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.setBrush(Qt.BrushStyle.NoBrush)
        outer = QRectF(cx - r * 0.88, cy - r * 0.88, r * 1.76, r * 1.76)
        p.drawArc(outer, int(t * 48 * 16), 130 * 16)
        p.drawArc(outer, int((t * 48 + 180) * 16), 95 * 16)

        c2 = QColor(secondary)
        c2.setAlphaF(0.55)
        p.setPen(QPen(c2, 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        inner = QRectF(cx - r * 0.64, cy - r * 0.64, r * 1.28, r * 1.28)
        p.drawArc(inner, int(-t * 68 * 16), 210 * 16)

        self._draw_prism_core(p, cx, cy, r * 0.36, t, primary, secondary, silver)

    def _draw_prism_core(
        self,
        p: QPainter,
        cx: float,
        cy: float,
        r: float,
        t: float,
        primary: QColor,
        secondary: QColor,
        silver: QColor,
    ) -> None:
        # Bright inner core glow
        core_grad = QRadialGradient(QPointF(cx, cy), r * 1.9)
        g0 = QColor(silver)
        g0.setAlphaF(0.95)
        g1 = QColor(primary)
        g1.setAlphaF(0.65)
        g2 = QColor(secondary)
        g2.setAlphaF(0.0)
        core_grad.setColorAt(0.0, g0)
        core_grad.setColorAt(0.45, g1)
        core_grad.setColorAt(1.0, g2)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(core_grad)
        p.drawEllipse(QPointF(cx, cy), r * 1.9, r * 1.9)

        # Rotating faceted diamond
        p.save()
        p.translate(cx, cy)
        p.rotate(math.sin(t * 0.9) * 12.0 if self._state != CoreState.EXECUTING else t * 42.0)
        scale = 1.0 + 0.08 * math.sin(t * 3.0)
        d = r * scale
        poly = QPolygonF(
            [QPointF(0, -d), QPointF(d * 0.78, 0), QPointF(0, d), QPointF(-d * 0.78, 0)]
        )
        p.setPen(QPen(silver, 1.5))
        fill = QColor(primary)
        fill.setAlphaF(0.32)
        p.setBrush(fill)
        p.drawPolygon(poly)

        inner_poly = QPolygonF(
            [
                QPointF(0, -d * 0.52),
                QPointF(d * 0.40, 0),
                QPointF(0, d * 0.52),
                QPointF(-d * 0.40, 0),
            ]
        )
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(silver)
        p.drawPolygon(inner_poly)
        p.restore()
