"""Privacy filter preventing passwords, API keys, and sensitive secrets in Memory."""

from __future__ import annotations

import re

_SECRET_PATTERNS = (
    re.compile(r"\b(sk-[A-Za-z0-9_-]{12,}|AIza[0-9A-Za-z_-]{16,}|AQ\.[0-9A-Za-z_-]{16,}|gsk_[A-Za-z0-9_-]{12,})\b"),
    re.compile(r"(?i)\b(api[_\s-]?key|secret[_\s-]?key|access[_\s-]?token|auth[_\s-]?token)\s*[:=]\s*\S+"),
    re.compile(r"(?i)\b(password|passcode|pin\s*code|cvv|otp|seed\s*phrase|recovery\s*phrase)\b"),
    re.compile(r"(?i)\b(credit\s*card|debit\s*card|card\s*number|bank\s*account|routing\s*number)\b"),
    re.compile(r"\b(?:\d[ -]*?){13,19}\b"),  # payment-card-like digit sequences
)


def is_sensitive_memory(text: str) -> tuple[bool, str]:
    """Return (is_sensitive, reason). Blocks storing credentials/secrets in SQLite."""
    cleaned = text.strip()
    if not cleaned:
        return True, "Memory content cannot be empty."
    for pat in _SECRET_PATTERNS:
        if pat.search(cleaned):
            return (
                True,
                "Blocked for privacy: passwords, API keys, tokens, card numbers, and secrets "
                "cannot be saved to Long-term Memory.",
            )
    return False, ""
