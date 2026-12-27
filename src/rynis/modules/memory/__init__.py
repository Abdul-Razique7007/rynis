"""Module 6: Long-term Memory (persistent local SQLite, approval-gated)."""

from rynis.modules.memory.extractor import MemoryCandidate, detect_memory_candidate
from rynis.modules.memory.privacy import is_sensitive_memory
from rynis.modules.memory.store import MEMORY_CATEGORIES, MemoryRecord, MemoryStore

__all__ = [
    "MEMORY_CATEGORIES",
    "MemoryCandidate",
    "MemoryRecord",
    "MemoryStore",
    "detect_memory_candidate",
    "is_sensitive_memory",
]
