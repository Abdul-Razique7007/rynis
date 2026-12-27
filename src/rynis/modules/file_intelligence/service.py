"""File Intelligence Service (document reader, report writer, safe organizer).

Strictly enforces `SafetyGate.is_path_approved()`. Never overwrites or deletes
files without explicit user confirmation.
"""

from __future__ import annotations

import shutil
from datetime import datetime, timezone
from pathlib import Path

from rynis.modules.computer_control.files_controller import resolve_folder_alias
from rynis.modules.safety.gate import SafetyGate

_TEXT_EXTENSIONS = frozenset({".txt", ".md", ".csv", ".json", ".log", ".py", ".yaml", ".yml", ".xml", ".ini"})

_CATEGORY_MAP: dict[str, str] = {
    ".pdf": "Documents",
    ".doc": "Documents",
    ".docx": "Documents",
    ".txt": "Documents",
    ".md": "Documents",
    ".xlsx": "Spreadsheets",
    ".csv": "Spreadsheets",
    ".png": "Images",
    ".jpg": "Images",
    ".jpeg": "Images",
    ".webp": "Images",
    ".mp4": "Videos",
    ".mkv": "Videos",
    ".mp3": "Audio",
    ".wav": "Audio",
    ".zip": "Archives",
    ".7z": "Archives",
    ".rar": "Archives",
    ".py": "Code",
    ".js": "Code",
    ".json": "Data",
}


class FileIntelligenceService:
    """Reads supported local docs, previews folder organization & saves reports."""

    def __init__(self, safety_gate: SafetyGate, project_root: Path | None = None) -> None:
        self._safety = safety_gate
        self._project_root = project_root

    def read_document(self, path_str: str, *, max_chars: int = 16000) -> tuple[bool, str, str]:
        """Return `(ok, content, message)` for supported text docs and PDFs."""
        path = resolve_folder_alias(path_str, self._project_root).expanduser().resolve()
        ok, msg = self._safety.is_path_approved(path)
        if not ok:
            return False, "", msg
        if not path.is_file():
            return False, "", f"File not found: {path}"

        ext = path.suffix.lower()
        if ext in _TEXT_EXTENSIONS:
            try:
                content = path.read_text(encoding="utf-8", errors="replace")
                if len(content) > max_chars:
                    content = content[:max_chars] + "\n... [truncated]"
                return True, content, f"Loaded {path.name} ({len(content)} chars)."
            except Exception as exc:
                return False, "", f"Could not read '{path.name}': {exc}"

        if ext == ".pdf":
            try:
                import pypdf  # type: ignore[import-not-found]
            except ImportError:
                return (
                    False,
                    "",
                    "PDF text extraction requires the optional package 'pypdf'. "
                    "Install it inside .venv (`pip install pypdf`) to read PDFs.",
                )
            try:
                reader = pypdf.PdfReader(str(path))
                pages: list[str] = []
                for idx, page in enumerate(reader.pages[:40], start=1):
                    txt = (page.extract_text() or "").strip()
                    if txt:
                        pages.append(f"--- Page {idx} ---\n{txt}")
                joined = "\n\n".join(pages)
                if not joined:
                    return False, "", "No selectable text found (PDF may be scanned/image-only)."
                if len(joined) > max_chars:
                    joined = joined[:max_chars] + "\n... [truncated]"
                return True, joined, f"Extracted text from {len(reader.pages)} page(s) in {path.name}."
            except Exception as exc:
                return False, "", f"Failed to parse PDF '{path.name}': {exc}"

        return False, "", f"Unsupported file type '{ext}'. Supported: text/code/config files and PDF (with pypdf)."

    def preview_organize_folder(self, folder: str) -> tuple[bool, list[tuple[Path, Path]], str]:
        """Build a non-destructive move plan grouping top-level files by category."""
        root = resolve_folder_alias(folder, self._project_root).expanduser().resolve()
        ok, msg = self._safety.is_path_approved(root)
        if not ok:
            return False, [], msg
        if not root.is_dir():
            return False, [], f"Folder not found: {root}"

        moves: list[tuple[Path, Path]] = []
        for entry in sorted(root.iterdir()):
            if not entry.is_file():
                continue
            category = _CATEGORY_MAP.get(entry.suffix.lower())
            if not category:
                continue
            dest = root / category / entry.name
            if dest != entry:
                moves.append((entry, dest))
        return True, moves, f"Planned {len(moves)} move(s) inside {root}."

    def apply_organize_moves(
        self,
        moves: list[tuple[Path, Path]],
        *,
        confirmed: bool = False,
    ) -> tuple[bool, str, int]:
        """Move previewed files only after explicit user confirmation (never overwrites)."""
        if not confirmed:
            return False, "Folder organization blocked — explicit user approval required.", 0
        moved = 0
        skipped = 0
        for src, dst in moves:
            ok_s, _ = self._safety.is_path_approved(src)
            ok_d, _ = self._safety.is_path_approved(dst)
            if not ok_s or not ok_d or not src.is_file() or dst.exists():
                skipped += 1
                continue
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dst))
            if dst.is_file() and not src.exists():
                moved += 1
        return True, f"Organized {moved} file(s) ({skipped} skipped to prevent overwrite/violations).", moved

    def save_report(
        self,
        folder: str,
        filename: str,
        markdown_content: str,
        *,
        overwrite: bool = False,
    ) -> tuple[bool, str, Path | None]:
        """Write a Markdown report safely inside an approved folder."""
        root = resolve_folder_alias(folder, self._project_root).expanduser().resolve()
        if any(sep in filename for sep in ("/", "\\", "..")) or not filename.strip():
            return False, "Invalid report filename.", None
        fname = filename.strip() if filename.lower().endswith(".md") else f"{filename.strip()}.md"
        target = root / fname
        ok, msg = self._safety.is_path_approved(target)
        if not ok:
            return False, msg, None
        if target.exists() and not overwrite:
            return False, f"Report already exists (overwrite blocked without confirmation): {target}", None
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            header = f"<!-- Generated by RYNIS File Intelligence on {datetime.now(timezone.utc).isoformat()} -->\n\n"
            target.write_text(header + markdown_content.strip() + "\n", encoding="utf-8")
            return True, f"Saved report: {target}", target
        except Exception as exc:
            return False, f"Could not save report: {exc}", None
