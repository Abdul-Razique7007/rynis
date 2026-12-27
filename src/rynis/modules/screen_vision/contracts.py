"""Modular contracts for RYNIS Screen Vision and future automation modules.

Zero PySide6 imports — clean boundaries for future mouse/keyboard control,
visual element interaction, wake word, memory, and autonomous tasks.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Protocol


class VisionAction(str, Enum):
    """Supported explicit user-triggered screen vision analysis modes."""

    ANALYZE = "analyze"
    OCR = "ocr"
    EXPLAIN_ERRORS = "explain_errors"
    SUMMARIZE = "summarize"
    UI_GUIDE = "ui_guide"
    ASK = "ask"


class VisionStatus(str, Enum):
    """Live state of the Screen Vision subsystem."""

    IDLE = "idle"
    CAPTURED = "captured"
    ANALYZING = "analyzing"
    COMPLETE = "complete"
    CANCELLED = "cancelled"
    ERROR = "error"


@dataclass(frozen=True)
class DisplayInfo:
    """Connected monitor metadata."""

    index: int
    name: str
    width: int
    height: int
    x: int
    y: int
    device_pixel_ratio: float
    is_primary: bool


@dataclass(frozen=True)
class WindowInfo:
    """Visible desktop window metadata detected via Win32."""

    hwnd: int
    title: str
    process_name: str
    x: int
    y: int
    width: int
    height: int
    is_foreground: bool
    is_sensitive: bool = False
    sensitive_reason: str = ""


@dataclass
class CaptureFrame:
    """Ephemeral in-memory screenshot capture (NEVER saved to disk by default)."""

    png_bytes: bytes
    width: int
    height: int
    source_kind: str  # "screen" | "window" | "region"
    source_label: str
    active_app: str = ""
    window_title: str = ""
    captured_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    is_sensitive: bool = False
    sensitive_reason: str = ""

    def wipe(self) -> None:
        """Release raw screenshot bytes from memory immediately."""
        self.png_bytes = b""


@dataclass(frozen=True)
class VisionAnalysisRecord:
    """Session-only record of a completed (or failed) vision analysis."""

    record_id: str
    action: VisionAction
    prompt: str
    response_text: str
    ocr_text: str
    model: str
    latency_ms: int
    source_label: str
    window_title: str
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    error: str | None = None


# ---------------------------------------------------------------------------
# Future integration interfaces (Step 6+ — not implemented yet)
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class UIElementBox:
    """Normalized bounding box of a detected visual UI control."""

    label: str
    role: str  # "button" | "input" | "menu" | "icon" | "text"
    x: int
    y: int
    width: int
    height: int
    confidence: float = 0.0


class ComputerControlProtocol(Protocol):
    """Contract for future guarded mouse/keyboard & UIA control."""

    def click_element(self, element: UIElementBox, *, confirmed: bool) -> bool: ...

    def type_text(self, text: str, *, confirmed: bool) -> bool: ...


class VisionMemoryHookProtocol(Protocol):
    """Contract for future opt-in Long-term Memory indexing."""

    def store_visual_summary(self, record: VisionAnalysisRecord) -> None: ...


class AutonomousTaskHookProtocol(Protocol):
    """Contract for future Safety-Gated autonomous multi-step execution."""

    def plan_ui_steps(self, goal: str, elements: list[UIElementBox]) -> list[str]: ...
