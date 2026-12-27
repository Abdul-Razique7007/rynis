"""Natural neural Text-to-Speech provider using Microsoft Edge Read Aloud.

Supports Male & Female voices for Hindi, Hinglish/Indian-English, US-English,
and UK-English, plus speaking speed, pitch, and volume controls — zero API key
required. Clearly flagged as an EXTERNAL ONLINE service.
"""

from __future__ import annotations

import asyncio
import logging
import tempfile
import threading
import uuid
from pathlib import Path

from rynis.modules.voice_engine.profiles import (
    ALL_PROFILES,
    format_edge_pitch,
    format_edge_rate,
    format_edge_volume,
)
from rynis.modules.voice_engine.stt.google_stt import contains_devanagari

_logger = logging.getLogger(__name__)

# Backward-compatible tuple exported for existing imports
CURATED_VOICES: tuple[tuple[str, str, str], ...] = tuple(
    (p.voice_id, p.display_label, p.locale) for p in ALL_PROFILES
)


class EdgeTTSProvider:
    """Synthesizes natural MP3 speech via `edge-tts` (online, no API key)."""

    def __init__(self) -> None:
        self._temp_dir = Path(tempfile.gettempdir()) / "rynis_tts"
        self._temp_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def pick_voice_for_text(text: str, preferred_voice: str, gender: str | None = None) -> str:
        """Auto-switch to a Hindi neural voice when text is in Devanagari script."""
        if contains_devanagari(text) and not preferred_voice.startswith("hi-IN-"):
            is_male = gender == "male" or any(tok in preferred_voice for tok in ("Prabhat", "Guy", "Ryan", "Madhur"))
            return "hi-IN-MadhurNeural" if is_male else "hi-IN-SwaraNeural"
        return preferred_voice

    def synthesize_to_file(
        self,
        text: str,
        voice: str = "en-IN-NeerjaNeural",
        rate: str | int = "+0%",
        pitch: str | int = "+0Hz",
        volume: str | int = "+0%",
        gender: str | None = None,
        cancel_event: threading.Event | None = None,
    ) -> Path:
        if cancel_event is not None and cancel_event.is_set():
            raise RuntimeError("TTS cancelled before synthesis.")

        try:
            import edge_tts
        except Exception as exc:
            raise RuntimeError(f"edge-tts package unavailable: {exc}") from exc

        rate_str = format_edge_rate(rate) if isinstance(rate, int) else rate
        pitch_str = format_edge_pitch(pitch) if isinstance(pitch, int) else pitch
        volume_str = format_edge_volume(volume) if isinstance(volume, int) else volume

        selected_voice = self.pick_voice_for_text(text, voice, gender=gender)
        out_path = self._temp_dir / f"rynis_{uuid.uuid4().hex}.mp3"

        async def _run() -> None:
            communicate = edge_tts.Communicate(
                text=text,
                voice=selected_voice,
                rate=rate_str,
                pitch=pitch_str,
                volume=volume_str,
            )
            await communicate.save(str(out_path))

        try:
            asyncio.run(_run())
        except Exception as exc:
            if out_path.exists():
                try:
                    out_path.unlink()
                except OSError:
                    pass
            raise RuntimeError(f"Online Edge Neural TTS failed: {exc}") from exc

        if cancel_event is not None and cancel_event.is_set():
            self.cleanup_file(out_path)
            raise RuntimeError("TTS cancelled.")

        if not out_path.exists() or out_path.stat().st_size == 0:
            raise RuntimeError("TTS generated an empty audio file.")
        return out_path

    @staticmethod
    def cleanup_file(path: Path | None) -> None:
        if path is not None and path.exists():
            try:
                path.unlink()
            except OSError:
                pass
