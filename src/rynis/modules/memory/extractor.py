"""Detects personal facts/preferences worth asking permission to remember."""

from __future__ import annotations

import re
from dataclasses import dataclass

from rynis.modules.memory.privacy import is_sensitive_memory


@dataclass(frozen=True)
class MemoryCandidate:
    """Proposed personal fact/preference awaiting explicit user approval."""

    category: str
    content: str


_EXPLICIT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("profile", re.compile(r"^\s*(?:remember\s+that\s+)?my\s+name\s+is\s+([a-zA-Z\u0900-\u097F ]{2,40})[.!]?\s*$", re.IGNORECASE)),
    ("profile", re.compile(r"^\s*mera\s+naam\s+([a-zA-Z\u0900-\u097F ]{2,40}?)(?:\s+hai)?[.!]?\s*$", re.IGNORECASE)),
    ("preference", re.compile(r"^\s*(?:please\s+)?remember\s+(?:that\s+)?i\s+(prefer|like|always use|love)\s+(.{3,100})[.!]?\s*$", re.IGNORECASE)),
    ("fact", re.compile(r"^\s*(?:please\s+)?remember\s+(?:that\s+)?(.{4,140})[.!]?\s*$", re.IGNORECASE)),
    ("fact", re.compile(r"^\s*(?:yaad\s+rakhna|yaad\s+rakho)\s*(?:ki\s+)?(.{4,140})[.!]?\s*$", re.IGNORECASE)),
    ("preference", re.compile(r"^\s*i\s+(?:always\s+)?prefer\s+(.{3,100})[.!]?\s*$", re.IGNORECASE)),
)


def detect_memory_candidate(user_text: str) -> MemoryCandidate | None:
    """Return a proposed MemoryCandidate if user shared a memorable personal fact.

    Never proposes passwords, API keys, or sensitive data.
    """
    cleaned = user_text.strip()
    if not cleaned or len(cleaned) < 6 or "?" in cleaned:
        return None
    sensitive, _reason = is_sensitive_memory(cleaned)
    if sensitive:
        return None

    # Profile name
    m_name = _EXPLICIT_PATTERNS[0][1].match(cleaned) or _EXPLICIT_PATTERNS[1][1].match(cleaned)
    if m_name:
        name = m_name.group(1).strip()
        return MemoryCandidate(category="profile", content=f"User's name is {name}.")

    m_pref = _EXPLICIT_PATTERNS[2][1].match(cleaned)
    if m_pref:
        verb, obj = m_pref.group(1).lower(), m_pref.group(2).strip()
        return MemoryCandidate(category="preference", content=f"User {verb}s {obj}.")

    for cat, pat in _EXPLICIT_PATTERNS[3:]:
        m = pat.match(cleaned)
        if m:
            body = m.group(1).strip()
            if cat == "preference":
                return MemoryCandidate(category="preference", content=f"User prefers {body}.")
            return MemoryCandidate(category="fact", content=body[0].upper() + body[1:])

    return None
