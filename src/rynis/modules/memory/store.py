"""Persistent local SQLite Long-Term Memory store for RYNIS.

Stores only user-approved preferences, facts, notes, and workflow context inside
a gitignored local SQLite DB (`data/memory/rynis_memory.db`). Zero extra deps.
"""

from __future__ import annotations

import re
import sqlite3
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from rynis.modules.memory.privacy import is_sensitive_memory

MEMORY_CATEGORIES: tuple[str, ...] = (
    "preference",
    "profile",
    "fact",
    "workflow",
    "note",
)


@dataclass(frozen=True)
class MemoryRecord:
    """Single user-approved persistent memory entry."""

    memory_id: str
    category: str
    content: str
    created_at: str
    updated_at: str
    source: str = "user"


class MemoryStore:
    """Thread-safe SQLite-backed persistent memory repository."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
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
                CREATE TABLE IF NOT EXISTS memories (
                    memory_id TEXT PRIMARY KEY,
                    category TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    source TEXT NOT NULL DEFAULT 'user'
                )
                """
            )
            conn.commit()

    def add(
        self,
        content: str,
        category: str = "fact",
        source: str = "user",
        *,
        approved: bool = True,
    ) -> MemoryRecord:
        if not approved:
            raise ValueError("Memory cannot be saved without user approval.")
        cleaned = content.strip()
        sensitive, reason = is_sensitive_memory(cleaned)
        if sensitive:
            raise ValueError(reason)
        cat = category.strip().lower()
        if cat not in MEMORY_CATEGORIES:
            cat = "note"

        now = datetime.now(timezone.utc).isoformat()
        mem_id = uuid.uuid4().hex[:10]

        with self._lock, self._connect() as conn:
            # Avoid exact duplicate memories
            dup = conn.execute(
                "SELECT memory_id FROM memories WHERE LOWER(content) = LOWER(?) LIMIT 1",
                (cleaned,),
            ).fetchone()
            if dup is not None:
                return self.update(str(dup["memory_id"]), cleaned, cat)

            conn.execute(
                """
                INSERT INTO memories (memory_id, category, content, created_at, updated_at, source)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (mem_id, cat, cleaned, now, now, source),
            )
            conn.commit()

        return MemoryRecord(
            memory_id=mem_id,
            category=cat,
            content=cleaned,
            created_at=now,
            updated_at=now,
            source=source,
        )

    def list_all(self, search: str = "", category: str = "") -> list[MemoryRecord]:
        sql = "SELECT memory_id, category, content, created_at, updated_at, source FROM memories"
        clauses: list[str] = []
        params: list[str] = []
        if category.strip():
            clauses.append("category = ?")
            params.append(category.strip().lower())
        if search.strip():
            clauses.append("(LOWER(content) LIKE ? OR LOWER(category) LIKE ?)")
            term = f"%{search.strip().lower()}%"
            params.extend([term, term])
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY updated_at DESC"

        with self._lock, self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [
            MemoryRecord(
                memory_id=str(r["memory_id"]),
                category=str(r["category"]),
                content=str(r["content"]),
                created_at=str(r["created_at"]),
                updated_at=str(r["updated_at"]),
                source=str(r["source"]),
            )
            for r in rows
        ]

    def get(self, memory_id: str) -> MemoryRecord | None:
        with self._lock, self._connect() as conn:
            r = conn.execute(
                "SELECT memory_id, category, content, created_at, updated_at, source FROM memories WHERE memory_id = ?",
                (memory_id,),
            ).fetchone()
        if r is None:
            return None
        return MemoryRecord(
            memory_id=str(r["memory_id"]),
            category=str(r["category"]),
            content=str(r["content"]),
            created_at=str(r["created_at"]),
            updated_at=str(r["updated_at"]),
            source=str(r["source"]),
        )

    def update(self, memory_id: str, content: str, category: str | None = None) -> MemoryRecord:
        cleaned = content.strip()
        sensitive, reason = is_sensitive_memory(cleaned)
        if sensitive:
            raise ValueError(reason)

        existing = self.get(memory_id)
        if existing is None:
            raise KeyError(f"Memory '{memory_id}' not found.")
        new_cat = (category or existing.category).strip().lower()
        if new_cat not in MEMORY_CATEGORIES:
            new_cat = existing.category
        now = datetime.now(timezone.utc).isoformat()

        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE memories SET content = ?, category = ?, updated_at = ? WHERE memory_id = ?",
                (cleaned, new_cat, now, memory_id),
            )
            conn.commit()
        return MemoryRecord(
            memory_id=memory_id,
            category=new_cat,
            content=cleaned,
            created_at=existing.created_at,
            updated_at=now,
            source=existing.source,
        )

    def delete(self, memory_id: str) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM memories WHERE memory_id = ?", (memory_id,))
            conn.commit()
            return cur.rowcount > 0

    def clear_all(self, *, confirmed: bool = False) -> int:
        if not confirmed:
            raise ValueError("Clearing all memories requires explicit confirmation.")
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM memories")
            conn.commit()
            return int(cur.rowcount or 0)

    def count(self) -> int:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) FROM memories").fetchone()
        return int(row[0]) if row else 0

    def retrieve_relevant(self, query: str, limit: int = 6) -> list[MemoryRecord]:
        """Rank saved memories by token overlap + always include profile/preference basics."""
        all_rows = self.list_all()
        if not all_rows:
            return []
        q_tokens = set(re.findall(r"[a-zA-Z0-9\u0900-\u097F]{2,}", query.lower()))
        scored: list[tuple[int, MemoryRecord]] = []
        for rec in all_rows:
            r_tokens = set(re.findall(r"[a-zA-Z0-9\u0900-\u097F]{2,}", rec.content.lower()))
            overlap = len(q_tokens & r_tokens) * 3
            priority = 2 if rec.category in ("profile", "preference") else 0
            score = overlap + priority
            if score > 0 or len(all_rows) <= limit:
                scored.append((score, rec))
        scored.sort(key=lambda pair: (-pair[0], pair[1].updated_at), reverse=False)
        return [rec for _s, rec in scored[:limit]]

    def format_context_block(self, query: str, limit: int = 6) -> str:
        """Build a concise prompt block of relevant user-approved memories."""
        relevant = self.retrieve_relevant(query, limit=limit)
        if not relevant:
            return ""
        lines = [f"- [{rec.category}] {rec.content}" for rec in relevant]
        return "Relevant user-approved long-term memories (use naturally when helpful):\n" + "\n".join(lines)
