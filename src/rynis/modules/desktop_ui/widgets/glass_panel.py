"""Reusable glassmorphic containers, status badges, and sparkline charts."""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget


class GlassPanel(QFrame):
    """Translucent frosted panel with consistent RYNIS border & padding."""

    def __init__(
        self,
        title: str | None = None,
        badge: str | None = None,
        badge_color: str = "#7A8CA8",
        accent: bool = False,
        padding: int = 14,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("GlassPanelAccent" if accent else "GlassPanel")
        self.root_layout = QVBoxLayout(self)
        self.root_layout.setContentsMargins(padding, padding, padding, padding)
        self.root_layout.setSpacing(10)

        self.header_layout: QHBoxLayout | None = None
        self.badge_label: StatusBadge | None = None
        if title:
            hdr = QHBoxLayout()
            hdr.setContentsMargins(0, 0, 0, 0)
            hdr.setSpacing(6)
            title_lbl = QLabel(title.upper())
            title_lbl.setObjectName("SectionTitle")
            title_lbl.setStyleSheet(
                "font-size: 10.5px; font-weight: 700; letter-spacing: 1.0px; color: #B8C7DC;"
            )
            title_lbl.setMinimumWidth(0)
            hdr.addWidget(title_lbl, stretch=1)
            if badge:
                self.badge_label = StatusBadge(badge, badge_color)
                hdr.addWidget(self.badge_label)
            self.root_layout.addLayout(hdr)
            self.header_layout = hdr

    def add_widget(self, widget: QWidget, stretch: int = 0) -> None:
        self.root_layout.addWidget(widget, stretch)

    def add_layout(self, layout) -> None:
        self.root_layout.addLayout(layout)


class StatusBadge(QLabel):
    """Compact pill indicator for module/state status."""

    def __init__(self, text: str, color: str = "#22E6F5", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.set_color(color)

    def set_color(self, color: str) -> None:
        qc = QColor(color)
        bg = f"rgba({qc.red()}, {qc.green()}, {qc.blue()}, 0.16)"
        bd = f"rgba({qc.red()}, {qc.green()}, {qc.blue()}, 0.48)"
        self.setStyleSheet(
            f"background-color: {bg}; border: 1px solid {bd}; color: #E2E8F0; "
            f"border-radius: 8px; padding: 2px 7px; font-size: 9px; font-weight: 700; "
            f"letter-spacing: 0.5px;"
        )


class SparklineChart(QWidget):
    """Lightweight real-data sparkline chart for CPU/RAM history."""

    def __init__(self, color: str = "#22E6F5", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._values: list[float] = []
        self._color = color
        self.setMinimumHeight(30)
        self.setMaximumHeight(52)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_values(self, values: Sequence[float]) -> None:
        self._values = list(values)
        self.update()

    def set_color(self, color: str) -> None:
        self._color = color
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        w = float(self.width())
        h = float(self.height())
        # Baseline subtle track
        p.setPen(QPen(QColor(203, 213, 225, 22), 1.0))
        p.drawLine(QPointF(0, h - 1), QPointF(w, h - 1))

        if len(self._values) < 2:
            p.end()
            return

        points: list[QPointF] = []
        n = len(self._values)
        for idx, val in enumerate(self._values):
            x = (idx / (n - 1)) * w
            clamped = max(0.0, min(100.0, val))
            y = h - 4.0 - (clamped / 100.0) * (h - 8.0)
            points.append(QPointF(x, y))

        path = QPainterPath()
        path.moveTo(points[0])
        for pt in points[1:]:
            path.lineTo(pt)

        fill_path = QPainterPath(path)
        fill_path.lineTo(w, h)
        fill_path.lineTo(0.0, h)
        fill_path.closeSubpath()

        c = QColor(self._color)
        grad = QLinearGradient(0, 0, 0, h)
        top = QColor(c)
        top.setAlphaF(0.32)
        bot = QColor(c)
        bot.setAlphaF(0.02)
        grad.setColorAt(0.0, top)
        grad.setColorAt(1.0, bot)
        p.fillPath(fill_path, grad)

        p.setPen(QPen(c, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawPath(path)

        last = points[-1]
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#F1F5F9"))
        p.drawEllipse(last, 2.8, 2.8)
        p.end()
