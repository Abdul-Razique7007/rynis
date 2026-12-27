"""Visual Action Coordinator — real Observe -> Plan -> Act -> Re-Observe -> Verify -> Recover loop."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass

from rynis.modules.computer_control.tool_registry import ConfirmationCallback, ToolRegistry
from rynis.modules.visual_agent.observer import ScreenObservation, VisualStateObserver
from rynis.modules.visual_agent.recovery import FailureRecoveryAdvisor, RecoveryDiagnosis

CaptureCallback = Callable[[], tuple[bytes, int, int]]


@dataclass(frozen=True)
class VerifiedActionReport:
    ok: bool
    verified: bool
    screen_changed: bool
    action_label: str
    message: str
    diagnosis: RecoveryDiagnosis | None = None


class VisualActionCoordinator:
    """Executes desktop actions inside a strict Observe-Act-Verify safety loop."""

    def __init__(
        self,
        observer: VisualStateObserver,
        tool_registry: ToolRegistry,
        capture_cb: CaptureCallback | None = None,
    ) -> None:
        self._observer = observer
        self._registry = tool_registry
        self._capture_cb = capture_cb

    def set_capture_callback(self, cb: CaptureCallback) -> None:
        self._capture_cb = cb

    def _safe_capture(self) -> ScreenObservation:
        if self._capture_cb is not None:
            try:
                png, w, h = self._capture_cb()
                return self._observer.observe(png, w, h)
            except Exception:
                pass
        return self._observer.observe()

    def execute_verified_tool(
        self,
        tool_name: str,
        args: dict,
        *,
        expected_window_keyword: str = "",
        settle_seconds: float = 0.45,
        confirmation_callback: ConfirmationCallback | None = None,
    ) -> VerifiedActionReport:
        """Observe before, verify expected app focus, execute, re-observe after & diagnose failures."""
        before = self._safe_capture()
        if expected_window_keyword:
            fg = before.active_window
            if fg is None or expected_window_keyword.lower() not in (fg.title + " " + fg.process_name).lower():
                err = f"Unexpected screen state: expected '{expected_window_keyword}' focused before '{tool_name}'."
                return VerifiedActionReport(
                    ok=False,
                    verified=False,
                    screen_changed=False,
                    action_label=tool_name,
                    message=err,
                    diagnosis=FailureRecoveryAdvisor.diagnose(err),
                )

        res = self._registry.execute(tool_name, args, confirmation_callback=confirmation_callback)
        if not res.get("ok"):
            msg = str(res.get("message") or f"{tool_name} failed.")
            return VerifiedActionReport(
                ok=False,
                verified=False,
                screen_changed=False,
                action_label=tool_name,
                message=msg,
                diagnosis=FailureRecoveryAdvisor.diagnose(msg),
            )

        time.sleep(max(0.1, float(settle_seconds)))
        after = self._safe_capture()
        changed, change_msg = self._observer.did_screen_change(before, after)
        verified = bool(res.get("verified")) or changed
        return VerifiedActionReport(
            ok=True,
            verified=verified,
            screen_changed=changed,
            action_label=tool_name,
            message=f"{res.get('message')} ({change_msg})",
        )

    def click_visual_element(
        self,
        target_description: str,
        *,
        confirmation_callback: ConfirmationCallback | None = None,
    ) -> VerifiedActionReport:
        """Locate a UI element using Gemini Vision, click its calibrated center, and verify change."""
        obs = self._safe_capture()
        box, loc_msg = self._observer.locate_element_via_vision(obs, target_description)
        if box is None:
            return VerifiedActionReport(
                ok=False,
                verified=False,
                screen_changed=False,
                action_label=f"locate:{target_description}",
                message=loc_msg,
                diagnosis=FailureRecoveryAdvisor.diagnose(loc_msg),
            )
        cx = int(box.x + box.width / 2)
        cy = int(box.y + box.height / 2)
        return self.execute_verified_tool(
            "click_mouse",
            {"x": cx, "y": cy, "button": "left", "clicks": 1},
            confirmation_callback=confirmation_callback,
        )
