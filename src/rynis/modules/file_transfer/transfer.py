"""Real Universal Drag, Drop & File Attachment Transfer Engine.

Supports:
- Actual Win32 mouse drag-and-drop (`drag_mouse`) with DPI & multi-monitor awareness
- Universal file attachment via clipboard URL list (`Ctrl+V`) or Windows `#32770` File Open dialog
- Platform checks (WhatsApp, Telegram, Gmail, Browser upload forms, Desktop apps)
- Visual verification hook (`verify_transfer`) — never claims upload success without verification!
- Transfer job tracking & cancellation (`cancel_transfer`)
"""

from __future__ import annotations

import threading
import time
import uuid
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from rynis.modules.computer_control.apps_windows import focus_window
from rynis.modules.computer_control.files_controller import resolve_folder_alias
from rynis.modules.computer_control.input_win32 import (
    drag_mouse,
    execute_shortcut,
    get_dpi_scale,
    move_mouse,
    press_key,
    type_text,
    virtual_screen_bounds,
)
from rynis.modules.file_transfer.discovery import inspect_file
from rynis.modules.safety.gate import SafetyGate
from rynis.modules.screen_vision.windows_inspector import get_active_window, list_visible_windows

ClipboardFilesCallback = Callable[[list[str]], bool]
ConfirmationCallback = Callable[[str], bool]
CaptureHashCallback = Callable[[], str]


@dataclass
class TransferJob:
    job_id: str
    files: list[str]
    destination: str
    method: str  # "drag_drop" | "clipboard_attach" | "dialog_attach" | "upload"
    status: str  # "pending" | "running" | "awaiting_approval" | "attached_unverified" | "verified" | "failed" | "cancelled"
    progress_percent: int = 0
    verified: bool = False
    message: str = ""
    error: str = ""
    cancel_event: threading.Event = field(default_factory=threading.Event, repr=False)
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "files": list(self.files),
            "destination": self.destination,
            "method": self.method,
            "status": self.status,
            "progress_percent": self.progress_percent,
            "verified": self.verified,
            "message": self.message,
            "error": self.error,
            "created_at": self.created_at,
        }


class FileTransferManager:
    """Thread-safe universal drag-drop, attachment & transfer coordinator."""

    def __init__(self, safety_gate: SafetyGate, project_root: Path | None = None) -> None:
        self._safety = safety_gate
        self._project_root = project_root
        self._lock = threading.RLock()
        self._jobs: dict[str, TransferJob] = {}
        self._recent: deque[str] = deque(maxlen=40)
        self._drag_origin: tuple[int, int] | None = None
        self._drag_file_path: str = ""

    def _register_job(self, files: list[str], destination: str, method: str) -> TransferJob:
        job = TransferJob(
            job_id=uuid.uuid4().hex[:8],
            files=list(files),
            destination=destination,
            method=method,
            status="running",
        )
        with self._lock:
            self._jobs[job.job_id] = job
            self._recent.appendleft(job.job_id)
        return job

    def get_job(self, job_id: str) -> TransferJob | None:
        with self._lock:
            if not job_id and self._recent:
                return self._jobs.get(self._recent[0])
            return self._jobs.get(job_id)

    def cancel_transfer(self, job_id: str = "") -> tuple[bool, str]:
        job = self.get_job(job_id)
        if job is None:
            return False, "No active or matching transfer job found."
        job.cancel_event.set()
        if job.status in ("pending", "running", "awaiting_approval"):
            job.status = "cancelled"
            job.message = f"Transfer '{job.job_id}' cancelled by user."
        return True, f"Cancelled transfer '{job.job_id}'."

    def validate_files(self, file_paths: list[str], destination: str) -> tuple[bool, list[str], list[str], str]:
        """Validate every file against SafetyGate approved roots & platform limits."""
        if not file_paths:
            return False, [], [], "No files specified for transfer."
        validated: list[str] = []
        warnings: list[str] = []
        for raw in file_paths:
            ok, meta, f_warns, msg = inspect_file(
                self._safety,
                raw,
                platform=destination,
                project_root=self._project_root,
            )
            if not ok or meta is None:
                return False, [], warnings, msg
            validated.append(meta.path)
            warnings.extend(f_warns)
        return True, validated, warnings, f"Validated {len(validated)} file(s)."

    def drag_file_step(
        self,
        *,
        start_x: int,
        start_y: int,
        end_x: int,
        end_y: int,
        file_path: str = "",
        capture_hash_cb: CaptureHashCallback | None = None,
    ) -> dict[str, Any]:
        """Perform a real DPI-clamped Windows drag-and-drop mouse operation."""
        min_x, min_y, max_x, max_y = virtual_screen_bounds()
        sx = max(min_x, min(max_x, int(start_x)))
        sy = max(min_y, min(max_y, int(start_y)))
        ex = max(min_x, min(max_x, int(end_x)))
        ey = max(min_y, min(max_y, int(end_y)))
        dpi = get_dpi_scale()

        job = self._register_job([file_path] if file_path else [], f"coords({ex},{ey})", "drag_drop")
        before_hash = capture_hash_cb() if capture_hash_cb else ""
        try:
            fx, fy = drag_mouse(sx, sy, ex, ey, steps=14, duration_s=0.35)
        except Exception as exc:
            job.status = "failed"
            job.error = str(exc)
            return {"ok": False, "verified": False, "job_id": job.job_id, "message": f"Drag failed: {exc}"}

        time.sleep(0.55)
        after_hash = capture_hash_cb() if capture_hash_cb else ""
        changed = bool(before_hash and after_hash and before_hash != after_hash)
        job.progress_percent = 100
        job.verified = changed
        job.status = "verified" if changed else "attached_unverified"
        job.message = (
            f"Dragged ({sx},{sy}) -> ({fx},{fy}) [DPI {dpi:.2f}x]. "
            + ("Visual change detected — verify attachment preview." if changed else "No screen change detected — verify visually.")
        )
        return {"ok": True, "verified": changed, "job_id": job.job_id, "message": job.message}

    def begin_drag(self, file_path: str, x: int, y: int) -> dict[str, Any]:
        self._drag_origin = (int(x), int(y))
        self._drag_file_path = file_path
        move_mouse(int(x), int(y))
        return {
            "ok": True,
            "verified": True,
            "message": f"Positioned drag source at ({x},{y}) for '{file_path}'. Now call drop_file with destination coordinates.",
        }

    def finish_drop(
        self,
        dest_x: int,
        dest_y: int,
        *,
        capture_hash_cb: CaptureHashCallback | None = None,
    ) -> dict[str, Any]:
        if self._drag_origin is None:
            return {"ok": False, "verified": False, "message": "Call drag_file first to set source coordinates."}
        sx, sy = self._drag_origin
        fp = self._drag_file_path
        self._drag_origin = None
        self._drag_file_path = ""
        return self.drag_file_step(
            start_x=sx, start_y=sy, end_x=dest_x, end_y=dest_y, file_path=fp, capture_hash_cb=capture_hash_cb
        )

    def attach_files(
        self,
        *,
        file_paths: list[str],
        destination_app: str,
        copy_files_cb: ClipboardFilesCallback | None,
        confirm_cb: ConfirmationCallback | None = None,
        capture_hash_cb: CaptureHashCallback | None = None,
        submit_after_attach: bool = False,
        recipient: str = "",
    ) -> dict[str, Any]:
        """Safely attach 1+ approved files into WhatsApp, Telegram, Gmail, or browser upload window."""
        ok_v, valid_paths, warnings, v_msg = self.validate_files(file_paths, destination_app)
        if not ok_v:
            return {"ok": False, "verified": False, "message": v_msg}

        job = self._register_job(valid_paths, destination_app, "upload" if submit_after_attach else "clipboard_attach")
        names_preview = "\n• ".join(Path(p).name for p in valid_paths[:8])
        warn_block = ("\n\nWarnings:\n• " + "\n• ".join(warnings)) if warnings else ""
        action_word = "UPLOAD / SEND" if submit_after_attach else "ATTACH (without sending)"
        prompt = (
            f"Confirm External File {action_word}:\n\n"
            f"Destination: {destination_app}"
            + (f"\nRecipient: {recipient}" if recipient else "")
            + f"\nFiles ({len(valid_paths)}):\n• {names_preview}{warn_block}\n\n"
            "Allow RYNIS to proceed?"
        )
        if confirm_cb is None or not confirm_cb(prompt):
            job.status = "cancelled"
            job.message = "Cancelled: user denied file sharing approval."
            return {"ok": False, "verified": False, "job_id": job.job_id, "message": job.message}

        if job.cancel_event.is_set():
            return {"ok": False, "verified": False, "job_id": job.job_id, "message": "Transfer cancelled."}

        # Focus destination window
        dest_low = destination_app.strip().lower()
        target_win = next(
            (w for w in list_visible_windows() if dest_low in w.title.lower() or dest_low in w.process_name.lower()),
            None,
        )
        if target_win is None and dest_low in ("gmail", "browser", "upload"):
            target_win = next(
                (w for w in list_visible_windows() if any(b in w.process_name.lower() for b in ("chrome", "msedge", "firefox", "brave"))),
                None,
            )
        if target_win is None:
            job.status = "failed"
            job.error = f"Destination window '{destination_app}' is not open."
            return {"ok": False, "verified": False, "job_id": job.job_id, "message": job.error}

        focus_window(target_win)
        time.sleep(0.4)
        before_hash = capture_hash_cb() if capture_hash_cb else ""

        fg = get_active_window()
        # Case A: If a native Windows File Open dialog is focused, type exact path directly!
        if fg is not None and any(k in fg.title.lower() for k in ("open", "choose file", "select file", "upload")):
            joined = " ".join(f'"{p}"' for p in valid_paths) if len(valid_paths) > 1 else valid_paths[0]
            type_text(joined, cancel_event=job.cancel_event, delay_ms=6)
            time.sleep(0.25)
            press_key("enter")
            job.method = "dialog_attach"
        else:
            # Case B: Universal clipboard URL paste (`Ctrl+V` works in WhatsApp, Telegram, Gmail & many web forms)
            if copy_files_cb is None or not copy_files_cb(valid_paths):
                job.status = "failed"
                job.error = "Clipboard file staging is unavailable."
                return {"ok": False, "verified": False, "job_id": job.job_id, "message": job.error}
            time.sleep(0.2)
            execute_shortcut("ctrl+v")

        job.progress_percent = 80
        time.sleep(1.3)
        after_hash = capture_hash_cb() if capture_hash_cb else ""
        changed = bool(before_hash and after_hash and before_hash != after_hash)

        if submit_after_attach and not job.cancel_event.is_set():
            # Require WhatsApp/target still focused before pressing Enter
            fg_post = get_active_window()
            if fg_post is not None and (dest_low in (fg_post.title + fg_post.process_name).lower()):
                press_key("enter")
                time.sleep(0.6)

        job.progress_percent = 100
        job.verified = changed
        job.status = "verified" if changed else "attached_unverified"
        job.message = (
            f"Staged {len(valid_paths)} file(s) in '{target_win.title}' "
            + ("(visual screen change detected — please confirm recipient & preview)." if changed else "(screen change NOT confirmed — please verify attachment visually).")
        )
        return {
            "ok": True,
            "verified": changed,
            "job_id": job.job_id,
            "destination": target_win.title,
            "files": valid_paths,
            "warnings": warnings,
            "message": job.message,
        }

    def verify_transfer(self, job_id: str = "", *, capture_hash_cb: CaptureHashCallback | None = None) -> dict[str, Any]:
        """Inspect honest transfer status without fabricating delivery proof."""
        job = self.get_job(job_id)
        if job is None:
            return {"ok": False, "verified": False, "message": "No transfer job found to verify."}
        note = job.message
        if capture_hash_cb is not None and job.status == "attached_unverified":
            note += " Tip: call analyze_screen('Check if attachment preview is visible') for OCR/Vision confirmation."
        return {
            "ok": job.status in ("verified", "attached_unverified"),
            "verified": job.verified,
            "job": job.to_dict(),
            "message": f"Transfer {job.job_id}: {job.status} — {note}",
        }
