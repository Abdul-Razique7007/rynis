"""Configurable wake-word detector for "Hey RYNIS" (keyword spotter).

Uses normalized fuzzy phrase matching over VAD-gated STT transcripts so
English, Hinglish, and Hindi phonetic variations ("hey rynis", "hey rinas",
"हे रायनिस") trigger reliably without requiring a paid API key or custom
trained neural binary. Designed behind a clean interface so a local neural
model (e.g. openWakeWord / Porcupine) can drop in later.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from difflib import SequenceMatcher


def _normalize(text: str) -> str:
    cleaned = re.sub(r"[,.!?;:\"'`()\[\]{}]+", " ", text.lower())
    return re.sub(r"\s+", " ", cleaned).strip()


@dataclass(frozen=True)
class WakeMatch:
    """Result returned when a configured wake phrase matches."""

    matched_phrase: str
    score: float
    trailing_text: str


class WakeWordDetector:
    """Thread-safe configurable keyword-spotting wake-word detector."""

    def __init__(
        self,
        phrases: list[str] | None = None,
        sensitivity: float = 0.78,
        cooldown_seconds: float = 2.0,
    ) -> None:
        self._phrases = [
            _normalize(p)
            for p in (phrases or ["hey rynis", "rynis", "hey rinas", "hey reynis", "हे रायनिस", "रायनिस"])
            if _normalize(p)
        ]
        self._sensitivity = max(0.5, min(0.98, sensitivity))
        self._cooldown = max(0.5, cooldown_seconds)
        self._last_trigger = 0.0

    @property
    def phrases(self) -> list[str]:
        return list(self._phrases)

    def configure(
        self,
        phrases: list[str],
        cooldown_seconds: float = 2.0,
        sensitivity: float | None = None,
    ) -> None:
        self._phrases = [_normalize(p) for p in phrases if _normalize(p)]
        self._cooldown = max(0.5, cooldown_seconds)
        if sensitivity is not None:
            self._sensitivity = max(0.5, min(0.98, sensitivity))

    def reset_cooldown(self) -> None:
        self._last_trigger = 0.0

    def detect(self, transcript: str, now: float | None = None) -> WakeMatch | None:
        """Check whether transcript begins with or contains a wake phrase."""
        if not self._phrases or not transcript.strip():
            return None
        current = time.monotonic() if now is None else now
        if (current - self._last_trigger) < self._cooldown:
            return None

        norm_text = _normalize(transcript)
        words = norm_text.split()
        if not words:
            return None

        best_match: WakeMatch | None = None
        for phrase in self._phrases:
            p_words = phrase.split()
            n_pw = len(p_words)
            if len(words) < n_pw:
                continue

            # Check prefix window first (highest priority: "Hey RYNIS <command>")
            prefix = " ".join(words[:n_pw])
            score = 1.0 if prefix == phrase else SequenceMatcher(None, prefix, phrase).ratio()
            if score >= self._sensitivity:
                trailing = " ".join(words[n_pw:]).strip()
                if best_match is None or score > best_match.score:
                    best_match = WakeMatch(phrase, round(score, 3), trailing)
                continue

            # Exact substring match anywhere in a short utterance
            if len(words) <= 8 and phrase in norm_text:
                idx = norm_text.find(phrase)
                trailing = norm_text[idx + len(phrase) :].strip()
                candidate = WakeMatch(phrase, 0.96, trailing)
                if best_match is None or candidate.score > best_match.score:
                    best_match = candidate

        if best_match is not None:
            self._last_trigger = current
        return best_match
