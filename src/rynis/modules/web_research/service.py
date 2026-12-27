"""Web Research helper: search-intent detection & safe citation normalization."""

from __future__ import annotations

import re
from urllib.parse import urlparse

from rynis.modules.ai_brain.providers.base import SourceLink

_WEB_INTENT_KEYWORDS = (
    "latest",
    "today",
    "news",
    "current",
    "recent",
    "update",
    "price",
    "weather",
    "score",
    "release",
    "version",
    "search",
    "look up",
    "lookup",
    "research",
    "source",
    "sources",
    "link",
    "links",
    "website",
    "who is",
    "when is",
    "what happened",
    "2025",
    "2026",
    "2027",
    # Hinglish & Hindi web-intent cues
    "aaj",
    "abhi",
    "khabar",
    "taaza",
    "taja",
    "dhundo",
    "khojo",
    "batao latest",
    "आज",
    "खबर",
    "ताज़ा",
    "ताजा",
    "खोजो",
    "ढूंढो",
)


def is_safe_url(url: str) -> bool:
    """Allow only http/https citation links (blocks file://, javascript:, etc.)."""
    try:
        parsed = urlparse(url.strip())
        return parsed.scheme in ("http", "https") and bool(parsed.netloc)
    except Exception:
        return False


class WebResearchService:
    """Decides when to request grounded web search and sanitizes source citations."""

    @staticmethod
    def should_ground(query: str, enabled: bool) -> bool:
        if not enabled:
            return False
        low = query.lower()
        return any(kw in low for kw in _WEB_INTENT_KEYWORDS)

    @staticmethod
    def normalize_sources(raw_sources: list[dict[str, str]]) -> list[SourceLink]:
        seen: set[str] = set()
        results: list[SourceLink] = []
        for item in raw_sources:
            url = str(item.get("url") or "").strip()
            if not url or not is_safe_url(url) or url in seen:
                continue
            seen.add(url)
            title = str(item.get("title") or "").strip()
            if not title:
                title = urlparse(url).netloc or url
            # Keep title tidy for chat UI rendering
            title = re.sub(r"\s+", " ", title)[:80]
            results.append(SourceLink(title=title, url=url))
            if len(results) >= 6:
                break
        return results
