"""Central Autonomous Task Orchestrator (single mutex lock preventing conflicting actions)."""

from __future__ import annotations

import re
import threading
from dataclasses import dataclass


@dataclass(frozen=True)
class CompoundIntent:
    """High-level classified multi-part user intent."""

    kind: str  # "record_whatsapp_send" | "start_recording" | "stop_recording" | "standard"
    contact: str = ""
    message: str = ""
    raw_text: str = ""


class TaskOrchestrator:
    """Coordinates exclusive execution across Vision, PC Control, Recorder & WhatsApp."""

    def __init__(self) -> None:
        self._exec_lock = threading.Lock()
        self._owner = "Idle"
        self._last_error = ""
        self._last_recovery = ""
        self._vision_status = "Ready (Opt-in)"

    @property
    def active_owner(self) -> str:
        return self._owner

    @property
    def is_busy(self) -> bool:
        return self._exec_lock.locked()

    @property
    def last_error(self) -> str:
        return self._last_error

    @property
    def last_recovery(self) -> str:
        return self._last_recovery

    @property
    def vision_status(self) -> str:
        return self._vision_status

    def set_vision_status(self, status: str) -> None:
        self._vision_status = status

    def record_recovery(self, error: str, recovery_hint: str) -> None:
        self._last_error = error
        self._last_recovery = recovery_hint

    def try_acquire(self, owner: str) -> bool:
        acquired = self._exec_lock.acquire(blocking=False)
        if acquired:
            self._owner = owner
        return acquired

    def release(self) -> None:
        self._owner = "Idle"
        if self._exec_lock.locked():
            try:
                self._exec_lock.release()
            except RuntimeError:
                pass

    @staticmethod
    def detect_compound_intent(text: str) -> CompoundIntent:
        """Recognize natural Hindi/Hinglish/English multi-part recording & WhatsApp intents."""
        cleaned = re.sub(r"^\s*(?:hey\s+)?rynis[,:\s]+", "", text.strip(), flags=re.IGNORECASE).strip()
        low = cleaned.lower().rstrip(".!?")

        # "screen recording start karo, WhatsApp kholo, mere bhai ko Hi bhejo aur recording bhi send karo"
        if ("record" in low or "recording" in low) and "whatsapp" in low and (
            "bhejo" in low or "send" in low or "message" in low
        ):
            # Extract recipient phrase cleanly if provided
            m_to = re.search(
                r"(?:mere\s+)?([a-zA-Z0-9_\u0900-\u097F ]{2,28}?)\s+ko\s+[\"']?(.+?)[\"']?\s+(?:bhejo|send)",
                cleaned,
                re.IGNORECASE,
            )
            if not m_to:
                m_to = re.search(
                    r"(?:to)\s+([a-zA-Z0-9_\u0900-\u097F ]{2,28}?)\s+(?:saying|message)\s+[\"']?(.+?)[\"']?(?:\s+and|\s*,|$)",
                    cleaned,
                    re.IGNORECASE,
                )
            contact = m_to.group(1).strip() if m_to else "brother"
            message = m_to.group(2).strip() if m_to else "Hi"
            return CompoundIntent(
                kind="record_whatsapp_send",
                contact=contact,
                message=message,
                raw_text=text,
            )

        if any(p in low for p in ("start screen recording", "screen recording start karo", "recording start karo", "start recording", "record screen")):
            return CompoundIntent(kind="start_recording", raw_text=text)
        if any(p in low for p in ("stop screen recording", "screen recording stop karo", "recording stop karo", "stop recording", "recording band karo")):
            return CompoundIntent(kind="stop_recording", raw_text=text)

        return CompoundIntent(kind="standard", raw_text=text)
