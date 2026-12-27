"""File Discovery, Metadata & Platform Compatibility Inspection (approved roots only)."""

from __future__ import annotations

import hashlib
import mimetypes
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from rynis.modules.computer_control.files_controller import resolve_folder_alias
from rynis.modules.safety.gate import SafetyGate

CATEGORY_EXTENSIONS: dict[str, frozenset[str]] = {
    "images": frozenset({".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".svg"}),
    "videos": frozenset({".mp4", ".mkv", ".mov", ".avi", ".webm", ".wmv"}),
    "documents": frozenset({".pdf", ".doc", ".docx", ".txt", ".md", ".csv", ".xlsx", ".pptx", ".rtf"}),
    "audio": frozenset({".mp3", ".wav", ".m4a", ".flac", ".ogg", ".aac"}),
    "archives": frozenset({".zip", ".7z", ".rar", ".tar", ".gz"}),
}

_EXT_TO_CAT: dict[str, str] = {}
for _cat, _exts in CATEGORY_EXTENSIONS.items():
    for _ext in _exts:
        _EXT_TO_CAT[_ext] = _cat

_BLOCKED_EXEC_EXTS = frozenset({".exe", ".bat", ".cmd", ".msi", ".ps1", ".vbs", ".scr", ".com"})

PLATFORM_MAX_MB: dict[str, float] = {
    "whatsapp": 100.0,
    "telegram": 2000.0,
    "gmail": 25.0,
    "browser": 200.0,
}


@dataclass(frozen=True)
class FileMetadata:
    path: str
    name: str
    extension: str
    category: str
    size_bytes: int
    modified_iso: str
    created_iso: str
    mime_type: str
    sha256: str = ""


def classify_extension(ext: str) -> str:
    return _EXT_TO_CAT.get(ext.lower(), "other")


def _parse_date_filter(modified_after: str) -> datetime | None:
    raw = modified_after.strip().lower()
    if not raw:
        return None
    now = datetime.now(timezone.utc)
    if raw == "today":
        return now.replace(hour=0, minute=0, second=0, microsecond=0)
    if raw == "yesterday":
        return (now - timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    if raw in ("last_7_days", "week", "7d"):
        return now - timedelta(days=7)
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        return None


def _build_metadata(entry: Path, *, compute_hash: bool = False) -> FileMetadata:
    st = entry.stat()
    ext = entry.suffix.lower()
    mime, _ = mimetypes.guess_type(entry.name)
    sha = ""
    if compute_hash and st.st_size <= 50 * 1024 * 1024:
        try:
            h = hashlib.sha256()
            with entry.open("rb") as f:
                for chunk in iter(lambda: f.read(1024 * 1024), b""):
                    h.update(chunk)
            sha = h.hexdigest()[:16]
        except OSError:
            sha = ""
    return FileMetadata(
        path=str(entry),
        name=entry.name,
        extension=ext,
        category=classify_extension(ext),
        size_bytes=st.st_size,
        modified_iso=datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat(),
        created_iso=datetime.fromtimestamp(st.st_ctime, tz=timezone.utc).isoformat(),
        mime_type=mime or "application/octet-stream",
        sha256=sha,
    )


def discover_files(
    safety_gate: SafetyGate,
    *,
    query: str = "",
    folder: str = "",
    category: str = "",
    extension: str = "",
    modified_after: str = "",
    include_folders: bool = False,
    max_results: int = 25,
    project_root: Path | None = None,
    recordings_dir: Path | None = None,
) -> tuple[bool, list[FileMetadata], str]:
    """Search files (and optionally folders!) inside approved roots by name, extension, category & date."""
    q = query.strip().lower()
    cat = category.strip().lower()
    ext_filter = extension.strip().lower()
    if ext_filter and not ext_filter.startswith("."):
        ext_filter = "." + ext_filter
    after_dt = _parse_date_filter(modified_after)

    if folder.strip():
        low_f = folder.strip().lower()
        if low_f == "recordings" and recordings_dir is not None:
            roots = [recordings_dir]
        else:
            roots = [resolve_folder_alias(folder, project_root)]
    else:
        roots = list(safety_gate.approved_roots)
        if recordings_dir is not None and recordings_dir not in roots:
            roots.append(recordings_dir)

    results: list[FileMetadata] = []
    for root in roots:
        resolved = root.expanduser().resolve()
        ok, _msg = safety_gate.is_path_approved(resolved)
        if not ok or not resolved.exists():
            continue
        try:
            for entry in resolved.rglob("*"):
                is_dir = entry.is_dir()
                if is_dir and not (include_folders and not ext_filter and (not cat or cat in ("all", "folder", "folders"))):
                    continue
                if not is_dir and not entry.is_file():
                    continue
                if q and q not in entry.name.lower():
                    continue
                if is_dir:
                    st = entry.stat()
                    results.append(
                        FileMetadata(
                            path=str(entry),
                            name=entry.name,
                            extension="",
                            category="folder",
                            size_bytes=0,
                            modified_iso=datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat(),
                            created_iso=datetime.fromtimestamp(st.st_ctime, tz=timezone.utc).isoformat(),
                            mime_type="inode/directory",
                        )
                    )
                else:
                    e_ext = entry.suffix.lower()
                    if ext_filter and e_ext != ext_filter:
                        continue
                    if cat and cat != "all" and classify_extension(e_ext) != cat:
                        continue
                    if after_dt is not None:
                        mtime = datetime.fromtimestamp(entry.stat().st_mtime, tz=timezone.utc)
                        if mtime < after_dt:
                            continue
                    results.append(_build_metadata(entry, compute_hash=False))
                if len(results) >= max_results:
                    break
        except OSError:
            continue
        if len(results) >= max_results:
            break

    results.sort(key=lambda m: m.modified_iso, reverse=True)
    if not results:
        return True, [], "No matching items found inside approved folders."
    return True, results, f"Found {len(results)} matching item(s)."


def inspect_file(
    safety_gate: SafetyGate,
    path_str: str,
    *,
    platform: str = "",
    project_root: Path | None = None,
) -> tuple[bool, FileMetadata | None, list[str], str]:
    """Inspect real file metadata, checksum & target platform restrictions."""
    path = resolve_folder_alias(path_str, project_root).expanduser().resolve()
    ok, msg = safety_gate.is_path_approved(path)
    if not ok:
        return False, None, [], msg
    if not path.is_file():
        return False, None, [], f"File not found: {path}"

    meta = _build_metadata(path, compute_hash=True)
    warnings: list[str] = []
    size_mb = meta.size_bytes / (1024.0 * 1024.0)
    plat = platform.strip().lower()

    if plat == "gmail" and meta.extension in _BLOCKED_EXEC_EXTS:
        warnings.append(f"Gmail blocks executable attachment type '{meta.extension}'.")
    if plat in PLATFORM_MAX_MB and size_mb > PLATFORM_MAX_MB[plat]:
        warnings.append(
            f"File size ({size_mb:.1f} MB) exceeds typical {plat.title()} limit ({PLATFORM_MAX_MB[plat]:.0f} MB)."
        )
    elif plat == "whatsapp" and meta.category == "images" and size_mb > 16.0:
        warnings.append(f"Image size ({size_mb:.1f} MB) may be compressed or rejected by WhatsApp.")

    summary = (
        f"{meta.name} | {meta.category} | {size_mb:.2f} MB | {meta.mime_type} | "
        f"Modified: {meta.modified_iso[:19]} UTC"
    )
    if warnings:
        summary += " | Warnings: " + "; ".join(warnings)
    return True, meta, warnings, summary
