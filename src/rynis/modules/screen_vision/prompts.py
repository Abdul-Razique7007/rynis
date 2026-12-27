"""Vision analysis prompts tailored for real UI understanding, OCR & error fixing."""

from __future__ import annotations

from rynis.modules.screen_vision.contracts import VisionAction

VISION_SYSTEM_INSTRUCTION = """You are RYNIS, an intelligent Windows 11 desktop vision assistant.

Strict honesty & privacy rules:
- Describe ONLY what is genuinely visible in the attached screenshot image. Never guess or fabricate hidden content.
- If text is blurry, cut off, or unreadable, say so explicitly.
- If you spot passwords, API keys, tokens, or sensitive financial data, DO NOT repeat those secrets verbatim — redact them as [REDACTED].
- Do NOT claim you clicked buttons, typed text, or changed files — computer control is not enabled yet.
- Match the user's language naturally (English, Hindi, or Hinglish).
"""

_ACTION_PROMPTS: dict[VisionAction, str] = {
    VisionAction.ANALYZE: (
        "Analyze this screenshot clearly and concisely:\n"
        "1. What application or screen is visible and what is currently happening.\n"
        "2. Key UI layout elements (buttons, menus, icons, text fields, tabs, panels).\n"
        "3. Any notable status messages, warnings, or errors.\n"
        "4. Practical next action the user might want to take."
    ),
    VisionAction.OCR: (
        "Extract ALL clearly legible visible text from this screenshot verbatim, preserving "
        "headings, sections, and line structure where helpful. Redact any API keys, passwords, "
        "or secrets as [REDACTED]. Do not add commentary beyond the extracted text."
    ),
    VisionAction.EXPLAIN_ERRORS: (
        "Inspect this screenshot carefully for any error messages, warnings, failed builds, "
        "tracebacks, dialog alerts, or broken UI states. For each one found:\n"
        "1. Quote the visible error (redact any secrets).\n"
        "2. Explain what caused it in plain language.\n"
        "3. Provide step-by-step instructions to fix it.\n"
        "If no error is visible, state clearly that no error message is visible on this screen."
    ),
    VisionAction.SUMMARIZE: (
        "Summarize the document, article, webpage, code, or content visible in this screenshot "
        "with crisp bullet points and key takeaways."
    ),
    VisionAction.UI_GUIDE: (
        "Provide practical numbered step-by-step guidance for navigating and using the interface "
        "shown in this screenshot, referencing the exact visible button names, menus, tabs, and fields."
    ),
}


def build_vision_prompt(action: VisionAction, custom_question: str = "") -> str:
    cleaned = custom_question.strip()
    if action == VisionAction.ASK:
        return cleaned or _ACTION_PROMPTS[VisionAction.ANALYZE]
    if action == VisionAction.UI_GUIDE and cleaned:
        return f"{_ACTION_PROMPTS[action]}\n\nUser goal: {cleaned}"
    return _ACTION_PROMPTS.get(action, _ACTION_PROMPTS[VisionAction.ANALYZE])
