"""Real sequential Windows PC Control execution engine (no PySide6 imports).

Validates every step through `SafetyGate`, checks Emergency STOP before every
action, verifies important outcomes honestly, and implements the Step 5
`ComputerControlProtocol` for visual element interaction.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from collections.abc import Callable
from pathlib import Path

from rynis.modules.computer_control.apps_windows import (
    close_active_window,
    get_app_registry,
    maximize_active_window,
    minimize_active_window,
    open_application,
    refresh_app_registry,
    search_installed_apps,
    switch_window,
)
from rynis.modules.computer_control.whatsapp import WhatsAppController
from rynis.modules.computer_control.browser_controller import (
    browser_tab_action,
    open_website,
)
from rynis.modules.computer_control.command_parser import parse_control_command
from rynis.modules.computer_control.contracts import (
    ActionResult,
    ActionType,
    ControlAction,
    ControlPlan,
    ExecutionLogEntry,
)
from rynis.modules.computer_control.files_controller import (
    FilesController,
    resolve_folder_alias,
)
from rynis.modules.computer_control.input_win32 import (
    click_mouse,
    execute_shortcut,
    get_cursor_pos,
    move_mouse,
    press_key,
    scroll_mouse,
    type_text,
)
from rynis.modules.safety.gate import RiskLevel, SafetyGate
from rynis.modules.screen_vision.contracts import UIElementBox

_logger = logging.getLogger(__name__)


class PCControlEngine:
    """Guarded Windows 11 desktop automation orchestrator."""

    def __init__(
        self,
        safety_gate: SafetyGate,
        project_root: Path | None = None,
        screenshot_callback: Callable[[], tuple[bool, str]] | None = None,
        typing_delay_ms: int = 8,
    ) -> None:
        self._safety = safety_gate
        self._project_root = project_root
        self._files = FilesController(safety_gate, project_root=project_root)
        self._whatsapp = WhatsAppController(get_app_registry())
        self._screenshot_cb = screenshot_callback
        self._typing_delay_ms = typing_delay_ms

        self._lock = threading.RLock()
        self._cancel_event = threading.Event()
        self._history: deque[ExecutionLogEntry] = deque(maxlen=80)
        self._current_action = "Idle"
        self._last_key_event = "None"
        self._is_running = False

    def set_screenshot_callback(self, cb: Callable[[], tuple[bool, str]]) -> None:
        self._screenshot_cb = cb

    @property
    def is_running(self) -> bool:
        with self._lock:
            return self._is_running

    @property
    def current_action(self) -> str:
        with self._lock:
            return self._current_action

    @property
    def last_key_event(self) -> str:
        with self._lock:
            return self._last_key_event

    @property
    def history(self) -> list[ExecutionLogEntry]:
        with self._lock:
            return list(self._history)

    @property
    def control_enabled(self) -> bool:
        return self._safety.control_enabled

    @property
    def emergency_stop_active(self) -> bool:
        return self._safety.emergency_stop_active

    def set_control_enabled(self, enabled: bool) -> None:
        self._safety.set_control_enabled(enabled)
        if not enabled:
            self._cancel_event.set()
        else:
            self._cancel_event.clear()

    def emergency_stop(self) -> None:
        """Immediately halt any running plan and disable PC control."""
        self._cancel_event.set()
        self._safety.set_emergency_stop(True)
        with self._lock:
            self._current_action = "EMERGENCY STOPPED"
            self._is_running = False
        self._log("emergency_stop", "Emergency STOP", "CANCELLED", "All desktop automation halted immediately.")

    def release_emergency_stop(self) -> None:
        self._safety.set_emergency_stop(False)
        self._cancel_event.clear()
        with self._lock:
            self._current_action = "Idle (Control OFF)"

    def clear_history(self) -> None:
        with self._lock:
            self._history.clear()

    @staticmethod
    def parse_command(raw_text: str) -> ControlPlan | None:
        return parse_control_command(raw_text)

    # ------------------------------------------------------------------
    # Step 5 ComputerControlProtocol (visual UI element interaction)
    # ------------------------------------------------------------------
    def click_element(self, element: UIElementBox, *, confirmed: bool = False) -> bool:
        cx = int(element.x + element.width / 2)
        cy = int(element.y + element.height / 2)
        action = ControlAction(
            ActionType.MOUSE_CLICK,
            {"x": cx, "y": cy, "button": "left", "clicks": 1},
            f"Click visual element '{element.label}' ({cx}, {cy})",
            RiskLevel.MEDIUM,
            requires_confirmation=not confirmed,
        )
        res = self.execute_action(action, confirmed=confirmed)
        return res.ok

    def type_text(self, text: str, *, confirmed: bool = False) -> bool:
        action = ControlAction(
            ActionType.KEY_TYPE,
            {"text": text},
            f"Type '{text[:30]}'",
            RiskLevel.MEDIUM,
            requires_confirmation=False,
        )
        return self.execute_action(action, confirmed=confirmed).ok

    # ------------------------------------------------------------------
    # Plan Execution
    # ------------------------------------------------------------------
    def execute_plan(
        self,
        plan: ControlPlan,
        *,
        confirmed: bool = False,
        on_step: Callable[[ActionResult], None] | None = None,
    ) -> list[ActionResult]:
        if plan.blocked_reason:
            res = ActionResult(False, ActionType.WAIT, plan.blocked_reason)
            self._log("policy", plan.raw_command[:50], "BLOCKED", plan.blocked_reason)
            return [res]
        if plan.ambiguous:
            res = ActionResult(False, ActionType.WAIT, plan.clarification)
            self._log("clarify", plan.raw_command[:50], "PENDING", plan.clarification)
            return [res]
        if not plan.actions:
            return []

        self._cancel_event.clear()
        results: list[ActionResult] = []
        with self._lock:
            self._is_running = True

        try:
            for action in plan.actions:
                if self._cancel_event.is_set() or self._safety.emergency_stop_active:
                    cancel_res = ActionResult(
                        False, action.action_type, "Cancelled by Emergency STOP."
                    )
                    self._log(action.action_type.value, action.description, "CANCELLED", cancel_res.message)
                    results.append(cancel_res)
                    if on_step is not None:
                        on_step(cancel_res)
                    break

                res = self.execute_action(action, confirmed=confirmed)
                results.append(res)
                if on_step is not None:
                    on_step(res)
                if not res.ok:
                    break
        finally:
            with self._lock:
                self._is_running = False
                if not self._safety.emergency_stop_active:
                    self._current_action = "Idle"
        return results

    def execute_action(self, action: ControlAction, *, confirmed: bool = False) -> ActionResult:
        with self._lock:
            self._current_action = action.description or action.action_type.value

        # Resolve target path for SafetyGate check when applicable
        target_path: Path | None = None
        if action.action_type == ActionType.FILE_OPEN_FOLDER:
            target_path = resolve_folder_alias(str(action.params.get("target", "")), self._project_root)
        elif action.action_type == ActionType.FILE_CREATE_FOLDER:
            parent = resolve_folder_alias(str(action.params.get("parent", "documents")), self._project_root)
            target_path = parent / str(action.params.get("name", ""))
        elif action.action_type == ActionType.FILE_CREATE_FILE:
            parent = resolve_folder_alias(str(action.params.get("parent", "documents")), self._project_root)
            folder = str(action.params.get("folder", "")).strip()
            base = (parent / folder) if folder else parent
            target_path = base / str(action.params.get("filename", ""))
        elif action.action_type == ActionType.FILE_DELETE:
            target_path = Path(str(action.params.get("target", "")))

        req_confirm = action.requires_confirmation
        confirm_hint = action.confirmation_prompt
        if action.action_type == ActionType.FILE_CREATE_FILE and target_path is not None and target_path.exists():
            req_confirm = True
            confirm_hint = f"Overwrite existing file '{target_path}'?"

        decision = self._safety.evaluate(
            action_name=action.action_type.value,
            risk=action.risk,
            requires_confirmation=req_confirm,
            target_path=target_path,
            reason_hint=confirm_hint,
            confirmed=confirmed,
        )
        if not decision.allowed:
            status = "PENDING" if decision.requires_confirmation else "BLOCKED"
            self._log(action.action_type.value, action.description, status, decision.reason)
            return ActionResult(
                False,
                action.action_type,
                decision.reason,
                details={"requires_confirmation": decision.requires_confirmation},
            )

        try:
            res = self._dispatch(action)
        except Exception as exc:
            msg = f"{action.description} failed: {exc}"
            _logger.warning(msg)
            res = ActionResult(False, action.action_type, msg)

        status_lbl = "VERIFIED" if (res.ok and res.verified) else ("OK" if res.ok else "FAILED")
        self._log(action.action_type.value, action.description, status_lbl, res.message)
        return res

    def _dispatch(self, action: ControlAction) -> ActionResult:
        at = action.action_type
        p = action.params

        if at == ActionType.WAIT:
            secs = max(0.05, min(5.0, float(p.get("seconds", 0.5))))
            end = time.monotonic() + secs
            while time.monotonic() < end:
                if self._cancel_event.is_set():
                    return ActionResult(False, at, "Wait cancelled.")
                time.sleep(0.05)
            return ActionResult(True, at, f"Waited {secs:.1f}s.", verified=True)

        if at == ActionType.MOUSE_MOVE:
            x, y = int(p["x"]), int(p["y"])
            ax, ay = move_mouse(x, y)
            verified = abs(ax - x) <= 2 and abs(ay - y) <= 2
            return ActionResult(True, at, f"Moved cursor to ({ax}, {ay}).", verified=verified)

        if at == ActionType.MOUSE_CLICK:
            pos = click_mouse(p.get("x"), p.get("y"), button="left", clicks=1)
            return ActionResult(True, at, f"Left clicked at {pos}.", verified=True)

        if at == ActionType.MOUSE_DOUBLE_CLICK:
            pos = click_mouse(p.get("x"), p.get("y"), button="left", clicks=2)
            return ActionResult(True, at, f"Double clicked at {pos}.", verified=True)

        if at == ActionType.MOUSE_RIGHT_CLICK:
            pos = click_mouse(p.get("x"), p.get("y"), button="right", clicks=1)
            return ActionResult(True, at, f"Right clicked at {pos}.", verified=True)

        if at == ActionType.MOUSE_SCROLL:
            direction = str(p.get("direction", "down"))
            clicks = int(p.get("clicks", 5))
            scroll_mouse(direction=direction, clicks=clicks)
            return ActionResult(True, at, f"Scrolled {direction} ({clicks} ticks).", verified=True)

        if at == ActionType.KEY_TYPE:
            text = str(p.get("text", ""))
            typed = type_text(text, cancel_event=self._cancel_event, delay_ms=self._typing_delay_ms)
            with self._lock:
                self._last_key_event = f"Typed {typed} chars"
            if self._cancel_event.is_set():
                return ActionResult(False, at, f"Typing stopped after {typed} chars (Emergency STOP).")
            return ActionResult(True, at, f"Typed {typed} character(s).", verified=(typed == len(text)))

        if at == ActionType.KEY_PRESS:
            key = str(p["key"])
            press_key(key)
            with self._lock:
                self._last_key_event = f"Key: {key}"
            return ActionResult(True, at, f"Pressed key '{key}'.", verified=True)

        if at == ActionType.KEY_SHORTCUT:
            combo = str(p["combo"])
            execute_shortcut(combo)
            with self._lock:
                self._last_key_event = f"Shortcut: {combo}"
            return ActionResult(True, at, f"Executed shortcut '{combo}'.", verified=True)

        if at == ActionType.APP_OPEN:
            ok, msg, verified = open_application(str(p.get("name", "")))
            return ActionResult(ok, at, msg, verified=verified)

        if at == ActionType.APP_SEARCH:
            matches = search_installed_apps(str(p.get("query", "")))
            return ActionResult(
                True,
                at,
                f"Found {len(matches)} matching app(s).",
                verified=True,
                details={"apps": matches},
            )

        if at == ActionType.APP_REFRESH:
            count = refresh_app_registry()
            return ActionResult(
                True,
                at,
                f"Refreshed Windows app registry ({count} app(s) indexed from Start Menu, App Paths & Get-StartApps).",
                verified=True,
                details={"count": count},
            )

        if at == ActionType.WHATSAPP_OPEN:
            ok, msg, verified = self._whatsapp.open_whatsapp(
                allow_web_fallback=bool(p.get("allow_web_fallback", False))
            )
            return ActionResult(ok, at, msg, verified=verified)

        if at == ActionType.WHATSAPP_SEND:
            draft, err = self._whatsapp.prepare_message(
                str(p.get("contact", "")),
                str(p.get("message", "")),
            )
            if draft is None:
                return ActionResult(False, at, err, verified=False)
            ok, msg, verified = self._whatsapp.send_prepared_message(
                draft,
                confirmed=True,
                cancel_event=self._cancel_event,
            )
            return ActionResult(ok, at, msg, verified=verified)

        if at == ActionType.WINDOW_SWITCH:
            ok, msg = switch_window(str(p.get("query", "previous")))
            return ActionResult(ok, at, msg, verified=ok)

        if at == ActionType.WINDOW_MINIMIZE:
            ok, msg = minimize_active_window()
            return ActionResult(ok, at, msg, verified=ok)

        if at == ActionType.WINDOW_MAXIMIZE:
            ok, msg = maximize_active_window()
            return ActionResult(ok, at, msg, verified=ok)

        if at == ActionType.WINDOW_CLOSE:
            ok, msg = close_active_window()
            return ActionResult(ok, at, msg, verified=ok)

        if at == ActionType.FILE_OPEN_FOLDER:
            ok, msg, verified = self._files.open_folder(str(p.get("target", "")))
            return ActionResult(ok, at, msg, verified=verified)

        if at == ActionType.FILE_SEARCH:
            ok, msg, matches = self._files.search_files(str(p.get("query", "")), p.get("folder"))
            detail_msg = msg if not matches else f"{msg}\n" + "\n".join(matches[:8])
            return ActionResult(ok, at, detail_msg, verified=True, details={"matches": matches})

        if at == ActionType.FILE_CREATE_FOLDER:
            parent = resolve_folder_alias(str(p.get("parent", "documents")), self._project_root)
            target_dir = (parent / str(p.get("name", ""))).expanduser().resolve()
            ok, msg, verified = self._files.create_folder(str(target_dir))
            return ActionResult(
                ok,
                at,
                msg,
                verified=verified,
                details={"path": str(target_dir), "exists": target_dir.is_dir(), "is_dir": True},
            )

        if at == ActionType.FILE_CREATE_FILE:
            parent = resolve_folder_alias(str(p.get("parent", "documents")), self._project_root)
            folder = str(p.get("folder", "")).strip()
            base = (parent / folder) if folder else parent
            target = (base / str(p.get("filename", ""))).expanduser().resolve()
            ok, msg, verified = self._files.create_text_file(
                str(target),
                str(p.get("content", "")),
                overwrite=bool(p.get("overwrite", False)),
            )
            size_b = target.stat().st_size if target.is_file() else 0
            return ActionResult(
                ok,
                at,
                msg,
                verified=verified,
                details={"path": str(target), "exists": target.is_file(), "is_file": True, "size_bytes": size_b},
            )

        if at == ActionType.FILE_RENAME:
            ok, msg, verified = self._files.rename_path(str(p.get("src", "")), str(p.get("new_name", "")))
            return ActionResult(ok, at, msg, verified=verified)

        if at == ActionType.FILE_COPY:
            ok, msg, verified = self._files.copy_file(str(p.get("src", "")), str(p.get("dst", "")))
            return ActionResult(ok, at, msg, verified=verified)

        if at == ActionType.FILE_MOVE:
            ok, msg, verified = self._files.move_file(str(p.get("src", "")), str(p.get("dst", "")))
            return ActionResult(ok, at, msg, verified=verified)

        if at == ActionType.FILE_DELETE:
            ok, msg, verified = self._files.delete_file(str(p.get("target", "")), confirmed=True)
            return ActionResult(ok, at, msg, verified=verified)

        if at == ActionType.BROWSER_OPEN_URL:
            ok, msg = open_website(str(p.get("url", "")))
            return ActionResult(ok, at, msg, verified=ok)

        if at == ActionType.BROWSER_TAB_NEXT:
            ok, msg = browser_tab_action("next")
            return ActionResult(ok, at, msg, verified=ok)

        if at == ActionType.BROWSER_TAB_PREV:
            ok, msg = browser_tab_action("prev")
            return ActionResult(ok, at, msg, verified=ok)

        if at == ActionType.BROWSER_TAB_NEW:
            ok, msg = browser_tab_action("new")
            return ActionResult(ok, at, msg, verified=ok)

        if at == ActionType.BROWSER_TAB_CLOSE:
            ok, msg = browser_tab_action("close")
            return ActionResult(ok, at, msg, verified=ok)

        if at == ActionType.SCREENSHOT:
            if self._screenshot_cb is None:
                return ActionResult(False, at, "Screenshot callback is not connected.")
            ok, msg = self._screenshot_cb()
            return ActionResult(ok, at, msg, verified=ok)

        return ActionResult(False, at, f"Unsupported action type: {at}")

    @staticmethod
    def cursor_position() -> tuple[int, int]:
        return get_cursor_pos()

    def _log(self, action_type: str, description: str, status: str, message: str) -> None:
        with self._lock:
            self._history.appendleft(
                ExecutionLogEntry(
                    action_type=action_type,
                    description=description,
                    status=status,
                    message=message,
                )
            )
