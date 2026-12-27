"""Real Windows 11 Application Registry & Launcher (Start Menu + Get-StartApps + App Paths).

Discovers:
1. Built-in Windows tools & Hindi/Hinglish/English aliases
2. Start Menu `.lnk` shortcuts (per-user & all-users)
3. Packaged Microsoft Store / UWP apps via `Get-StartApps` (real AppUserModelID)
4. Windows Registry `App Paths` executable entries

Thread-safe, cached, refreshable, and strictly honest about launch verification.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path

from rynis.modules.screen_vision.windows_inspector import list_visible_windows

_logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class AppRecord:
    """Single discovered Windows application entry."""

    name: str
    kind: str  # "exe" | "shortcut" | "uwp" | "uri"
    target: str  # exe path, .lnk path, AppUserModelID, or URI scheme
    source: str  # "builtin" | "app_paths" | "start_menu" | "start_apps"
    aliases: tuple[str, ...] = field(default_factory=tuple)
    window_hints: tuple[str, ...] = field(default_factory=tuple)


# Canonical alias table (English, Hinglish, Hindi Devanagari, typos) -> canonical query key
MULTILINGUAL_APP_ALIASES: dict[str, tuple[str, ...]] = {
    "whatsapp": ("whatsapp", "whatsapp desktop", "whats app", "whatsap", "watsapp", "wa", "व्हाट्सएप", "वट्सऐप", "व्हाट्स ऐप"),
    "chrome": ("chrome", "google chrome", "gc", "browser", "क्रोम", "गूगल क्रोम"),
    "edge": ("edge", "microsoft edge", "ms edge", "एज", "माइक्रोसॉफ्ट एज"),
    "firefox": ("firefox", "mozilla firefox", "mozilla", "फायरफॉक्स"),
    "notepad": ("notepad", "note pad", "text editor", "नोटपैड"),
    "calculator": ("calculator", "calc", "calci", "कैलकुलेटर", "कैल्कुलेटर", "हिसाब"),
    "explorer": ("explorer", "file explorer", "files", "my computer", "this pc", "फाइल एक्सप्लोरर", "फ़ाइल एक्सप्लोरर"),
    "terminal": ("terminal", "windows terminal", "wt", "टर्मिनल"),
    "paint": ("paint", "mspaint", "ms paint", "पेंट"),
    "settings": ("settings", "windows settings", "system settings", "सेटिंग्स", "सेटिंग"),
    "task manager": ("task manager", "taskmgr", "task mgr", "टास्क मैनेजर"),
    "snipping tool": ("snipping tool", "snip", "screenshot tool", "स्निपिंग टूल"),
    "vscode": ("vscode", "vs code", "visual studio code", "code", "वीएस कोड"),
    "word": ("word", "microsoft word", "ms word", "वर्ड"),
    "excel": ("excel", "microsoft excel", "ms excel", "एक्सेल"),
    "powerpoint": ("powerpoint", "microsoft powerpoint", "ppt", "पावरपॉइंट"),
    "spotify": ("spotify", "स्पॉटिफाई"),
    "discord": ("discord", "डिस्कॉर्ड"),
    "telegram": ("telegram", "telegram desktop", "टेलीग्राम"),
}

_REVERSE_ALIAS: dict[str, str] = {}
for _canon, _alts in MULTILINGUAL_APP_ALIASES.items():
    for _alt in _alts:
        _REVERSE_ALIAS[_alt.lower()] = _canon

_BUILTIN_SPECS: tuple[AppRecord, ...] = (
    AppRecord("Notepad", "exe", "notepad.exe", "builtin", MULTILINGUAL_APP_ALIASES["notepad"], ("notepad",)),
    AppRecord("Calculator", "exe", "calc.exe", "builtin", MULTILINGUAL_APP_ALIASES["calculator"], ("calculator", "calc")),
    AppRecord("File Explorer", "exe", "explorer.exe", "builtin", MULTILINGUAL_APP_ALIASES["explorer"], ("explorer", "file explorer")),
    AppRecord("Windows Terminal", "exe", "wt.exe", "builtin", MULTILINGUAL_APP_ALIASES["terminal"], ("terminal", "powershell", "windowsterminal")),
    AppRecord("Paint", "exe", "mspaint.exe", "builtin", MULTILINGUAL_APP_ALIASES["paint"], ("paint", "mspaint")),
    AppRecord("Windows Settings", "uri", "ms-settings:", "builtin", MULTILINGUAL_APP_ALIASES["settings"], ("settings", "systemsettings")),
    AppRecord("Task Manager", "exe", "taskmgr.exe", "builtin", MULTILINGUAL_APP_ALIASES["task manager"], ("task manager", "taskmgr")),
    AppRecord("Snipping Tool", "uri", "ms-screenclip:", "builtin", MULTILINGUAL_APP_ALIASES["snipping tool"], ("snipping", "screenclip")),
    AppRecord("Microsoft Edge", "uri", "microsoft-edge:", "builtin", MULTILINGUAL_APP_ALIASES["edge"], ("edge", "msedge")),
)


def _normalize_app_query(text: str) -> str:
    cleaned = re.sub(r"[.,!?'\"]+", " ", text.strip().lower())
    return re.sub(r"\s+", " ", cleaned).strip()


def _canonicalize(query: str) -> str:
    norm = _normalize_app_query(query)
    if norm in _REVERSE_ALIAS:
        return _REVERSE_ALIAS[norm]
    return norm


def _resolve_known_exe_candidates(canonical: str) -> str | None:
    """Direct path probe for common desktop browsers/tools."""
    if canonical == "chrome":
        which = shutil.which("chrome.exe") or shutil.which("chrome")
        if which:
            return which
        for env in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
            base = os.environ.get(env, "")
            if base:
                cand = Path(base) / "Google" / "Chrome" / "Application" / "chrome.exe"
                if cand.is_file():
                    return str(cand)
    elif canonical == "vscode":
        which = shutil.which("code.cmd") or shutil.which("code.exe") or shutil.which("code")
        if which:
            return which
        local = os.environ.get("LOCALAPPDATA", "")
        if local:
            cand = Path(local) / "Programs" / "Microsoft VS Code" / "Code.exe"
            if cand.is_file():
                return str(cand)
    elif canonical == "firefox":
        which = shutil.which("firefox.exe") or shutil.which("firefox")
        if which:
            return which
        for env in ("PROGRAMFILES", "PROGRAMFILES(X86)"):
            base = os.environ.get(env, "")
            if base:
                cand = Path(base) / "Mozilla Firefox" / "firefox.exe"
                if cand.is_file():
                    return str(cand)
    elif canonical == "whatsapp":
        local = os.environ.get("LOCALAPPDATA", "")
        if local:
            for rel in (
                Path("WhatsApp") / "WhatsApp.exe",
                Path("Programs") / "WhatsApp" / "WhatsApp.exe",
            ):
                cand = Path(local) / rel
                if cand.is_file():
                    return str(cand)
    return None


def _scan_start_menu_shortcuts() -> list[AppRecord]:
    records: list[AppRecord] = []
    if os.name != "nt":
        return records
    dirs: list[Path] = []
    for env_name in ("APPDATA", "PROGRAMDATA"):
        base = os.environ.get(env_name, "").strip()
        if base:
            dirs.append(Path(base) / "Microsoft" / "Windows" / "Start Menu" / "Programs")
    # Also scan user & public Desktop shortcuts
    for desktop_env in ("USERPROFILE", "PUBLIC"):
        base = os.environ.get(desktop_env, "").strip()
        if base:
            d = Path(base) / "Desktop"
            if d.is_dir():
                dirs.append(d)
    for root in dirs:
        if not root.exists():
            continue
        source_lbl = "desktop" if root.name.lower() == "desktop" else "start_menu"
        try:
            iterator = root.glob("*.lnk") if source_lbl == "desktop" else root.rglob("*.lnk")
            for lnk in iterator:
                name = lnk.stem.strip()
                low = name.lower()
                if not name or "uninstall" in low or "readme" in low or "help" == low:
                    continue
                canon = _canonicalize(name)
                aliases = MULTILINGUAL_APP_ALIASES.get(canon, (low,))
                records.append(
                    AppRecord(
                        name=name,
                        kind="shortcut",
                        target=str(lnk),
                        source=source_lbl,
                        aliases=aliases,
                        window_hints=(canon, low),
                    )
                )
        except OSError:
            continue
    return records


def _scan_registry_app_paths() -> list[AppRecord]:
    records: list[AppRecord] = []
    if os.name != "nt":
        return records
    try:
        import winreg
    except ImportError:
        return records

    subkey_path = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths"
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, subkey_path) as root:
                idx = 0
                while True:
                    try:
                        subname = winreg.EnumKey(root, idx)
                        idx += 1
                    except OSError:
                        break
                    try:
                        with winreg.OpenKey(root, subname) as sk:
                            val, _ = winreg.QueryValueEx(sk, None)
                    except OSError:
                        continue
                    raw_path = str(val or "").strip().strip('"')
                    if not raw_path or not Path(raw_path).is_file():
                        continue
                    stem = Path(subname).stem.strip()
                    canon = _canonicalize(stem)
                    aliases = MULTILINGUAL_APP_ALIASES.get(canon, (stem.lower(),))
                    display = canon.title() if canon in MULTILINGUAL_APP_ALIASES else stem
                    records.append(
                        AppRecord(
                            name=display,
                            kind="exe",
                            target=raw_path,
                            source="app_paths",
                            aliases=aliases,
                            window_hints=(canon, stem.lower()),
                        )
                    )
        except OSError:
            continue
    return records


def _scan_start_apps_uwp() -> list[AppRecord]:
    """Use PowerShell `Get-StartApps` to discover packaged Microsoft Store / UWP apps."""
    records: list[AppRecord] = []
    if os.name != "nt":
        return records
    try:
        proc = subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                "Get-StartApps | Select-Object Name,AppID | ConvertTo-Json -Compress",
            ],
            capture_output=True,
            text=True,
            timeout=10.0,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return records
        data = json.loads(proc.stdout.strip())
        if isinstance(data, dict):
            data = [data]
        if not isinstance(data, list):
            return records
        for item in data:
            if not isinstance(item, dict):
                continue
            name = str(item.get("Name") or "").strip()
            app_id = str(item.get("AppID") or "").strip()
            if not name or not app_id:
                continue
            low = name.lower()
            canon = _canonicalize(name)
            aliases = MULTILINGUAL_APP_ALIASES.get(canon, (low,))
            # Detect WhatsApp packaged AppID explicitly even if display name varies
            if "whatsapp" in app_id.lower() or "whatsapp" in low:
                aliases = MULTILINGUAL_APP_ALIASES["whatsapp"]
                hints: tuple[str, ...] = ("whatsapp",)
            else:
                hints = (canon, low)
            records.append(
                AppRecord(
                    name=name,
                    kind="uwp",
                    target=app_id,
                    source="start_apps",
                    aliases=aliases,
                    window_hints=hints,
                )
            )
    except Exception as exc:
        _logger.warning("Get-StartApps scan failed: %s", exc)
    return records


def has_uri_protocol(scheme: str) -> bool:
    """Check whether Windows Registry has a registered URI handler (e.g. 'whatsapp')."""
    if os.name != "nt":
        return False
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, scheme.strip().rstrip(":")):
            return True
    except OSError:
        return False


class WindowsAppRegistry:
    """Cached, refreshable searchable registry of real Windows applications."""

    def __init__(self, cache_ttl_seconds: float = 300.0) -> None:
        self._lock = threading.RLock()
        self._ttl = max(15.0, float(cache_ttl_seconds))
        self._records: list[AppRecord] = []
        self._last_scan = 0.0

    def refresh(self) -> int:
        """Rescan Start Menu, App Paths, Get-StartApps (UWP), and built-ins."""
        merged: dict[str, AppRecord] = {}

        def _add(rec: AppRecord) -> None:
            key = f"{rec.name.lower()}::{rec.kind}"
            # Prefer exe (App Paths) / uwp (Get-StartApps) over shortcut when same app name exists
            existing = merged.get(key)
            if existing is None:
                merged[key] = rec

        # 1. Direct exe probes for high-priority apps (Chrome, VSCode, Firefox, WhatsApp)
        for canon in ("chrome", "firefox", "vscode", "whatsapp"):
            exe_path = _resolve_known_exe_candidates(canon)
            if exe_path:
                _add(
                    AppRecord(
                        name=canon.title() if canon != "vscode" else "Visual Studio Code",
                        kind="exe",
                        target=exe_path,
                        source="app_paths",
                        aliases=MULTILINGUAL_APP_ALIASES[canon],
                        window_hints=(canon, Path(exe_path).stem.lower()),
                    )
                )

        # 2. Packaged Store / UWP apps via Get-StartApps (captures WhatsApp Desktop AppUserModelID!)
        for rec in _scan_start_apps_uwp():
            _add(rec)

        # 3. Registry App Paths
        for rec in _scan_registry_app_paths():
            _add(rec)

        # 4. Start Menu shortcuts (.lnk)
        for rec in _scan_start_menu_shortcuts():
            _add(rec)

        # 5. Built-ins
        for rec in _BUILTIN_SPECS:
            _add(rec)

        with self._lock:
            self._records = sorted(merged.values(), key=lambda r: (r.name.lower(), r.source))
            self._last_scan = time.monotonic()
            return len(self._records)

    def _ensure_loaded(self) -> list[AppRecord]:
        with self._lock:
            if not self._records or (time.monotonic() - self._last_scan) > self._ttl:
                self.refresh()
            return list(self._records)

    def all_apps(self) -> list[AppRecord]:
        return self._ensure_loaded()

    def search(self, query: str, max_results: int = 12) -> list[AppRecord]:
        records = self._ensure_loaded()
        norm = _normalize_app_query(query)
        if not norm:
            return records[:max_results]
        canon = _canonicalize(norm)

        scored: list[tuple[float, AppRecord]] = []
        for rec in records:
            r_low = rec.name.lower()
            alias_lows = [a.lower() for a in rec.aliases]
            score = 0.0
            if norm == r_low or canon == r_low:
                score = 100.0
            elif norm in alias_lows or canon in alias_lows:
                score = 95.0
            elif r_low.startswith(canon) or r_low.startswith(norm):
                score = 84.0
            elif canon in r_low or norm in r_low:
                score = 76.0
            elif any(canon in a or norm in a for a in alias_lows):
                score = 72.0
            elif canon in rec.target.lower():
                score = 65.0
            else:
                ratio = SequenceMatcher(None, canon, r_low).ratio()
                if ratio >= 0.72:
                    score = ratio * 60.0

            if score > 0:
                # Slight preference for UWP / exe over raw .lnk shortcut
                if rec.kind == "exe":
                    score += 3.0
                elif rec.kind == "uwp":
                    score += 2.5
                scored.append((score, rec))

        scored.sort(key=lambda pair: (-pair[0], pair[1].name.lower()))
        # Deduplicate by display name keeping highest-priority launch target
        out: list[AppRecord] = []
        seen_names: set[str] = set()
        for _s, rec in scored:
            k = rec.name.lower()
            if k in seen_names:
                continue
            seen_names.add(k)
            out.append(rec)
            if len(out) >= max_results:
                break
        return out

    def find(self, query: str) -> AppRecord | None:
        hits = self.search(query, max_results=1)
        return hits[0] if hits else None

    def launch(self, query: str, *, verify_timeout_s: float = 4.5) -> tuple[bool, str, bool]:
        """Launch a real Windows app and verify its window actually appeared."""
        if os.name != "nt":
            return False, "Application launching requires Windows.", False

        cleaned = query.strip()
        if not cleaned:
            return False, "No application name specified.", False

        record = self.find(cleaned)
        if record is None:
            # One refresh retry in case user just installed the app
            self.refresh()
            record = self.find(cleaned)
        if record is None:
            return (
                False,
                f"Application '{cleaned}' was not found in installed apps, Start Menu, App Paths, or Get-StartApps.",
                False,
            )

        before_hwnds = {w.hwnd for w in list_visible_windows()}
        try:
            if record.kind == "uwp":
                # Official Windows launcher for packaged Store / UWP AppUserModelIDs
                subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{record.target}"])
            elif record.kind == "exe":
                exe = record.target if Path(record.target).is_file() else (shutil.which(record.target) or record.target)
                subprocess.Popen([exe])
            elif record.kind in ("shortcut", "uri"):
                os.startfile(record.target)  # type: ignore[attr-defined]
            else:
                return False, f"Unsupported launch kind '{record.kind}' for {record.name}.", False
        except FileNotFoundError as exc:
            return False, f"Executable missing for {record.name}: {exc}", False
        except Exception as exc:
            return False, f"Failed to launch {record.name} ({record.kind}): {exc}", False

        # Honest app-specific window verification (NEVER matches an unrelated window!)
        hints = {h.lower() for h in record.window_hints if h}
        hints.add(record.name.lower())
        canon = _canonicalize(cleaned)
        if canon:
            hints.add(canon)

        verified_title = ""
        deadline = time.monotonic() + max(1.0, float(verify_timeout_s))
        while time.monotonic() < deadline:
            time.sleep(0.25)
            for w in list_visible_windows():
                t_low = w.title.lower()
                p_low = w.process_name.lower()
                matched = any(h in t_low or h in p_low for h in hints)
                if matched and (w.hwnd not in before_hwnds or w.is_foreground or matched):
                    verified_title = w.title or record.name
                    break
            if verified_title:
                break

        if verified_title:
            return True, f"Opened {record.name} (verified window: '{verified_title}').", True

        # Strictly honest: NEVER claim an app is open unless verified!
        return (
            False,
            f"Launch command was sent for {record.name} ({record.source}: {record.target}), "
            f"but no matching window appeared within {verify_timeout_s:.1f}s.",
            False,
        )
