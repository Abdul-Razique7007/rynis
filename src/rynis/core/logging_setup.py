"""Rotating logger setup with automatic secret redaction."""

from __future__ import annotations

import logging
import re
from logging.handlers import RotatingFileHandler
from pathlib import Path

from rynis.core.models import LoggingConfig

_SECRET_PATTERNS = (
    re.compile(r"(?i)(api[_-]?key|secret|token|password|authorization)(\s*[:=]\s*)([^\s,;'\"]+)"),
    re.compile(r"\b(sk-[A-Za-z0-9_-]{16,}|AIza[0-9A-Za-z_-]{20,}|gsk_[A-Za-z0-9_-]{16,})\b"),
)


def redact_text(text: str) -> str:
    """Mask likely secrets/API keys before writing logs or diagnostics."""
    result = _SECRET_PATTERNS[0].sub(r"\1\2[REDACTED]", text)
    result = _SECRET_PATTERNS[1].sub("[REDACTED_KEY]", result)
    return result


class SecretRedactingFilter(logging.Filter):
    """Logging filter that scrubs potential secrets from formatted records."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            rendered = record.getMessage()
            redacted = redact_text(rendered)
            if redacted != rendered:
                record.msg = redacted
                record.args = ()
        except Exception:
            pass
        return True


def configure_logging(config: LoggingConfig, data_dir: Path) -> Path:
    """Configure rotating file + console logging safely without duplicates."""
    logs_dir = data_dir / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_path = logs_dir / "rynis.log"

    root = logging.getLogger("rynis")
    level = getattr(logging, config.level.upper(), logging.INFO)
    root.setLevel(level)

    if getattr(root, "_rynis_configured", False):
        return log_path

    formatter = logging.Formatter(
        "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    redactor = SecretRedactingFilter() if config.redact_secrets else None

    file_handler = RotatingFileHandler(
        log_path,
        maxBytes=config.max_bytes,
        backupCount=config.backup_count,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)
    if redactor:
        file_handler.addFilter(redactor)
    root.addHandler(file_handler)

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)
    if redactor:
        console_handler.addFilter(redactor)
    root.addHandler(console_handler)

    root.propagate = False
    root._rynis_configured = True  # type: ignore[attr-defined]
    return log_path
