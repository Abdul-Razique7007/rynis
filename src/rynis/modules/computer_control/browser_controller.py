"""Safe Windows browser navigation controller (http/https allowlist only)."""

from __future__ import annotations

import os
import webbrowser
from urllib.parse import urlparse

from rynis.modules.computer_control.input_win32 import execute_shortcut

_SAFE_SCHEMES = frozenset({"http", "https"})


def normalize_safe_url(raw_url: str) -> str | None:
    text = raw_url.strip()
    if not text:
        return None
    if "://" not in text:
        if " " in text or "." not in text:
            return None
        text = "https://" + text
    parsed = urlparse(text)
    if parsed.scheme.lower() not in _SAFE_SCHEMES or not parsed.netloc:
        return None
    return text


def open_website(raw_url: str) -> tuple[bool, str]:
    url = normalize_safe_url(raw_url)
    if url is None:
        return False, f"Refused unsafe or invalid URL: {raw_url!r} (only http/https allowed)."
    try:
        opened = webbrowser.open(url, new=2)
        if not opened and os.name == "nt":
            os.startfile(url)  # type: ignore[attr-defined]
        return True, f"Opened website: {url}"
    except Exception as exc:
        return False, f"Failed to open website '{url}': {exc}"


def browser_tab_action(action: str) -> tuple[bool, str]:
    mapping = {
        "next": ("ctrl+tab", "Switched to next browser tab."),
        "prev": ("ctrl+shift+tab", "Switched to previous browser tab."),
        "new": ("ctrl+t", "Opened a new browser tab."),
        "close": ("ctrl+w", "Closed active browser tab."),
    }
    entry = mapping.get(action)
    if entry is None:
        return False, f"Unknown browser tab action: {action!r}"
    combo, msg = entry
    try:
        execute_shortcut(combo)
        return True, msg
    except Exception as exc:
        return False, f"Tab shortcut failed: {exc}"
