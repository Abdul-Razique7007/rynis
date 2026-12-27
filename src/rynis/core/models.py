"""Typed domain models shared between RYNIS core and all modules.

Strictly independent of PySide6 so any interface or future CLI/service
shares the exact same data contracts.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any
import uuid

from pydantic import BaseModel, Field, field_validator


class CoreState(str, Enum):
    """Distinct operational visual states for the RYNIS AI core."""

    IDLE = "idle"
    LISTENING = "listening"
    THINKING = "thinking"
    SPEAKING = "speaking"
    EXECUTING = "executing"
    ERROR = "error"


class InterfaceMode(str, Enum):
    """Four switchable desktop visual modes sharing one backend."""

    NEURAL = "neural"
    ORB = "orb"
    COMMAND = "command"
    MINIMAL = "minimal"


class BackgroundStyle(str, Enum):
    """Curated dark ambient background styles."""

    OBSIDIAN = "obsidian"
    MIDNIGHT_NAVY = "midnight_navy"
    NEBULA_DUSK = "nebula_dusk"
    CARBON_VOID = "carbon_void"


class AnimationIntensity(str, Enum):
    """Animation cadence / motion budget."""

    OFF = "off"
    SUBTLE = "subtle"
    BALANCED = "balanced"
    CINEMATIC = "cinematic"

    @property
    def fps(self) -> int:
        return {
            AnimationIntensity.OFF: 0,
            AnimationIntensity.SUBTLE: 15,
            AnimationIntensity.BALANCED: 30,
            AnimationIntensity.CINEMATIC: 60,
        }[self]


class AppearanceConfig(BaseModel):
    """User-customizable appearance settings persisted to settings.yaml."""

    mode: InterfaceMode = InterfaceMode.NEURAL
    accent_color: str = "#22E6F5"
    secondary_accent: str = "#8B5CF6"
    background_style: BackgroundStyle = BackgroundStyle.MIDNIGHT_NAVY
    animation_intensity: AnimationIntensity = AnimationIntensity.CINEMATIC
    glass_opacity: float = Field(default=0.72, ge=0.35, le=0.95)
    show_grid_overlay: bool = True
    window_width: int = Field(default=1360, ge=500, le=7680)
    window_height: int = Field(default=840, ge=540, le=4320)
    window_maximized: bool = False

    @field_validator("accent_color", "secondary_accent")
    @classmethod
    def validate_hex_color(cls, value: str) -> str:
        text = value.strip()
        if not text.startswith("#") or len(text) not in (4, 7):
            raise ValueError(f"Invalid hex color: {value!r}")
        int(text[1:], 16)
        if len(text) == 4:
            text = "#" + "".join(ch * 2 for ch in text[1:])
        return text.upper()


class AppMetaConfig(BaseModel):
    """Application metadata and non-secret runtime defaults."""

    name: str = "RYNIS"
    environment: str = "development"
    portable_data_dir: str = "./data"
    theme: str = "dark"
    start_minimized_to_tray: bool = False


class LoggingConfig(BaseModel):
    """Rotating log settings."""

    level: str = "INFO"
    max_bytes: int = 5_242_880
    backup_count: int = 3
    redact_secrets: bool = True


class ModuleEntryConfig(BaseModel):
    """Per-module enablement flag."""

    enabled: bool = False
    provider: str | None = None


class VoiceLanguage(str, Enum):
    """Supported speech recognition / response language profiles."""

    HINGLISH = "hinglish"
    HINDI = "hi-IN"
    ENGLISH_IN = "en-IN"
    ENGLISH_US = "en-US"


class STTProviderType(str, Enum):
    """Speech-to-text provider backend."""

    GOOGLE_WEB = "google_web"
    WHISPER_LOCAL = "whisper_local"


class TTSProviderType(str, Enum):
    """Text-to-speech provider backend."""

    EDGE_NEURAL = "edge_neural"
    WINDOWS_SAPI = "windows_sapi"


class VoiceMode(str, Enum):
    """Selectable voice output mode in Voice Studio."""

    MALE = "male"
    FEMALE = "female"
    DUAL = "dual"


class VoiceRole(str, Enum):
    """Semantic speech role used for intelligent routing in Dual Voice Mode."""

    CONVERSATIONAL = "conversational"
    SYSTEM = "system"
    COMMAND = "command"


class VoiceConfig(BaseModel):
    """Persisted multi-voice, Voice Studio & wake-word preferences (no API keys)."""

    enabled: bool = True
    language: VoiceLanguage = VoiceLanguage.HINGLISH
    stt_provider: STTProviderType = STTProviderType.GOOGLE_WEB
    tts_provider: TTSProviderType = TTSProviderType.EDGE_NEURAL
    voice_mode: VoiceMode = VoiceMode.FEMALE
    male_voice: str = "en-IN-PrabhatNeural"
    female_voice: str = "en-IN-NeerjaNeural"
    dual_system_gender: str = "male"  # "male" | "female"
    dual_conversational_gender: str = "female"  # "male" | "female"
    sapi_male_voice: str = "Microsoft David Desktop"
    sapi_female_voice: str = "Microsoft Zira Desktop"
    speech_speed: int = Field(default=0, ge=-50, le=50)  # percent delta
    speech_pitch: int = Field(default=0, ge=-20, le=20)  # Hz delta (Edge Neural)
    speech_volume: int = Field(default=95, ge=0, le=100)  # 0..100%
    tts_voice: str = "en-IN-NeerjaNeural"
    tts_rate: str = "+0%"
    input_device_index: int | None = None
    output_device_id: str | None = None
    muted: bool = False
    auto_speak: bool = True
    skip_code_in_speech: bool = True
    conversation_mode: bool = False
    speak_confirmations: bool = True
    vad_threshold: float = Field(default=0.018, ge=0.004, le=0.20)
    silence_seconds: float = Field(default=1.15, ge=0.4, le=3.5)
    wake_word_enabled: bool = False
    wake_sensitivity: float = Field(default=0.78, ge=0.50, le=0.98)
    wake_phrases: list[str] = Field(
        default_factory=lambda: [
            "hey rynis",
            "rynis",
            "hey rinas",
            "hey reynis",
            "hey rineesh",
            "हे रायनिस",
            "रायनिस",
        ]
    )
    wake_cooldown_seconds: float = Field(default=2.0, ge=0.5, le=10.0)


class BrainStatus(str, Enum):
    """Connection status for the AI Brain module."""

    UNCONFIGURED = "unconfigured"
    READY = "ready"
    THINKING = "thinking"
    CONNECTED = "connected"
    ERROR = "error"


DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"


class BrainConfig(BaseModel):
    """Non-secret AI Brain preferences persisted to settings.yaml."""

    enabled: bool = True
    model: str = DEFAULT_GEMINI_MODEL
    temperature: float = Field(default=0.7, ge=0.0, le=2.0)
    max_output_tokens: int = Field(default=2048, ge=128, le=8192)
    max_history_turns: int = Field(default=16, ge=2, le=40)
    enable_web_research: bool = True
    auto_plan_tasks: bool = True
    speak_ai_replies: bool = True


class RynisConfig(BaseModel):
    """Root validated configuration loaded from settings.yaml."""

    app: AppMetaConfig = Field(default_factory=AppMetaConfig)
    logging: LoggingConfig = Field(default_factory=LoggingConfig)
    appearance: AppearanceConfig = Field(default_factory=AppearanceConfig)
    voice: VoiceConfig = Field(default_factory=VoiceConfig)
    brain: BrainConfig = Field(default_factory=BrainConfig)
    modules: dict[str, ModuleEntryConfig] = Field(default_factory=dict)


@dataclass(frozen=True)
class ModuleStatus:
    """Runtime status snapshot for one of the 10 architecture modules."""

    key: str
    display_name: str
    order: int
    enabled: bool
    connected: bool
    milestone: str
    description: str
    status_label: str


@dataclass
class ChatMessage:
    """Conversation entry persisted in memory across theme/mode switches."""

    role: str  # "user" | "system" | "assistant"
    text: str
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    source: str = "desktop_ui"
    sources: list[dict[str, str]] = field(default_factory=list)
    plan_steps: list[str] = field(default_factory=list)
    error: bool = False
    model: str | None = None
    message_id: str = field(default_factory=lambda: uuid.uuid4().hex[:10])


@dataclass
class ActivityEntry:
    """Audit/activity item recording real app actions."""

    category: str
    message: str
    level: str = "info"  # "info" | "warning" | "error" | "security"
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


@dataclass
class TaskEntry:
    """Real tracked local/UI task entry."""

    title: str
    status: str  # "completed" | "active" | "pending" | "not_connected"
    detail: str
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


@dataclass(frozen=True)
class PermissionTierInfo:
    """Parsed zero-trust risk tier entry from permissions YAML."""

    tier: str
    action: str
    description: str


@dataclass(frozen=True)
class PermissionPolicySnapshot:
    """Read-only summary of loaded permission policy."""

    default_policy: str
    kill_switch_enabled: bool
    kill_switch_hotkey: str
    halt_modules: tuple[str, ...]
    tiers: tuple[PermissionTierInfo, ...]
    source_path: str


@dataclass(frozen=True)
class SystemSnapshot:
    """Real Windows 11 hardware telemetry snapshot."""

    cpu_percent: float | None
    memory_percent: float | None
    memory_used_gb: float | None
    memory_total_gb: float | None
    disk_percent: float | None
    disk_free_gb: float | None
    disk_total_gb: float | None
    battery_percent: float | None
    battery_plugged: bool | None
    uptime_seconds: int | None
    os_label: str
    python_label: str
    hostname: str
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    error: str | None = None


@dataclass(frozen=True)
class Event:
    """Typed envelope dispatched on the Core EventBus."""

    topic: str
    payload: dict[str, Any] = field(default_factory=dict)
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
