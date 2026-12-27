"""Persisted configuration & customization model for RYNIS 3D Human Avatar System."""

from __future__ import annotations

import json
import threading
from dataclasses import asdict, dataclass
from pathlib import Path

AVATAR_GENDERS: tuple[str, ...] = ("female", "male")
OUTFIT_STYLES: tuple[str, ...] = ("executive", "futuristic", "casual", "midnight")
BACKGROUND_STYLES: tuple[str, ...] = ("studio_dark", "cyber_lab", "warm_office", "minimal_void")
PERSONALITIES: tuple[str, ...] = ("professional", "friendly", "mentor", "concise")
QUALITY_PRESETS: tuple[str, ...] = ("low", "medium", "hd", "ultra")

QUALITY_SPECS: dict[str, dict[str, float | int | bool]] = {
    "low": {"fps": 20, "dpr": 0.75, "shadows": False, "aa": False, "detail": 0},
    "medium": {"fps": 30, "dpr": 1.0, "shadows": False, "aa": True, "detail": 1},
    "hd": {"fps": 45, "dpr": 1.25, "shadows": True, "aa": True, "detail": 2},
    "ultra": {"fps": 60, "dpr": 1.5, "shadows": True, "aa": True, "detail": 3},
}


@dataclass
class AvatarConfig:
    gender: str = "female"  # "female" | "male"
    female_name: str = "Aanya"
    male_name: str = "Aryan"
    female_glb_path: str = ""  # Optional photorealistic .glb / .vrm
    male_glb_path: str = ""
    outfit_style: str = "executive"
    background_style: str = "studio_dark"
    personality: str = "friendly"
    quality: str = "hd"
    animation_intensity: float = 1.0  # 0.0..1.5
    eye_contact_enabled: bool = True
    auto_blink_enabled: bool = True
    lip_sync_enabled: bool = True

    @property
    def active_name(self) -> str:
        return self.male_name if self.gender == "male" else self.female_name

    @property
    def active_glb_path(self) -> str:
        return self.male_glb_path if self.gender == "male" else self.female_glb_path

    def to_dict(self) -> dict:
        return asdict(self)


class AvatarConfigStore:
    """Thread-safe JSON persistence for avatar customization (`data/avatars/avatar_config.json`)."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.config = self._load()

    def _load(self) -> AvatarConfig:
        if not self.path.is_file():
            return AvatarConfig()
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                valid = {k: v for k, v in raw.items() if k in AvatarConfig.__dataclass_fields__}
                cfg = AvatarConfig(**valid)
                if cfg.gender not in AVATAR_GENDERS:
                    cfg.gender = "female"
                if cfg.quality not in QUALITY_PRESETS:
                    cfg.quality = "hd"
                cfg.animation_intensity = max(0.0, min(1.5, float(cfg.animation_intensity)))
                return cfg
        except Exception:
            pass
        return AvatarConfig()

    def save(self) -> None:
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.config.to_dict(), indent=2), encoding="utf-8")

    def update(self, **changes: object) -> AvatarConfig:
        with self._lock:
            for k, v in changes.items():
                if hasattr(self.config, k):
                    setattr(self.config, k, v)
            if self.config.gender not in AVATAR_GENDERS:
                self.config.gender = "female"
            if self.config.quality not in QUALITY_PRESETS:
                self.config.quality = "hd"
            self.config.animation_intensity = max(0.0, min(1.5, float(self.config.animation_intensity)))
            self.save()
            return self.config
