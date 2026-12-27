"""Centralized Smart Permission Manager for RYNIS (10 categories + 4 profiles).

Scopes:
- Screen Capture, Screen Recording, Mouse Control, Keyboard Control,
  Application Access, File & Folder Access, Browser Access, Clipboard Access,
  Audio Capture, External Communication.

Profiles:
- Ask Every Time
- Allow for This Task
- Allow for Selected Trusted Applications
- Revoke All Permissions

Zero silent grants — Emergency STOP & task completion expire temporary grants.
"""

from __future__ import annotations

import threading
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum


class PermissionScope(str, Enum):
    SCREEN_CAPTURE = "screen_capture"
    SCREEN_RECORDING = "screen_recording"
    MOUSE_CONTROL = "mouse_control"
    KEYBOARD_CONTROL = "keyboard_control"
    APP_ACCESS = "app_access"
    FILE_ACCESS = "file_access"
    BROWSER_ACCESS = "browser_access"
    CLIPBOARD_ACCESS = "clipboard_access"
    AUDIO_CAPTURE = "audio_capture"
    EXTERNAL_COMMUNICATION = "external_communication"


SCOPE_LABELS: dict[PermissionScope, str] = {
    PermissionScope.SCREEN_CAPTURE: "Screen Capture",
    PermissionScope.SCREEN_RECORDING: "Screen Recording (Video MP4)",
    PermissionScope.MOUSE_CONTROL: "Mouse Control",
    PermissionScope.KEYBOARD_CONTROL: "Keyboard Control",
    PermissionScope.APP_ACCESS: "Application Access",
    PermissionScope.FILE_ACCESS: "File & Folder Access",
    PermissionScope.BROWSER_ACCESS: "Browser Access",
    PermissionScope.CLIPBOARD_ACCESS: "Clipboard Access",
    PermissionScope.AUDIO_CAPTURE: "Audio Capture (Mic / System)",
    PermissionScope.EXTERNAL_COMMUNICATION: "External Communication (Messages / Email)",
}

# Scopes that ALWAYS require final user confirmation regardless of profile
ALWAYS_CONFIRM_SCOPES: frozenset[PermissionScope] = frozenset({PermissionScope.EXTERNAL_COMMUNICATION})


class GrantMode(str, Enum):
    DENIED = "denied"
    TEMPORARY_TASK = "temporary_task"
    SESSION = "session"


class PermissionProfile(str, Enum):
    ASK_EVERY_TIME = "ask_every_time"
    ALLOW_THIS_TASK = "allow_this_task"
    TRUSTED_APPS = "trusted_apps"
    REVOKE_ALL = "revoke_all"


@dataclass(frozen=True)
class PermissionEvent:
    scope: str
    mode: str
    reason: str
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


# Callback returns "task" | "session" | "deny"
PermissionPromptCallback = Callable[[PermissionScope, str], str]


class PermissionManager:
    """Thread-safe zero-trust permission manager with profiles & trusted apps."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._profile: PermissionProfile = PermissionProfile.ASK_EVERY_TIME
        self._grants: dict[PermissionScope, GrantMode] = {s: GrantMode.DENIED for s in PermissionScope}
        self._trusted_apps: set[str] = {"notepad", "calculator", "explorer"}
        self._events: deque[PermissionEvent] = deque(maxlen=200)

    @property
    def profile(self) -> PermissionProfile:
        with self._lock:
            return self._profile

    @property
    def trusted_apps(self) -> list[str]:
        with self._lock:
            return sorted(self._trusted_apps)

    def set_profile(self, profile: PermissionProfile) -> None:
        with self._lock:
            self._profile = profile
            if profile == PermissionProfile.REVOKE_ALL:
                for scope in PermissionScope:
                    self._grants[scope] = GrantMode.DENIED
                self._events.appendleft(PermissionEvent("all", "denied", "Profile set to Revoke All"))
            elif profile == PermissionProfile.ASK_EVERY_TIME:
                for scope in PermissionScope:
                    self._grants[scope] = GrantMode.DENIED
                self._events.appendleft(PermissionEvent("profile", profile.value, "Switched to Ask Every Time"))
            elif profile == PermissionProfile.ALLOW_THIS_TASK:
                self._events.appendleft(PermissionEvent("profile", profile.value, "Task-scoped grants enabled"))
            elif profile == PermissionProfile.TRUSTED_APPS:
                self._events.appendleft(PermissionEvent("profile", profile.value, "Trusted-app auto-grants enabled"))

    def add_trusted_app(self, app_name: str) -> None:
        clean = app_name.strip().lower()
        if clean:
            with self._lock:
                self._trusted_apps.add(clean)
                self._events.appendleft(PermissionEvent("trusted_app", "added", clean))

    def remove_trusted_app(self, app_name: str) -> None:
        clean = app_name.strip().lower()
        with self._lock:
            self._trusted_apps.discard(clean)
            self._events.appendleft(PermissionEvent("trusted_app", "removed", clean))

    def status(self, scope: PermissionScope) -> GrantMode:
        with self._lock:
            return self._grants.get(scope, GrantMode.DENIED)

    def snapshot(self) -> dict[PermissionScope, GrantMode]:
        with self._lock:
            return dict(self._grants)

    def events(self) -> list[PermissionEvent]:
        with self._lock:
            return list(self._events)

    def is_allowed(self, scope: PermissionScope, *, app_name: str = "") -> bool:
        with self._lock:
            if scope in ALWAYS_CONFIRM_SCOPES:
                return False  # Always ask final approval for external comms!
            mode = self._grants.get(scope, GrantMode.DENIED)
            if mode in (GrantMode.TEMPORARY_TASK, GrantMode.SESSION):
                return True
            if (
                self._profile == PermissionProfile.TRUSTED_APPS
                and app_name.strip().lower() in self._trusted_apps
                and scope in (
                    PermissionScope.APP_ACCESS,
                    PermissionScope.KEYBOARD_CONTROL,
                    PermissionScope.MOUSE_CONTROL,
                    PermissionScope.SCREEN_CAPTURE,
                )
            ):
                return True
            return False

    def grant(self, scope: PermissionScope, mode: GrantMode, reason: str = "") -> None:
        with self._lock:
            self._grants[scope] = mode
            self._events.appendleft(PermissionEvent(scope.value, mode.value, reason or "User updated permission"))

    def revoke(self, scope: PermissionScope, reason: str = "Revoked by user") -> None:
        with self._lock:
            self._grants[scope] = GrantMode.DENIED
            self._events.appendleft(PermissionEvent(scope.value, GrantMode.DENIED.value, reason))

    def revoke_all(self, reason: str = "Revoked all permissions") -> None:
        with self._lock:
            for scope in PermissionScope:
                self._grants[scope] = GrantMode.DENIED
            self._profile = PermissionProfile.ASK_EVERY_TIME
            self._events.appendleft(PermissionEvent("all", GrantMode.DENIED.value, reason))

    def end_task_scope(self, reason: str = "Task finished — temporary permissions expired") -> int:
        expired = 0
        with self._lock:
            for scope, mode in list(self._grants.items()):
                if mode == GrantMode.TEMPORARY_TASK:
                    self._grants[scope] = GrantMode.DENIED
                    self._events.appendleft(PermissionEvent(scope.value, GrantMode.DENIED.value, reason))
                    expired += 1
        return expired

    def require(
        self,
        scope: PermissionScope,
        reason: str,
        *,
        app_name: str = "",
        prompt_callback: PermissionPromptCallback | None = None,
    ) -> tuple[bool, str]:
        if self.is_allowed(scope, app_name=app_name):
            return True, f"Permission active: {SCOPE_LABELS[scope]}."

        if prompt_callback is None:
            return (
                False,
                f"Permission required: '{SCOPE_LABELS[scope]}' for '{reason}'.",
            )

        decision = str(prompt_callback(scope, reason) or "deny").strip().lower()
        if decision == "task":
            if scope not in ALWAYS_CONFIRM_SCOPES:
                self.grant(scope, GrantMode.TEMPORARY_TASK, f"Temporary (this task): {reason}")
            return True, f"Temporary permission granted for {SCOPE_LABELS[scope]}."
        if decision == "session":
            if scope not in ALWAYS_CONFIRM_SCOPES:
                self.grant(scope, GrantMode.SESSION, f"Session grant: {reason}")
            return True, f"Session permission granted for {SCOPE_LABELS[scope]}."

        self.revoke(scope, f"Denied by user for: {reason}")
        return False, f"Permission denied by user for '{SCOPE_LABELS[scope]}'."
