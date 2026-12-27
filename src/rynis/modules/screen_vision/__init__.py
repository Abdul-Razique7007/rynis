"""Module 4: Screen Vision (opt-in, in-memory, privacy-first).

Provides multi-monitor capture contracts, Windows active-window inspection,
sensitivity detection, multimodal Gemini image analysis, OCR, and clean future
integration interfaces for computer control and autonomous tasks.
"""

from rynis.modules.screen_vision.analyzer import ScreenVisionAnalyzer
from rynis.modules.screen_vision.contracts import (
    AutonomousTaskHookProtocol,
    CaptureFrame,
    ComputerControlProtocol,
    DisplayInfo,
    UIElementBox,
    VisionAction,
    VisionAnalysisRecord,
    VisionMemoryHookProtocol,
    VisionStatus,
    WindowInfo,
)
from rynis.modules.screen_vision.privacy import check_sensitive_window
from rynis.modules.screen_vision.windows_inspector import (
    get_active_window,
    list_visible_windows,
)

__all__ = [
    "AutonomousTaskHookProtocol",
    "CaptureFrame",
    "ComputerControlProtocol",
    "DisplayInfo",
    "ScreenVisionAnalyzer",
    "UIElementBox",
    "VisionAction",
    "VisionAnalysisRecord",
    "VisionMemoryHookProtocol",
    "VisionStatus",
    "WindowInfo",
    "check_sensitive_window",
    "get_active_window",
    "list_visible_windows",
]
