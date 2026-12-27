"""Module 5: Computer Control (guarded Windows 11 desktop automation)."""

from rynis.modules.computer_control.apps_windows import (
    open_application,
    search_installed_apps,
    switch_window,
)
from rynis.modules.computer_control.command_parser import parse_control_command
from rynis.modules.computer_control.contracts import (
    ActionResult,
    ActionType,
    ControlAction,
    ControlPlan,
    ExecutionLogEntry,
)
from rynis.modules.computer_control.engine import PCControlEngine
from rynis.modules.computer_control.files_controller import FilesController
from rynis.modules.computer_control.tool_registry import (
    PC_TOOL_DECLARATIONS,
    ToolRegistry,
)

__all__ = [
    "ActionResult",
    "ActionType",
    "ControlAction",
    "ControlPlan",
    "ExecutionLogEntry",
    "FilesController",
    "PCControlEngine",
    "PC_TOOL_DECLARATIONS",
    "ToolRegistry",
    "open_application",
    "parse_control_command",
    "search_installed_apps",
    "switch_window",
]
