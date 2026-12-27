"""Module 2: AI Brain (decoupled from PySide6).

Provides RYNIS's Google Gemini intelligent conversation engine, web research
grounding support, and step-by-step task planning.
"""

from rynis.modules.ai_brain.brain import AIBrain
from rynis.modules.ai_brain.planner import TaskPlanner
from rynis.modules.ai_brain.providers.base import (
    AIProviderProtocol,
    BrainError,
    BrainResponse,
    ConversationTurn,
    SourceLink,
)
from rynis.modules.ai_brain.providers.gemini_provider import GEMINI_MODELS, GeminiProvider

__all__ = [
    "AIBrain",
    "AIProviderProtocol",
    "BrainError",
    "BrainResponse",
    "ConversationTurn",
    "GEMINI_MODELS",
    "GeminiProvider",
    "SourceLink",
    "TaskPlanner",
]
