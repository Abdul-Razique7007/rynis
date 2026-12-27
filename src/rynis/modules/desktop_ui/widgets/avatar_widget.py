"""PySide6 real-time 3D Avatar viewport widget (`QWebEngineView` + native QPainter fallback).

Never crashes if `PySide6-WebEngine` isn't installed: automatically provides a
live native blinking, head-tracking, lip-syncing 3D-shaded human bust fallback!
"""

from __future__ import annotations

import json
import math
import time
from pathlib import Path

from PySide6.QtCore import QPointF, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import QVBoxLayout, QWidget

from rynis.modules.avatar_3d.config import AvatarConfig

try:
    from PySide6.QtWebEngineWidgets import QWebEngineView  # type: ignore[import-not-found]

    _HAS_WEBENGINE = True
except Exception:
    QWebEngineView = None  # type: ignore[assignment]
    _HAS_WEBENGINE = False


_HTML_PATH = Path(__file__).resolve().parents[2] / "avatar_3d" / "web" / "avatar_viewer.html"


def has_webengine_support() -> bool:
    return _HAS_WEBENGINE


class _NativeAvatarCanvas(QWidget):
    """Smooth native PySide6 fallback 3D-shaded human avatar (blinks, tracks & lip-syncs)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._cfg = AvatarConfig()
        self._jaw = 0.0
        self._lip_w = 0.0
        self._smile = 0.14
        self._brow_up = 0.05
        self._brow_furrow = 0.0
        self._head_tilt = 0.0
        self._speaking = False
        self._listening = False
        self._thinking = False
        self._blink = 0.0
        self._next_blink = time.monotonic() + 2.8
        self._blink_start = -1.0
        self._px = 0.0
        self._py = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._tick)
        self._timer.start()
        self.setMouseTracking(True)
        self.setMinimumSize(220, 260)

    def apply_config(self, cfg: AvatarConfig) -> None:
        self._cfg = cfg
        self.update()

    def apply_state(self, state: dict) -> None:
        self._jaw = float(state.get("jawOpen", 0.0))
        self._lip_w = float(state.get("lipWidth", 0.0))
        self._smile = float(state.get("smile", 0.14))
        self._brow_up = float(state.get("browUp", 0.05))
        self._brow_furrow = float(state.get("browFurrow", 0.0))
        self._head_tilt = float(state.get("headTilt", 0.0))
        self._speaking = bool(state.get("speaking", False))
        self._listening = bool(state.get("listening", False))
        self._thinking = bool(state.get("thinking", False))
        self.update()

    def mouseMoveEvent(self, event) -> None:
        w = max(1.0, float(self.width()))
        h = max(1.0, float(self.height()))
        self._px = (event.position().x() / w) * 2.0 - 1.0
        self._py = (event.position().y() / h) * 2.0 - 1.0

    def _tick(self) -> None:
        if not self.isVisible():
            return
        now = time.monotonic()
        if self._cfg.auto_blink_enabled:
            if self._blink_start < 0 and now >= self._next_blink:
                self._blink_start = now
            if self._blink_start >= 0:
                bp = (now - self._blink_start) / 0.16
                if bp >= 1.0:
                    self._blink_start = -1.0
                    self._blink = 0.0
                    self._next_blink = now + 3.2
                else:
                    self._blink = math.sin(bp * math.pi)
        else:
            self._blink = 0.0
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = float(self.width()), float(self.height())
        t = time.monotonic()

        bg = QRadialGradient(QPointF(w * 0.5, h * 0.36), max(w, h) * 0.7)
        bg.setColorAt(0.0, QColor("#162642"))
        bg.setColorAt(1.0, QColor("#04070F"))
        p.fillRect(self.rect(), bg)

        is_f = self._cfg.gender == "female"
        s = min(w, h) * 0.0024
        cx, cy = w * 0.5, h * 0.44 + math.sin(t * 1.6) * 3.0 * self._cfg.animation_intensity
        ox = self._px * 18.0 if self._cfg.eye_contact_enabled else 0.0
        oy = self._py * 10.0 if self._cfg.eye_contact_enabled else 0.0

        p.translate(cx, cy)
        p.scale(s, s)

        # Shoulders
        jg = QLinearGradient(-150, 120, 150, 260)
        jg.setColorAt(0.0, QColor("#1E293B"))
        jg.setColorAt(1.0, QColor("#0B1120"))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(jg)
        p.drawRoundedRect(-155, 118, 310, 190, 80, 80)

        # Neck
        skin_hi = QColor("#F2C9B0" if is_f else "#DDA98A")
        skin_mid = QColor("#D9A082" if is_f else "#BE8262")
        p.setBrush(skin_mid)
        p.drawRoundedRect(-36, 56, 72, 85, 16, 16)

        # Head
        hg = QRadialGradient(QPointF(-24, -40), 130)
        hg.setColorAt(0.0, skin_hi)
        hg.setColorAt(1.0, skin_mid)
        p.setBrush(hg)
        p.drawEllipse(QPointF(0, -10), 82 if is_f else 88, 108)

        # Hair cap
        p.setBrush(QColor("#2B1E1A" if is_f else "#1F1B1A"))
        p.drawChord(-88, -126, 176, 130, 0, 180 * 16)

        # Eyes + blink
        open_h = max(1.0, (1.0 - self._blink) * 10.0)
        for side in (-1, 1):
            ex, ey = side * 32 + ox * 0.6, -18 + oy * 0.5
            p.setBrush(QColor("#F8FAFC"))
            p.drawEllipse(QPointF(ex, ey), 14, open_h)
            if open_h > 3.0:
                p.setBrush(QColor("#3B82A6" if is_f else "#4B6B5E"))
                p.drawEllipse(QPointF(ex + ox * 0.12, ey + oy * 0.12), 6, min(6.0, open_h - 1))

        # Lip-sync mouth (closed when silent!)
        m_open = (self._jaw * 18.0) if self._speaking else 0.0
        m_w = 24.0 * (1.0 + self._lip_w * 0.25 + self._smile * 0.2)
        p.setBrush(QColor("#B85C60" if is_f else "#9E5E54"))
        p.drawEllipse(QPointF(ox * 0.5, 50 + oy * 0.4), m_w, max(3.5, 4.5 + m_open * 0.55))
        if m_open > 2.0:
            p.setBrush(QColor("#2A1216"))
            p.drawEllipse(QPointF(ox * 0.5, 51 + oy * 0.4), m_w * 0.72, m_open * 0.42)

        # Caption
        p.resetTransform()
        p.setPen(QPen(QColor("#E2E8F0")))
        mode_tag = "SPEAKING" if self._speaking else ("LISTENING" if self._listening else ("THINKING" if self._thinking else "READY"))
        p.drawText(14, self.height() - 14, f"{self._cfg.active_name.upper()} • {self._cfg.gender.upper()} • {mode_tag}")
        p.end()


class RynisAvatarWidget(QWidget):
    """Unified 3D Avatar viewport (QtWebEngine when available, native 3D canvas fallback otherwise)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._web = None
        self._native = None
        self._ready = False
        self._pending_config: dict | None = None

        if _HAS_WEBENGINE and QWebEngineView is not None and _HTML_PATH.is_file():
            self._web = QWebEngineView(self)
            self._web.loadFinished.connect(self._on_loaded)
            self._web.load(QUrl.fromLocalFile(str(_HTML_PATH)))
            self._layout.addWidget(self._web)
        else:
            self._native = _NativeAvatarCanvas(self)
            self._layout.addWidget(self._native)

    @property
    def backend_name(self) -> str:
        return "WebGL / HTML5 3D Rig (QtWebEngine)" if self._web is not None else "Native PySide6 3D Fallback"

    def _on_loaded(self, ok: bool) -> None:
        self._ready = ok
        if ok and self._pending_config is not None:
            self._js(f"window.rynisAvatar && window.rynisAvatar.setConfig({json.dumps(self._pending_config)});")

    def _js(self, script: str) -> None:
        if self._web is not None and self._ready:
            self._web.page().runJavaScript(script)

    def apply_config(self, cfg: AvatarConfig) -> None:
        payload = {
            "gender": cfg.gender,
            "name": cfg.active_name,
            "outfit": cfg.outfit_style,
            "background": cfg.background_style,
            "quality": cfg.quality,
            "animationIntensity": cfg.animation_intensity,
            "eyeContact": cfg.eye_contact_enabled,
            "autoBlink": cfg.auto_blink_enabled,
        }
        self._pending_config = payload
        if self._web is not None:
            self._js(f"window.rynisAvatar && window.rynisAvatar.setConfig({json.dumps(payload)});")
            if cfg.active_glb_path:
                self._js(f"window.rynisAvatar && window.rynisAvatar.loadModelNotice({json.dumps(cfg.active_glb_path)});")
        elif self._native is not None:
            self._native.apply_config(cfg)

    def apply_state(self, state: dict) -> None:
        if self._web is not None:
            self._js(f"window.rynisAvatar && window.rynisAvatar.setState({json.dumps(state)});")
        elif self._native is not None:
            self._native.apply_state(state)
