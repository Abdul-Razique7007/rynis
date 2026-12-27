"""Real Windows 11 mouse & keyboard control using stdlib ctypes Win32 SendInput.

Zero extra Python dependencies. Always clamps mouse coordinates to the virtual
screen and releases modifier keys inside `finally` blocks so no key gets stuck.
"""

from __future__ import annotations

import ctypes
import os
import threading
import time
from ctypes import wintypes

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1

MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_WHEEL = 0x0800
WHEEL_DELTA = 120

KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004

SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79

_VK_MAP: dict[str, int] = {
    "backspace": 0x08,
    "tab": 0x09,
    "enter": 0x0D,
    "return": 0x0D,
    "shift": 0x10,
    "ctrl": 0x11,
    "control": 0x11,
    "alt": 0x12,
    "pause": 0x13,
    "capslock": 0x14,
    "esc": 0x1B,
    "escape": 0x1B,
    "space": 0x20,
    "pageup": 0x21,
    "pgup": 0x21,
    "pagedown": 0x22,
    "pgdn": 0x22,
    "end": 0x23,
    "home": 0x24,
    "left": 0x25,
    "up": 0x26,
    "right": 0x27,
    "down": 0x28,
    "delete": 0x2E,
    "del": 0x2E,
    "win": 0x5B,
    "windows": 0x5B,
    "f1": 0x70,
    "f2": 0x71,
    "f3": 0x72,
    "f4": 0x73,
    "f5": 0x74,
    "f6": 0x75,
    "f7": 0x76,
    "f8": 0x77,
    "f9": 0x78,
    "f10": 0x79,
    "f11": 0x7A,
    "f12": 0x7B,
}

# Add alphanumeric keys cleanly
for _ch in "abcdefghijklmnopqrstuvwxyz":
    _VK_MAP[_ch] = ord(_ch.upper())
for _d in "0123456789":
    _VK_MAP[_d] = ord(_d)


class _POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(wintypes.ULONG)),
    ]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(wintypes.ULONG)),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("union", _INPUT_UNION)]


def _require_windows() -> None:
    if os.name != "nt":
        raise RuntimeError("Windows PC Control requires Windows OS.")


def _send_inputs(*inputs: _INPUT) -> None:
    arr = (_INPUT * len(inputs))(*inputs)
    sent = ctypes.windll.user32.SendInput(len(inputs), ctypes.byref(arr), ctypes.sizeof(_INPUT))
    if sent != len(inputs):
        raise RuntimeError("Windows SendInput rejected input event (check window focus/UAC).")


def get_cursor_pos() -> tuple[int, int]:
    if os.name != "nt":
        return 0, 0
    pt = _POINT()
    if ctypes.windll.user32.GetCursorPos(ctypes.byref(pt)):
        return int(pt.x), int(pt.y)
    return 0, 0


def virtual_screen_bounds() -> tuple[int, int, int, int]:
    if os.name != "nt":
        return 0, 0, 1920, 1080
    u = ctypes.windll.user32
    x = int(u.GetSystemMetrics(SM_XVIRTUALSCREEN))
    y = int(u.GetSystemMetrics(SM_YVIRTUALSCREEN))
    w = int(u.GetSystemMetrics(SM_CXVIRTUALSCREEN))
    h = int(u.GetSystemMetrics(SM_CYVIRTUALSCREEN))
    return x, y, x + max(1, w) - 1, y + max(1, h) - 1


def move_mouse(x: int, y: int) -> tuple[int, int]:
    _require_windows()
    min_x, min_y, max_x, max_y = virtual_screen_bounds()
    tx = max(min_x, min(max_x, int(x)))
    ty = max(min_y, min(max_y, int(y)))
    if not ctypes.windll.user32.SetCursorPos(tx, ty):
        raise RuntimeError(f"SetCursorPos failed for ({tx}, {ty}).")
    return get_cursor_pos()


def click_mouse(
    x: int | None = None,
    y: int | None = None,
    button: str = "left",
    clicks: int = 1,
) -> tuple[int, int]:
    _require_windows()
    if x is not None and y is not None:
        move_mouse(x, y)
        time.sleep(0.03)
    down_flag = MOUSEEVENTF_RIGHTDOWN if button == "right" else MOUSEEVENTF_LEFTDOWN
    up_flag = MOUSEEVENTF_RIGHTUP if button == "right" else MOUSEEVENTF_LEFTUP
    for _ in range(max(1, min(3, clicks))):
        _send_inputs(
            _INPUT(type=INPUT_MOUSE, union=_INPUT_UNION(mi=_MOUSEINPUT(0, 0, 0, down_flag, 0, None))),
            _INPUT(type=INPUT_MOUSE, union=_INPUT_UNION(mi=_MOUSEINPUT(0, 0, 0, up_flag, 0, None))),
        )
        time.sleep(0.04)
    return get_cursor_pos()


def get_dpi_scale() -> float:
    """Return Windows primary DPI scaling factor (e.g. 1.0 = 100%, 1.25 = 125%, 1.5 = 150%)."""
    if os.name != "nt":
        return 1.0
    try:
        dpi = ctypes.windll.user32.GetDpiForSystem()
        if dpi and dpi >= 72:
            return round(float(dpi) / 96.0, 3)
    except Exception:
        pass
    return 1.0


def drag_mouse(
    start_x: int,
    start_y: int,
    end_x: int,
    end_y: int,
    *,
    steps: int = 12,
    duration_s: float = 0.25,
) -> tuple[int, int]:
    """Smoothly drag the mouse from (start_x, start_y) to (end_x, end_y)."""
    _require_windows()
    sx, sy = move_mouse(start_x, start_y)
    time.sleep(0.03)
    _send_inputs(_INPUT(type=INPUT_MOUSE, union=_INPUT_UNION(mi=_MOUSEINPUT(0, 0, 0, MOUSEEVENTF_LEFTDOWN, 0, None))))
    try:
        n = max(2, min(40, int(steps)))
        step_sleep = max(0.005, float(duration_s) / n)
        for i in range(1, n + 1):
            frac = i / float(n)
            nx = int(round(sx + (end_x - sx) * frac))
            ny = int(round(sy + (end_y - sy) * frac))
            move_mouse(nx, ny)
            time.sleep(step_sleep)
    finally:
        _send_inputs(_INPUT(type=INPUT_MOUSE, union=_INPUT_UNION(mi=_MOUSEINPUT(0, 0, 0, MOUSEEVENTF_LEFTUP, 0, None))))
    return get_cursor_pos()


def scroll_mouse(direction: str = "down", clicks: int = 5) -> None:
    _require_windows()
    amount = max(1, min(20, int(clicks))) * WHEEL_DELTA
    delta = -amount if direction.lower() == "down" else amount
    mouse_data = ctypes.c_uint32(delta & 0xFFFFFFFF).value
    _send_inputs(
        _INPUT(type=INPUT_MOUSE, union=_INPUT_UNION(mi=_MOUSEINPUT(0, 0, mouse_data, MOUSEEVENTF_WHEEL, 0, None)))
    )


def _key_vk_event(vk: int, key_up: bool = False) -> _INPUT:
    return _INPUT(
        type=INPUT_KEYBOARD,
        union=_INPUT_UNION(
            ki=_KEYBDINPUT(wVk=vk, wScan=0, dwFlags=(KEYEVENTF_KEYUP if key_up else 0), time=0, dwExtraInfo=None)
        ),
    )


def press_key(key_name: str) -> None:
    _require_windows()
    vk = _VK_MAP.get(key_name.strip().lower())
    if vk is None:
        raise ValueError(f"Unsupported key name: {key_name!r}")
    _send_inputs(_key_vk_event(vk, False), _key_vk_event(vk, True))


def execute_shortcut(combo: str) -> None:
    """Press and cleanly release a keyboard shortcut (e.g. 'ctrl+c', 'alt+tab')."""
    _require_windows()
    parts = [p.strip().lower() for p in combo.split("+") if p.strip()]
    if not parts:
        raise ValueError("Empty keyboard shortcut.")
    vks: list[int] = []
    for part in parts:
        vk = _VK_MAP.get(part)
        if vk is None:
            raise ValueError(f"Unsupported key in shortcut '{combo}': {part!r}")
        vks.append(vk)

    pressed: list[int] = []
    try:
        for vk in vks:
            _send_inputs(_key_vk_event(vk, False))
            pressed.append(vk)
            time.sleep(0.015)
        time.sleep(0.02)
    finally:
        for vk in reversed(pressed):
            try:
                _send_inputs(_key_vk_event(vk, True))
            except Exception:
                pass


def type_text(
    text: str,
    cancel_event: threading.Event | None = None,
    delay_ms: int = 8,
) -> int:
    """Type real Unicode text (supports English, symbols & Hindi Devanagari)."""
    _require_windows()
    typed = 0
    delay_s = max(0.0, min(0.05, delay_ms / 1000.0))
    for ch in text:
        if cancel_event is not None and cancel_event.is_set():
            break
        if ch == "\n":
            press_key("enter")
        elif ch == "\t":
            press_key("tab")
        else:
            code = ord(ch)
            # Encode BMP chars directly via KEYEVENTF_UNICODE
            if code <= 0xFFFF:
                _send_inputs(
                    _INPUT(
                        type=INPUT_KEYBOARD,
                        union=_INPUT_UNION(
                            ki=_KEYBDINPUT(wVk=0, wScan=code, dwFlags=KEYEVENTF_UNICODE, time=0, dwExtraInfo=None)
                        ),
                    ),
                    _INPUT(
                        type=INPUT_KEYBOARD,
                        union=_INPUT_UNION(
                            ki=_KEYBDINPUT(
                                wVk=0,
                                wScan=code,
                                dwFlags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP,
                                time=0,
                                dwExtraInfo=None,
                            )
                        ),
                    ),
                )
        typed += 1
        if delay_s > 0:
            time.sleep(delay_s)
    return typed
