"""Speech text sanitizer & sentence splitter for natural RYNIS TTS.

Removes code blocks, markdown syntax, raw URLs, and technical clutter before
speaking aloud — while keeping full rich text intact in the written chat UI.
Preserves English, Hinglish, and Hindi (Devanagari + danda `।`).
"""

from __future__ import annotations

import re

_FENCED_CODE_RE = re.compile(r"```[\s\S]*?```", re.MULTILINE)
_INLINE_CODE_RE = re.compile(r"`([^`]+)`")
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^)]+)\)")
_RAW_URL_RE = re.compile(r"https?://\S+")
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_HEADING_RE = re.compile(r"(?m)^\s{0,3}#{1,6}\s*")
_BULLET_RE = re.compile(r"(?m)^\s*[-*•+]\s+")
_TABLE_RULE_RE = re.compile(r"(?m)^\s*\|?[\s:\-|]+\|?\s*$")
_MULTI_SPACE_RE = re.compile(r"[ \t]+")
_MULTI_NEWLINE_RE = re.compile(r"\n{2,}")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?।])\s+|\n+")


def sanitize_for_speech(
    text: str,
    *,
    skip_code_blocks: bool = True,
    strip_formatting: bool = True,
) -> str:
    """Clean an AI response so it sounds natural when read aloud."""
    if not text or not text.strip():
        return ""

    out = text
    had_code_block = bool(_FENCED_CODE_RE.search(out))
    if skip_code_blocks and had_code_block:
        out = _FENCED_CODE_RE.sub(" ", out)

    if strip_formatting:
        # Preserve readable label from markdown links; drop raw URLs
        out = _MD_LINK_RE.sub(r"\1", out)
        out = _RAW_URL_RE.sub(" ", out)
        out = _HTML_TAG_RE.sub(" ", out)
        out = _INLINE_CODE_RE.sub(r"\1", out)
        out = _HEADING_RE.sub("", out)
        out = _BULLET_RE.sub("", out)
        # Drop pure markdown table divider lines and stray pipes
        out = _TABLE_RULE_RE.sub("", out)
        out = out.replace("|", ", ")
        # Strip bold/italic/strikethrough/blockquote markers
        out = re.sub(r"[*_~>]+", "", out)
        # Strip common decorative symbols/box characters while keeping Devanagari & punctuation
        out = re.sub(r"[\u2500-\u257F\u2600-\u27BF\U0001F300-\U0001FAFF]", "", out)

    out = _MULTI_SPACE_RE.sub(" ", out)
    out = _MULTI_NEWLINE_RE.sub("\n", out)
    cleaned = out.strip()

    if not cleaned and had_code_block:
        return "I have provided the code on screen."
    if cleaned and had_code_block and skip_code_blocks:
        return f"{cleaned} Code is shown on screen."
    return cleaned


def split_into_sentences(text: str) -> list[str]:
    """Split text cleanly into natural sentence chunks (supports Hindi `।`)."""
    cleaned = text.strip()
    if not cleaned:
        return []
    parts = [p.strip() for p in _SENTENCE_SPLIT_RE.split(cleaned) if p.strip()]
    return parts if parts else [cleaned]


def active_sentence_index(sentences: list[str], progress: float) -> int:
    """Map playback progress (0.0..1.0) proportionally by character length."""
    if not sentences:
        return -1
    clamped = max(0.0, min(1.0, progress))
    total_chars = sum(len(s) for s in sentences)
    if total_chars <= 0:
        return 0
    target = clamped * total_chars
    running = 0
    for idx, sent in enumerate(sentences):
        running += len(sent)
        if running >= target:
            return idx
    return len(sentences) - 1
