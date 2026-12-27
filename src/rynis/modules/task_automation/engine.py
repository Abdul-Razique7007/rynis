"""Thread-safe Autonomous Task Execution Engine for RYNIS (Step 8).

Executes ONLY user-approved multi-step plans via the existing `ToolRegistry` &
`PCControlEngine`, supports live Pause / Resume / Emergency STOP, performs
verified outcome checks + limited safe retries, persists compact task history,
and reports honest failures without ever faking completion.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from collections import deque
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from rynis.modules.computer_control.engine import PCControlEngine
from rynis.modules.computer_control.tool_registry import ConfirmationCallback, ToolRegistry
from rynis.modules.task_automation.contracts import (
    SAFE_RETRY_TOOLS,
    AutomationStep,
    AutomationTask,
    StepStatus,
    TaskStatus,
)

_logger = logging.getLogger(__name__)

TaskCallback = Callable[[AutomationTask], None]
FailureDecisionCallback = Callable[[AutomationStep, str], str]  # returns "retry" | "skip" | "abort"


class AutonomousTaskEngine:
    """Runs approved multi-step desktop workflows with recovery & safety gates."""

    def __init__(
        self,
        tool_registry: ToolRegistry,
        pc_control: PCControlEngine,
        history_path: Path | None = None,
        retry_delay_seconds: float = 0.6,
    ) -> None:
        self._registry = tool_registry
        self._pc = pc_control
        self._history_path = Path(history_path) if history_path is not None else None
        self._retry_delay = max(0.05, float(retry_delay_seconds))

        self._lock = threading.RLock()
        self._draft_task: AutomationTask | None = None
        self._active_task: AutomationTask | None = None
        self._history: deque[dict[str, Any]] = deque(maxlen=50)

        self._cancel_event = threading.Event()
        self._pause_event = threading.Event()
        self._pause_event.set()  # set == running, clear == paused
        self._worker: threading.Thread | None = None

        self._load_history()

    # ------------------------------------------------------------------
    # Properties
    # ------------------------------------------------------------------
    @property
    def draft_task(self) -> AutomationTask | None:
        with self._lock:
            return self._draft_task

    @property
    def active_task(self) -> AutomationTask | None:
        with self._lock:
            return self._active_task

    @property
    def is_running(self) -> bool:
        with self._lock:
            return (
                self._active_task is not None
                and self._active_task.status in (TaskStatus.RUNNING, TaskStatus.PAUSED, TaskStatus.APPROVED)
            )

    @property
    def is_paused(self) -> bool:
        with self._lock:
            return self._active_task is not None and self._active_task.status == TaskStatus.PAUSED

    @property
    def history(self) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._history)

    # ------------------------------------------------------------------
    # Draft Plan Management (Edit / Cancel Before Execution)
    # ------------------------------------------------------------------
    def stage_draft(self, task: AutomationTask) -> AutomationTask:
        with self._lock:
            self._draft_task = task
        return task

    def update_draft_step(self, step_id: str, *, description: str | None = None, args: dict[str, Any] | None = None) -> bool:
        with self._lock:
            if self._draft_task is None or self._draft_task.status != TaskStatus.DRAFT:
                return False
            for st in self._draft_task.steps:
                if st.step_id == step_id:
                    if description is not None and description.strip():
                        st.description = description.strip()
                    if args is not None:
                        st.args = dict(args)
                    return True
            return False

    def remove_draft_step(self, step_id: str) -> bool:
        with self._lock:
            if self._draft_task is None or self._draft_task.status != TaskStatus.DRAFT:
                return False
            before = len(self._draft_task.steps)
            self._draft_task.steps = [s for s in self._draft_task.steps if s.step_id != step_id]
            return len(self._draft_task.steps) < before

    def move_draft_step(self, step_id: str, delta: int) -> bool:
        with self._lock:
            if self._draft_task is None or self._draft_task.status != TaskStatus.DRAFT:
                return False
            steps = self._draft_task.steps
            idx = next((i for i, s in enumerate(steps) if s.step_id == step_id), -1)
            if idx < 0:
                return False
            new_idx = max(0, min(len(steps) - 1, idx + delta))
            if new_idx == idx:
                return False
            step = steps.pop(idx)
            steps.insert(new_idx, step)
            return True

    def cancel_draft(self) -> None:
        with self._lock:
            if self._draft_task is not None:
                self._draft_task.status = TaskStatus.CANCELLED
                self._draft_task.summary = "Plan cancelled before execution."
                self._record_history(self._draft_task)
                self._draft_task = None

    # ------------------------------------------------------------------
    # Approval & Execution
    # ------------------------------------------------------------------
    def approve_and_start(
        self,
        task: AutomationTask | None = None,
        *,
        on_update: TaskCallback | None = None,
        on_finished: TaskCallback | None = None,
        confirmation_callback: ConfirmationCallback | None = None,
        failure_callback: FailureDecisionCallback | None = None,
        run_async: bool = True,
    ) -> tuple[bool, str]:
        """Approve a DRAFT plan and execute every step via ToolRegistry."""
        with self._lock:
            if self.is_running:
                return False, "Another autonomous task is already running."
            target = task or self._draft_task
            if target is None:
                return False, "No task plan available to approve."
            if target.blocked_reason:
                return False, target.blocked_reason
            if not target.steps:
                return False, "Cannot run an empty plan."
            if target.status != TaskStatus.DRAFT:
                return False, f"Only DRAFT plans can be approved (current: {target.status.value})."

            target.status = TaskStatus.APPROVED
            target.started_at = datetime.now(timezone.utc).isoformat()
            self._active_task = target
            if self._draft_task is target:
                self._draft_task = None
            self._cancel_event.clear()
            self._pause_event.set()

        if run_async:
            self._worker = threading.Thread(
                target=self._run_task,
                args=(target, on_update, on_finished, confirmation_callback, failure_callback),
                daemon=True,
                name=f"rynis-auto-{target.task_id}",
            )
            self._worker.start()
        else:
            self._run_task(target, on_update, on_finished, confirmation_callback, failure_callback)
        return True, f"Started autonomous task: {target.goal}"

    def pause(self) -> bool:
        with self._lock:
            if self._active_task is None or self._active_task.status != TaskStatus.RUNNING:
                return False
            self._pause_event.clear()
            self._active_task.status = TaskStatus.PAUSED
            return True

    def resume(self) -> bool:
        with self._lock:
            if self._active_task is None or self._active_task.status != TaskStatus.PAUSED:
                return False
            self._active_task.status = TaskStatus.RUNNING
            self._pause_event.set()
            return True

    def emergency_stop(self) -> None:
        """Immediately halt the running task and engage PC Control Emergency STOP."""
        self._cancel_event.set()
        self._pause_event.set()  # wake paused worker so it terminates cleanly
        self._pc.emergency_stop()
        with self._lock:
            if self._active_task is not None and self._active_task.status in (
                TaskStatus.RUNNING,
                TaskStatus.PAUSED,
                TaskStatus.APPROVED,
            ):
                self._active_task.status = TaskStatus.CANCELLED
                self._active_task.summary = "Halted by Emergency STOP."

    def clear_history(self) -> None:
        with self._lock:
            self._history.clear()
            self._save_history()

    # ------------------------------------------------------------------
    # Worker Loop
    # ------------------------------------------------------------------
    def _run_task(
        self,
        task: AutomationTask,
        on_update: TaskCallback | None,
        on_finished: TaskCallback | None,
        confirmation_callback: ConfirmationCallback | None,
        failure_callback: FailureDecisionCallback | None,
    ) -> None:
        with self._lock:
            if self._cancel_event.is_set() or self._pc.emergency_stop_active:
                task.status = TaskStatus.CANCELLED
                task.summary = "Halted before execution by Emergency STOP."
            else:
                task.status = TaskStatus.RUNNING
        self._emit(on_update, task)

        aborted = task.status == TaskStatus.CANCELLED
        failed_step_error = ""

        try:
            for idx, step in enumerate(task.steps):
                # Wait while paused (exits immediately on cancel/emergency stop)
                if not self._wait_if_paused(task, on_update):
                    step.status = StepStatus.CANCELLED
                    step.error = "Cancelled by Emergency STOP."
                    aborted = True
                    break

                task.current_step_index = idx
                step.status = StepStatus.RUNNING
                step.error = ""
                self._emit(on_update, task)

                # Step-level explicit confirmation requested by planner
                if step.requires_confirmation:
                    step.status = StepStatus.WAITING_CONFIRMATION
                    self._emit(on_update, task)
                    if confirmation_callback is None or not confirmation_callback(
                        step.confirmation_prompt or f"Allow step: {step.description}?"
                    ):
                        step.status = StepStatus.CANCELLED
                        step.error = "User denied confirmation."
                        aborted = True
                        break
                    step.status = StepStatus.RUNNING
                    self._emit(on_update, task)

                res = self._execute_with_recovery(step, task, on_update, confirmation_callback)
                if res.get("ok"):
                    step.status = StepStatus.COMPLETED
                    step.verified = bool(res.get("verified", False))
                    step.result_message = str(res.get("message") or "Done.")
                    self._update_context(task, step.tool_name, res)
                    self._emit(on_update, task)
                    continue

                # Step failed after allowed retries
                if self._cancel_event.is_set() or self._pc.emergency_stop_active:
                    step.status = StepStatus.CANCELLED
                    step.error = "Cancelled by Emergency STOP."
                    aborted = True
                    break

                err_msg = str(res.get("message") or "Action failed.")
                step.status = StepStatus.FAILED
                step.error = err_msg
                step.result_message = err_msg
                self._emit(on_update, task)

                decision = "abort"
                if failure_callback is not None:
                    try:
                        decision = failure_callback(step, err_msg)
                    except Exception:
                        decision = "abort"

                if decision == "retry":
                    step.status = StepStatus.RETRYING
                    self._emit(on_update, task)
                    retry_res = self._registry.execute(
                        step.tool_name,
                        step.args,
                        confirmation_callback=confirmation_callback,
                    )
                    step.attempts += 1
                    if retry_res.get("ok"):
                        step.status = StepStatus.COMPLETED
                        step.verified = bool(retry_res.get("verified", False))
                        step.result_message = str(retry_res.get("message") or "Done on manual retry.")
                        step.error = ""
                        self._update_context(task, step.tool_name, retry_res)
                        self._emit(on_update, task)
                        continue
                    step.status = StepStatus.FAILED
                    step.error = str(retry_res.get("message") or err_msg)
                    failed_step_error = step.error
                    break
                elif decision == "skip":
                    step.status = StepStatus.SKIPPED
                    step.result_message = f"Skipped after error: {err_msg}"
                    self._emit(on_update, task)
                    continue
                else:
                    failed_step_error = err_msg
                    break

            # Mark any remaining pending steps cancelled if aborted early
            if aborted or failed_step_error:
                for rest in task.steps:
                    if rest.status == StepStatus.PENDING:
                        rest.status = StepStatus.CANCELLED if aborted else StepStatus.SKIPPED

            task.finished_at = datetime.now(timezone.utc).isoformat()
            if aborted or self._cancel_event.is_set() or self._pc.emergency_stop_active:
                task.status = TaskStatus.CANCELLED
                task.summary = f"Cancelled ({task.completed_count}/{task.total_steps} completed)."
            elif failed_step_error:
                task.status = TaskStatus.FAILED
                task.summary = f"Failed ({task.completed_count}/{task.total_steps} completed): {failed_step_error}"
            else:
                task.status = TaskStatus.COMPLETED
                task.summary = f"Completed {task.completed_count}/{task.total_steps} step(s)."
        finally:
            self._record_history(task)
            self._emit(on_update, task)
            if on_finished is not None:
                try:
                    on_finished(task)
                except Exception:
                    _logger.exception("on_finished callback failed")

    def _wait_if_paused(self, task: AutomationTask, on_update: TaskCallback | None) -> bool:
        while not self._pause_event.is_set():
            if self._cancel_event.is_set() or self._pc.emergency_stop_active:
                return False
            time.sleep(0.05)
        if self._cancel_event.is_set() or self._pc.emergency_stop_active:
            return False
        with self._lock:
            if task.status == TaskStatus.PAUSED:
                task.status = TaskStatus.RUNNING
                self._emit(on_update, task)
        return True

    def _execute_with_recovery(
        self,
        step: AutomationStep,
        task: AutomationTask,
        on_update: TaskCallback | None,
        confirmation_callback: ConfirmationCallback | None,
    ) -> dict[str, Any]:
        # Only safe, idempotent tools may auto-retry (capped at 2 retries)
        allowed_retries = min(2, step.max_retries) if step.tool_name in SAFE_RETRY_TOOLS else 0
        total_attempts = 1 + allowed_retries
        last_res: dict[str, Any] = {"ok": False, "verified": False, "message": "Not executed."}

        for attempt in range(1, total_attempts + 1):
            if self._cancel_event.is_set() or self._pc.emergency_stop_active:
                return {"ok": False, "verified": False, "message": "Cancelled by Emergency STOP."}
            step.attempts = attempt
            if attempt > 1:
                step.status = StepStatus.RETRYING
                step.result_message = f"Retrying safe action ({attempt}/{total_attempts})..."
                self._emit(on_update, task)
                if not self._interruptible_sleep(self._retry_delay):
                    return {"ok": False, "verified": False, "message": "Cancelled during retry."}
                if not self._wait_if_paused(task, on_update):
                    return {"ok": False, "verified": False, "message": "Cancelled while paused."}

            last_res = self._registry.execute(
                step.tool_name,
                step.args,
                confirmation_callback=confirmation_callback,
            )
            if last_res.get("ok"):
                return last_res
            # Do not retry if user denied confirmation or safety blocked it
            msg_low = str(last_res.get("message") or "").lower()
            if "cancelled" in msg_low or "blocked" in msg_low or "denied" in msg_low:
                return last_res
        return last_res

    def _interruptible_sleep(self, seconds: float) -> bool:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if self._cancel_event.is_set() or self._pc.emergency_stop_active:
                return False
            time.sleep(0.05)
        return True

    @staticmethod
    def _update_context(task: AutomationTask, tool_name: str, res: dict[str, Any]) -> None:
        if tool_name == "get_active_window" and res.get("title"):
            task.context["active_window"] = res["title"]
        elif tool_name == "search_files" and "matches" in res:
            task.context["last_matches"] = list(res["matches"])
        elif tool_name == "create_folder":
            task.context["last_folder"] = res.get("message", "")
        elif tool_name == "create_text_file":
            task.context["last_file"] = res.get("message", "")

    def _emit(self, cb: TaskCallback | None, task: AutomationTask) -> None:
        if cb is not None:
            try:
                cb(task)
            except Exception:
                _logger.exception("Task update callback failed")

    # ------------------------------------------------------------------
    # History Persistence (Non-sensitive summaries only)
    # ------------------------------------------------------------------
    def _record_history(self, task: AutomationTask) -> None:
        with self._lock:
            self._history.appendleft(task.to_summary_dict())
            self._save_history()

    def _load_history(self) -> None:
        if self._history_path is None or not self._history_path.is_file():
            return
        try:
            data = json.loads(self._history_path.read_text(encoding="utf-8"))
            if isinstance(data, list):
                for item in data[:50]:
                    if isinstance(item, dict):
                        self._history.append(item)
        except Exception as exc:
            _logger.warning("Could not load task history: %s", exc)

    def _save_history(self) -> None:
        if self._history_path is None:
            return
        try:
            self._history_path.parent.mkdir(parents=True, exist_ok=True)
            self._history_path.write_text(
                json.dumps(list(self._history), indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
        except Exception as exc:
            _logger.warning("Could not save task history: %s", exc)
