"""Persistent Personal Assistant Store (Reminders, Projects, Notifications & Briefing).

Uses local SQLite (`data/assistant/rynis_assistant.db`), zero extra dependencies.
Includes a clean `CalendarProviderProtocol` architecture marked honestly as
Not Connected until the user configures an external calendar provider later.
"""

from __future__ import annotations

import sqlite3
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Protocol


@dataclass(frozen=True)
class ReminderRecord:
    reminder_id: str
    title: str
    due_at: str  # ISO string or ""
    priority: str  # "low" | "normal" | "high"
    completed: bool
    notified: bool
    created_at: str


@dataclass(frozen=True)
class ProjectRecord:
    project_id: str
    name: str
    status: str  # "active" | "paused" | "completed"
    notes: str
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class NotificationRecord:
    notif_id: str
    title: str
    message: str
    level: str  # "info" | "warning" | "alert"
    read: bool
    created_at: str


class CalendarProviderProtocol(Protocol):
    """Future Google/Outlook Calendar integration boundary."""

    def is_connected(self) -> bool: ...
    def status_message(self) -> str: ...
    def list_upcoming_events(self, limit: int = 10) -> list[dict[str, str]]: ...


class NotConnectedCalendarProvider:
    """Honest placeholder provider until external calendar OAuth is configured."""

    def is_connected(self) -> bool:
        return False

    def status_message(self) -> str:
        return "Calendar integration architecture ready — external provider Not Connected."

    def list_upcoming_events(self, limit: int = 10) -> list[dict[str, str]]:
        return []


class PersonalAssistantStore:
    """Thread-safe SQLite store for reminders, projects, and notifications."""

    def __init__(self, db_path: Path, calendar: CalendarProviderProtocol | None = None) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.calendar: CalendarProviderProtocol = calendar or NotConnectedCalendarProvider()
        self._lock = threading.RLock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS reminders (
                    reminder_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    due_at TEXT NOT NULL DEFAULT '',
                    priority TEXT NOT NULL DEFAULT 'normal',
                    completed INTEGER NOT NULL DEFAULT 0,
                    notified INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS projects (
                    project_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'active',
                    notes TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS notifications (
                    notif_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    message TEXT NOT NULL,
                    level TEXT NOT NULL DEFAULT 'info',
                    read INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.commit()

    # ------------------------------------------------------------------
    # Reminders & Tasks
    # ------------------------------------------------------------------
    def add_reminder(self, title: str, due_at: str = "", priority: str = "normal") -> ReminderRecord:
        clean = title.strip()
        if not clean:
            raise ValueError("Reminder title cannot be empty.")
        prio = priority.lower() if priority.lower() in ("low", "normal", "high") else "normal"
        now = datetime.now(timezone.utc).isoformat()
        rid = uuid.uuid4().hex[:10]
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO reminders (reminder_id, title, due_at, priority, completed, notified, created_at)
                VALUES (?, ?, ?, ?, 0, 0, ?)
                """,
                (rid, clean, due_at.strip(), prio, now),
            )
            conn.commit()
        return ReminderRecord(rid, clean, due_at.strip(), prio, False, False, now)

    def list_reminders(self, *, include_completed: bool = True) -> list[ReminderRecord]:
        sql = "SELECT * FROM reminders"
        if not include_completed:
            sql += " WHERE completed = 0"
        sql += " ORDER BY completed ASC, CASE priority WHEN 'high' THEN 0 WHEN 'normal' THEN 1 ELSE 2 END, created_at DESC"
        with self._lock, self._connect() as conn:
            rows = conn.execute(sql).fetchall()
        return [
            ReminderRecord(
                str(r["reminder_id"]),
                str(r["title"]),
                str(r["due_at"]),
                str(r["priority"]),
                bool(r["completed"]),
                bool(r["notified"]),
                str(r["created_at"]),
            )
            for r in rows
        ]

    def set_reminder_completed(self, reminder_id: str, completed: bool) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                "UPDATE reminders SET completed = ? WHERE reminder_id = ?",
                (1 if completed else 0, reminder_id),
            )
            conn.commit()
            return cur.rowcount > 0

    def delete_reminder(self, reminder_id: str) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM reminders WHERE reminder_id = ?", (reminder_id,))
            conn.commit()
            return cur.rowcount > 0

    def pop_due_reminders(self, now_iso: str | None = None) -> list[ReminderRecord]:
        """Return unnotified incomplete reminders whose ISO due_at <= now."""
        now_dt = datetime.fromisoformat(now_iso) if now_iso else datetime.now(timezone.utc)
        if now_dt.tzinfo is None:
            now_dt = now_dt.replace(tzinfo=timezone.utc)
        due: list[ReminderRecord] = []
        for rem in self.list_reminders(include_completed=False):
            if rem.notified or not rem.due_at:
                continue
            try:
                target = datetime.fromisoformat(rem.due_at.replace("Z", "+00:00"))
                if target.tzinfo is None:
                    target = target.replace(tzinfo=timezone.utc)
                if target <= now_dt:
                    due.append(rem)
            except ValueError:
                continue
        if due:
            with self._lock, self._connect() as conn:
                for rem in due:
                    conn.execute("UPDATE reminders SET notified = 1 WHERE reminder_id = ?", (rem.reminder_id,))
                conn.commit()
        return due

    # ------------------------------------------------------------------
    # Projects
    # ------------------------------------------------------------------
    def add_project(self, name: str, notes: str = "", status: str = "active") -> ProjectRecord:
        clean = name.strip()
        if not clean:
            raise ValueError("Project name cannot be empty.")
        st = status.lower() if status.lower() in ("active", "paused", "completed") else "active"
        now = datetime.now(timezone.utc).isoformat()
        pid = uuid.uuid4().hex[:10]
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO projects (project_id, name, status, notes, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (pid, clean, st, notes.strip(), now, now),
            )
            conn.commit()
        return ProjectRecord(pid, clean, st, notes.strip(), now, now)

    def list_projects(self) -> list[ProjectRecord]:
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT * FROM projects ORDER BY updated_at DESC").fetchall()
        return [
            ProjectRecord(
                str(r["project_id"]),
                str(r["name"]),
                str(r["status"]),
                str(r["notes"]),
                str(r["created_at"]),
                str(r["updated_at"]),
            )
            for r in rows
        ]

    def update_project(self, project_id: str, *, status: str | None = None, notes: str | None = None) -> bool:
        now = datetime.now(timezone.utc).isoformat()
        sets = ["updated_at = ?"]
        params: list[str] = [now]
        if status is not None and status.lower() in ("active", "paused", "completed"):
            sets.append("status = ?")
            params.append(status.lower())
        if notes is not None:
            sets.append("notes = ?")
            params.append(notes.strip())
        params.append(project_id)
        with self._lock, self._connect() as conn:
            cur = conn.execute(f"UPDATE projects SET {', '.join(sets)} WHERE project_id = ?", params)
            conn.commit()
            return cur.rowcount > 0

    def delete_project(self, project_id: str) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM projects WHERE project_id = ?", (project_id,))
            conn.commit()
            return cur.rowcount > 0

    # ------------------------------------------------------------------
    # Notifications
    # ------------------------------------------------------------------
    def add_notification(self, title: str, message: str, level: str = "info") -> NotificationRecord:
        lvl = level.lower() if level.lower() in ("info", "warning", "alert") else "info"
        now = datetime.now(timezone.utc).isoformat()
        nid = uuid.uuid4().hex[:10]
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO notifications (notif_id, title, message, level, read, created_at)
                VALUES (?, ?, ?, ?, 0, ?)
                """,
                (nid, title.strip(), message.strip(), lvl, now),
            )
            conn.execute(
                """
                DELETE FROM notifications WHERE notif_id NOT IN (
                    SELECT notif_id FROM notifications ORDER BY created_at DESC LIMIT 100
                )
                """
            )
            conn.commit()
        return NotificationRecord(nid, title.strip(), message.strip(), lvl, False, now)

    def list_notifications(self, limit: int = 30) -> list[NotificationRecord]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM notifications ORDER BY created_at DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
        return [
            NotificationRecord(
                str(r["notif_id"]),
                str(r["title"]),
                str(r["message"]),
                str(r["level"]),
                bool(r["read"]),
                str(r["created_at"]),
            )
            for r in rows
        ]

    def mark_all_notifications_read(self) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("UPDATE notifications SET read = 1")
            conn.commit()

    def clear_notifications(self) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM notifications")
            conn.commit()

    def unread_count(self) -> int:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) FROM notifications WHERE read = 0").fetchone()
        return int(row[0]) if row else 0

    # ------------------------------------------------------------------
    # Daily Briefing (Real Data Only)
    # ------------------------------------------------------------------
    def build_daily_briefing(
        self,
        *,
        memory_count: int,
        health_score: int,
        advisories: list[str],
        mic_available: bool,
    ) -> str:
        pending_rems = self.list_reminders(include_completed=False)
        active_projs = [p for p in self.list_projects() if p.status == "active"]
        lines = [
            f"Daily Briefing — {datetime.now().strftime('%A, %d %B %Y %H:%M')}",
            f"• System Health: {health_score}/100 ({advisories[0] if advisories else 'OK'})",
            f"• Pending Reminders: {len(pending_rems)}",
            f"• Active Projects: {len(active_projs)}",
            f"• Saved Memories: {memory_count}",
            f"• Audio Mode: {'Microphone Ready' if mic_available else 'No Microphone Mode (Speakers + Typed Chat)'}",
            f"• Calendar: {'Connected' if self.calendar.is_connected() else 'Not Connected'}",
        ]
        if pending_rems:
            lines.append("\nTop Reminders:")
            for rem in pending_rems[:5]:
                due = f" (due {rem.due_at})" if rem.due_at else ""
                lines.append(f"  - [{rem.priority.upper()}] {rem.title}{due}")
        if active_projs:
            lines.append("\nActive Projects:")
            for p in active_projs[:5]:
                lines.append(f"  - {p.name}")
        return "\n".join(lines)
