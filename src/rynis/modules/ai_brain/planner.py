"""Intelligent task planner: detects planning intent & extracts clean step lists.

Does NOT execute computer automation — strictly turns assistant guidance into
reviewable steps displayed in RYNIS's Task Timeline.
"""

from __future__ import annotations

import re

_PLAN_CUES = (
    "plan",
    "roadmap",
    "steps",
    "step by step",
    "step-by-step",
    "how to",
    "guide me",
    "checklist",
    "schedule",
    "break down",
    "organize",
    "kaise",
    "tarika",
    "yojana",
    "कैसे",
    "योजना",
    "स्टेप",
)

_NUMBERED_STEP_RE = re.compile(r"^\s*(?:step\s*)?(\d{1,2})[.):\-]\s+(.+)$", re.IGNORECASE)


class TaskPlanner:
    """Extracts structured actionable steps from AI Brain responses."""

    @staticmethod
    def is_planning_request(user_query: str) -> bool:
        low = user_query.lower()
        return any(cue in low for cue in _PLAN_CUES)

    @classmethod
    def extract_steps(cls, user_query: str, reply_text: str, enabled: bool = True) -> list[str]:
        if not enabled or not cls.is_planning_request(user_query):
            return []
        steps: list[str] = []
        for raw_line in reply_text.splitlines():
            match = _NUMBERED_STEP_RE.match(raw_line)
            if match:
                step = re.sub(r"[*_`]+", "", match.group(2)).strip()
                if len(step) >= 6:
                    steps.append(step[:140])
            if len(steps) >= 8:
                break
        return steps if len(steps) >= 2 else []
