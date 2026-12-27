"""Real Windows microphone input, enumeration, permission checks & VAD capture.

Uses `sounddevice` (PortAudio) + `numpy`. Never fabricates audio levels or
transcripts — classifies missing devices, busy streams, and Windows privacy
permission denials clearly.
"""

from __future__ import annotations

import logging
import queue
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

_logger = logging.getLogger(__name__)


class AudioDeviceError(RuntimeError):
    """Raised when the microphone cannot be opened or accessed."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code  # "no_device" | "permission" | "busy" | "driver" | "unavailable"


@dataclass(frozen=True)
class MicrophoneDevice:
    """Discovered real audio input device."""

    index: int
    name: str
    channels: int
    default_samplerate: float
    is_default: bool


@dataclass(frozen=True)
class RecordedUtterance:
    """Captured real PCM16 mono utterance ready for STT."""

    pcm16_bytes: bytes
    sample_rate: int
    duration_seconds: float
    peak_rms: float


def _import_sounddevice():
    try:
        import sounddevice as sd

        return sd
    except Exception as exc:
        raise AudioDeviceError(
            "unavailable",
            f"Audio library 'sounddevice' is not available: {exc}",
        ) from exc


def list_input_devices() -> list[MicrophoneDevice]:
    """Enumerate available Windows microphone input devices."""
    sd = _import_sounddevice()
    devices: list[MicrophoneDevice] = []
    try:
        default_in = sd.default.device[0] if isinstance(sd.default.device, (list, tuple)) else sd.default.device
        all_devs = sd.query_devices()
    except Exception as exc:
        raise AudioDeviceError("driver", f"Could not query audio devices: {exc}") from exc

    for idx, dev in enumerate(all_devs):
        max_in = int(dev.get("max_input_channels", 0))
        if max_in > 0:
            devices.append(
                MicrophoneDevice(
                    index=idx,
                    name=str(dev.get("name", f"Input Device {idx}")),
                    channels=max_in,
                    default_samplerate=float(dev.get("default_samplerate", 16000.0)),
                    is_default=(idx == default_in),
                )
            )
    return devices


def _resolve_input_device(device_index: int | None) -> tuple[int, MicrophoneDevice]:
    """Pick requested mic, system default, or best available microphone fallback."""
    devices = list_input_devices()
    if not devices:
        raise AudioDeviceError(
            "no_device",
            "No active microphone detected. Plug in or enable a microphone in Windows Settings > Sound.",
        )
    if device_index is not None:
        match = next((d for d in devices if d.index == device_index), None)
        if match is not None:
            return match.index, match
    default_dev = next((d for d in devices if d.is_default), None)
    if default_dev is not None:
        return default_dev.index, default_dev
    mic_dev = next(
        (d for d in devices if "microphone" in d.name.lower() or "mic " in d.name.lower()),
        devices[0],
    )
    return mic_dev.index, mic_dev


def _resample_to_16k(audio: np.ndarray, src_rate: int, dst_rate: int = 16000) -> np.ndarray:
    if src_rate == dst_rate or len(audio) < 2:
        return audio
    new_len = max(1, int(round(len(audio) * (dst_rate / float(src_rate)))))
    old_idx = np.linspace(0.0, 1.0, num=len(audio), endpoint=False)
    new_idx = np.linspace(0.0, 1.0, num=new_len, endpoint=False)
    return np.interp(new_idx, old_idx, audio).astype(np.float32)


def _classify_sd_error(exc: Exception) -> AudioDeviceError:
    msg = str(exc)
    low = msg.lower()
    if (
        "no default input" in low
        or "invalid device" in low
        or "device unavailable" in low
        or "querying device -1" in low
    ):
        return AudioDeviceError(
            "no_device",
            "No default microphone set on Windows. Select a microphone in RYNIS Voice Settings "
            "or enable one in Windows Settings > System > Sound > Input.",
        )
    if "access" in low or "denied" in low or "permission" in low or "0x80070005" in low:
        return AudioDeviceError(
            "permission",
            "Microphone access blocked. Enable access in Windows Settings > Privacy & security > Microphone.",
        )
    if "busy" in low or "in use" in low or "unanticipated host error" in low:
        return AudioDeviceError(
            "busy",
            "Microphone is busy or blocked by another app / Windows privacy setting. "
            "Check Windows Settings > Privacy & security > Microphone.",
        )
    return AudioDeviceError("driver", f"Microphone stream error: {msg}")


def check_microphone_access(device_index: int | None = None, sample_rate: int = 16000) -> tuple[bool, str]:
    """Open a brief read-only stream to verify real Windows mic permission."""
    try:
        resolved_idx, dev = _resolve_input_device(device_index)
        sd = _import_sounddevice()
        open_rate = sample_rate
        try:
            stream = sd.InputStream(
                device=resolved_idx,
                samplerate=open_rate,
                channels=1,
                dtype="float32",
                blocksize=1024,
            )
        except Exception:
            open_rate = int(dev.default_samplerate) or 44100
            stream = sd.InputStream(
                device=resolved_idx,
                samplerate=open_rate,
                channels=1,
                dtype="float32",
                blocksize=1024,
            )
        with stream:
            data, _overflow = stream.read(1024)
            rms = float(np.sqrt(np.mean(np.square(data)))) if len(data) else 0.0
        fallback_note = "" if dev.is_default else " (auto-selected — no Windows default mic)"
        return True, f"Microphone ready: {dev.name}{fallback_note} @ {open_rate} Hz (RMS {rms:.4f})"
    except AudioDeviceError as exc:
        return False, str(exc)
    except Exception as exc:
        return False, str(_classify_sd_error(exc))


def record_utterance(
    *,
    cancel_event: threading.Event,
    device_index: int | None = None,
    sample_rate: int = 16000,
    vad_threshold: float = 0.018,
    silence_seconds: float = 1.15,
    max_wait_speech_seconds: float = 9.0,
    max_utterance_seconds: float = 18.0,
    on_level: Callable[[float], None] | None = None,
    on_speech_start: Callable[[], None] | None = None,
) -> RecordedUtterance | None:
    """Capture one real spoken utterance using energy-based VAD endpointing.

    Returns `None` if cancelled or no speech exceeded `vad_threshold`.
    """
    sd = _import_sounddevice()
    resolved_idx, dev = _resolve_input_device(device_index)
    open_rate = sample_rate
    blocksize = 1024  # ~64 ms at 16 kHz
    frame_queue: queue.Queue[np.ndarray] = queue.Queue()

    def _callback(indata: np.ndarray, _frames: int, _time_info, status) -> None:
        if status:
            _logger.debug("Audio input status: %s", status)
        frame_queue.put(indata.copy())

    pre_roll: list[np.ndarray] = []
    max_pre_roll = 6  # ~380 ms lead-in so first syllable isn't clipped
    captured: list[np.ndarray] = []
    speech_started = False
    speech_start_time = 0.0
    last_voice_time = 0.0
    peak_rms = 0.0
    start_time = time.monotonic()

    try:
        try:
            stream = sd.InputStream(
                device=resolved_idx,
                samplerate=open_rate,
                channels=1,
                dtype="float32",
                blocksize=blocksize,
                callback=_callback,
            )
        except Exception:
            open_rate = int(dev.default_samplerate) or 44100
            stream = sd.InputStream(
                device=resolved_idx,
                samplerate=open_rate,
                channels=1,
                dtype="float32",
                blocksize=blocksize,
                callback=_callback,
            )
        with stream:
            while not cancel_event.is_set():
                now = time.monotonic()
                if not speech_started and (now - start_time) >= max_wait_speech_seconds:
                    return None
                if speech_started and (now - speech_start_time) >= max_utterance_seconds:
                    break

                try:
                    chunk = frame_queue.get(timeout=0.12)
                except queue.Empty:
                    continue

                mono = chunk[:, 0] if chunk.ndim > 1 else chunk
                rms = float(np.sqrt(np.mean(np.square(mono)))) if len(mono) else 0.0
                if on_level is not None:
                    # Normalize gently into 0..1 visual meter range
                    on_level(min(1.0, rms / max(0.08, vad_threshold * 5.0)))

                if rms >= vad_threshold:
                    if not speech_started:
                        speech_started = True
                        speech_start_time = now
                        captured.extend(pre_roll)
                        if on_speech_start is not None:
                            on_speech_start()
                    last_voice_time = now
                    peak_rms = max(peak_rms, rms)
                    captured.append(mono)
                elif speech_started:
                    captured.append(mono)
                    if (now - last_voice_time) >= silence_seconds:
                        break
                else:
                    pre_roll.append(mono)
                    if len(pre_roll) > max_pre_roll:
                        pre_roll.pop(0)
    except AudioDeviceError:
        raise
    except Exception as exc:
        raise _classify_sd_error(exc) from exc
    finally:
        if on_level is not None:
            on_level(0.0)

    if cancel_event.is_set() or not captured or not speech_started:
        return None

    audio = np.concatenate(captured)
    if open_rate != sample_rate:
        audio = _resample_to_16k(audio, open_rate, sample_rate)
    duration = float(len(audio)) / float(sample_rate)
    if duration < 0.25:
        return None

    # Convert float32 [-1, 1] -> PCM16 bytes cleanly
    clipped = np.clip(audio, -1.0, 1.0)
    pcm16 = (clipped * 32767.0).astype(np.int16).tobytes()
    return RecordedUtterance(
        pcm16_bytes=pcm16,
        sample_rate=sample_rate,
        duration_seconds=round(duration, 2),
        peak_rms=round(peak_rms, 4),
    )


def sample_mic_level(
    *,
    cancel_event: threading.Event,
    device_index: int | None = None,
    sample_rate: int = 16000,
    on_level: Callable[[float], None],
    duration_seconds: float = 4.0,
) -> None:
    """Brief real-time mic meter check for Settings UI."""
    sd = _import_sounddevice()
    resolved_idx, dev = _resolve_input_device(device_index)
    end = time.monotonic() + duration_seconds
    try:
        open_rate = sample_rate
        try:
            stream = sd.InputStream(
                device=resolved_idx,
                samplerate=open_rate,
                channels=1,
                dtype="float32",
                blocksize=1024,
            )
        except Exception:
            open_rate = int(dev.default_samplerate) or 44100
            stream = sd.InputStream(
                device=resolved_idx,
                samplerate=open_rate,
                channels=1,
                dtype="float32",
                blocksize=1024,
            )
        with stream:
            while not cancel_event.is_set() and time.monotonic() < end:
                data, _overflow = stream.read(1024)
                rms = float(np.sqrt(np.mean(np.square(data)))) if len(data) else 0.0
                on_level(min(1.0, rms / 0.12))
    except Exception as exc:
        raise _classify_sd_error(exc) from exc
    finally:
        on_level(0.0)
