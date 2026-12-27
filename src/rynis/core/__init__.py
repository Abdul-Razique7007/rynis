"""Core micro-kernel package for RYNIS.

Provides configuration persistence, secret-redacting logging, typed EventBus,
real Windows 11 system telemetry, and the GUI-independent `RynisBackend`.
"""

from rynis.core.backend import RynisBackend
from rynis.core.events import EventBus
from rynis.core.models import (
    AnimationIntensity,
    AppearanceConfig,
    BackgroundStyle,
    CoreState,
    InterfaceMode,
)

__all__ = [
    "AnimationIntensity",
    "AppearanceConfig",
    "BackgroundStyle",
    "CoreState",
    "EventBus",
    "InterfaceMode",
    "RynisBackend",
]
