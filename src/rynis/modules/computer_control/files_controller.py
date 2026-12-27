"""Safe, allowlist-enforced Windows file & folder operations."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from rynis.modules.safety.gate import SafetyGate


def _windows_known_folder(folder_alias: str) -> Path | None:
    """Resolve real Windows Shell Known Folder (handles OneDrive-redirected Desktop/Documents!)."""
    if os.name != "nt":
        return None
    guids = {
        "desktop": "{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}",
        "documents": "{FDD39AD0-238F-46AF-ADB4-6C85480369C7}",
        "downloads": "{374DE290-123F-4565-9164-39C4925E467B}",
        "pictures": "{33E28130-4E1E-4676-835A-98395C3BC3BB}",
    }
    raw_guid = guids.get(folder_alias)
    if not raw_guid:
        return None
    try:
        import ctypes
        import uuid
        from ctypes import wintypes

        class _GUID(ctypes.Structure):
            _fields_ = [
                ("Data1", wintypes.DWORD),
                ("Data2", wintypes.WORD),
                ("Data3", wintypes.WORD),
                ("Data4", ctypes.c_ubyte * 8),
            ]

        u = uuid.UUID(raw_guid)
        guid = _GUID(u.time_low, u.time_mid, u.time_hi_version, (ctypes.c_ubyte * 8)(*u.bytes[8:]))
        path_ptr = ctypes.c_wchar_p()
        res = ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(path_ptr))
        if res == 0 and path_ptr.value:
            resolved = Path(path_ptr.value)
            ctypes.windll.ole32.CoTaskMemFree(path_ptr)
            if resolved.exists():
                return resolved
    except Exception:
        pass
    # Safe OneDrive fallback check
    home = Path.home()
    folder_cap = folder_alias.title()
    for env_key in ("OneDriveConsumer", "OneDrive", "OneDriveCommercial"):
        od = os.environ.get(env_key, "").strip()
        if od:
            cand = Path(od) / folder_cap
            if cand.exists():
                return cand
    return home / folder_cap


def resolve_folder_alias(name: str, project_root: Path | None = None) -> Path:
    """Resolve user-friendly folder names cleanly to real Windows paths (OneDrive-aware)."""
    home = Path.home()
    low = name.strip().lower().rstrip("\\/")
    desktop = _windows_known_folder("desktop") or (home / "Desktop")
    documents = _windows_known_folder("documents") or (home / "Documents")
    downloads = _windows_known_folder("downloads") or (home / "Downloads")
    pictures = _windows_known_folder("pictures") or (home / "Pictures")
    aliases: dict[str, Path] = {
        "downloads": downloads,
        "download": downloads,
        "documents": documents,
        "document": documents,
        "docs": documents,
        "desktop": desktop,
        "pictures": pictures,
        "photos": pictures,
        "images": pictures,
        "videos": home / "Videos",
        "music": home / "Music",
    }
    if project_root is not None:
        aliases["rynis"] = project_root
        aliases["data"] = project_root / "data"
    if low in aliases:
        return aliases[low]
    return Path(name).expanduser()


class FilesController:
    """File/folder controller restricted strictly to SafetyGate approved roots."""

    def __init__(self, safety_gate: SafetyGate, project_root: Path | None = None) -> None:
        self._safety = safety_gate
        self._project_root = project_root

    def _require_approved(self, path: Path) -> tuple[bool, Path, str]:
        resolved = path.expanduser().resolve()
        ok, msg = self._safety.is_path_approved(resolved)
        return ok, resolved, msg

    def open_folder(self, target: str) -> tuple[bool, str, bool]:
        path = resolve_folder_alias(target, self._project_root)
        ok, resolved, msg = self._require_approved(path)
        if not ok:
            return False, msg, False
        if not resolved.exists():
            return False, f"Folder does not exist: {resolved}", False
        try:
            os.startfile(str(resolved))  # type: ignore[attr-defined]
            return True, f"Opened folder: {resolved}", True
        except Exception as exc:
            return False, f"Failed to open folder '{resolved}': {exc}", False

    def search_files(
        self,
        query: str,
        folder: str | None = None,
        max_results: int = 20,
    ) -> tuple[bool, str, list[str]]:
        q = query.strip().lower().lstrip(".")
        if not q:
            return False, "No search term provided.", []

        roots = (
            [resolve_folder_alias(folder, self._project_root)]
            if folder
            else self._safety.approved_roots
        )
        matches: list[str] = []
        for root in roots:
            ok, resolved, _msg = self._require_approved(root)
            if not ok or not resolved.exists():
                continue
            try:
                for entry in resolved.rglob("*"):
                    if not entry.is_file():
                        continue
                    name_low = entry.name.lower()
                    if q in name_low or name_low.endswith(f".{q}"):
                        matches.append(str(entry))
                        if len(matches) >= max_results:
                            return True, f"Found {len(matches)}+ file(s) matching '{query}'.", matches
            except OSError:
                continue

        if not matches:
            return True, f"No files matching '{query}' found in approved folders.", []
        return True, f"Found {len(matches)} file(s) matching '{query}'.", matches

    def create_folder(self, target: str) -> tuple[bool, str, bool]:
        path = resolve_folder_alias(target, self._project_root)
        ok, resolved, msg = self._require_approved(path)
        if not ok:
            return False, msg, False
        try:
            resolved.mkdir(parents=True, exist_ok=True)
            verified = resolved.is_dir()
            return verified, f"Created folder: {resolved}", verified
        except Exception as exc:
            return False, f"Could not create folder '{resolved}': {exc}", False

    def create_text_file(
        self,
        target: str,
        content: str,
        *,
        overwrite: bool = False,
    ) -> tuple[bool, str, bool]:
        """Safely write a UTF-8 text file inside an approved folder.

        Never overwrites an existing file unless `overwrite=True` (confirmed).
        """
        path = resolve_folder_alias(target, self._project_root)
        ok, resolved, msg = self._require_approved(path)
        if not ok:
            return False, msg, False
        if resolved.exists() and not overwrite:
            return (
                False,
                f"File already exists (overwrite blocked without confirmation): {resolved}",
                False,
            )
        try:
            resolved.parent.mkdir(parents=True, exist_ok=True)
            resolved.write_text(content, encoding="utf-8")
            verified = resolved.is_file() and resolved.read_text(encoding="utf-8") == content
            return verified, f"Saved text file ({len(content)} chars): {resolved}", verified
        except Exception as exc:
            return False, f"Could not write file '{resolved}': {exc}", False

    def rename_path(self, src: str, new_name: str) -> tuple[bool, str, bool]:
        ok, resolved, msg = self._require_approved(Path(src))
        if not ok:
            return False, msg, False
        if not resolved.exists():
            return False, f"Source not found: {resolved}", False
        if not new_name.strip() or any(sep in new_name for sep in ("/", "\\", "..")):
            return False, f"Invalid new name: {new_name!r}", False
        dest = resolved.with_name(new_name.strip())
        ok_dst, resolved_dst, msg_dst = self._require_approved(dest)
        if not ok_dst:
            return False, msg_dst, False
        if resolved_dst.exists():
            return False, f"Destination already exists: {resolved_dst}", False
        try:
            resolved.rename(resolved_dst)
            verified = resolved_dst.exists() and not resolved.exists()
            return verified, f"Renamed '{resolved.name}' -> '{resolved_dst.name}'.", verified
        except Exception as exc:
            return False, f"Rename failed: {exc}", False

    def copy_file(self, src: str, dst: str) -> tuple[bool, str, bool]:
        ok_s, r_src, msg_s = self._require_approved(Path(src))
        if not ok_s:
            return False, msg_s, False
        ok_d, r_dst, msg_d = self._require_approved(resolve_folder_alias(dst, self._project_root))
        if not ok_d:
            return False, msg_d, False
        if not r_src.is_file():
            return False, f"Source file not found: {r_src}", False
        target = (r_dst / r_src.name) if r_dst.is_dir() else r_dst
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(r_src, target)
            verified = target.is_file()
            return verified, f"Copied to: {target}", verified
        except Exception as exc:
            return False, f"Copy failed: {exc}", False

    def move_file(self, src: str, dst: str) -> tuple[bool, str, bool]:
        ok_s, r_src, msg_s = self._require_approved(Path(src))
        if not ok_s:
            return False, msg_s, False
        ok_d, r_dst, msg_d = self._require_approved(resolve_folder_alias(dst, self._project_root))
        if not ok_d:
            return False, msg_d, False
        if not r_src.exists():
            return False, f"Source not found: {r_src}", False
        target = (r_dst / r_src.name) if r_dst.is_dir() else r_dst
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(r_src), str(target))
            verified = target.exists() and not r_src.exists()
            return verified, f"Moved to: {target}", verified
        except Exception as exc:
            return False, f"Move failed: {exc}", False

    def delete_file(self, src: str, *, confirmed: bool = False) -> tuple[bool, str, bool]:
        """Never permanently delete without explicit user confirmation."""
        if not confirmed:
            return False, "Permanent deletion blocked — explicit confirmation required.", False
        ok, resolved, msg = self._require_approved(Path(src))
        if not ok:
            return False, msg, False
        if not resolved.exists():
            return False, f"Path not found: {resolved}", False
        try:
            if resolved.is_dir():
                shutil.rmtree(resolved)
            else:
                resolved.unlink()
            verified = not resolved.exists()
            return verified, f"Deleted: {resolved}", verified
        except Exception as exc:
            return False, f"Delete failed: {exc}", False
