"""Visual miniature preview cards for RYNIS's four switchable interface modes."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import QFrame, QLabel, QSizePolicy, QVBoxLayout, QWidget

from rynis.core.models import InterfaceMode

MODE_DESCRIPTIONS: dict[InterfaceMode, tuple[str, str]] = {
    InterfaceMode.NEURAL: (
        "NEURAL MODE",
        "Hero animated neural lattice core with floating glassmorphic telemetry panels.",
    ),
    InterfaceMode.ORB: (
        "ORB MODE",
        "Voice-first holographic energy sphere with minimal futuristic wave layout.",
    ),
    InterfaceMode.COMMAND: (
        "COMMAND CENTER",
        "Tactical multi-panel dashboard for tasks, live telemetry, vision & security.",
    ),
    InterfaceMode.MINIMAL: (
        "MINIMAL MODE",
        "Clean, compact AI assistant with lightweight core and streamlined controls.",
    ),
}


class _MiniLayoutPreview(QWidget):
    def __init__(self, mode: InterfaceMode, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._mode = mode
        self._accent = "#22E6F5"
        self._secondary = "#8B5CF6"
        self.setFixedHeight(112)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_colors(self, accent: str, secondary: str) -> None:
        self._accent = accent
        self._secondary = secondary
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        w = float(self.width())
        h = float(self.height())
        bg_rect = QRectF(0, 0, w, h)

        bg = QLinearGradient(0, 0, w, h)
        bg.setColorAt(0.0, QColor("#050914"))
        bg.setColorAt(1.0, QColor("#0D1830"))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(bg)
        p.drawRoundedRect(bg_rect, 9, 9)

        ac = QColor(self._accent)
        sc = QColor(self._secondary)
        panel_bg = QColor(148, 197, 255, 22)
        panel_bd = QColor(203, 213, 225, 42)

        def draw_box(x: float, y: float, bw: float, bh: float, accent_border: bool = False) -> None:
            p.setBrush(panel_bg)
            p.setPen(QPen(QColor(ac.red(), ac.green(), ac.blue(), 120) if accent_border else panel_bd, 1.0))
            p.drawRoundedRect(QRectF(x, y, bw, bh), 5, 5)

        if self._mode == InterfaceMode.NEURAL:
            draw_box(8, 10, w * 0.24, h - 20)
            draw_box(w * 0.76 - 8, 10, w * 0.24, h - 20)
            draw_box(w * 0.29, h - 24, w * 0.42, 14, accent_border=True)
            cx, cy = w * 0.5, h * 0.44
            glow = QRadialGradient(QPointF(cx, cy), 28)
            glow.setColorAt(0.0, QColor(ac.red(), ac.green(), ac.blue(), 170))
            glow.setColorAt(0.6, QColor(sc.red(), sc.green(), sc.blue(), 60))
            glow.setColorAt(1.0, QColor(0, 0, 0, 0))
            p.setBrush(glow)
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(QPointF(cx, cy), 28, 28)
            p.setPen(QPen(ac, 1.6))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(QPointF(cx, cy), 19, 19)
            p.drawEllipse(QPointF(cx, cy), 11, 11)

        elif self._mode == InterfaceMode.ORB:
            cx, cy = w * 0.5, h * 0.45
            glow = QRadialGradient(QPointF(cx, cy), 34)
            glow.setColorAt(0.0, QColor(241, 245, 249, 200))
            glow.setColorAt(0.35, QColor(ac.red(), ac.green(), ac.blue(), 150))
            glow.setColorAt(0.75, QColor(sc.red(), sc.green(), sc.blue(), 75))
            glow.setColorAt(1.0, QColor(0, 0, 0, 0))
            p.setBrush(glow)
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(QPointF(cx, cy), 34, 34)
            p.setPen(QPen(QColor(226, 232, 240, 120), 1.0))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(QPointF(cx, cy), 40, 12)
            # Minimal waveform ribbon
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(ac)
            for i in range(13):
                bx = w * 0.24 + i * (w * 0.52 / 13)
                bh = 4 + (abs(6 - i) * -1 + 6) * 1.4
                p.drawRoundedRect(QRectF(bx, h - 18 - bh / 2, 3, bh), 1.5, 1.5)

        elif self._mode == InterfaceMode.COMMAND:
            col_w = (w - 28) / 3.0
            draw_box(8, 10, col_w, h * 0.45)
            draw_box(8, h * 0.55 + 6, col_w, h * 0.35)
            draw_box(14 + col_w, 10, col_w, h * 0.30, accent_border=True)
            draw_box(14 + col_w, h * 0.42 + 6, col_w, h * 0.48)
            draw_box(20 + col_w * 2, 10, col_w, h * 0.42)
            draw_box(20 + col_w * 2, h * 0.54 + 6, col_w, h * 0.36)
            # Mini core indicator
            p.setPen(QPen(ac, 1.5))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(QPointF(14 + col_w + col_w * 0.5, 25), 9, 9)

        else:  # MINIMAL
            draw_box(w * 0.16, 10, w * 0.68, h - 20, accent_border=True)
            p.setPen(QPen(ac, 1.6))
            p.setBrush(QColor(ac.red(), ac.green(), ac.blue(), 40))
            p.drawEllipse(QPointF(w * 0.5, 29), 9, 9)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(203, 213, 225, 50))
            p.drawRoundedRect(QRectF(w * 0.23, 47, w * 0.50, 9), 4, 4)
            p.drawRoundedRect(QRectF(w * 0.23, 61, w * 0.38, 9), 4, 4)
            p.setBrush(QColor(ac.red(), ac.green(), ac.blue(), 75))
            p.drawRoundedRect(QRectF(w * 0.23, 79, w * 0.54, 12), 5, 5)

        p.end()


class ModePreviewCard(QFrame):
    """Clickable Appearance switcher card displaying a live mode preview."""

    selected = Signal(object)  # InterfaceMode

    def __init__(self, mode: InterfaceMode, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.mode = mode
        self._active = False
        self._accent = "#22E6F5"
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setObjectName("GlassPanel")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        self._preview = _MiniLayoutPreview(mode)
        layout.addWidget(self._preview)

        title, desc = MODE_DESCRIPTIONS[mode]
        self._title_lbl = QLabel(title)
        self._title_lbl.setStyleSheet("font-size: 12px; font-weight: 700; letter-spacing: 1.2px;")
        layout.addWidget(self._title_lbl)

        desc_lbl = QLabel(desc)
        desc_lbl.setWordWrap(True)
        desc_lbl.setObjectName("MutedLabel")
        layout.addWidget(desc_lbl)

        self._badge = QLabel("ACTIVE")
        self._badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self._badge)
        self._refresh_style()

    def set_state(self, active: bool, accent: str, secondary: str) -> None:
        self._active = active
        self._accent = accent
        self._preview.set_colors(accent, secondary)
        self._refresh_style()

    def _refresh_style(self) -> None:
        if self._active:
            self.setObjectName("GlassPanelAccent")
            qc = QColor(self._accent)
            self._badge.setText("ACTIVE MODE")
            self._badge.setStyleSheet(
                f"background: rgba({qc.red()}, {qc.green()}, {qc.blue()}, 0.22); "
                f"border: 1px solid rgba({qc.red()}, {qc.green()}, {qc.blue()}, 0.70); "
                f"color: #F8FAFC; border-radius: 8px; padding: 3px 8px; "
                f"font-size: 10px; font-weight: 700; letter-spacing: 1px;"
            )
        else:
            self.setObjectName("GlassPanel")
            self._badge.setText("SELECT MODE")
            self._badge.setStyleSheet(
                "background: rgba(203, 213, 225, 0.08); border: 1px solid rgba(203, 213, 225, 0.16); "
                "color: #94A3B8; border-radius: 8px; padding: 3px 8px; "
                "font-size: 10px; font-weight: 600; letter-spacing: 1px;"
            )
        self.style().unpolish(self)
        self.style().polish(self)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.selected.emit(self.mode)
        super().mousePressEvent(event)
