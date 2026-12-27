"""Windows 11 active-window & visible-window inspector using stdlib ctypes.

Zero extra packages required. Safely falls back to empty results on non-Windows.
"""

from __future__ import annotations

import ctypes
import os
from ctypes import wintypes

from rynis.modules.screen_vision.contracts import WindowInfo
from rynis.modules.screen_vision.privacy import check_sensitive_window

_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


class _RECT(ctypes.Structure):
    _fields_ = [
        ("left", wintypes.LONG),
        ("top", wintypes.LONG),
        ("right", wintypes.LONG),
        ("bottom", wintypes.LONG),
    ]


def _get_process_name(pid: int) -> str:
    if os.name != "nt" or pid <= 0:
        return ""
    try:
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return ""
        try:
            buf = ctypes.create_unicode_buffer(512)
            size = wintypes.DWORD(512)
            if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
                full_path = buf.value
                return os.path.basename(full_path)
        finally:
            kernel32.CloseHandle(handle)
    except Exception:
        pass
    return ""


def _build_window_info(hwnd: int, fg_hwnd: int) -> WindowInfo | None:
    user32 = ctypes.windll.user32
    if not user32.IsWindowVisible(hwnd):
        return None
    length = user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return None
    title_buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, title_buf, length + 1)
    title = title_buf.value.strip()
    if not title or title in ("Program Manager", "Settings", "Windows Input Experience"):
        return None

    rect = _RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return None
    width = int(rect.right - rect.left)
    height = int(rect.bottom - rect.top)
    if width < 80 or height < 60:
        return None

    pid = wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    proc_name = _get_process_name(int(pid.value))
    sensitive, reason = check_sensitive_window(title, proc_name)

    return WindowInfo(
        hwnd=int(hwnd),
        title=title,
        process_name=proc_name,
        x=int(rect.left),
        y=int(rect.top),
        width=width,
        height=height,
        is_foreground=(int(hwnd) == int(fg_hwnd)),
        is_sensitive=sensitive,
        sensitive_reason=reason,
    )


def get_active_window() -> WindowInfo | None:
    """Return metadata for the currently focused Windows 11 window."""
    if os.name != "nt":
        return None
    try:
        fg = int(ctypes.windll.user32.GetForegroundWindow())
        if fg <= 0:
            return None
        return _build_window_info(fg, fg)
    except Exception:
        return None


def list_visible_windows(exclude_hwnd: int | None = None) -> list[WindowInfo]:
    """Enumerate visible top-level application windows."""
    if os.name != "nt":
        return []
    user32 = ctypes.windll.user32
    fg = int(user32.GetForegroundWindow())
    results: list[WindowInfo] = []

    enum_proc_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def _callback(hwnd: int, _lparam: int) -> bool:
        if exclude_hwnd is not None and int(hwnd) == int(exclude_hwnd):
            return True
        info = _build_window_info(int(hwnd), fg)
        if info is not None:
            results.append(info)
        return True

    try:
        user32.EnumWindows(enum_proc_type(_callback), 0)
    except Exception:
        return []

    # Sort foreground window first, then alphabetically by title
    results.sort(key=lambda w: (not w.is_foreground, w.title.lower()))
    return results
