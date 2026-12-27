"""Module 7: Wake Word.

Provides the configurable "Hey RYNIS" keyword-spotting detector.
"""

from rynis.modules.wake_word.detector import WakeMatch, WakeWordDetector

__all__ = ["WakeMatch", "WakeWordDetector"]
