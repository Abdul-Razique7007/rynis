"""Safe configuration persistence and secret-presence inspection.

Reads non-secret YAML defaults from `config/settings.example.yaml` and persists
user overrides to `config/settings.yaml` (gitignored). Never returns or logs
actual secret values from `.env` or environment variables.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml
from dotenv import dotenv_values

from rynis.core.models import (
    AppearanceConfig,
    PermissionPolicySnapshot,
    PermissionTierInfo,
    RynisConfig,
)

PROJECT_ROOT = Path(__file__).resolve().parents[3]
CONFIG_DIR = PROJECT_ROOT / "config"
SETTINGS_PATH = CONFIG_DIR / "settings.yaml"
SETTINGS_EXAMPLE_PATH = CONFIG_DIR / "settings.example.yaml"
PERMISSIONS_PATH = CONFIG_DIR / "permissions.yaml"
PERMISSIONS_EXAMPLE_PATH = CONFIG_DIR / "permissions.example.yaml"
ENV_PATH = PROJECT_ROOT / ".env"

_DEFAULT_TIER_DESCRIPTIONS = {
    "low": "Read-only local status queries & non-destructive internal views",
    "medium": "App launching, web search requests, draft creation",
    "high": "File changes, shell commands, outbound messages, OS input",
    "critical": "Credential access, registry/system changes, sensitive operations",
}

_TRACKED_SECRET_NAMES = (
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "GEMINI_API_KEY",
    "DEEPGRAM_API_KEY",
    "ELEVENLABS_API_KEY",
    "SEARCH_API_KEY",
)


def _read_yaml_dict(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    return raw if isinstance(raw, dict) else {}


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def resolve_data_dir(config: RynisConfig, root: Path = PROJECT_ROOT) -> Path:
    """Resolve portable data directory safely."""
    candidate = Path(config.app.portable_data_dir)
    return candidate if candidate.is_absolute() else (root / candidate).resolve()


def load_config(
    settings_path: Path = SETTINGS_PATH,
    example_path: Path = SETTINGS_EXAMPLE_PATH,
) -> RynisConfig:
    """Load validated RYNIS configuration merging defaults and local overrides."""
    base_data = _read_yaml_dict(example_path)
    override_data = _read_yaml_dict(settings_path)
    merged = _deep_merge(base_data, override_data)
    return RynisConfig.model_validate(merged)


def save_config(config: RynisConfig, settings_path: Path = SETTINGS_PATH) -> Path:
    """Atomically persist non-secret settings to local gitignored YAML."""
    settings_path.parent.mkdir(parents=True, exist_ok=True)
    payload = config.model_dump(mode="json")
    tmp_path = settings_path.with_suffix(".yaml.tmp")
    tmp_path.write_text(
        yaml.safe_dump(payload, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )
    tmp_path.replace(settings_path)
    return settings_path


def default_appearance() -> AppearanceConfig:
    """Return factory default appearance preferences."""
    return AppearanceConfig()


def load_permission_policy(
    permissions_path: Path = PERMISSIONS_PATH,
    example_path: Path = PERMISSIONS_EXAMPLE_PATH,
) -> PermissionPolicySnapshot:
    """Load read-only zero-trust permission policy metadata."""
    source = permissions_path if permissions_path.exists() else example_path
    data = _read_yaml_dict(source)
    risk_tiers = data.get("risk_tiers") or {}
    tiers: list[PermissionTierInfo] = []
    for tier_name, spec in risk_tiers.items():
        action = spec.get("action", "ask") if isinstance(spec, dict) else "ask"
        tiers.append(
            PermissionTierInfo(
                tier=str(tier_name),
                action=str(action),
                description=_DEFAULT_TIER_DESCRIPTIONS.get(
                    str(tier_name), "Custom policy risk tier"
                ),
            )
        )
    ks = data.get("kill_switch") or {}
    halt = tuple(str(m) for m in (ks.get("halt_modules") or ()))
    return PermissionPolicySnapshot(
        default_policy=str(data.get("default_policy", "ask")),
        kill_switch_enabled=bool(ks.get("enabled", True)),
        kill_switch_hotkey=str(ks.get("hotkey", "Ctrl+Shift+Escape")),
        halt_modules=halt,
        tiers=tuple(tiers),
        source_path=str(source),
    )


def get_secret_presence(env_path: Path = ENV_PATH) -> dict[str, bool]:
    """Check whether tracked API keys are configured WITHOUT exposing values."""
    file_values = dotenv_values(env_path) if env_path.exists() else {}
    presence: dict[str, bool] = {}
    for name in _TRACKED_SECRET_NAMES:
        env_val = os.environ.get(name, "")
        file_val = file_values.get(name) or ""
        presence[name] = bool(str(env_val).strip() or str(file_val).strip())
    return presence


def get_api_key(key_name: str, env_path: Path = ENV_PATH) -> str | None:
    """Read an API key securely from environment or gitignored `.env`.

    Callers MUST NEVER log, print, or expose the returned value in UI text.
    """
    env_val = os.environ.get(key_name, "").strip()
    if env_val:
        return env_val
    if env_path.exists():
        file_values = dotenv_values(env_path)
        file_val = str(file_values.get(key_name) or "").strip()
        if file_val:
            return file_val
    return None
