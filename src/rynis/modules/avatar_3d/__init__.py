"""RYNIS Realistic 3D Human Avatar System (WebGL/Three.js + Viseme Lip-Sync)."""

from rynis.modules.avatar_3d.config import (
    AVATAR_GENDERS,
    BACKGROUND_STYLES,
    OUTFIT_STYLES,
    PERSONALITIES,
    QUALITY_PRESETS,
    QUALITY_SPECS,
    AvatarConfig,
    AvatarConfigStore,
)
from rynis.modules.avatar_3d.emotion import ExpressionWeights, detect_expression
from rynis.modules.avatar_3d.lipsync import (
    VISEME_SHAPES,
    VisemeFrame,
    sample_viseme,
    text_to_viseme_sequence,
)

__all__ = [
    "AVATAR_GENDERS",
    "BACKGROUND_STYLES",
    "OUTFIT_STYLES",
    "PERSONALITIES",
    "QUALITY_PRESETS",
    "QUALITY_SPECS",
    "VISEME_SHAPES",
    "AvatarConfig",
    "AvatarConfigStore",
    "ExpressionWeights",
    "VisemeFrame",
    "detect_expression",
    "sample_viseme",
    "text_to_viseme_sequence",
]
