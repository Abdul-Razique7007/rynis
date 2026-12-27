"""Validated PC Automation Tool Registry connected to Gemini Function Calling.

Strictly allowlisted tools only — NO arbitrary terminal or shell execution.
Every call validates arguments, enforces `SafetyGate`, verifies real outcomes,
and returns honest structured results back to Gemini.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from rynis.modules.computer_control.contracts import ActionType, ControlAction
from rynis.modules.computer_control.engine import PCControlEngine
from rynis.modules.safety.gate import RiskLevel
from rynis.modules.screen_vision.windows_inspector import get_active_window

_logger = logging.getLogger(__name__)

ConfirmationCallback = Callable[[str], bool]

# Official Gemini `function_declarations` JSON Schemas
PC_TOOL_DECLARATIONS: list[dict[str, Any]] = [
    {
        "name": "open_application",
        "description": (
            "Open an installed Windows 11 desktop or packaged Microsoft Store/UWP app "
            "(discovered via Start Menu, App Paths, and Get-StartApps with English/Hinglish/Hindi aliases "
            "such as WhatsApp, Chrome, Notepad, Calculator, Edge, VS Code). "
            "Verifies specifically whether the app window actually opened — NEVER claims success if unverified."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "name": {"type": "STRING", "description": "Application name to open, e.g. 'WhatsApp', 'Chrome', 'Notepad'."}
            },
            "required": ["name"],
        },
    },
    {
        "name": "find_application",
        "description": (
            "Search the real Windows app registry (Start Menu shortcuts, Registry App Paths, and "
            "Get-StartApps packaged UWP AppUserModelIDs) using English, Hinglish, or Hindi names."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "query": {"type": "STRING", "description": "App name to search, e.g. 'WhatsApp' or 'Chrome'."}
            },
            "required": ["query"],
        },
    },
    {
        "name": "refresh_app_registry",
        "description": "Rescan installed Windows applications, Start Menu shortcuts, and packaged UWP apps.",
        "parameters": {"type": "OBJECT", "properties": {}},
    },
    {
        "name": "check_whatsapp_status",
        "description": "Check whether WhatsApp Desktop is installed (Get-StartApps/shortcut/exe), running, and likely logged in (read-only).",
        "parameters": {"type": "OBJECT", "properties": {}},
    },
    {
        "name": "open_whatsapp",
        "description": "Open WhatsApp Desktop if installed. If not installed, optionally open WhatsApp Web (https://web.whatsapp.com) only when allow_web_fallback=true.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "allow_web_fallback": {
                    "type": "BOOLEAN",
                    "description": "Set true only if the user agreed to use WhatsApp Web when Desktop isn't installed.",
                }
            },
        },
    },
    {
        "name": "send_whatsapp_message",
        "description": (
            "Compose and send a WhatsApp message to a contact. ALWAYS requires explicit user confirmation "
            "showing the exact recipient and message before sending, and reports honestly that delivery "
            "requires visual verification."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "contact": {"type": "STRING", "description": "Exact recipient contact name to search in WhatsApp."},
                "message": {"type": "STRING", "description": "Message text to send."},
            },
            "required": ["contact", "message"],
        },
    },
    {
        "name": "type_text",
        "description": (
            "Type real Unicode text into the currently focused Windows application using "
            "SendInput (supports English, symbols, and Hindi Devanagari). Always open or "
            "focus the target application first."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "text": {"type": "STRING", "description": "Exact text to type into the active window."}
            },
            "required": ["text"],
        },
    },
    {
        "name": "press_key",
        "description": "Press a single keyboard key (enter, escape, tab, backspace, delete, space, up, down, left, right, home, end, f1-f12).",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "key": {"type": "STRING", "description": "Key name such as 'enter' or 'escape'."}
            },
            "required": ["key"],
        },
    },
    {
        "name": "execute_shortcut",
        "description": "Execute a safe keyboard shortcut such as 'ctrl+c', 'ctrl+v', 'ctrl+a', 'ctrl+z', 'ctrl+s', 'alt+tab', 'ctrl+t', 'ctrl+tab'.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "combo": {"type": "STRING", "description": "Shortcut string joined by '+', e.g. 'ctrl+c'."}
            },
            "required": ["combo"],
        },
    },
    {
        "name": "move_mouse",
        "description": "Move the Windows mouse cursor to exact virtual screen coordinates (x, y).",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "x": {"type": "INTEGER", "description": "Horizontal pixel coordinate."},
                "y": {"type": "INTEGER", "description": "Vertical pixel coordinate."},
            },
            "required": ["x", "y"],
        },
    },
    {
        "name": "click_mouse",
        "description": "Click the mouse (single, double, or right click) at current cursor or given (x, y) coordinates.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "x": {"type": "INTEGER", "description": "Optional X coordinate."},
                "y": {"type": "INTEGER", "description": "Optional Y coordinate."},
                "button": {"type": "STRING", "description": "'left' or 'right' (default 'left')."},
                "clicks": {"type": "INTEGER", "description": "1 for single click, 2 for double click."},
            },
        },
    },
    {
        "name": "scroll_mouse",
        "description": "Scroll the active window up or down using mouse wheel events.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "direction": {"type": "STRING", "description": "'up' or 'down'."},
                "clicks": {"type": "INTEGER", "description": "Scroll ticks between 1 and 20 (default 6)."},
            },
            "required": ["direction"],
        },
    },
    {
        "name": "switch_window",
        "description": "Switch focus to the previous window or an open window matching a title/app query.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "query": {"type": "STRING", "description": "'previous' or app/title keyword like 'notepad'."}
            },
            "required": ["query"],
        },
    },
    {
        "name": "window_control",
        "description": "Minimize, maximize, or gracefully close the currently active window (closing asks confirmation).",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {"type": "STRING", "description": "One of: 'minimize', 'maximize', 'close'."}
            },
            "required": ["action"],
        },
    },
    {
        "name": "open_folder",
        "description": "Open an approved Windows user folder (downloads, documents, desktop, pictures, rynis, data) in File Explorer.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "target": {"type": "STRING", "description": "Folder alias like 'downloads' or approved path."}
            },
            "required": ["target"],
        },
    },
    {
        "name": "search_files",
        "description": "Search for files by name or extension (e.g. 'pdf', 'report') inside user-approved folders.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "query": {"type": "STRING", "description": "Filename keyword or extension (without dot)."},
                "folder": {"type": "STRING", "description": "Optional approved folder alias like 'downloads'."},
            },
            "required": ["query"],
        },
    },
    {
        "name": "create_folder",
        "description": "Create a new folder inside an approved user directory (e.g. Documents or Downloads).",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "parent": {"type": "STRING", "description": "Approved parent alias like 'documents' or 'downloads'."},
                "name": {"type": "STRING", "description": "New folder name (no slashes or '..')."},
            },
            "required": ["parent", "name"],
        },
    },
    {
        "name": "create_text_file",
        "description": "Create a UTF-8 text file inside an approved folder (asks confirmation before overwriting existing files).",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "parent": {"type": "STRING", "description": "Approved parent alias like 'documents', 'downloads', or 'desktop'."},
                "folder": {"type": "STRING", "description": "Optional subfolder name inside parent."},
                "filename": {"type": "STRING", "description": "Filename (e.g. 'notes.txt', no slashes or '..')."},
                "content": {"type": "STRING", "description": "Text content to write."},
            },
            "required": ["parent", "filename", "content"],
        },
    },
    {
        "name": "wait",
        "description": "Pause briefly (0.1 to 5.0 seconds) between steps so an app window can finish loading.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "seconds": {"type": "NUMBER", "description": "Seconds to wait (default 0.8)."},
            },
        },
    },
    {
        "name": "open_website",
        "description": "Open a safe http:// or https:// website URL in the user's default browser.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "url": {"type": "STRING", "description": "Website domain or full http/https URL."}
            },
            "required": ["url"],
        },
    },
    {
        "name": "get_active_window",
        "description": "Inspect the currently active foreground Windows application and window title (read-only).",
        "parameters": {
            "type": "OBJECT",
            "properties": {},
        },
    },
]

_ALLOWED_TOOL_NAMES = frozenset(d["name"] for d in PC_TOOL_DECLARATIONS)


class ToolRegistry:
    """Validates and executes Gemini function calls against `PCControlEngine`."""

    def __init__(self, engine: PCControlEngine) -> None:
        self._engine = engine

    @staticmethod
    def declarations() -> list[dict[str, Any]]:
        return list(PC_TOOL_DECLARATIONS)

    def execute(
        self,
        tool_name: str,
        args: dict[str, Any] | None = None,
        *,
        confirmation_callback: ConfirmationCallback | None = None,
    ) -> dict[str, Any]:
        """Validate tool call, check safety & confirmation, execute, return real outcome."""
        params = dict(args or {})
        if tool_name not in _ALLOWED_TOOL_NAMES:
            return {
                "ok": False,
                "verified": False,
                "tool": tool_name,
                "message": f"Denied: '{tool_name}' is not an approved RYNIS PC tool.",
            }

        # Read-only active window & app discovery tools (no PC Control toggle required)
        if tool_name == "get_active_window":
            fg = get_active_window()
            if fg is None:
                return {"ok": True, "verified": True, "tool": tool_name, "message": "No active foreground window detected."}
            return {
                "ok": True,
                "verified": True,
                "tool": tool_name,
                "title": fg.title,
                "process_name": fg.process_name,
                "message": f"Active window: '{fg.title}' ({fg.process_name}).",
            }

        if tool_name == "find_application":
            from rynis.modules.computer_control.apps_windows import search_installed_apps

            query = str(params.get("query") or "").strip()
            hits = search_installed_apps(query, max_results=10)
            if not hits:
                return {"ok": False, "verified": True, "tool": tool_name, "apps": [], "message": f"No installed app matching '{query}' was found."}
            summary = ", ".join(f"{h['name']} ({h['kind']})" for h in hits[:5])
            return {"ok": True, "verified": True, "tool": tool_name, "apps": hits, "message": f"Found {len(hits)} app(s): {summary}."}

        if tool_name == "check_whatsapp_status":
            st = self._engine._whatsapp.detect_status()
            if st.is_running:
                msg = f"WhatsApp Desktop is installed ({st.launch_kind}) and RUNNING ('{st.window_title}', login: {st.login_state})."
            elif st.installed:
                msg = f"WhatsApp Desktop is installed ({st.launch_kind}: {st.target}) but not currently running."
            elif st.web_running:
                msg = f"WhatsApp Desktop is not installed, but WhatsApp Web tab appears open ('{st.window_title}', login: {st.login_state})."
            else:
                msg = "WhatsApp Desktop is NOT installed on this PC. WhatsApp Web (https://web.whatsapp.com) can be offered as an alternative."
            return {
                "ok": True,
                "verified": True,
                "tool": tool_name,
                "installed": st.installed,
                "is_running": st.is_running,
                "web_running": st.web_running,
                "login_state": st.login_state,
                "message": msg,
            }

        action = self._build_action(tool_name, params, project_root=self._engine._project_root)
        if isinstance(action, dict):
            return action  # validation error payload

        confirmed = False
        if action.requires_confirmation:
            if confirmation_callback is None:
                return {
                    "ok": False,
                    "verified": False,
                    "tool": tool_name,
                    "requires_confirmation": True,
                    "message": action.confirmation_prompt or f"Action '{tool_name}' requires explicit user confirmation.",
                }
            if not confirmation_callback(action.confirmation_prompt or f"Allow '{action.description}'?"):
                return {
                    "ok": False,
                    "verified": False,
                    "tool": tool_name,
                    "message": f"Cancelled: user denied confirmation for '{action.description}'.",
                }
            confirmed = True

        result = self._engine.execute_action(action, confirmed=confirmed)
        payload: dict[str, Any] = {
            "ok": result.ok,
            "verified": result.verified,
            "tool": tool_name,
            "message": result.message,
        }
        if result.details:
            for key in ("matches", "path", "exists", "is_dir", "is_file", "size_bytes", "apps", "count"):
                if key in result.details:
                    val = result.details[key]
                    payload[key] = val[:12] if key == "matches" and isinstance(val, list) else val
        return payload

    @staticmethod
    def _build_action(
        tool_name: str,
        p: dict[str, Any],
        *,
        project_root: Any = None,
    ) -> ControlAction | dict[str, Any]:
        def _err(msg: str) -> dict[str, Any]:
            return {"ok": False, "verified": False, "tool": tool_name, "message": msg}

        if tool_name == "open_application":
            name = str(p.get("name") or "").strip()
            if not name:
                return _err("Missing required argument 'name'.")
            return ControlAction(ActionType.APP_OPEN, {"name": name}, f"Open {name}", RiskLevel.MEDIUM)

        if tool_name == "refresh_app_registry":
            return ControlAction(ActionType.APP_REFRESH, {}, "Refresh Windows app registry", RiskLevel.LOW)

        if tool_name == "open_whatsapp":
            allow_web = bool(p.get("allow_web_fallback", False))
            return ControlAction(
                ActionType.WHATSAPP_OPEN,
                {"allow_web_fallback": allow_web},
                "Open WhatsApp",
                RiskLevel.MEDIUM,
            )

        if tool_name == "send_whatsapp_message":
            contact = str(p.get("contact") or "").strip()
            message = str(p.get("message") or "").strip()
            if not contact or not message:
                return _err("Both 'contact' and 'message' are required.")
            prompt = (
                "Confirm WhatsApp Message:\n\n"
                f"Recipient: {contact}\n"
                f"Message: {message}\n\n"
                "Send this message now?"
            )
            return ControlAction(
                ActionType.WHATSAPP_SEND,
                {"contact": contact, "message": message},
                f"Send WhatsApp to '{contact}'",
                RiskLevel.HIGH,
                requires_confirmation=True,
                confirmation_prompt=prompt,
            )

        if tool_name == "type_text":
            text = str(p.get("text") or "")
            if not text:
                return _err("Missing required argument 'text'.")
            if len(text) > 2000:
                return _err("Text too long (max 2000 characters per call).")
            return ControlAction(ActionType.KEY_TYPE, {"text": text}, f"Type '{text[:36]}'", RiskLevel.MEDIUM)

        if tool_name == "press_key":
            key = str(p.get("key") or "").strip()
            if not key:
                return _err("Missing required argument 'key'.")
            return ControlAction(ActionType.KEY_PRESS, {"key": key}, f"Press '{key}'", RiskLevel.LOW)

        if tool_name == "execute_shortcut":
            combo = str(p.get("combo") or "").strip().lower()
            if not combo:
                return _err("Missing required argument 'combo'.")
            # Block risky shortcuts without confirmation
            risky = combo in ("alt+f4", "ctrl+w", "ctrl+shift+del", "win+r")
            return ControlAction(
                ActionType.KEY_SHORTCUT,
                {"combo": combo},
                f"Shortcut '{combo}'",
                RiskLevel.HIGH if risky else RiskLevel.LOW,
                requires_confirmation=risky,
                confirmation_prompt=f"Execute keyboard shortcut '{combo}'?",
            )

        if tool_name == "move_mouse":
            try:
                x, y = int(p["x"]), int(p["y"])
            except Exception:
                return _err("Arguments 'x' and 'y' must be integers.")
            return ControlAction(ActionType.MOUSE_MOVE, {"x": x, "y": y}, f"Move mouse to ({x}, {y})", RiskLevel.LOW)

        if tool_name == "click_mouse":
            button = str(p.get("button") or "left").lower()
            clicks = int(p.get("clicks") or 1)
            x = int(p["x"]) if p.get("x") is not None else None
            y = int(p["y"]) if p.get("y") is not None else None
            if button == "right":
                atype = ActionType.MOUSE_RIGHT_CLICK
            elif clicks >= 2:
                atype = ActionType.MOUSE_DOUBLE_CLICK
            else:
                atype = ActionType.MOUSE_CLICK
            return ControlAction(
                atype,
                {"x": x, "y": y, "button": button, "clicks": max(1, min(2, clicks))},
                f"{button.title()} click ({clicks}x)" + (f" at ({x},{y})" if x is not None else ""),
                RiskLevel.MEDIUM,
            )

        if tool_name == "scroll_mouse":
            direction = str(p.get("direction") or "down").lower()
            if direction not in ("up", "down"):
                return _err("Argument 'direction' must be 'up' or 'down'.")
            clicks = max(1, min(20, int(p.get("clicks") or 6)))
            return ControlAction(
                ActionType.MOUSE_SCROLL,
                {"direction": direction, "clicks": clicks},
                f"Scroll {direction} ({clicks} ticks)",
                RiskLevel.LOW,
            )

        if tool_name == "switch_window":
            query = str(p.get("query") or "previous").strip()
            return ControlAction(ActionType.WINDOW_SWITCH, {"query": query}, f"Switch window '{query}'", RiskLevel.LOW)

        if tool_name == "window_control":
            act = str(p.get("action") or "").lower()
            if act == "minimize":
                return ControlAction(ActionType.WINDOW_MINIMIZE, {}, "Minimize active window", RiskLevel.LOW)
            if act == "maximize":
                return ControlAction(ActionType.WINDOW_MAXIMIZE, {}, "Maximize active window", RiskLevel.LOW)
            if act == "close":
                return ControlAction(
                    ActionType.WINDOW_CLOSE,
                    {},
                    "Close active window",
                    RiskLevel.HIGH,
                    requires_confirmation=True,
                    confirmation_prompt="Close the currently active window?",
                )
            return _err("Argument 'action' must be 'minimize', 'maximize', or 'close'.")

        if tool_name == "open_folder":
            target = str(p.get("target") or "").strip()
            if not target:
                return _err("Missing required argument 'target'.")
            return ControlAction(ActionType.FILE_OPEN_FOLDER, {"target": target}, f"Open folder '{target}'", RiskLevel.MEDIUM)

        if tool_name == "search_files":
            query = str(p.get("query") or "").strip()
            if not query:
                return _err("Missing required argument 'query'.")
            folder = str(p["folder"]).strip() if p.get("folder") else None
            return ControlAction(ActionType.FILE_SEARCH, {"query": query, "folder": folder}, f"Search files '{query}'", RiskLevel.LOW)

        if tool_name == "create_folder":
            parent = str(p.get("parent") or "documents").strip()
            name = str(p.get("name") or "").strip()
            if not name or any(sep in name for sep in ("/", "\\", "..")):
                return _err("Invalid folder name.")
            return ControlAction(ActionType.FILE_CREATE_FOLDER, {"parent": parent, "name": name}, f"Create folder '{name}' in {parent}", RiskLevel.MEDIUM)

        if tool_name == "create_text_file":
            parent = str(p.get("parent") or "documents").strip()
            folder = str(p.get("folder") or "").strip()
            filename = str(p.get("filename") or "").strip()
            content = str(p.get("content") or "")
            if not filename or any(sep in filename for sep in ("/", "\\", "..")):
                return _err("Invalid filename.")
            if folder and any(sep in folder for sep in ("/", "\\", "..")):
                return _err("Invalid subfolder name.")
            overwrite = bool(p.get("overwrite", False))
            # Determine if overwrite confirmation is required
            from rynis.modules.computer_control.files_controller import resolve_folder_alias

            base = resolve_folder_alias(parent, project_root)
            target = (base / folder / filename) if folder else (base / filename)
            exists = target.exists()
            return ControlAction(
                ActionType.FILE_CREATE_FILE,
                {
                    "parent": parent,
                    "folder": folder,
                    "filename": filename,
                    "content": content,
                    "overwrite": overwrite or exists,
                },
                f"Create file '{filename}' in {parent}" + (f"/{folder}" if folder else ""),
                RiskLevel.MEDIUM,
                requires_confirmation=exists,
                confirmation_prompt=f"Overwrite existing file '{target}'?" if exists else "",
            )

        if tool_name == "wait":
            secs = max(0.1, min(5.0, float(p.get("seconds") or 0.8)))
            return ControlAction(ActionType.WAIT, {"seconds": secs}, f"Wait {secs:.1f}s", RiskLevel.LOW)

        if tool_name == "open_website":
            url = str(p.get("url") or "").strip()
            if not url:
                return _err("Missing required argument 'url'.")
            return ControlAction(ActionType.BROWSER_OPEN_URL, {"url": url}, f"Open website '{url}'", RiskLevel.MEDIUM)

        return _err(f"Unhandled tool: {tool_name}")
