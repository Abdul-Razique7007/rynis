"""Module 3: Voice Engine & Multi-Voice Studio (decoupled from PySide6)."""

from rynis.modules.voice_engine.audio_io import (
    AudioDeviceError,
    MicrophoneDevice,
    check_microphone_access,
    list_input_devices,
)
from rynis.modules.voice_engine.engine import TEST_VOICE_PHRASE, VoiceCallbacks, VoiceEngine
from rynis.modules.voice_engine.profiles import (
    ALL_PROFILES,
    FEMALE_PROFILES,
    MALE_PROFILES,
    InstalledSAPIVoice,
    VoiceProfile,
    detect_windows_sapi_voices,
    parse_voice_switch_command,
    resolve_voice,
)
from rynis.modules.voice_engine.speech_text import (
    active_sentence_index,
    sanitize_for_speech,
    split_into_sentences,
)
from rynis.modules.voice_engine.stt.google_stt import TranscriptionResult
from rynis.modules.voice_engine.tts.edge_tts_provider import CURATED_VOICES

__all__ = [
    "ALL_PROFILES",
    "AudioDeviceError",
    "CURATED_VOICES",
    "FEMALE_PROFILES",
    "InstalledSAPIVoice",
    "MALE_PROFILES",
    "MicrophoneDevice",
    "TEST_VOICE_PHRASE",
    "TranscriptionResult",
    "VoiceCallbacks",
    "VoiceEngine",
    "VoiceProfile",
    "active_sentence_index",
    "check_microphone_access",
    "detect_windows_sapi_voices",
    "list_input_devices",
    "parse_voice_switch_command",
    "resolve_voice",
    "sanitize_for_speech",
    "split_into_sentences",
]
