"""Multi-voice profile registry, Windows SAPI discovery, Dual routing & spoken commands.

Pure Python (zero PySide6 imports). Works offline for voice discovery via
Windows Registry (`winreg`).
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass

from rynis.core.models import VoiceConfig, VoiceLanguage, VoiceMode, VoiceRole
from rynis.modules.voice_engine.stt.google_stt import contains_devanagari


@dataclass(frozen=True)
class VoiceProfile:
    """Curated neural TTS voice profile."""

    voice_id: str
    short_name: str
    display_label: str
    gender: str  # "male" | "female"
    locale: str  # "en-IN" | "hi-IN" | "en-US" | "en-GB"
    is_online: bool = True


@dataclass(frozen=True)
class InstalledSAPIVoice:
    """Real Windows SAPI voice detected from the system registry."""

    name: str
    gender: str  # "male" | "female" | "unknown"
    language_id: str


@dataclass(frozen=True)
class ResolvedVoice:
    """Concrete voice chosen for a specific utterance and role."""

    gender: str  # "male" | "female"
    neural_voice_id: str
    sapi_voice_name: str
    label: str
    role: VoiceRole


MALE_PROFILES: tuple[VoiceProfile, ...] = (
    VoiceProfile("en-IN-PrabhatNeural", "Prabhat", "Prabhat — Hinglish / English (IN, Male)", "male", "en-IN"),
    VoiceProfile("hi-IN-MadhurNeural", "Madhur", "Madhur — Hindi (IN, Male)", "male", "hi-IN"),
    VoiceProfile("en-US-GuyNeural", "Guy", "Guy — English (US, Male)", "male", "en-US"),
    VoiceProfile("en-GB-RyanNeural", "Ryan", "Ryan — English (UK, Male)", "male", "en-GB"),
)

FEMALE_PROFILES: tuple[VoiceProfile, ...] = (
    VoiceProfile("en-IN-NeerjaNeural", "Neerja", "Neerja — Hinglish / English (IN, Female)", "female", "en-IN"),
    VoiceProfile("hi-IN-SwaraNeural", "Swara", "Swara — Hindi (IN, Female)", "female", "hi-IN"),
    VoiceProfile("en-US-AriaNeural", "Aria", "Aria — English (US, Female)", "female", "en-US"),
    VoiceProfile("en-GB-SoniaNeural", "Sonia", "Sonia — English (UK, Female)", "female", "en-GB"),
)

ALL_PROFILES: tuple[VoiceProfile, ...] = MALE_PROFILES + FEMALE_PROFILES
PROFILE_BY_ID: dict[str, VoiceProfile] = {p.voice_id: p for p in ALL_PROFILES}


def detect_windows_sapi_voices() -> list[InstalledSAPIVoice]:
    """Read actually installed Windows SAPI5 voices directly via winreg."""
    if os.name != "nt":
        return []
    voices: list[InstalledSAPIVoice] = []
    try:
        import winreg

        base_keys = (
            r"SOFTWARE\Microsoft\Speech\Voices\Tokens",
            r"SOFTWARE\Microsoft\Speech_OneCore\Voices\Tokens",
        )
        seen: set[str] = set()
        for subkey_path in base_keys:
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, subkey_path) as key:
                    count = winreg.QueryInfoKey(key)[0]
                    for idx in range(count):
                        token_name = winreg.EnumKey(key, idx)
                        try:
                            with winreg.OpenKey(key, token_name) as tok:
                                try:
                                    display_name, _ = winreg.QueryValueEx(tok, "")
                                except OSError:
                                    display_name = token_name
                                name_str = str(display_name).strip()
                                if not name_str or name_str in seen:
                                    continue
                                seen.add(name_str)

                                gender = "unknown"
                                lang_id = ""
                                try:
                                    with winreg.OpenKey(tok, "Attributes") as attrs:
                                        try:
                                            g_val, _ = winreg.QueryValueEx(attrs, "Gender")
                                            gender = str(g_val).strip().lower()
                                        except OSError:
                                            pass
                                        try:
                                            l_val, _ = winreg.QueryValueEx(attrs, "Language")
                                            lang_id = str(l_val).strip()
                                        except OSError:
                                            pass
                                except OSError:
                                    pass

                                voices.append(
                                    InstalledSAPIVoice(
                                        name=name_str,
                                        gender=gender if gender in ("male", "female") else "unknown",
                                        language_id=lang_id,
                                    )
                                )
                        except OSError:
                            continue
            except OSError:
                continue
    except Exception:
        return []
    return voices


def format_edge_rate(speed_percent: int) -> str:
    clamped = max(-50, min(50, int(speed_percent)))
    return f"{clamped:+d}%"


def format_edge_pitch(pitch_hz: int) -> str:
    clamped = max(-20, min(20, int(pitch_hz)))
    return f"{clamped:+d}Hz"


def format_edge_volume(volume_percent: int) -> str:
    # Edge TTS volume uses relative % delta from 100% (e.g. 95 -> -5%, 100 -> +0%)
    clamped = max(0, min(100, int(volume_percent)))
    return f"{clamped - 100:+d}%"


def speed_percent_to_sapi_rate(speed_percent: int) -> int:
    # Map -50..+50% cleanly to SAPI Rate -5..+5
    return max(-10, min(10, int(round(speed_percent / 10.0))))


def resolve_gender_for_role(config: VoiceConfig, role: VoiceRole) -> str:
    """Choose Male or Female gender intelligently for the active VoiceMode & role."""
    if config.voice_mode == VoiceMode.MALE:
        return "male"
    if config.voice_mode == VoiceMode.FEMALE:
        return "female"
    # DUAL mode: distinct voice per semantic response role
    if role == VoiceRole.SYSTEM:
        return "male" if config.dual_system_gender == "male" else "female"
    return "female" if config.dual_conversational_gender == "female" else "male"


def resolve_voice(
    config: VoiceConfig,
    role: VoiceRole = VoiceRole.CONVERSATIONAL,
    text: str = "",
    force_gender: str | None = None,
) -> ResolvedVoice:
    """Resolve concrete neural + SAPI voice IDs honoring Devanagari auto-switch."""
    gender = force_gender if force_gender in ("male", "female") else resolve_gender_for_role(config, role)
    neural_id = config.male_voice if gender == "male" else config.female_voice

    if contains_devanagari(text) and not neural_id.startswith("hi-IN-"):
        neural_id = "hi-IN-MadhurNeural" if gender == "male" else "hi-IN-SwaraNeural"

    sapi_name = config.sapi_male_voice if gender == "male" else config.sapi_female_voice
    profile = PROFILE_BY_ID.get(neural_id)
    short = profile.short_name if profile else neural_id
    label = f"{gender.upper()} • {short}"
    return ResolvedVoice(
        gender=gender,
        neural_voice_id=neural_id,
        sapi_voice_name=sapi_name,
        label=label,
        role=role,
    )


def get_preview_text(gender: str, language: VoiceLanguage, role: VoiceRole | None = None) -> str:
    """Honest voice preview text matching the selected language & profile."""
    if language == VoiceLanguage.HINDI:
        if gender == "male":
            return "नमस्ते! मैं रायनिस की पुरुष आवाज हूँ। सिस्टम अलर्ट और तकनीकी जानकारी के लिए तैयार हूँ।"
        return "नमस्ते! मैं रायनिस की महिला आवाज हूँ। आपकी सहायता के लिए तैयार हूँ।"
    if language == VoiceLanguage.HINGLISH:
        if gender == "male":
            return "Namaste! Main RYNIS ki male voice hoon. System status aur technical updates ke liye ready hoon."
        return "Namaste! Main RYNIS ki female voice hoon. Aapki conversation aur help ke liye ready hoon."
    if gender == "male":
        if role == VoiceRole.SYSTEM:
            return "Hello, I am RYNIS system voice. Handling diagnostics, alerts, and technical updates."
        return "Hello, I am RYNIS using the male voice profile. Your personal AI assistant is ready."
    if role == VoiceRole.CONVERSATIONAL:
        return "Hello, I am RYNIS conversational voice. Handling greetings, assistance, and dialogue."
    return "Hello, I am RYNIS using the female voice profile. Your personal AI assistant is ready."


def parse_voice_switch_command(transcript: str) -> str | None:
    """Parse English, Hinglish, or Hindi spoken commands to switch voices.

    Returns: "male" | "female" | "dual" | "swap" | None
    """
    low = re.sub(r"[,.!?;:'\"]+", " ", transcript.lower()).strip()
    low = re.sub(r"\s+", " ", low)
    if not low:
        return None

    swap_phrases = (
        "swap voices",
        "swap voice",
        "reverse dual voices",
        "switch dual roles",
        "aawaz badlo",
        "aawaz swap karo",
    )
    if any(p in low for p in swap_phrases):
        return "swap"

    dual_phrases = (
        "both voices",
        "both voice",
        "dual voice",
        "dual mode",
        "two voices",
        "use both",
        "dono aawaz",
        "dono voice",
        "दोनों आवाज",
    )
    if any(p in low for p in dual_phrases):
        return "dual"

    female_phrases = (
        "female voice",
        "woman voice",
        "girl voice",
        "lady voice",
        "switch to female",
        "use female",
        "ladki ki aawaz",
        "mahila aawaz",
        "महिला आवाज",
    )
    if any(p in low for p in female_phrases):
        return "female"

    male_phrases = (
        "male voice",
        "man voice",
        "boy voice",
        "switch to male",
        "use male",
        "ladke ki aawaz",
        "purush aawaz",
        "पुरुष आवाज",
        "mail voice",  # common STT transcription for "male voice"
    )
    if any(p in low for p in male_phrases):
        return "male"

    return None
