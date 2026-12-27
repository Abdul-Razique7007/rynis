"""Speech-to-Text provider supporting Hindi, Hinglish, and English.

Uses `SpeechRecognition` (`recognize_google`) directly from raw PCM bytes —
zero PyAudio build dependency and zero API key needed for standard personal use.
Clearly flagged as an EXTERNAL ONLINE service (requires internet access).
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass

from rynis.core.models import STTProviderType, VoiceLanguage

_logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class TranscriptionResult:
    """Structured output of a real STT recognition call."""

    text: str
    language: str
    provider: str
    latency_ms: int
    is_online: bool


class STTError(RuntimeError):
    """Raised when transcription fails due to network, API, or configuration."""


def contains_devanagari(text: str) -> bool:
    """Detect whether text contains Hindi (Devanagari) script characters."""
    return any("\u0900" <= ch <= "\u097F" for ch in text)


class SpeechRecognizer:
    """Real speech recognizer with Hindi, Hinglish, and English profiles."""

    def transcribe(
        self,
        pcm16_bytes: bytes,
        sample_rate: int,
        language: VoiceLanguage = VoiceLanguage.HINGLISH,
        provider: STTProviderType = STTProviderType.GOOGLE_WEB,
    ) -> TranscriptionResult | None:
        if provider == STTProviderType.WHISPER_LOCAL:
            raise STTError(
                "Offline Whisper provider ('faster-whisper') is not installed yet. "
                "Switch STT Provider to 'Google Web Speech (Online)' in Voice Settings."
            )

        try:
            import speech_recognition as sr
        except Exception as exc:
            raise STTError(f"SpeechRecognition package unavailable: {exc}") from exc

        audio = sr.AudioData(pcm16_bytes, sample_rate, 2)
        recognizer = sr.Recognizer()
        start = time.monotonic()

        # Language priority list: Hinglish tries Indian English first (captures
        # mixed Hindi/English nicely) and falls back to Hindi Devanagari if missed.
        if language == VoiceLanguage.HINGLISH:
            lang_candidates = ("en-IN", "hi-IN")
        elif language == VoiceLanguage.HINDI:
            lang_candidates = ("hi-IN",)
        elif language == VoiceLanguage.ENGLISH_IN:
            lang_candidates = ("en-IN",)
        else:
            lang_candidates = ("en-US",)

        last_request_error: Exception | None = None
        for lang_code in lang_candidates:
            try:
                text = recognizer.recognize_google(audio, language=lang_code)
                cleaned = str(text).strip()
                if cleaned:
                    latency_ms = int((time.monotonic() - start) * 1000)
                    return TranscriptionResult(
                        text=cleaned,
                        language=lang_code,
                        provider="Google Web Speech (Online, no key)",
                        latency_ms=latency_ms,
                        is_online=True,
                    )
            except sr.UnknownValueError:
                continue
            except sr.RequestError as exc:
                last_request_error = exc
                _logger.warning("Google Web Speech request error (%s): %s", lang_code, exc)
                break

        if last_request_error is not None:
            raise STTError(
                "Online speech recognition unreachable (check internet connection or rate limit): "
                f"{last_request_error}"
            )
        return None
