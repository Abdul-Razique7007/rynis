"""Smart Proactivity Monitor (low CPU, non-destructive alerts only).

Detects low disk space, sustained high CPU/RAM usage, and due reminders.
Never performs unsolicited destructive actions — only suggests safe options.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

from rynis.core.models import SystemSnapshot
from rynis.modules.pc_intelligence.service import DriveInfo
from rynis.modules.personal_assistant.store import PersonalAssistantStore


@dataclass(frozen=True)
class ProactiveAlert:
    key: str
    title: str
    message: str
    level: str  # "info" | "warning" | "alert"


class ProactivityMonitor:
    """Rate-limited advisory monitor keeping CPU overhead near zero."""

    def __init__(self, cooldown_seconds: float = 300.0) -> None:
        self._cooldown = max(10.0, float(cooldown_seconds))
        self._last_sent: dict[str, float] = {}
        self._high_cpu_streak = 0

    def check(
        self,
        snapshot: SystemSnapshot,
        drives: list[DriveInfo],
        assistant: PersonalAssistantStore | None = None,
        *,
        now: float | None = None,
    ) -> list[ProactiveAlert]:
        t = time.monotonic() if now is None else now
        alerts: list[ProactiveAlert] = []

        # 1. Low disk space
        for drv in drives:
            free_pct = 100.0 - drv.used_percent
            if free_pct <= 12.0 or drv.free_gb < 15.0:
                alerts.append(
                    self._maybe_emit(
                        f"low_disk_{drv.mount}",
                        f"Low Disk Space ({drv.mount})",
                        f"Only {drv.free_gb:.1f} GB free ({drv.used_percent:.0f}% used). "
                        "Suggestion: open Disk Cleanup or review Downloads.",
                        "warning",
                        t,
                    )
                )

        # 2. Sustained unusual CPU load (avoid single-spike noise)
        if snapshot.cpu_percent is not None and snapshot.cpu_percent >= 92.0:
            self._high_cpu_streak += 1
            if self._high_cpu_streak >= 3:
                alerts.append(
                    self._maybe_emit(
                        "high_cpu",
                        "Sustained High CPU Usage",
                        f"CPU load stayed at {snapshot.cpu_percent:.0f}%. "
                        "Suggestion: check PC Intel > Process Monitor.",
                        "warning",
                        t,
                    )
                )
        else:
            self._high_cpu_streak = 0

        # 3. High RAM usage
        if snapshot.memory_percent is not None and snapshot.memory_percent >= 90.0:
            alerts.append(
                self._maybe_emit(
                    "high_ram",
                    "High Memory Usage",
                    f"RAM usage is at {snapshot.memory_percent:.0f}%. "
                    "Suggestion: close unused browser tabs or heavy apps.",
                    "warning",
                    t,
                )
            )

        # 4. Due reminders
        if assistant is not None:
            for rem in assistant.pop_due_reminders():
                alerts.append(
                    ProactiveAlert(
                        key=f"reminder_{rem.reminder_id}",
                        title="Reminder Due",
                        message=f"[{rem.priority.upper()}] {rem.title}",
                        level="alert",
                    )
                )

        return [a for a in alerts if a is not None]

    def _maybe_emit(
        self,
        key: str,
        title: str,
        message: str,
        level: str,
        now: float,
    ) -> ProactiveAlert | None:
        last = self._last_sent.get(key, -1e9)
        if (now - last) < self._cooldown:
            return None
        self._last_sent[key] = now
        return ProactiveAlert(key=key, title=title, message=message, level=level)
