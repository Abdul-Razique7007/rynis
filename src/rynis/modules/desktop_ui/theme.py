"""RYNIS next-generation theme engine, color palette math, QSS & vector icons.

Deep obsidian & midnight navy surfaces paired with electric cyan, astral violet,
and cool silver accents — distinct from generic chatbot or JARVIS aesthetics.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QLinearGradient, QPainter, QPen, QPixmap, QPolygonF

from rynis.core.models import AppearanceConfig, BackgroundStyle, CoreState


@dataclass(frozen=True)
class ThemePalette:
    """Computed color palette derived from AppearanceConfig."""

    bg_deep: str
    bg_mid: str
    bg_glow: str
    surface_rgba: str
    surface_elevated_rgba: str
    surface_hover_rgba: str
    border_subtle: str
    border_accent: str
    accent: str
    secondary: str
    silver: str
    text_primary: str
    text_secondary: str
    text_muted: str
    success: str
    warning: str
    danger: str
    grid_rgba: str


BACKGROUND_PRESETS: dict[BackgroundStyle, tuple[str, str, str, str]] = {
    BackgroundStyle.OBSIDIAN: ("Obsidian Deep", "#04060A", "#080C14", "#0D1626"),
    BackgroundStyle.MIDNIGHT_NAVY: ("Midnight Navy", "#050914", "#0A1226", "#101E3A"),
    BackgroundStyle.NEBULA_DUSK: ("Nebula Dusk", "#080614", "#120C28", "#1B123A"),
    BackgroundStyle.CARBON_VOID: ("Carbon Void", "#060708", "#0C0E12", "#141820"),
}

ACCENT_SWATCHES: tuple[tuple[str, str, str], ...] = (
    ("Electric Cyan", "#22E6F5", "#8B5CF6"),
    ("Astral Violet", "#A78BFA", "#22E6F5"),
    ("Glacier Silver", "#CBD5E1", "#38BDF8"),
    ("Plasma Cobalt", "#38BDF8", "#818CF8"),
    ("Emerald Pulse", "#2DD4BF", "#38BDF8"),
    ("Rose Aurora", "#F472B6", "#8B5CF6"),
)

STATE_META: dict[CoreState, tuple[str, str, str]] = {
    CoreState.IDLE: ("IDLE", "#22E6F5", "Standby — awaiting instruction"),
    CoreState.LISTENING: ("LISTENING", "#38BDF8", "Audio reception active (preview)"),
    CoreState.THINKING: ("THINKING", "#A78BFA", "Neural reasoning cadence (preview)"),
    CoreState.SPEAKING: ("SPEAKING", "#5EEAD4", "Vocal synthesis cadence (preview)"),
    CoreState.EXECUTING: ("EXECUTING", "#34D399", "Precision task execution (preview)"),
    CoreState.ERROR: ("ERROR", "#FB7185", "Fault state indicator (preview)"),
}


def hex_to_rgba(hex_color: str, alpha: float) -> str:
    color = QColor(hex_color)
    a = max(0.0, min(1.0, alpha))
    return f"rgba({color.red()}, {color.green()}, {color.blue()}, {a:.3f})"


def mix_hex(c1: str, c2: str, t: float) -> str:
    a = QColor(c1)
    b = QColor(c2)
    t = max(0.0, min(1.0, t))
    r = int(a.red() + (b.red() - a.red()) * t)
    g = int(a.green() + (b.green() - a.green()) * t)
    bl = int(a.blue() + (b.blue() - a.blue()) * t)
    return f"#{r:02X}{g:02X}{bl:02X}"


def build_palette(appearance: AppearanceConfig) -> ThemePalette:
    _, bg_deep, bg_mid, bg_glow = BACKGROUND_PRESETS.get(
        appearance.background_style,
        BACKGROUND_PRESETS[BackgroundStyle.MIDNIGHT_NAVY],
    )
    accent = appearance.accent_color
    secondary = appearance.secondary_accent
    alpha = appearance.glass_opacity

    surface_base = mix_hex(bg_mid, "#1B2A4A", 0.35)
    elevated_base = mix_hex(bg_glow, "#24365C", 0.40)

    return ThemePalette(
        bg_deep=bg_deep,
        bg_mid=bg_mid,
        bg_glow=bg_glow,
        surface_rgba=hex_to_rgba(surface_base, alpha),
        surface_elevated_rgba=hex_to_rgba(elevated_base, min(0.95, alpha + 0.12)),
        surface_hover_rgba=hex_to_rgba(accent, 0.14),
        border_subtle=hex_to_rgba("#CBD5E1", 0.13),
        border_accent=hex_to_rgba(accent, 0.48),
        accent=accent,
        secondary=secondary,
        silver="#CBD5E1",
        text_primary="#F1F5F9",
        text_secondary="#B8C7DC",
        text_muted="#7A8CA8",
        success="#34D399",
        warning="#FBBF24",
        danger="#FB7185",
        grid_rgba=hex_to_rgba(accent, 0.055),
    )


def build_stylesheet(appearance: AppearanceConfig) -> str:
    """Generate clean, responsive QSS tailored to the active AppearanceConfig."""
    p = build_palette(appearance)
    accent_soft = hex_to_rgba(p.accent, 0.16)
    accent_border = hex_to_rgba(p.accent, 0.55)
    sec_soft = hex_to_rgba(p.secondary, 0.18)
    danger_soft = hex_to_rgba(p.danger, 0.16)
    danger_border = hex_to_rgba(p.danger, 0.55)
    input_bg = hex_to_rgba(p.bg_deep, 0.68)

    return f"""
QWidget {{
    color: {p.text_primary};
    font-family: "Segoe UI Variable Text", "Segoe UI", "Inter", sans-serif;
    font-size: 13px;
    background: transparent;
}}

QMainWindow {{
    background: {p.bg_deep};
}}

QLabel {{
    background: transparent;
    border: none;
}}

QLabel#TitleLabel {{
    font-family: "Segoe UI Variable Display", "Segoe UI", sans-serif;
    font-size: 18px;
    font-weight: 700;
    letter-spacing: 3px;
    color: {p.text_primary};
}}

QLabel#SectionTitle {{
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 1.6px;
    color: {p.text_secondary};
}}

QLabel#MutedLabel {{
    color: {p.text_muted};
    font-size: 12px;
}}

QLabel#MetricValue {{
    font-family: "Segoe UI Variable Display", "Segoe UI", sans-serif;
    font-size: 20px;
    font-weight: 600;
    color: {p.text_primary};
}}

QFrame#GlassPanel {{
    background-color: {p.surface_rgba};
    border: 1px solid {p.border_subtle};
    border-radius: 14px;
}}

QFrame#GlassPanelAccent {{
    background-color: {p.surface_elevated_rgba};
    border: 1px solid {p.border_accent};
    border-radius: 14px;
}}

QFrame#SubCard {{
    background-color: {hex_to_rgba(p.bg_deep, 0.42)};
    border: 1px solid {hex_to_rgba(p.silver, 0.10)};
    border-radius: 10px;
}}

QFrame#NavRail {{
    background-color: {hex_to_rgba(p.bg_deep, 0.72)};
    border-right: 1px solid {p.border_subtle};
}}

QFrame#TopBar {{
    background-color: {hex_to_rgba(p.bg_deep, 0.56)};
    border-bottom: 1px solid {p.border_subtle};
}}

QFrame#StatusBarFrame {{
    background-color: {hex_to_rgba(p.bg_deep, 0.68)};
    border-top: 1px solid {p.border_subtle};
}}

QPushButton {{
    background-color: {hex_to_rgba(p.silver, 0.08)};
    color: {p.text_primary};
    border: 1px solid {p.border_subtle};
    border-radius: 9px;
    padding: 7px 14px;
    font-weight: 600;
}}

QPushButton:hover {{
    background-color: {p.surface_hover_rgba};
    border-color: {accent_border};
}}

QPushButton:pressed {{
    background-color: {hex_to_rgba(p.accent, 0.25)};
}}

QPushButton:disabled {{
    color: {p.text_muted};
    border-color: {hex_to_rgba(p.silver, 0.06)};
    background-color: {hex_to_rgba(p.silver, 0.03)};
}}

QPushButton[accent="true"] {{
    background-color: {accent_soft};
    border: 1px solid {accent_border};
    color: {p.text_primary};
}}

QPushButton[accent="true"]:hover {{
    background-color: {hex_to_rgba(p.accent, 0.28)};
    border-color: {p.accent};
}}

QPushButton[nav="true"] {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 10px;
    padding: 9px 10px;
    text-align: left;
    color: {p.text_secondary};
    font-weight: 500;
}}

QPushButton[nav="true"]:hover {{
    background-color: {hex_to_rgba(p.silver, 0.07)};
    color: {p.text_primary};
}}

QPushButton[nav="true"][active="true"] {{
    background-color: {accent_soft};
    border: 1px solid {hex_to_rgba(p.accent, 0.42)};
    color: {p.text_primary};
    font-weight: 600;
}}

QPushButton[pill="true"] {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 14px;
    padding: 5px 12px;
    font-size: 12px;
    font-weight: 600;
    color: {p.text_secondary};
}}

QPushButton[pill="true"]:hover {{
    background-color: {hex_to_rgba(p.silver, 0.09)};
    color: {p.text_primary};
}}

QPushButton[pill="true"][active="true"] {{
    background-color: {accent_soft};
    border: 1px solid {accent_border};
    color: {p.text_primary};
}}

QPushButton#KillSwitchBtn {{
    background-color: {danger_soft};
    border: 1px solid {danger_border};
    color: #FFE4E6;
    border-radius: 9px;
    padding: 5px 12px;
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 0.8px;
}}

QPushButton#KillSwitchBtn:hover {{
    background-color: {hex_to_rgba(p.danger, 0.30)};
    border-color: {p.danger};
}}

QPushButton#KillSwitchBtn[engaged="true"] {{
    background-color: {hex_to_rgba(p.danger, 0.46)};
    border: 1px solid {p.danger};
    color: #FFFFFF;
}}

QLineEdit, QTextEdit, QPlainTextEdit {{
    background-color: {input_bg};
    color: {p.text_primary};
    border: 1px solid {p.border_subtle};
    border-radius: 10px;
    padding: 8px 12px;
    selection-background-color: {hex_to_rgba(p.accent, 0.40)};
}}

QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus {{
    border: 1px solid {accent_border};
}}

QComboBox {{
    background-color: {input_bg};
    color: {p.text_primary};
    border: 1px solid {p.border_subtle};
    border-radius: 9px;
    padding: 6px 12px;
}}

QComboBox:hover {{
    border-color: {accent_border};
}}

QComboBox QAbstractItemView {{
    background-color: {p.bg_mid};
    color: {p.text_primary};
    border: 1px solid {p.border_accent};
    selection-background-color: {accent_soft};
    outline: none;
}}

QProgressBar {{
    background-color: {hex_to_rgba(p.silver, 0.09)};
    border: none;
    border-radius: 4px;
    height: 7px;
    text-align: center;
}}

QProgressBar::chunk {{
    background-color: {p.accent};
    border-radius: 4px;
}}

QSlider::groove:horizontal {{
    height: 5px;
    background: {hex_to_rgba(p.silver, 0.14)};
    border-radius: 3px;
}}

QSlider::sub-page:horizontal {{
    background: {p.accent};
    border-radius: 3px;
}}

QSlider::handle:horizontal {{
    background: {p.text_primary};
    border: 2px solid {p.accent};
    width: 14px;
    height: 14px;
    margin: -6px 0;
    border-radius: 8px;
}}

QCheckBox {{
    spacing: 8px;
    color: {p.text_secondary};
}}

QCheckBox::indicator {{
    width: 16px;
    height: 16px;
    border-radius: 5px;
    border: 1px solid {p.border_subtle};
    background-color: {input_bg};
}}

QCheckBox::indicator:checked {{
    background-color: {p.accent};
    border-color: {p.accent};
}}

QScrollArea {{
    border: none;
    background: transparent;
}}

QScrollBar:vertical {{
    background: transparent;
    width: 8px;
    margin: 2px;
}}

QScrollBar::handle:vertical {{
    background: {hex_to_rgba(p.silver, 0.22)};
    border-radius: 4px;
    min-height: 28px;
}}

QScrollBar::handle:vertical:hover {{
    background: {hex_to_rgba(p.accent, 0.50)};
}}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
    background: transparent;
    height: 0px;
}}

QScrollBar:horizontal {{
    height: 0px;
}}

QTabWidget::pane {{
    border: 1px solid {p.border_subtle};
    border-radius: 12px;
    background-color: {hex_to_rgba(p.bg_deep, 0.35)};
    top: -1px;
}}

QTabBar::tab {{
    background: transparent;
    color: {p.text_muted};
    border: 1px solid transparent;
    border-radius: 8px;
    padding: 7px 14px;
    margin-right: 4px;
    font-weight: 600;
}}

QTabBar::tab:selected {{
    background-color: {sec_soft};
    border-color: {hex_to_rgba(p.secondary, 0.45)};
    color: {p.text_primary};
}}

QTabBar::tab:hover:!selected {{
    color: {p.text_primary};
    background-color: {hex_to_rgba(p.silver, 0.06)};
}}

QToolTip {{
    background-color: {p.bg_mid};
    color: {p.text_primary};
    border: 1px solid {p.border_accent};
    border-radius: 6px;
    padding: 5px 8px;
}}

QFrame#ChatBubbleUser {{
    background-color: {accent_soft};
    border: 1px solid {hex_to_rgba(p.accent, 0.38)};
    border-radius: 12px;
}}

QFrame#ChatBubbleAssistant {{
    background-color: {hex_to_rgba(p.bg_glow, 0.78)};
    border: 1px solid {hex_to_rgba(p.accent, 0.52)};
    border-radius: 12px;
}}

QFrame#ChatBubbleSystem {{
    background-color: {hex_to_rgba(p.secondary, 0.11)};
    border: 1px solid {hex_to_rgba(p.secondary, 0.28)};
    border-radius: 12px;
}}

QFrame#ChatBubbleError {{
    background-color: {danger_soft};
    border: 1px solid {danger_border};
    border-radius: 12px;
}}
"""


def make_icon(kind: str, color: str = "#CBD5E1", size: int = 20) -> QIcon:
    """Draw crisp DPI-aware vector icons using QPainter (zero external assets)."""
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    pen = QPen(QColor(color), max(1.4, size * 0.085))
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)

    s = float(size)
    c = s / 2.0

    if kind == "neural":
        painter.drawEllipse(QPointF(c, c), s * 0.36, s * 0.36)
        painter.drawEllipse(QPointF(c, c), s * 0.12, s * 0.12)
        for ang in (0, 60, 120, 180, 240, 300):
            rad = math.radians(ang)
            p1 = QPointF(c + math.cos(rad) * s * 0.15, c + math.sin(rad) * s * 0.15)
            p2 = QPointF(c + math.cos(rad) * s * 0.34, c + math.sin(rad) * s * 0.34)
            painter.drawLine(p1, p2)
    elif kind == "orb":
        grad = QLinearGradient(0, 0, s, s)
        grad.setColorAt(0.0, QColor(color))
        grad.setColorAt(1.0, QColor(color).darker(160))
        painter.drawEllipse(QPointF(c, c), s * 0.36, s * 0.36)
        painter.drawArc(QRectF(s * 0.14, s * 0.32, s * 0.72, s * 0.36), 20 * 16, 140 * 16)
        painter.drawArc(QRectF(s * 0.14, s * 0.32, s * 0.72, s * 0.36), 200 * 16, 140 * 16)
    elif kind == "command":
        gap = s * 0.08
        box = s * 0.30
        painter.drawRoundedRect(QRectF(s * 0.16, s * 0.16, box, box), 2.0, 2.0)
        painter.drawRoundedRect(QRectF(s * 0.16 + box + gap, s * 0.16, box, box), 2.0, 2.0)
        painter.drawRoundedRect(QRectF(s * 0.16, s * 0.16 + box + gap, box, box), 2.0, 2.0)
        painter.drawRoundedRect(QRectF(s * 0.16 + box + gap, s * 0.16 + box + gap, box, box), 2.0, 2.0)
    elif kind == "minimal":
        painter.drawRoundedRect(QRectF(s * 0.18, s * 0.24, s * 0.64, s * 0.52), 4.0, 4.0)
        painter.drawLine(QPointF(s * 0.34, c), QPointF(s * 0.66, c))
    elif kind == "mic":
        painter.drawRoundedRect(QRectF(s * 0.37, s * 0.16, s * 0.26, s * 0.42), 3.0, 3.0)
        painter.drawArc(QRectF(s * 0.25, s * 0.30, s * 0.50, s * 0.40), 180 * 16, 180 * 16)
        painter.drawLine(QPointF(c, s * 0.70), QPointF(c, s * 0.85))
        painter.drawLine(QPointF(s * 0.36, s * 0.85), QPointF(s * 0.64, s * 0.85))
    elif kind == "send":
        poly = QPolygonF(
            [QPointF(s * 0.18, s * 0.20), QPointF(s * 0.84, c), QPointF(s * 0.18, s * 0.80), QPointF(s * 0.32, c)]
        )
        painter.drawPolygon(poly)
    elif kind == "shield":
        poly = QPolygonF(
            [
                QPointF(c, s * 0.14),
                QPointF(s * 0.80, s * 0.26),
                QPointF(s * 0.74, s * 0.64),
                QPointF(c, s * 0.86),
                QPointF(s * 0.26, s * 0.64),
                QPointF(s * 0.20, s * 0.26),
            ]
        )
        painter.drawPolygon(poly)
    elif kind == "settings":
        painter.drawEllipse(QPointF(c, c), s * 0.18, s * 0.18)
        painter.drawEllipse(QPointF(c, c), s * 0.34, s * 0.34)
        for ang in (0, 45, 90, 135, 180, 225, 270, 315):
            rad = math.radians(ang)
            p1 = QPointF(c + math.cos(rad) * s * 0.33, c + math.sin(rad) * s * 0.33)
            p2 = QPointF(c + math.cos(rad) * s * 0.42, c + math.sin(rad) * s * 0.42)
            painter.drawLine(p1, p2)
    elif kind == "apps":
        for row in range(3):
            for col in range(3):
                painter.drawPoint(QPointF(s * (0.26 + col * 0.24), s * (0.26 + row * 0.24)))
    elif kind == "vision":
        painter.drawArc(QRectF(s * 0.14, s * 0.26, s * 0.72, s * 0.48), 15 * 16, 150 * 16)
        painter.drawArc(QRectF(s * 0.14, s * 0.26, s * 0.72, s * 0.48), 195 * 16, 150 * 16)
        painter.drawEllipse(QPointF(c, c), s * 0.12, s * 0.12)
    elif kind == "memory":
        painter.drawEllipse(QRectF(s * 0.20, s * 0.16, s * 0.60, s * 0.22))
        painter.drawLine(QPointF(s * 0.20, s * 0.27), QPointF(s * 0.20, s * 0.73))
        painter.drawLine(QPointF(s * 0.80, s * 0.27), QPointF(s * 0.80, s * 0.73))
        painter.drawArc(QRectF(s * 0.20, s * 0.40, s * 0.60, s * 0.22), 180 * 16, 180 * 16)
        painter.drawArc(QRectF(s * 0.20, s * 0.62, s * 0.60, s * 0.22), 180 * 16, 180 * 16)
    elif kind == "cpu":
        painter.drawRoundedRect(QRectF(s * 0.28, s * 0.28, s * 0.44, s * 0.44), 2.5, 2.5)
        for frac in (0.38, 0.50, 0.62):
            painter.drawLine(QPointF(s * frac, s * 0.16), QPointF(s * frac, s * 0.27))
            painter.drawLine(QPointF(s * frac, s * 0.73), QPointF(s * frac, s * 0.84))
            painter.drawLine(QPointF(s * 0.16, s * frac), QPointF(s * 0.27, s * frac))
            painter.drawLine(QPointF(s * 0.73, s * frac), QPointF(s * 0.84, s * frac))
    elif kind == "power":
        painter.drawArc(QRectF(s * 0.20, s * 0.22, s * 0.60, s * 0.60), 125 * 16, 290 * 16)
        painter.drawLine(QPointF(c, s * 0.14), QPointF(c, s * 0.48))
    elif kind == "rynis_logo":
        grad = QLinearGradient(0, 0, s, s)
        grad.setColorAt(0.0, QColor(color))
        grad.setColorAt(1.0, QColor("#8B5CF6"))
        painter.setPen(QPen(grad, max(1.8, size * 0.09), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        diamond = QPolygonF(
            [QPointF(c, s * 0.10), QPointF(s * 0.90, c), QPointF(c, s * 0.90), QPointF(s * 0.10, c)]
        )
        painter.drawPolygon(diamond)
        inner = QPolygonF(
            [QPointF(c, s * 0.30), QPointF(s * 0.70, c), QPointF(c, s * 0.70), QPointF(s * 0.30, c)]
        )
        painter.drawPolygon(inner)
        painter.setBrush(QColor(color))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(QPointF(c, c), s * 0.09, s * 0.09)
    else:
        painter.drawEllipse(QPointF(c, c), s * 0.28, s * 0.28)

    painter.end()
    return QIcon(pixmap)
