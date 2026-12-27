"""Contracts for RYNIS Step 8 Autonomous AI Task Automation Engine."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any


class StepStatus(str, Enum):
    """Lifecycle state of one step inside an autonomous workflow."""

    PENDING = "pending"
    RUNNING = "running"
    RETRYING = "retrying"
    WAITING_CONFIRMATION = "waiting_confirmation"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"
    CANCELLED = "cancelled"


class TaskStatus(str, Enum):
    """Lifecycle state of an autonomous multi-step task."""

    DRAFT = "draft"
    APPROVED = "approved"
    RUNNING = "running"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


# Only idempotent / non-destructive tools are eligible for automatic retry
SAFE_RETRY_TOOLS: frozenset[str] = frozenset(
    {
        "open_application",
        "wait",
        "get_active_window",
        "search_files",
        "switch_window",
        "move_mouse",
        "scroll_mouse",
    }
)


@dataclass
class AutomationStep:
    """Single validated, editable action step inside an AutomationTask."""

    tool_name: str
    args: dict[str, Any] = field(default_factory=dict)
    description: str = ""
    step_id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    max_retries: int = 0
    attempts: int = 0
    status: StepStatus = StepStatus.PENDING
    result_message: str = ""
    verified: bool = False
    requires_confirmation: bool = False
    confirmation_prompt: str = ""
    error: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "step_id": self.step_id,
            "tool_name": self.tool_name,
            "args": dict(self.args),
            "description": self.description,
            "status": self.status.value,
            "attempts": self.attempts,
            "verified": self.verified,
            "result_message": self.result_message,
            "error": self.error,
        }


@dataclass
class AutomationTask:
    """Multi-step autonomous desktop task plan and live execution record."""

    goal: str
    steps: list[AutomationStep] = field(default_factory=list)
    task_id: str = field(default_factory=lambda: uuid.uuid4().hex[:10])
    status: TaskStatus = TaskStatus.DRAFT
    planner_source: str = "deterministic"  # "gemini" | "deterministic"
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    started_at: str = ""
    finished_at: str = ""
    current_step_index: int = -1
    context: dict[str, Any] = field(default_factory=dict)
    memory_context: str = ""
    summary: str = ""
    blocked_reason: str = ""

    @property
    def total_steps(self) -> int:
        return len(self.steps)

    @property
    def completed_count(self) -> int:
        return sum(1 for s in self.steps if s.status == StepStatus.COMPLETED)

    @property
    def failed_count(self) -> int:
        return sum(1 for s in self.steps if s.status == StepStatus.FAILED)

    @property
    def progress_percent(self) -> int:
        if not self.steps:
            return 0
        done = sum(
            1
            for s in self.steps
            if s.status in (StepStatus.COMPLETED, StepStatus.SKIPPED, StepStatus.FAILED, StepStatus.CANCELLED)
        )
        return int(round((done / len(self.steps)) * 100))

    def to_summary_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "goal": self.goal,
            "status": self.status.value,
            "planner_source": self.planner_source,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "total_steps": self.total_steps,
            "completed_count": self.completed_count,
            "failed_count": self.failed_count,
            "summary": self.summary,
            "recording_path": str(self.context.get("recording_path") or ""),
            "steps": [s.to_dict() for s in self.steps],
        }
