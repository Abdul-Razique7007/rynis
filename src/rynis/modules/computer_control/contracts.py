"""Structured contracts for RYNIS Windows PC Control Engine."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any

from rynis.modules.safety.gate import RiskLevel


class ActionType(str, Enum):
    """Allowlisted structured desktop automation action types."""

    MOUSE_MOVE = "mouse_move"
    MOUSE_CLICK = "mouse_click"
    MOUSE_DOUBLE_CLICK = "mouse_double_click"
    MOUSE_RIGHT_CLICK = "mouse_right_click"
    MOUSE_SCROLL = "mouse_scroll"
    KEY_TYPE = "key_type"
    KEY_PRESS = "key_press"
    KEY_SHORTCUT = "key_shortcut"
    APP_OPEN = "app_open"
    APP_SEARCH = "app_search"
    APP_REFRESH = "app_refresh"
    WHATSAPP_OPEN = "whatsapp_open"
    WHATSAPP_SEND = "whatsapp_send"
    WINDOW_SWITCH = "window_switch"
    WINDOW_MINIMIZE = "window_minimize"
    WINDOW_MAXIMIZE = "window_maximize"
    WINDOW_CLOSE = "window_close"
    FILE_OPEN_FOLDER = "file_open_folder"
    FILE_SEARCH = "file_search"
    FILE_CREATE_FOLDER = "file_create_folder"
    FILE_CREATE_FILE = "file_create_file"
    FILE_RENAME = "file_rename"
    FILE_COPY = "file_copy"
    FILE_MOVE = "file_move"
    FILE_DELETE = "file_delete"
    BROWSER_OPEN_URL = "browser_open_url"
    BROWSER_TAB_NEXT = "browser_tab_next"
    BROWSER_TAB_PREV = "browser_tab_prev"
    BROWSER_TAB_NEW = "browser_tab_new"
    BROWSER_TAB_CLOSE = "browser_tab_close"
    SCREENSHOT = "screenshot"
    WAIT = "wait"


@dataclass(frozen=True)
class ControlAction:
    """Single validated step inside a PC Control execution plan."""

    action_type: ActionType
    params: dict[str, Any] = field(default_factory=dict)
    description: str = ""
    risk: RiskLevel = RiskLevel.LOW
    requires_confirmation: bool = False
    confirmation_prompt: str = ""


@dataclass(frozen=True)
class ActionResult:
    """Honest outcome reported after executing (or blocking) one action."""

    ok: bool
    action_type: ActionType
    message: str
    verified: bool = False
    details: dict[str, Any] = field(default_factory=dict)
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


@dataclass(frozen=True)
class ControlPlan:
    """Structured plan converted from a natural-language user command."""

    raw_command: str
    actions: list[ControlAction] = field(default_factory=list)
    ambiguous: bool = False
    clarification: str = ""
    blocked_reason: str = ""


@dataclass(frozen=True)
class ExecutionLogEntry:
    """Dashboard execution history entry."""

    action_type: str
    description: str
    status: str  # "OK" | "VERIFIED" | "FAILED" | "BLOCKED" | "CANCELLED" | "PENDING"
    message: str
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
