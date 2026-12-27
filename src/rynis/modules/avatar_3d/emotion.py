"""Emotion & facial expression mapper driven by RYNIS core state + text sentiment."""

from __future__ import annotations

from dataclasses import dataclass

from rynis.core.models import CoreState


@dataclass(frozen=True)
class ExpressionWeights:
    """Normalized facial blendshape weights (0..1) sent to the 3D avatar."""

    name: str  # "neutral" | "happy" | "listening" | "thinking" | "speaking" | "executing" | "concerned"
    smile: float = 0.0
    brow_up: float = 0.0
    brow_furrow: float = 0.0
    head_tilt: float = 0.0


_HAPPY_WORDS = (
    "great", "awesome", "welcome", "happy", "glad", "ready", "success", "completed",
    "done", "verified", "congrats", "hello", "namaste", "badhiya", "shukriya", "accha",
    "खुश", "बढ़िया", "नमस्ते", "धन्यवाद", "हो गया",
)
_CONCERN_WORDS = (
    "error", "failed", "sorry", "cannot", "blocked", "warning", "denied", "missing",
    "maaf", "galat", "nahi mila", "problem", "क्षमा", "माफ़", "त्रुटि", "नहीं मिला",
)


def detect_expression(state: CoreState, text: str = "") -> ExpressionWeights:
    """Map real AI state & multilingual message sentiment to smooth facial expressions."""
    low = text.lower()

    if state == CoreState.ERROR:
        return ExpressionWeights("concerned", smile=0.0, brow_up=0.1, brow_furrow=0.72, head_tilt=-0.06)
    if state == CoreState.LISTENING:
        return ExpressionWeights("listening", smile=0.18, brow_up=0.45, brow_furrow=0.0, head_tilt=0.10)
    if state == CoreState.THINKING:
        return ExpressionWeights("thinking", smile=0.05, brow_up=0.22, brow_furrow=0.32, head_tilt=-0.08)
    if state == CoreState.EXECUTING:
        return ExpressionWeights("executing", smile=0.12, brow_up=0.18, brow_furrow=0.15, head_tilt=0.0)

    if any(w in low for w in _CONCERN_WORDS):
        return ExpressionWeights("concerned", smile=0.0, brow_up=0.18, brow_furrow=0.58, head_tilt=-0.05)
    if any(w in low for w in _HAPPY_WORDS):
        return ExpressionWeights("happy", smile=0.68, brow_up=0.22, brow_furrow=0.0, head_tilt=0.05)

    if state == CoreState.SPEAKING:
        return ExpressionWeights("speaking", smile=0.24, brow_up=0.16, brow_furrow=0.0, head_tilt=0.03)
    return ExpressionWeights("neutral", smile=0.14, brow_up=0.05, brow_furrow=0.0, head_tilt=0.0)
