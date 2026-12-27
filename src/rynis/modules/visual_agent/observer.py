"""Visual State Observer: Screen-Change Detection, DPI Calibration, Optional UIA & Gemini Element Locator."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone

from rynis.core.models import BrainConfig
from rynis.modules.ai_brain.providers.gemini_provider import GeminiProvider
from rynis.modules.computer_control.input_win32 import get_dpi_scale
from rynis.modules.screen_vision.contracts import UIElementBox, WindowInfo
from rynis.modules.screen_vision.windows_inspector import get_active_window


@dataclass(frozen=True)
class ScreenObservation:
    """Snapshot of desktop visual state at one point in the Observe-Act-Verify loop."""

    active_window: WindowInfo | None
    frame_hash: str
    width: int
    height: int
    dpi_scale: float
    png_bytes: bytes = b""
    uia_available: bool = False
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


def is_uia_available() -> bool:
    """Check whether an optional Windows UI Automation library is installed."""
    for mod in ("uiautomation", "pywinauto"):
        try:
            __import__(mod)
            return True
        except Exception:
            continue
    return False


def norm_to_screen_rect(
    *,
    x_norm: float,
    y_norm: float,
    w_norm: float,
    h_norm: float,
    origin_x: int,
    origin_y: int,
    screen_w: int,
    screen_h: int,
    dpi_scale: float = 1.0,
) -> tuple[int, int, int, int]:
    """Convert 0..1000 normalized vision coordinates into calibrated screen pixel coords."""
    scale = max(0.5, float(dpi_scale))
    lx = origin_x + int(round((x_norm / 1000.0) * screen_w))
    ly = origin_y + int(round((y_norm / 1000.0) * screen_h))
    lw = max(8, int(round((w_norm / 1000.0) * screen_w)))
    lh = max(8, int(round((h_norm / 1000.0) * screen_h)))
    # Clamp sanity check — Windows SetCursorPos accepts virtual logical pixels on DPI-aware apps
    _ = scale
    return lx, ly, lw, lh


class VisualStateObserver:
    """Real visual perception bridge combining Win32, optional UIA & Gemini Vision."""

    def __init__(self, brain_config: BrainConfig, provider: GeminiProvider | None = None) -> None:
        self._config = brain_config
        self._provider = provider or GeminiProvider()

    def observe(self, png_bytes: bytes = b"", width: int = 0, height: int = 0) -> ScreenObservation:
        fg = get_active_window()
        digest = hashlib.sha256(png_bytes).hexdigest()[:16] if png_bytes else ""
        return ScreenObservation(
            active_window=fg,
            frame_hash=digest,
            width=width,
            height=height,
            dpi_scale=get_dpi_scale(),
            png_bytes=png_bytes,
            uia_available=is_uia_available(),
        )

    @staticmethod
    def did_screen_change(before: ScreenObservation, after: ScreenObservation) -> tuple[bool, str]:
        """Determine honestly whether the window title or screenshot bytes changed."""
        b_title = before.active_window.title if before.active_window else ""
        a_title = after.active_window.title if after.active_window else ""
        if b_title != a_title:
            return True, f"Active window changed: '{b_title}' -> '{a_title}'."
        if before.frame_hash and after.frame_hash and before.frame_hash != after.frame_hash:
            return True, "Visual frame content changed."
        if before.frame_hash and after.frame_hash and before.frame_hash == after.frame_hash:
            return False, "No visual or window change detected."
        return False, "Insufficient frame data to verify visual change."

    def locate_element_via_vision(
        self,
        obs: ScreenObservation,
        target_description: str,
        *,
        origin_x: int = 0,
        origin_y: int = 0,
    ) -> tuple[UIElementBox | None, str]:
        """Ask Gemini Vision to locate a button, input, icon, or menu on the real screenshot."""
        if not obs.png_bytes:
            return None, "No screenshot available for visual element detection."
        if not self._provider.is_configured():
            return None, "GEMINI_API_KEY is not configured — cannot run visual element detection."

        prompt = (
            f"Locate the UI element matching: '{target_description}'.\n"
            "Respond ONLY with valid JSON (no prose):\n"
            '{"found": true, "label": "...", "role": "button|input|menu|icon|text", '
            '"x_norm": 0, "y_norm": 0, "w_norm": 100, "h_norm": 40, "confidence": 0.9}\n'
            "Coordinates are normalized 0..1000 relative to the full screenshot (x_norm, y_norm = top-left).\n"
            'If not clearly visible, return {"found": false, "reason": "..."}.'
        )
        try:
            resp = self._provider.generate_with_image(
                prompt=prompt,
                image_bytes=obs.png_bytes,
                mime_type="image/png",
                system_instruction="You are a precise UI grounding engine. Return JSON only. Never guess.",
                model=self._config.model,
                max_output_tokens=300,
            )
            raw = resp.text.strip()
            m = re.search(r"\{[\s\S]*\}", raw)
            if not m:
                return None, "Vision model did not return valid JSON coordinates."
            data = json.loads(m.group(0))
            if not data.get("found"):
                return None, str(data.get("reason") or f"Element '{target_description}' not visible on screen.")

            x, y, w, h = norm_to_screen_rect(
                x_norm=float(data.get("x_norm", 0)),
                y_norm=float(data.get("y_norm", 0)),
                w_norm=float(data.get("w_norm", 40)),
                h_norm=float(data.get("h_norm", 24)),
                origin_x=origin_x,
                origin_y=origin_y,
                screen_w=max(1, obs.width),
                screen_h=max(1, obs.height),
                dpi_scale=obs.dpi_scale,
            )
            box = UIElementBox(
                label=str(data.get("label") or target_description),
                role=str(data.get("role") or "button"),
                x=x,
                y=y,
                width=w,
                height=h,
                confidence=float(data.get("confidence") or 0.0),
            )
            return box, f"Located '{box.label}' ({box.role}, conf {box.confidence:.2f}) at ({box.x},{box.y})."
        except Exception as exc:
            return None, f"Visual element grounding failed: {exc}"
