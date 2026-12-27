"""Real Windows 11 application discovery, launching & window management."""

from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
import time
from pathlib import Path

from rynis.modules.computer_control.app_registry import WindowsAppRegistry
from rynis.modules.screen_vision.contracts import WindowInfo
from rynis.modules.screen_vision.windows_inspector import list_visible_windows

SW_MINIMIZE = 6
SW_MAXIMIZE = 3
SW_RESTORE = 9
WM_CLOSE = 0x0010

_APP_REGISTRY = WindowsAppRegistry()


def get_app_registry() -> WindowsAppRegistry:
    """Return the shared cached WindowsAppRegistry instance."""
    return _APP_REGISTRY


def refresh_app_registry() -> int:
    """Rescan installed desktop, Start Menu, App Paths & Get-StartApps UWP apps."""
    return _APP_REGISTRY.refresh()


def search_installed_apps(query: str, max_results: int = 12) -> list[dict[str, str]]:
    """Search real Windows apps (built-in, App Paths, Start Menu, Get-StartApps + Hindi/Hinglish aliases)."""
    records = _APP_REGISTRY.search(query, max_results=max_results)
    return [
        {
            "name": r.name,
            "kind": r.kind,
            "target": r.target,
            "source": r.source,
        }
        for r in records
    ]


def open_application(name: str, verify_timeout_s: float = 4.5) -> tuple[bool, str, bool]:
    """Open a real Windows desktop or packaged UWP app and honestly verify its window."""
    return _APP_REGISTRY.launch(name, verify_timeout_s=verify_timeout_s)


def focus_window(window: WindowInfo) -> tuple[bool, str]:
    """Bring an open window cleanly to the foreground."""
    if os.name != "nt":
        return False, "Window switching requires Windows."
    try:
        user32 = ctypes.windll.user32
        if user32.IsIconic(window.hwnd):
            user32.ShowWindow(window.hwnd, SW_RESTORE)
        ok = bool(user32.SetForegroundWindow(window.hwnd))
        if ok:
            return True, f"Switched to '{window.title}'."
        return False, f"Windows prevented focusing '{window.title}' (focus lock)."
    except Exception as exc:
        return False, f"Failed to focus window: {exc}"


def switch_window(query: str = "previous", exclude_hwnd: int | None = None) -> tuple[bool, str]:
    """Switch to the previous window or a window matching `query`."""
    windows = list_visible_windows(exclude_hwnd=exclude_hwnd)
    if not windows:
        return False, "No open application windows found."
    q = query.strip().lower()
    if q in ("previous", "prev", "last", "other", ""):
        # First non-foreground window
        target = next((w for w in windows if not w.is_foreground), windows[0])
        return focus_window(target)
    match = next(
        (w for w in windows if q in w.title.lower() or q in w.process_name.lower()),
        None,
    )
    if match is None:
        return False, f"No open window matching '{query}'."
    return focus_window(match)


def minimize_active_window(hwnd: int | None = None) -> tuple[bool, str]:
    if os.name != "nt":
        return False, "Requires Windows."
    try:
        target = hwnd or int(ctypes.windll.user32.GetForegroundWindow())
        if not target:
            return False, "No active window found."
        ctypes.windll.user32.ShowWindow(target, SW_MINIMIZE)
        return True, "Minimized active window."
    except Exception as exc:
        return False, f"Could not minimize window: {exc}"


def maximize_active_window(hwnd: int | None = None) -> tuple[bool, str]:
    if os.name != "nt":
        return False, "Requires Windows."
    try:
        target = hwnd or int(ctypes.windll.user32.GetForegroundWindow())
        if not target:
            return False, "No active window found."
        ctypes.windll.user32.ShowWindow(target, SW_MAXIMIZE)
        return True, "Maximized active window."
    except Exception as exc:
        return False, f"Could not maximize window: {exc}"


def close_active_window(hwnd: int | None = None) -> tuple[bool, str]:
    """Send graceful WM_CLOSE (never force-kills processes or bypasses prompts)."""
    if os.name != "nt":
        return False, "Requires Windows."
    try:
        target = hwnd or int(ctypes.windll.user32.GetForegroundWindow())
        if not target:
            return False, "No active window found."
        ctypes.windll.user32.PostMessageW(target, WM_CLOSE, 0, 0)
        return True, "Sent graceful close request to active window."
    except Exception as exc:
        return False, f"Could not close window: {exc}"
