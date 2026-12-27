"""Populates the single CentralToolRegistry with every genuinely implemented RYNIS tool.

Zero fake tools: every handler invokes real backend code (PCControlEngine,
ScreenRecorder, ScreenVisionAnalyzer, VisualStateObserver, MemoryStore,
PersonalAssistantStore, PCIntelligenceService, FileIntelligenceService, WebReader).
"""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

from rynis.core.central_tools import CentralToolRegistry, ToolSpec
from rynis.modules.computer_control.tool_registry import PC_TOOL_DECLARATIONS, ToolRegistry
from rynis.modules.safety.permissions import PermissionScope
from rynis.modules.screen_vision.contracts import VisionAction
from rynis.modules.screen_vision.recorder import detect_video_encoder, list_recordings
from rynis.modules.web_research.reader import fetch_webpage_text

# Map PC Control tool names to their permission scopes
_PC_SCOPE_MAP: dict[str, PermissionScope | None] = {
    "open_application": PermissionScope.APP_ACCESS,
    "find_application": None,
    "refresh_app_registry": None,
    "check_whatsapp_status": None,
    "open_whatsapp": PermissionScope.APP_ACCESS,
    "send_whatsapp_message": PermissionScope.EXTERNAL_COMMUNICATION,
    "type_text": PermissionScope.KEYBOARD_CONTROL,
    "press_key": PermissionScope.KEYBOARD_CONTROL,
    "execute_shortcut": PermissionScope.KEYBOARD_CONTROL,
    "move_mouse": PermissionScope.MOUSE_CONTROL,
    "click_mouse": PermissionScope.MOUSE_CONTROL,
    "scroll_mouse": PermissionScope.MOUSE_CONTROL,
    "switch_window": PermissionScope.APP_ACCESS,
    "window_control": PermissionScope.APP_ACCESS,
    "open_folder": PermissionScope.FILE_ACCESS,
    "search_files": PermissionScope.FILE_ACCESS,
    "create_folder": PermissionScope.FILE_ACCESS,
    "create_text_file": PermissionScope.FILE_ACCESS,
    "open_website": PermissionScope.BROWSER_ACCESS,
    "get_active_window": None,
    "wait": None,
}


def build_central_tool_registry(
    *,
    backend: Any,
    pc_registry: ToolRegistry,
    confirm_cb: Callable[[str], bool],
    rec_start_cb: Callable[[str, str, int], dict[str, Any]],
    rec_pause_cb: Callable[[], dict[str, Any]],
    rec_resume_cb: Callable[[], dict[str, Any]],
    rec_stop_cb: Callable[[], dict[str, Any]],
    rec_play_cb: Callable[[str], dict[str, Any]],
    capture_screen_cb: Callable[[int], dict[str, Any]],
    copy_files_cb: Callable[[list[str]], bool] | None = None,
    preview_file_cb: Callable[[str], dict[str, Any]] | None = None,
) -> CentralToolRegistry:
    """Register every genuinely implemented tool across all RYNIS modules."""
    reg = CentralToolRegistry()

    # 1. Existing PC Control, App Discovery & WhatsApp tools (exact schemas preserved)
    for decl in PC_TOOL_DECLARATIONS:
        name = decl["name"]

        def _make_pc_handler(tname: str):
            def _run(args: dict[str, Any]) -> dict[str, Any]:
                pc = backend.pc_control
                scope = _PC_SCOPE_MAP.get(tname)
                if (
                    scope is not None
                    and not pc.control_enabled
                    and not pc.emergency_stop_active
                ):
                    prompt = (
                        f"PC Control is currently OFF.\n\n"
                        f"RYNIS wants to run: {tname}\n"
                        f"Arguments: {args}\n\n"
                        "Enable PC Control and allow this action?"
                    )
                    if not confirm_cb(prompt):
                        return {
                            "ok": False,
                            "verified": False,
                            "tool": tname,
                            "message": "Blocked: PC Control is OFF (user declined enabling PC Control).",
                        }
                    pc.set_control_enabled(True)
                return pc_registry.execute(tname, args, confirmation_callback=confirm_cb)

            return _run

        reg.register(
            ToolSpec(
                name=name,
                category="PC & Apps",
                description=decl["description"],
                parameters=decl["parameters"],
                permission_scope=_PC_SCOPE_MAP.get(name, PermissionScope.APP_ACCESS),
                timeout_seconds=25.0,
                handler=_make_pc_handler(name),
                requires_final_confirmation=(name == "send_whatsapp_message"),
            )
        )

    # 2. Screen Video Recording tools (connected to real ScreenRecorder!)
    def _enc_avail() -> tuple[bool, str]:
        k, msg = detect_video_encoder()
        return (k is not None), msg

    reg.register(
        ToolSpec(
            name="start_recording",
            category="Recording",
            description="Start real MP4 desktop/window screen video recording saved to D:\\Rynis\\data\\recordings. Requests permission first.",
            parameters={
                "type": "OBJECT",
                "properties": {
                    "label": {"type": "STRING", "description": "Optional filename prefix (default 'rynis_rec')."},
                    "resolution": {"type": "STRING", "description": "'720p', '1080p', or 'original' (default '720p')."},
                    "fps": {"type": "INTEGER", "description": "15, 30, or 60 FPS (default 15)."},
                },
            },
            permission_scope=PermissionScope.SCREEN_RECORDING,
            timeout_seconds=15.0,
            handler=lambda a: rec_start_cb(
                str(a.get("label") or "rynis_rec"),
                str(a.get("resolution") or "720p"),
                int(a.get("fps") or 15),
            ),
            availability_check=_enc_avail,
        )
    )
    reg.register(
        ToolSpec(
            name="pause_recording",
            category="Recording",
            description="Pause the currently active screen video recording.",
            parameters={"type": "OBJECT", "properties": {}},
            permission_scope=PermissionScope.SCREEN_RECORDING,
            timeout_seconds=5.0,
            handler=lambda _a: rec_pause_cb(),
        )
    )
    reg.register(
        ToolSpec(
            name="resume_recording",
            category="Recording",
            description="Resume a paused screen video recording.",
            parameters={"type": "OBJECT", "properties": {}},
            permission_scope=PermissionScope.SCREEN_RECORDING,
            timeout_seconds=5.0,
            handler=lambda _a: rec_resume_cb(),
        )
    )
    reg.register(
        ToolSpec(
            name="stop_recording",
            category="Recording",
            description="Stop active screen recording, save MP4 to D:\\Rynis\\data\\recordings, and verify the file exists and has a valid MP4 header.",
            parameters={"type": "OBJECT", "properties": {}},
            permission_scope=PermissionScope.SCREEN_RECORDING,
            timeout_seconds=18.0,
            handler=lambda _a: rec_stop_cb(),
        )
    )
    reg.register(
        ToolSpec(
            name="get_recording_status",
            category="Recording",
            description="Check whether screen recording is currently active, paused, timer, frame count, and output directory.",
            parameters={"type": "OBJECT", "properties": {}},
            permission_scope=None,
            timeout_seconds=5.0,
            handler=lambda _a: {
                "ok": True,
                "verified": True,
                "is_recording": backend.screen_recorder.is_recording,
                "is_paused": backend.screen_recorder.is_paused,
                "timer": backend.screen_recorder.formatted_timer(),
                "frames": backend.screen_recorder.frames_written,
                "output_dir": str(backend.recordings_dir),
                "encoder": detect_video_encoder()[1],
                "message": (
                    f"Recording {'PAUSED' if backend.screen_recorder.is_paused else 'ACTIVE'} "
                    f"({backend.screen_recorder.formatted_timer()}, {backend.screen_recorder.frames_written} frames)."
                    if backend.screen_recorder.is_recording
                    else f"No active recording. Save folder: {backend.recordings_dir}. Encoder: {detect_video_encoder()[1]}"
                ),
            },
        )
    )

    def _list_recs(_a: dict[str, Any]) -> dict[str, Any]:
        items = list_recordings(backend.recordings_dir)
        if not items:
            return {
                "ok": True,
                "verified": True,
                "recordings": [],
                "message": f"No saved MP4 recordings found in {backend.recordings_dir}.",
            }
        data = [
            {
                "name": i.name,
                "path": str(i.path),
                "size_kb": round(i.size_bytes / 1024.0, 1),
                "duration_s": i.duration_seconds,
                "created_at": i.created_at,
            }
            for i in items[:15]
        ]
        summary = ", ".join(f"{d['name']} ({d['size_kb']} KB)" for d in data[:5])
        return {
            "ok": True,
            "verified": True,
            "recordings": data,
            "message": f"Found {len(items)} recording(s) in {backend.recordings_dir}: {summary}.",
        }

    reg.register(
        ToolSpec(
            name="list_recordings",
            category="Recording",
            description="List all saved MP4 screen recordings in D:\\Rynis\\data\\recordings with size, duration, and creation date.",
            parameters={"type": "OBJECT", "properties": {}},
            permission_scope=PermissionScope.FILE_ACCESS,
            timeout_seconds=10.0,
            handler=_list_recs,
        )
    )
    reg.register(
        ToolSpec(
            name="play_recording",
            category="Recording",
            description="Load and play a saved MP4 recording inside the RYNIS Video Preview player (defaults to newest recording if filename omitted).",
            parameters={
                "type": "OBJECT",
                "properties": {
                    "filename": {"type": "STRING", "description": "Optional MP4 filename from list_recordings."},
                },
            },
            permission_scope=PermissionScope.FILE_ACCESS,
            timeout_seconds=10.0,
            handler=lambda a: rec_play_cb(str(a.get("filename") or "").strip()),
        )
    )

    def _open_rec_dir(_a: dict[str, Any]) -> dict[str, Any]:
        d: Path = backend.recordings_dir
        d.mkdir(parents=True, exist_ok=True)
        if os.name == "nt":
            os.startfile(str(d))  # type: ignore[attr-defined]
            return {"ok": True, "verified": True, "message": f"Opened recordings folder: {d}"}
        return {"ok": False, "verified": False, "message": "Opening folder requires Windows."}

    reg.register(
        ToolSpec(
            name="open_recordings_folder",
            category="Recording",
            description="Open the recordings folder (D:\\Rynis\\data\\recordings) in Windows File Explorer.",
            parameters={"type": "OBJECT", "properties": {}},
            permission_scope=PermissionScope.FILE_ACCESS,
            timeout_seconds=8.0,
            handler=_open_rec_dir,
        )
    )

    # 3. Screen Vision & Visual Intelligence tools
    reg.register(
        ToolSpec(
            name="capture_screenshot",
            category="Vision",
            description="Capture an ephemeral in-memory screenshot of the Windows desktop (never saved to disk by default).",
            parameters={
                "type": "OBJECT",
                "properties": {
                    "display_index": {"type": "INTEGER", "description": "Display index (0 = primary)."},
                },
            },
            permission_scope=PermissionScope.SCREEN_CAPTURE,
            timeout_seconds=10.0,
            handler=lambda a: capture_screen_cb(int(a.get("display_index") or 0)),
        )
    )

    def _analyze_screen(a: dict[str, Any]) -> dict[str, Any]:
        cap = capture_screen_cb(0)
        if not cap.get("ok"):
            return cap
        frame = cap.get("_frame")
        if frame is None:
            return {"ok": False, "verified": False, "message": "No captured frame available."}
        mode_map = {
            "analyze": VisionAction.ANALYZE,
            "ocr": VisionAction.OCR,
            "explain_errors": VisionAction.EXPLAIN_ERRORS,
            "ui_guide": VisionAction.UI_GUIDE,
            "ask": VisionAction.ASK,
        }
        q = str(a.get("question") or "").strip()
        mode = mode_map.get(str(a.get("mode") or ("ask" if q else "analyze")).lower(), VisionAction.ANALYZE)
        try:
            rec = backend.screen_vision.analyze(frame, action=mode, custom_question=q)
            text = rec.ocr_text or rec.response_text
            return {"ok": True, "verified": True, "analysis": text, "message": text[:1200]}
        except Exception as exc:
            return {"ok": False, "verified": False, "message": f"Vision analysis failed: {exc}"}

    reg.register(
        ToolSpec(
            name="analyze_screen",
            category="Vision",
            description="Capture the current Windows screen and analyze visible text (OCR), UI layout, or errors using Gemini Vision.",
            parameters={
                "type": "OBJECT",
                "properties": {
                    "question": {"type": "STRING", "description": "Optional specific question about what is on screen."},
                    "mode": {"type": "STRING", "description": "'analyze', 'ocr', 'explain_errors', 'ui_guide', or 'ask'."},
                },
            },
            permission_scope=PermissionScope.SCREEN_CAPTURE,
            timeout_seconds=40.0,
            handler=_analyze_screen,
            availability_check=lambda: (backend.screen_vision.is_configured, "Requires GEMINI_API_KEY"),
        )
    )

    def _locate_elem(a: dict[str, Any]) -> dict[str, Any]:
        target = str(a.get("target") or "").strip()
        if not target:
            return {"ok": False, "verified": False, "message": "Missing required argument 'target'."}
        cap = capture_screen_cb(0)
        if not cap.get("ok") or cap.get("_frame") is None:
            return {"ok": False, "verified": False, "message": str(cap.get("message") or "Capture failed.")}
        frame = cap["_frame"]
        obs = backend.visual_observer.observe(frame.png_bytes, frame.width, frame.height)
        box, msg = backend.visual_observer.locate_element_via_vision(obs, target)
        if box is None:
            return {"ok": False, "verified": False, "message": msg}
        return {
            "ok": True,
            "verified": True,
            "element": {"label": box.label, "role": box.role, "x": box.x, "y": box.y, "w": box.width, "h": box.height, "confidence": box.confidence},
            "message": msg,
        }

    reg.register(
        ToolSpec(
            name="locate_ui_element",
            category="Vision",
            description="Find a button, text field, menu, or icon on the current screen using Gemini Vision and return calibrated pixel coordinates.",
            parameters={
                "type": "OBJECT",
                "properties": {
                    "target": {"type": "STRING", "description": "UI element to locate, e.g. 'Send button' or 'Search box'."},
                },
                "required": ["target"],
            },
            permission_scope=PermissionScope.SCREEN_CAPTURE,
            timeout_seconds=35.0,
            handler=_locate_elem,
            availability_check=lambda: (backend.screen_vision.is_configured, "Requires GEMINI_API_KEY"),
        )
    )

    # 4. Memory & Personal Assistant tools
    reg.register(
        ToolSpec(
            name="search_memories",
            category="Memory & Assistant",
            description="Search user-approved long-term memories stored in RYNIS local SQLite database.",
            parameters={
                "type": "OBJECT",
                "properties": {"query": {"type": "STRING", "description": "Keyword to search."}},
            },
            permission_scope=None,
            timeout_seconds=5.0,
            handler=lambda a: (
                lambda recs: {
                    "ok": True,
                    "verified": True,
                    "memories": [{"category": r.category, "content": r.content} for r in recs],
                    "message": f"Found {len(recs)} saved memory item(s): " + "; ".join(r.content for r in recs[:5]) if recs else "No matching memories found.",
                }
            )(backend.memory_store.list_all(search=str(a.get("query") or ""))),
        )
    )
    reg.register(
        ToolSpec(
            name="list_reminders",
            category="Memory & Assistant",
            description="List pending or all saved reminders/tasks in RYNIS Personal Assistant.",
            parameters={
                "type": "OBJECT",
                "properties": {"include_completed": {"type": "BOOLEAN", "description": "Include completed reminders (default false)."}},
            },
            permission_scope=None,
            timeout_seconds=5.0,
            handler=lambda a: (
                lambda rems: {
                    "ok": True,
                    "verified": True,
                    "reminders": [{"title": r.title, "due_at": r.due_at, "priority": r.priority, "done": r.completed} for r in rems],
                    "message": f"{len(rems)} reminder(s): " + "; ".join(r.title for r in rems[:5]) if rems else "No reminders saved.",
                }
            )(backend.assistant_store.list_reminders(include_completed=bool(a.get("include_completed", False)))),
        )
    )
    reg.register(
        ToolSpec(
            name="add_reminder",
            category="Memory & Assistant",
            description="Create a persistent reminder/task in RYNIS Personal Assistant.",
            parameters={
                "type": "OBJECT",
                "properties": {
                    "title": {"type": "STRING", "description": "Reminder title."},
                    "due_at": {"type": "STRING", "description": "Optional ISO datetime string."},
                    "priority": {"type": "STRING", "description": "'low', 'normal', or 'high'."},
                },
                "required": ["title"],
            },
            permission_scope=None,
            timeout_seconds=5.0,
            handler=lambda a: (
                lambda r: {"ok": True, "verified": True, "reminder_id": r.reminder_id, "message": f"Saved reminder: '{r.title}' ({r.priority})."}
            )(backend.assistant_store.add_reminder(str(a.get("title") or ""), str(a.get("due_at") or ""), str(a.get("priority") or "normal"))),
        )
    )
    reg.register(
        ToolSpec(
            name="get_daily_briefing",
            category="Memory & Assistant",
            description="Generate the live daily briefing combining PC health, reminders, projects, and saved memories.",
            parameters={"type": "OBJECT", "properties": {}},
            permission_scope=None,
            timeout_seconds=8.0,
            handler=lambda _a: (
                lambda snap: {
                    "ok": True,
                    "verified": True,
                    "message": backend.assistant_store.build_daily_briefing(
                        memory_count=backend.memory_store.count(),
                        health_score=backend.pc_intel.evaluate_health(snap, backend.pc_intel.list_drives(), backend.pc_intel.probe_gpu())[0],
                        advisories=backend.pc_intel.evaluate_health(snap, backend.pc_intel.list_drives(), backend.pc_intel.probe_gpu())[1],
                        mic_available=False,
                    ),
                }
            )(backend.get_system_snapshot()),
        )
    )

    # 5. PC Intelligence
    def _sys_health(_a: dict[str, Any]) -> dict[str, Any]:
        rep = backend.pc_intel.build_report(backend.get_system_snapshot(), include_processes=False)
        return {
            "ok": True,
            "verified": True,
            "health_score": rep.health_score,
            "cpu_percent": rep.snapshot.cpu_percent,
            "memory_percent": rep.snapshot.memory_percent,
            "gpu": rep.gpu.name,
            "drives": [{"mount": d.mount, "free_gb": d.free_gb, "used_pct": d.used_percent} for d in rep.drives],
            "message": f"Health {rep.health_score}/100 | CPU {rep.snapshot.cpu_percent}% | RAM {rep.snapshot.memory_percent}% | GPU: {rep.gpu.name} | {rep.advisories[0]}",
        }

    reg.register(
        ToolSpec(
            name="get_system_health",
            category="System",
            description="Inspect live Windows CPU, RAM, GPU, multi-drive storage, and system health advisories.",
            parameters={"type": "OBJECT", "properties": {}},
            permission_scope=None,
            timeout_seconds=10.0,
            handler=_sys_health,
        )
    )

    # 6. File & Web Intelligence
    def _read_doc(a: dict[str, Any]) -> dict[str, Any]:
        ok, content, msg = backend.file_intel.read_document(str(a.get("path") or ""))
        return {"ok": ok, "verified": ok, "content": content[:2500] if ok else "", "message": msg if not ok else f"{msg}\n{content[:1200]}"}

    reg.register(
        ToolSpec(
            name="read_document",
            category="Files & Web",
            description="Read a supported local document (txt, md, csv, json, log, py, yaml, or PDF if pypdf is installed) inside approved folders.",
            parameters={
                "type": "OBJECT",
                "properties": {"path": {"type": "STRING", "description": "Path inside an approved folder."}},
                "required": ["path"],
            },
            permission_scope=PermissionScope.FILE_ACCESS,
            timeout_seconds=12.0,
            handler=_read_doc,
        )
    )

    def _sum_web(a: dict[str, Any]) -> dict[str, Any]:
        ok, title, text, err = fetch_webpage_text(str(a.get("url") or ""))
        if not ok:
            return {"ok": False, "verified": False, "message": err}
        sok, summary = backend.ai_brain.summarize_text(title, text)
        return {"ok": True, "verified": True, "title": title, "message": summary if sok else text[:1200]}

    reg.register(
        ToolSpec(
            name="summarize_webpage",
            category="Files & Web",
            description="Fetch and summarize a public http/https webpage (SSRF-protected; blocks private/local IPs).",
            parameters={
                "type": "OBJECT",
                "properties": {"url": {"type": "STRING", "description": "Public http/https URL."}},
                "required": ["url"],
            },
            permission_scope=PermissionScope.BROWSER_ACCESS,
            timeout_seconds=25.0,
            handler=_sum_web,
        )
    )

    # 7. Universal Drag, Drop & File Transfer tools (real backend implementations!)
    from rynis.modules.file_transfer import discover_files, inspect_file

    def _capture_hash() -> str:
        cap = capture_screen_cb(0)
        frame = cap.get("_frame")
        if frame is None or not getattr(frame, "png_bytes", b""):
            return ""
        import hashlib

        return hashlib.sha256(frame.png_bytes).hexdigest()[:16]

    def _search_files_rich(a: dict[str, Any]) -> dict[str, Any]:
        ok, items, msg = discover_files(
            backend.safety_gate,
            query=str(a.get("query") or ""),
            folder=str(a.get("folder") or ""),
            category=str(a.get("category") or ""),
            extension=str(a.get("extension") or ""),
            modified_after=str(a.get("modified_after") or ""),
            include_folders=bool(a.get("include_folders", True)),
            max_results=int(a.get("max_results") or 20),
            project_root=getattr(backend.pc_control, "_project_root", None),
            recordings_dir=backend.recordings_dir,
        )
        return {
            "ok": ok,
            "verified": True,
            "files": [
                {"name": i.name, "path": i.path, "category": i.category, "size_kb": round(i.size_bytes / 1024.0, 1), "modified": i.modified_iso[:19]}
                for i in items
            ],
            "message": msg + ("\n" + "\n".join(i.path for i in items[:10]) if items else ""),
        }

    # Override basic PC search_files with richer category/date/extension/folder discovery!
    reg.register(
        ToolSpec(
            name="search_files",
            category="Transfer",
            description="Search files AND folders inside approved folders (Downloads, Documents, Desktop, Pictures, recordings) by name, extension, category (images/videos/documents/audio/archives/folder), and date (today/yesterday/last_7_days/ISO).",
            parameters={
                "type": "OBJECT",
                "properties": {
                    "query": {"type": "STRING", "description": "Optional filename or folder name keyword."},
                    "folder": {"type": "STRING", "description": "Optional folder alias: downloads, documents, desktop, pictures, recordings."},
                    "category": {"type": "STRING", "description": "Optional category: images, videos, documents, audio, archives, folder, all."},
                    "extension": {"type": "STRING", "description": "Optional extension e.g. 'pdf', 'mp4', 'png'."},
                    "modified_after": {"type": "STRING", "description": "Optional: 'today', 'yesterday', 'last_7_days', or ISO date."},
                    "include_folders": {"type": "BOOLEAN", "description": "Include folders in search results (default true)."},
                },
            },
            permission_scope=PermissionScope.FILE_ACCESS,
            timeout_seconds=15.0,
            handler=_search_files_rich,
        )
    )

    def _inspect_file(a: dict[str, Any]) -> dict[str, Any]:
        ok, meta, warnings, msg = inspect_file(
            backend.safety_gate,
            str(a.get("path") or ""),
            platform=str(a.get("platform") or ""),
            project_root=getattr(backend.pc_control, "_project_root", None),
        )
        return {
            "ok": ok,
            "verified": ok,
            "metadata": meta.__dict__ if meta is not None else {},
            "warnings": warnings,
            "message": msg,
        }

    reg.register(
        ToolSpec(
            name="inspect_file",
            category="Transfer",
            description="Inspect file metadata, size, MIME type, SHA-256 hash & platform limits (WhatsApp, Telegram, Gmail, Browser).",
            parameters={
                "type": "OBJECT",
                "properties": {
                    "path": {"type": "STRING", "description": "Approved file path."},
                    "platform": {"type": "STRING", "description": "Optional target platform: whatsapp, telegram, gmail, browser."},
                },
                "required": ["path"],
            },
            permission_scope=PermissionScope.FILE_ACCESS,
            timeout_seconds=12.0,
            handler=_inspect_file,
        )
    )

    def _preview_file(a: dict[str, Any]) -> dict[str, Any]:
        p_str = str(a.get("path") or "").strip()
        if preview_file_cb is not None:
            return preview_file_cb(p_str)
        ok, meta, warnings, msg = inspect_file(backend.safety_gate, p_str)
        return {"ok": ok, "verified": ok, "warnings": warnings, "message": msg}

    reg.register(
        ToolSpec(
            name="preview_file",
            category="Transfer",
            description="Preview a file before sharing externally (opens MP4 video in RYNIS player or displays metadata/OS preview).",
            parameters={
                "type": "OBJECT",
                "properties": {"path": {"type": "STRING", "description": "Approved file path to preview."}},
                "required": ["path"],
            },
            permission_scope=PermissionScope.FILE_ACCESS,
            timeout_seconds=10.0,
            handler=_preview_file,
        )
    )

    reg.register(
        ToolSpec(
            name="drag_file",
            category="Transfer",
            description="Position mouse at a source file location in File Explorer/screen to start a real drag-and-drop operation. Follow with drop_file.",
            parameters={
                "type": "OBJECT",
                "properties": {
                    "file_path": {"type": "STRING", "description": "Optional source file path."},
                    "start_x": {"type": "INTEGER", "description": "Source X coordinate."},
                    "start_y": {"type": "INTEGER", "description": "Source Y coordinate."},
                },
                "required": ["start_x", "start_y"],
            },
            permission_scope=PermissionScope.MOUSE_CONTROL,
            timeout_seconds=10.0,
            handler=lambda a: backend.file_transfer.begin_drag(
                str(a.get("file_path") or ""), int(a["start_x"]), int(a["start_y"])
            ),
        )
    )

    reg.register(
        ToolSpec(
            name="drop_file",
            category="Transfer",
            description="Complete a real DPI-aware Windows drag-and-drop from the previous drag_file source to destination coordinates and check visual change.",
            parameters={
                "type": "OBJECT",
                "properties": {
                    "dest_x": {"type": "INTEGER", "description": "Destination X coordinate."},
                    "dest_y": {"type": "INTEGER", "description": "Destination Y coordinate."},
                },
                "required": ["dest_x", "dest_y"],
            },
            permission_scope=PermissionScope.MOUSE_CONTROL,
            timeout_seconds=15.0,
            handler=lambda a: backend.file_transfer.finish_drop(
                int(a["dest_x"]), int(a["dest_y"]), capture_hash_cb=_capture_hash
            ),
        )
    )

    def _normalize_paths(a: dict[str, Any]) -> list[str]:
        raw = a.get("file_paths") or a.get("files") or a.get("path") or []
        if isinstance(raw, str):
            return [raw] if raw.strip() else []
        if isinstance(raw, list):
            return [str(x).strip() for x in raw if str(x).strip()]
        return []

    reg.register(
        ToolSpec(
            name="attach_file",
            category="Transfer",
            description="Attach one or more approved files into WhatsApp, Telegram, Gmail, or a browser upload form WITHOUT sending (asks approval first & checks platform limits).",
            parameters={
                "type": "OBJECT",
                "properties": {
                    "file_paths": {"type": "ARRAY", "items": {"type": "STRING"}, "description": "List of approved file paths."},
                    "destination_app": {"type": "STRING", "description": "Target app/site: 'whatsapp', 'telegram', 'gmail', 'chrome', 'edge'."},
                    "recipient": {"type": "STRING", "description": "Optional recipient name/email for confirmation display."},
                },
                "required": ["file_paths", "destination_app"],
            },
            permission_scope=PermissionScope.EXTERNAL_COMMUNICATION,
            timeout_seconds=45.0,
            requires_final_confirmation=True,
            handler=lambda a: backend.file_transfer.attach_files(
                file_paths=_normalize_paths(a),
                destination_app=str(a.get("destination_app") or ""),
                recipient=str(a.get("recipient") or ""),
                copy_files_cb=copy_files_cb,
                confirm_cb=confirm_cb,
                capture_hash_cb=_capture_hash,
                submit_after_attach=False,
            ),
        )
    )

    reg.register(
        ToolSpec(
            name="upload_file",
            category="Transfer",
            description="Upload/send one or more approved files to WhatsApp, Telegram, Gmail, or a browser upload form. ALWAYS requires explicit final user confirmation before submitting/sending.",
            parameters={
                "type": "OBJECT",
                "properties": {
                    "file_paths": {"type": "ARRAY", "items": {"type": "STRING"}, "description": "List of approved file paths."},
                    "destination_app": {"type": "STRING", "description": "Target app/site: 'whatsapp', 'telegram', 'gmail', 'chrome', 'edge'."},
                    "recipient": {"type": "STRING", "description": "Recipient name/email for final approval display."},
                },
                "required": ["file_paths", "destination_app"],
            },
            permission_scope=PermissionScope.EXTERNAL_COMMUNICATION,
            timeout_seconds=45.0,
            requires_final_confirmation=True,
            handler=lambda a: backend.file_transfer.attach_files(
                file_paths=_normalize_paths(a),
                destination_app=str(a.get("destination_app") or ""),
                recipient=str(a.get("recipient") or ""),
                copy_files_cb=copy_files_cb,
                confirm_cb=confirm_cb,
                capture_hash_cb=_capture_hash,
                submit_after_attach=True,
            ),
        )
    )

    reg.register(
        ToolSpec(
            name="verify_transfer",
            category="Transfer",
            description="Verify status of the most recent (or specified) file transfer job without fabricating upload proof.",
            parameters={
                "type": "OBJECT",
                "properties": {"job_id": {"type": "STRING", "description": "Optional transfer job ID."}},
            },
            permission_scope=None,
            timeout_seconds=8.0,
            handler=lambda a: backend.file_transfer.verify_transfer(
                str(a.get("job_id") or ""), capture_hash_cb=_capture_hash
            ),
        )
    )

    reg.register(
        ToolSpec(
            name="cancel_transfer",
            category="Transfer",
            description="Cancel an active or pending file transfer job.",
            parameters={
                "type": "OBJECT",
                "properties": {"job_id": {"type": "STRING", "description": "Optional transfer job ID."}},
            },
            permission_scope=None,
            timeout_seconds=5.0,
            handler=lambda a: (
                lambda ok, msg: {"ok": ok, "verified": ok, "message": msg}
            )(*backend.file_transfer.cancel_transfer(str(a.get("job_id") or ""))),
        )
    )

    return reg
