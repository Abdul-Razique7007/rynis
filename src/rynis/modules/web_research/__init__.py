"""Module 8: Web Research.

Provides search-intent detection and safe source citation normalization for
grounded AI research responses.
"""

from rynis.modules.web_research.service import WebResearchService, is_safe_url

__all__ = ["WebResearchService", "is_safe_url"]
