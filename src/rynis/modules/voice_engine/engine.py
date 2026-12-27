"""Decoupled Voice Engine orchestrator for RYNIS (no PySide6 imports).

Coordinates:
- Real Windows microphone input (`sounddevice` + energy VAD)
- Real-time Speech-to-Text (`en-IN` / `hi-IN` / `en-US` / Hinglish)
- Natural Text-to-Speech (Edge Neural online + Windows SAPI offline fallback)
- Voice Conversation Mode loop
- Mute / Unmute
- Instant Interrupt / Stop Speaking
- Configurable "Hey RYNIS" wake-word listener
- Safe error reporting & mic permission checks
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from rynis.core.models import CoreState, TTSProviderType, VoiceConfig, VoiceLanguage, VoiceMode, VoiceRole
from rynis.modules.voice_engine.audio_io import (
    AudioDeviceError,
    MicrophoneDevice,
    check_microphone_access,
    list_input_devices,
    record_utterance,
    sample_mic_level,
)
from rynis.modules.voice_engine.profiles import (
    get_preview_text,
    parse_voice_switch_command,
    resolve_voice,
)
from rynis.modules.voice_engine.speech_text import sanitize_for_speech
from rynis.modules.voice_engine.stt.google_stt import (
    SpeechRecognizer,
    STTError,
    TranscriptionResult,
    contains_devanagari,
)
from rynis.modules.voice_engine.tts.edge_tts_provider import EdgeTTSProvider
from rynis.modules.voice_engine.tts.player import AudioPlayerProtocol
from rynis.modules.voice_engine.tts.sapi_tts_provider import WindowsSAPITTSProvider
from rynis.modules.wake_word.detector import WakeMatch, WakeWordDetector

_logger = logging.getLogger(__name__)

_INTERRUPT_WORDS = frozenset({"stop", "stop speaking", "be quiet", "ruko", "chup", "shant"})
_MUTE_WORDS = frozenset({"mute", "mute mic", "mute microphone", "mic band karo"})
TEST_VOICE_PHRASE = "Hello, I am RYNIS. Your personal AI assistant is ready."


@dataclass
class VoiceCallbacks:
    """Thread-safe callback hooks invoked by background voice workers."""

    on_state: Callable[[CoreState, str], None] | None = None
    on_status: Callable[[str], None] | None = None
    on_level: Callable[[float], None] | None = None
    on_transcript: Callable[[TranscriptionResult, str], None] | None = None  # result, source
    on_speaking_changed: Callable[[bool], None] | None = None
    on_paused_changed: Callable[[bool], None] | None = None
    on_progress: Callable[[str, float], None] | None = None  # message_id, progress 0..1
    on_active_speaker: Callable[[str, str, str], None] | None = None  # gender, label, role
    on_voice_command: Callable[[str], None] | None = None  # "male" | "female" | "dual" | "swap"
    on_wake_word: Callable[[WakeMatch], None] | None = None
    on_error: Callable[[str, str], None] | None = None  # code, message


class VoiceEngine:
    """Complete GUI-independent Voice Engine orchestrator."""

    def __init__(
        self,
        config: VoiceConfig,
        player: AudioPlayerProtocol | None = None,
        callbacks: VoiceCallbacks | None = None,
    ) -> None:
        self._config = config.model_copy(deep=True)
        self._player = player
        self._callbacks = callbacks or VoiceCallbacks()
        self._stt = SpeechRecognizer()
        self._edge_tts = EdgeTTSProvider()
        self._sapi_tts = WindowsSAPITTSProvider()
        self._wake_detector = WakeWordDetector(
            phrases=self._config.wake_phrases,
            sensitivity=self._config.wake_sensitivity,
            cooldown_seconds=self._config.wake_cooldown_seconds,
        )

        self._lock = threading.RLock()
        self._speech_lock = threading.Lock()  # Strict serialization: never play 2 voices at once
        self._listen_cancel = threading.Event()
        self._speak_cancel = threading.Event()
        self._conv_stop = threading.Event()
        self._wake_stop = threading.Event()
        self._meter_cancel = threading.Event()
        self._playback_done = threading.Event()

        self._is_listening = False
        self._is_speaking = False
        self._is_paused = False
        self._mic_available = True
        self._last_spoken_id: str | None = None
        self._last_spoken_text: str = ""
        self._last_spoken_role: VoiceRole = VoiceRole.CONVERSATIONAL
        self._active_message_id: str = ""
        self._speaker_cooldown_until = 0.0
        self._external_ai_active = False
        self._active_temp_file: Path | None = None
        self._worker_thread: threading.Thread | None = None
        self._wake_thread: threading.Thread | None = None

    # ------------------------------------------------------------------
    # Configuration & Properties
    # ------------------------------------------------------------------
    def set_player(self, player: AudioPlayerProtocol) -> None:
        self._player = player

    def set_callbacks(self, callbacks: VoiceCallbacks) -> None:
        self._callbacks = callbacks

    def set_external_ai_active(self, active: bool) -> None:
        """When True, AI Brain handles spoken replies instead of offline echo."""
        self._external_ai_active = bool(active)

    def update_config(self, config: VoiceConfig) -> None:
        with self._lock:
            prev_wake = self._config.wake_word_enabled
            prev_muted = self._config.muted
            self._config = config.model_copy(deep=True)
            self._wake_detector.configure(
                phrases=self._config.wake_phrases,
                cooldown_seconds=self._config.wake_cooldown_seconds,
                sensitivity=self._config.wake_sensitivity,
            )
        if config.muted:
            self.stop_listening()
            self.stop_wake_word()
        elif not self._mic_available:
            self.stop_listening()
            self.stop_wake_word()
        elif config.wake_word_enabled and (not prev_wake or prev_muted) and not config.conversation_mode:
            self.start_wake_word()
        elif not config.wake_word_enabled and prev_wake:
            self.stop_wake_word()

    @property
    def mic_available(self) -> bool:
        return self._mic_available

    def set_mic_available(self, available: bool, label: str = "") -> None:
        """Enable or gracefully pause microphone-dependent features (hot-plug safe)."""
        with self._lock:
            changed = self._mic_available != bool(available)
            self._mic_available = bool(available)
        if not self._mic_available:
            self.stop_conversation_mode()
            self.stop_listening()
            self.stop_wake_word()
            self.stop_mic_meter()
            if changed:
                self._emit_status(
                    "Microphone not detected — speakers, TTS, memory & typed chat remain active."
                )
        elif changed:
            suffix = f" ({label})" if label else ""
            self._emit_status(f"Microphone connected{suffix} — voice input enabled.")
            if self._config.wake_word_enabled and not self._config.muted and not self.is_conversation_active:
                self.start_wake_word()

    @property
    def is_listening(self) -> bool:
        return self._is_listening

    @property
    def is_speaking(self) -> bool:
        return self._is_speaking

    @property
    def is_paused(self) -> bool:
        return self._is_paused

    @property
    def last_spoken_message_id(self) -> str | None:
        return self._last_spoken_id

    @property
    def is_muted(self) -> bool:
        return self._config.muted

    @property
    def is_conversation_active(self) -> bool:
        return not self._conv_stop.is_set() and (
            self._worker_thread is not None and self._worker_thread.is_alive()
        )

    @property
    def is_wake_active(self) -> bool:
        return not self._wake_stop.is_set() and (
            self._wake_thread is not None and self._wake_thread.is_alive()
        )

    # ------------------------------------------------------------------
    # Diagnostics
    # ------------------------------------------------------------------
    @staticmethod
    def list_microphones() -> list[MicrophoneDevice]:
        return list_input_devices()

    def check_microphone(self) -> tuple[bool, str]:
        return check_microphone_access(device_index=self._config.input_device_index)

    def start_mic_meter(self, duration_seconds: float = 4.0) -> None:
        self.stop_mic_meter()
        if self._is_listening or self.is_wake_active:
            self._emit_status("Mic busy with active listening — stop listening first.")
            return
        self._meter_cancel.clear()

        def _run() -> None:
            try:
                self._emit_status("Testing live microphone input level...")
                sample_mic_level(
                    cancel_event=self._meter_cancel,
                    device_index=self._config.input_device_index,
                    on_level=self._emit_level,
                    duration_seconds=duration_seconds,
                )
                self._emit_status("Microphone test complete.")
            except AudioDeviceError as exc:
                self._emit_error(exc.code, str(exc))

        threading.Thread(target=_run, daemon=True, name="rynis-mic-meter").start()

    def stop_mic_meter(self) -> None:
        self._meter_cancel.set()

    # ------------------------------------------------------------------
    # Core Actions: Listen Once / Conversation Mode / Wake Word
    # ------------------------------------------------------------------
    def listen_once(self) -> None:
        """Capture one spoken phrase, transcribe it, and optionally confirm via TTS."""
        if not self._mic_available:
            self._is_listening = False
            self._emit_status("Microphone not detected — connect a mic or type your message.")
            return
        if self._config.muted:
            self._emit_error("muted", "Microphone is muted. Unmute before listening.")
            return
        if self._is_listening:
            self.stop_listening()
            return
        self.stop_mic_meter()
        self.stop_speaking()
        self.stop_wake_word()
        self._listen_cancel.clear()
        self._conv_stop.set()

        def _run() -> None:
            self._capture_and_process(source="push_to_talk", auto_confirm=self._config.speak_confirmations)
            if self._config.wake_word_enabled and not self._config.muted:
                self.start_wake_word()

        self._worker_thread = threading.Thread(target=_run, daemon=True, name="rynis-listen-once")
        self._worker_thread.start()

    def start_conversation_mode(self) -> None:
        """Start continuous hands-free Listen -> Transcribe -> Confirm loop."""
        if not self._mic_available:
            self._emit_status("Microphone not detected — voice conversation mode paused.")
            return
        if self._config.muted:
            self._emit_error("muted", "Microphone is muted. Unmute to start Voice Conversation Mode.")
            return
        if self.is_conversation_active:
            return
        self.stop_mic_meter()
        self.stop_wake_word()
        self._listen_cancel.clear()
        self._conv_stop.clear()

        def _loop() -> None:
            self._emit_status("Voice Conversation Mode active — speak anytime.")
            while not self._conv_stop.is_set() and not self._config.muted:
                self._listen_cancel.clear()
                self._capture_and_process(
                    source="conversation",
                    auto_confirm=self._config.speak_confirmations,
                    wait_seconds=12.0,
                )
                if self._conv_stop.is_set():
                    break
                # Brief pause so TTS speaker audio doesn't re-trigger mic
                time.sleep(0.25)
            self._emit_state(CoreState.IDLE, "conversation stopped")
            self._emit_status("Voice Conversation Mode stopped.")
            if self._config.wake_word_enabled and not self._config.muted:
                self.start_wake_word()

        self._worker_thread = threading.Thread(target=_loop, daemon=True, name="rynis-conv-loop")
        self._worker_thread.start()

    def stop_conversation_mode(self) -> None:
        self._conv_stop.set()
        self.stop_listening()

    def stop_listening(self) -> None:
        self._listen_cancel.set()
        self._is_listening = False
        self._emit_level(0.0)

    def start_wake_word(self) -> None:
        """Start background keyword-spotting listener for 'Hey RYNIS'."""
        if not self._mic_available:
            self._emit_status("Microphone not detected — wake word paused until a mic is connected.")
            return
        if self._config.muted or not self._config.wake_word_enabled:
            return
        if self.is_wake_active or self._is_listening or self.is_conversation_active:
            return
        self._wake_stop.clear()

        def _wake_loop() -> None:
            self._emit_status("Wake Word active (local VAD) — say 'Hey RYNIS'...")
            while not self._wake_stop.is_set() and not self._config.muted and self._config.wake_word_enabled:
                # Prevent speaker -> microphone feedback loop during and just after TTS
                if self._is_speaking or time.monotonic() < self._speaker_cooldown_until:
                    time.sleep(0.25)
                    continue
                try:
                    utterance = record_utterance(
                        cancel_event=self._wake_stop,
                        device_index=self._config.input_device_index,
                        vad_threshold=self._config.vad_threshold,
                        silence_seconds=0.80,
                        max_wait_speech_seconds=5.0,
                        max_utterance_seconds=5.5,
                        on_level=self._emit_level,
                    )
                except AudioDeviceError as exc:
                    if exc.code == "no_device":
                        self._mic_available = False
                        self._emit_status(
                            "Microphone not detected — wake word paused until a mic is connected."
                        )
                    else:
                        self._emit_error(exc.code, str(exc))
                    self._wake_stop.set()
                    break
                if utterance is None or self._wake_stop.is_set():
                    time.sleep(0.30)  # Low-CPU idle pacing when room is quiet
                    continue
                if self._is_speaking or time.monotonic() < self._speaker_cooldown_until:
                    continue
                try:
                    res = self._stt.transcribe(
                        utterance.pcm16_bytes,
                        utterance.sample_rate,
                        language=self._config.language,
                        provider=self._config.stt_provider,
                    )
                except STTError as exc:
                    self._emit_status(f"Wake check skipped: {exc}")
                    time.sleep(2.0)
                    continue
                if res is None:
                    continue
                match = self._wake_detector.detect(res.text)
                if match is not None:
                    self._emit_status(f"Wake word detected: '{match.matched_phrase}'")
                    if self._callbacks.on_wake_word is not None:
                        self._callbacks.on_wake_word(match)
                    if match.trailing_text:
                        cleaned = TranscriptionResult(
                            text=match.trailing_text,
                            language=res.language,
                            provider=res.provider,
                            latency_ms=res.latency_ms,
                            is_online=res.is_online,
                        )
                        self._handle_transcript(cleaned, source="wake_word", auto_confirm=self._config.speak_confirmations)
                    else:
                        self.speak_async(self._wake_ack_text())
                        time.sleep(0.8)  # Let short ack finish before reopening mic
                        self._capture_and_process(
                            source="wake_word",
                            auto_confirm=self._config.speak_confirmations,
                            wait_seconds=7.0,
                        )

        self._wake_thread = threading.Thread(target=_wake_loop, daemon=True, name="rynis-wake-word")
        self._wake_thread.start()

    def stop_wake_word(self) -> None:
        self._wake_stop.set()

    # ------------------------------------------------------------------
    # Speech Output (TTS), Multi-Voice Sequencing & Instant Interrupt
    # ------------------------------------------------------------------
    def speak_async(
        self,
        text: str,
        force_provider: TTSProviderType | None = None,
        role: VoiceRole = VoiceRole.CONVERSATIONAL,
        force_gender: str | None = None,
        message_id: str | None = None,
        allow_repeat: bool = False,
    ) -> bool:
        """Speak text aloud after stopping any previous speech.

        Applies duplicate-speech guard when `message_id` matches the last
        spoken message unless `allow_repeat=True` (used by manual Replay).
        Returns True if speech started, False if skipped/empty.
        """
        if message_id and not allow_repeat and message_id == self._last_spoken_id:
            _logger.debug("Skipped duplicate TTS for message_id=%s", message_id)
            return False

        spoken_text = sanitize_for_speech(
            text,
            skip_code_blocks=self._config.skip_code_in_speech,
            strip_formatting=True,
        )
        if not spoken_text:
            return False

        self.stop_speaking()
        self._last_spoken_id = message_id
        self._last_spoken_text = text
        self._last_spoken_role = role
        self._active_message_id = message_id or ""
        self._is_paused = False
        self._emit_paused(False)
        self._speak_cancel.clear()
        threading.Thread(
            target=self._speak_blocking,
            args=(spoken_text, force_provider, role, force_gender),
            kwargs={"message_id": message_id or ""},
            daemon=True,
            name="rynis-tts",
        ).start()
        return True

    def pause_speaking(self) -> None:
        if self._is_speaking and not self._is_paused and self._player is not None:
            self._player.pause()
            self._is_paused = True
            self._emit_paused(True)
            self._emit_status("Speech paused.")

    def resume_speaking(self) -> None:
        if self._is_speaking and self._is_paused and self._player is not None:
            self._player.resume()
            self._is_paused = False
            self._emit_paused(False)
            self._emit_status("Speech resumed.")

    def toggle_pause_resume(self) -> None:
        if self._is_paused:
            self.resume_speaking()
        else:
            self.pause_speaking()

    def replay_last(self) -> bool:
        if not self._last_spoken_text:
            return False
        return self.speak_async(
            self._last_spoken_text,
            role=self._last_spoken_role,
            message_id=self._last_spoken_id,
            allow_repeat=True,
        )

    def speak_sequence(
        self,
        segments: list[tuple[str, VoiceRole, str | None]],
        force_provider: TTSProviderType | None = None,
    ) -> None:
        """Speak multiple segments strictly sequentially (never overlapping)."""
        valid = [(t.strip(), r, g) for (t, r, g) in segments if t.strip()]
        if not valid:
            return
        self.stop_speaking()
        self._speak_cancel.clear()

        def _run_seq() -> None:
            for idx, (seg_text, seg_role, seg_gender) in enumerate(valid):
                if self._speak_cancel.is_set():
                    break
                self._speak_blocking(
                    seg_text,
                    force_provider=force_provider,
                    role=seg_role,
                    force_gender=seg_gender,
                    keep_active_state=(idx < len(valid) - 1),
                )
                if self._speak_cancel.is_set():
                    break
                if idx < len(valid) - 1:
                    time.sleep(0.22)  # Clean conversational turn pause

        threading.Thread(target=_run_seq, daemon=True, name="rynis-tts-seq").start()

    def preview_voice(
        self,
        gender: str,
        force_provider: TTSProviderType | None = None,
    ) -> None:
        """Preview the configured Male or Female voice profile with real audio."""
        text = get_preview_text(gender, self._config.language)
        role = VoiceRole.SYSTEM if gender == "male" else VoiceRole.CONVERSATIONAL
        self.speak_async(text, force_provider=force_provider, role=role, force_gender=gender)

    def preview_dual_mode(self, force_provider: TTSProviderType | None = None) -> None:
        """Demonstrate Dual Voice Mode sequentially: system voice -> conversational voice."""
        sys_gender = "male" if self._config.dual_system_gender == "male" else "female"
        conv_gender = "female" if self._config.dual_conversational_gender == "female" else "male"
        seg1 = get_preview_text(sys_gender, self._config.language, role=VoiceRole.SYSTEM)
        seg2 = get_preview_text(conv_gender, self._config.language, role=VoiceRole.CONVERSATIONAL)
        self.speak_sequence(
            [
                (seg1, VoiceRole.SYSTEM, sys_gender),
                (seg2, VoiceRole.CONVERSATIONAL, conv_gender),
            ],
            force_provider=force_provider,
        )

    def stop_speaking(self) -> None:
        self._speak_cancel.set()
        self._playback_done.set()
        if self._player is not None:
            try:
                self._player.stop()
            except Exception:
                pass
        self._sapi_tts.stop()
        if self._active_temp_file is not None:
            self._edge_tts.cleanup_file(self._active_temp_file)
            self._active_temp_file = None
        if self._is_speaking:
            self._is_speaking = False
            self._is_paused = False
            self._emit_paused(False)
            self._emit_speaking(False)
            self._emit_progress(self._active_message_id, 0.0)
            self._emit_active_speaker("", "", "")
            self._emit_state(CoreState.IDLE, "speech interrupted")
            self._emit_status("Speech stopped.")

    def _speak_blocking(
        self,
        text: str,
        force_provider: TTSProviderType | None = None,
        role: VoiceRole = VoiceRole.CONVERSATIONAL,
        force_gender: str | None = None,
        keep_active_state: bool = False,
        message_id: str = "",
    ) -> None:
        with self._speech_lock:
            if self._speak_cancel.is_set():
                return
            provider = force_provider or self._config.tts_provider
            resolved = resolve_voice(
                self._config,
                role=role,
                text=text,
                force_gender=force_gender,
            )
            self._is_speaking = True
            self._emit_speaking(True)
            self._emit_active_speaker(resolved.gender, resolved.label, role.value)
            self._emit_state(CoreState.SPEAKING, f"speaking ({resolved.label})")
            temp_file: Path | None = None
            try:
                if provider == TTSProviderType.EDGE_NEURAL and self._player is not None:
                    try:
                        self._emit_status(f"Synthesizing {resolved.label}...")
                        temp_file = self._edge_tts.synthesize_to_file(
                            text=text,
                            voice=resolved.neural_voice_id,
                            rate=self._config.speech_speed,
                            pitch=self._config.speech_pitch,
                            volume=self._config.speech_volume,
                            gender=resolved.gender,
                            cancel_event=self._speak_cancel,
                        )
                        if self._speak_cancel.is_set():
                            return
                        self._active_temp_file = temp_file
                        self._playback_done.clear()
                        playback_err: list[str] = []

                        self._emit_status(f"Speaking [{resolved.label}] ({role.value})...")
                        self._player.play_file(
                            temp_file,
                            on_finished=lambda: self._playback_done.set(),
                            on_error=lambda err: (playback_err.append(err), self._playback_done.set()),
                            on_progress=lambda prog, mid=message_id: self._emit_progress(mid, prog),
                        )
                        max_wait = time.monotonic() + 180.0
                        while (
                            not self._playback_done.is_set()
                            and not self._speak_cancel.is_set()
                            and time.monotonic() < max_wait
                        ):
                            # Don't time out while user intentionally paused playback
                            if self._is_paused:
                                max_wait += 0.08
                            self._playback_done.wait(0.08)

                        if playback_err and not self._speak_cancel.is_set():
                            raise RuntimeError(playback_err[0])
                        if not self._playback_done.is_set() and not self._speak_cancel.is_set():
                            raise RuntimeError("Audio playback timed out before finishing.")
                        return
                    except Exception as exc:
                        if self._speak_cancel.is_set():
                            return
                        _logger.warning("Edge TTS failed, falling back to offline Windows SAPI: %s", exc)
                        self._emit_status("Online neural TTS unavailable — falling back to offline Windows SAPI.")

                if not self._speak_cancel.is_set():
                    self._emit_status(f"Speaking offline [{resolved.sapi_voice_name}]...")
                    self._sapi_tts.speak_blocking(
                        text,
                        cancel_event=self._speak_cancel,
                        voice_name=resolved.sapi_voice_name,
                        speed_percent=self._config.speech_speed,
                        volume_percent=self._config.speech_volume,
                    )
            except Exception as exc:
                if not self._speak_cancel.is_set():
                    self._emit_error("tts", f"Speech output failed: {exc}")
            finally:
                if temp_file is not None:
                    if self._active_temp_file == temp_file:
                        self._active_temp_file = None
                    self._edge_tts.cleanup_file(temp_file)
                if not keep_active_state:
                    self._is_speaking = False
                    self._is_paused = False
                    self._speaker_cooldown_until = time.monotonic() + 0.65
                    self._emit_paused(False)
                    self._emit_speaking(False)
                    self._emit_progress(message_id, 0.0)
                    self._emit_active_speaker("", "", "")
                    if not self._speak_cancel.is_set() and not self._is_listening:
                        self._emit_state(CoreState.IDLE, "speech complete")
                        self._emit_status("Voice Engine ready.")

    # ------------------------------------------------------------------
    # Internal Capture & Processing
    # ------------------------------------------------------------------
    def _capture_and_process(
        self,
        *,
        source: str,
        auto_confirm: bool,
        wait_seconds: float = 9.0,
    ) -> None:
        self._is_listening = True
        self._emit_state(CoreState.LISTENING, f"listening ({source})")
        self._emit_status("Listening on microphone... speak now.")
        try:
            utterance = record_utterance(
                cancel_event=self._listen_cancel,
                device_index=self._config.input_device_index,
                vad_threshold=self._config.vad_threshold,
                silence_seconds=self._config.silence_seconds,
                max_wait_speech_seconds=wait_seconds,
                on_level=self._emit_level,
                on_speech_start=lambda: self._emit_status("Voice detected — recording phrase..."),
            )
        except AudioDeviceError as exc:
            self._is_listening = False
            self._emit_state(CoreState.ERROR, exc.code)
            self._emit_error(exc.code, str(exc))
            self._conv_stop.set()
            return
        finally:
            self._is_listening = False
            self._emit_level(0.0)

        if self._listen_cancel.is_set():
            self._emit_state(CoreState.IDLE, "listening cancelled")
            return
        if utterance is None:
            self._emit_state(CoreState.IDLE, "no speech detected")
            self._emit_status("No speech detected — tap Listen to try again.")
            return

        self._emit_state(CoreState.THINKING, "transcribing speech")
        self._emit_status(f"Transcribing {utterance.duration_seconds:.1f}s audio...")
        try:
            result = self._stt.transcribe(
                utterance.pcm16_bytes,
                utterance.sample_rate,
                language=self._config.language,
                provider=self._config.stt_provider,
            )
        except STTError as exc:
            self._emit_state(CoreState.ERROR, "stt error")
            self._emit_error("stt", str(exc))
            return

        if result is None:
            self._emit_state(CoreState.IDLE, "speech unclear")
            self._emit_status("Could not understand audio — please try speaking clearly.")
            return

        self._handle_transcript(result, source=source, auto_confirm=auto_confirm)

    def _handle_transcript(self, result: TranscriptionResult, *, source: str, auto_confirm: bool) -> None:
        low = result.text.strip().lower()
        if self._callbacks.on_transcript is not None:
            self._callbacks.on_transcript(result, source)

        # Real built-in voice-engine self controls (no LLM needed)
        if low in _INTERRUPT_WORDS:
            self.stop_speaking()
            self._conv_stop.set()
            self._emit_state(CoreState.IDLE, "voice stop command")
            self._emit_status("Stopped via voice command.")
            return
        if low in _MUTE_WORDS:
            self._conv_stop.set()
            self._emit_status("Mute command heard — toggling mute.")
            return

        # Real spoken voice-switching commands (English / Hinglish / Hindi)
        switch_cmd = parse_voice_switch_command(result.text)
        if switch_cmd is not None:
            if self._callbacks.on_voice_command is not None:
                self._callbacks.on_voice_command(switch_cmd)
            self._speak_cancel.clear()
            if switch_cmd == "male":
                self._speak_blocking(
                    "Switched to male voice profile."
                    if self._config.language != VoiceLanguage.HINDI
                    else "पुरुष आवाज चालू हो गई है।",
                    role=VoiceRole.COMMAND,
                    force_gender="male",
                )
            elif switch_cmd == "female":
                self._speak_blocking(
                    "Switched to female voice profile."
                    if self._config.language != VoiceLanguage.HINDI
                    else "महिला आवाज चालू हो गई है।",
                    role=VoiceRole.COMMAND,
                    force_gender="female",
                )
            elif switch_cmd == "dual":
                seg1 = (
                    "Dual voice mode active. I will handle system status and alerts."
                    if self._config.language != VoiceLanguage.HINDI
                    else "ड्यूल वॉइस मोड चालू है। मैं सिस्टम अलर्ट संभालूँगा।"
                )
                seg2 = (
                    "And I will handle conversations and greetings."
                    if self._config.language != VoiceLanguage.HINDI
                    else "और मैं बातचीत और सहायता संभालूँगी।"
                )
                self._speak_blocking(seg1, role=VoiceRole.SYSTEM, keep_active_state=True)
                time.sleep(0.2)
                self._speak_blocking(seg2, role=VoiceRole.CONVERSATIONAL)
            else:
                self._speak_blocking("Dual voice roles swapped.", role=VoiceRole.SYSTEM)
            return

        if self._external_ai_active:
            self._emit_status(f"Heard ({result.language}) — sending to AI Brain...")
            return

        if auto_confirm:
            reply = self._build_honest_confirmation(result)
            self._speak_cancel.clear()
            self._speak_blocking(reply, role=VoiceRole.CONVERSATIONAL)
        else:
            self._emit_state(CoreState.IDLE, "transcript logged")
            self._emit_status(f"Heard ({result.language}, {result.latency_ms} ms).")

    def _build_honest_confirmation(self, result: TranscriptionResult) -> str:
        """Honest spoken acknowledgment — NEVER pretends to be an LLM reply."""
        lang = self._config.language
        if lang == VoiceLanguage.HINDI or contains_devanagari(result.text):
            return f"मैंने सुना: {result.text}. एआई ब्रेन अभी कनेक्टेड नहीं है, मैसेज सेव कर दिया गया है।"
        if lang == VoiceLanguage.HINGLISH:
            return f"Maine suna: {result.text}. AI Brain abhi connected nahi hai, message session mein save kar diya hai."
        return f"I heard: {result.text}. The AI Brain is not connected yet, so I saved your message."

    def _wake_ack_text(self) -> str:
        if self._config.language == VoiceLanguage.HINDI:
            return "जी, बोलिए।"
        if self._config.language == VoiceLanguage.HINGLISH:
            return "Ji, boliye."
        return "Yes, I'm listening."

    def shutdown(self) -> None:
        self._conv_stop.set()
        self._wake_stop.set()
        self._meter_cancel.set()
        self.stop_listening()
        self.stop_speaking()

    # ------------------------------------------------------------------
    # Safe Callback Emitters
    # ------------------------------------------------------------------
    def _emit_state(self, state: CoreState, reason: str) -> None:
        if self._callbacks.on_state is not None:
            self._callbacks.on_state(state, reason)

    def _emit_status(self, text: str) -> None:
        if self._callbacks.on_status is not None:
            self._callbacks.on_status(text)

    def _emit_level(self, level: float) -> None:
        if self._callbacks.on_level is not None:
            self._callbacks.on_level(level)

    def _emit_speaking(self, speaking: bool) -> None:
        if self._callbacks.on_speaking_changed is not None:
            self._callbacks.on_speaking_changed(speaking)

    def _emit_paused(self, paused: bool) -> None:
        if self._callbacks.on_paused_changed is not None:
            self._callbacks.on_paused_changed(paused)

    def _emit_progress(self, message_id: str, progress: float) -> None:
        if self._callbacks.on_progress is not None:
            self._callbacks.on_progress(message_id, progress)

    def _emit_active_speaker(self, gender: str, label: str, role: str) -> None:
        if self._callbacks.on_active_speaker is not None:
            self._callbacks.on_active_speaker(gender, label, role)

    def _emit_error(self, code: str, message: str) -> None:
        _logger.warning("VoiceEngine error [%s]: %s", code, message)
        if self._callbacks.on_error is not None:
            self._callbacks.on_error(code, message)
