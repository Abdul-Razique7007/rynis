"""Interactive fullscreen cyan-crosshair region selector overlay (multi-monitor safe)."""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QWidget


class RegionSelectorOverlay(QWidget):
    """Lets the user drag a rectangle over a frozen in-memory screen snapshot."""

    regionSelected = Signal(QRect)
    cancelled = Signal()

    def __init__(self, snapshot: QPixmap, geometry: QRect, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._snapshot = snapshot
        self._origin: QPoint | None = None
        self._current: QPoint | None = None

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setGeometry(geometry)

    def _selection_rect(self) -> QRect:
        if self._origin is None or self._current is None:
            return QRect()
        return QRect(self._origin, self._current).normalized()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.RightButton:
            self.cancelled.emit()
            self.close()
            return
        if event.button() == Qt.MouseButton.LeftButton:
            self._origin = event.position().toPoint()
            self._current = self._origin
            self.update()

    def mouseMoveEvent(self, event) -> None:
        if self._origin is not None:
            self._current = event.position().toPoint()
            self.update()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._origin is not None:
            rect = self._selection_rect()
            self._origin = None
            if rect.width() >= 12 and rect.height() >= 12:
                self.regionSelected.emit(rect)
            else:
                self.cancelled.emit()
            self.close()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.cancelled.emit()
            self.close()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.drawPixmap(self.rect(), self._snapshot)

        # Dark translucent privacy scrim
        p.fillRect(self.rect(), QColor(5, 9, 20, 145))

        rect = self._selection_rect()
        if not rect.isNull() and rect.width() > 2 and rect.height() > 2:
            # Reveal crisp original pixels inside dragged region
            sx = self._snapshot.width() / max(1, self.width())
            sy = self._snapshot.height() / max(1, self.height())
            src_rect = QRect(
                int(rect.x() * sx),
                int(rect.y() * sy),
                int(rect.width() * sx),
                int(rect.height() * sy),
            )
            p.drawPixmap(rect, self._snapshot, src_rect)
            p.setPen(QPen(QColor("#22E6F5"), 2.0))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(rect)

            dim_text = f"{int(rect.width() * sx)} x {int(rect.height() * sy)} px"
            p.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
            badge_y = rect.top() - 26 if rect.top() > 30 else rect.bottom() + 6
            badge_rect = QRect(rect.left(), badge_y, 130, 22)
            p.fillRect(badge_rect, QColor(5, 9, 20, 220))
            p.setPen(QColor("#22E6F5"))
            p.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, dim_text)
        else:
            p.setFont(QFont("Segoe UI", 13, QFont.Weight.Bold))
            p.setPen(QColor("#F1F5F9"))
            p.drawText(
                self.rect(),
                Qt.AlignmentFlag.AlignCenter,
                "Drag to select region to capture  •  Press ESC or Right-Click to cancel",
            )
        p.end()
