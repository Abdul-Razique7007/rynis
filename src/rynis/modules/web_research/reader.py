"""Safe Webpage Reader & Research Note Saver (stdlib only, SSRF-protected).

Fetches public http/https pages only — blocks loopback, private, and link-local
IPs. Extracts clean readable text using stdlib `HTMLParser` and saves useful
research notes cleanly as Markdown inside `data/research/` (no silent overwrite).
"""

from __future__ import annotations

import ipaddress
import re
import socket
import urllib.request
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlparse

from rynis.modules.web_research.service import is_safe_url

_SKIP_TAGS = frozenset({"script", "style", "noscript", "svg", "nav", "footer"})


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._skip_depth = 0
        self._in_title = False
        self.title_parts: list[str] = []
        self.chunks: list[str] = []

    def handle_starttag(self, tag: str, attrs) -> None:
        t = tag.lower()
        if t in _SKIP_TAGS:
            self._skip_depth += 1
        elif t == "title":
            self._in_title = True

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in _SKIP_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1
        elif t == "title":
            self._in_title = False

    def handle_data(self, data: str) -> None:
        if self._skip_depth > 0:
            return
        cleaned = data.strip()
        if not cleaned:
            return
        if self._in_title:
            self.title_parts.append(cleaned)
        else:
            self.chunks.append(cleaned)


def _is_public_host(url: str) -> tuple[bool, str]:
    parsed = urlparse(url.strip())
    host = parsed.hostname or ""
    if not host:
        return False, "Missing hostname in URL."
    if host.lower() in ("localhost", "127.0.0.1", "::1"):
        return False, "Blocked: local/loopback URLs cannot be fetched."
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            return False, f"Blocked: non-public IP address '{host}'."
        return True, ""
    except ValueError:
        pass
    try:
        for info in socket.getaddrinfo(host, None):
            ip_str = info[4][0]
            ip = ipaddress.ip_address(ip_str)
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
                return False, f"Blocked: host resolves to private IP ({ip_str})."
    except Exception:
        return True, ""
    return True, ""


def fetch_webpage_text(url: str, *, max_chars: int = 12000, timeout: float = 10.0) -> tuple[bool, str, str, str]:
    """Return `(ok, title, extracted_text, error_message)`."""
    target = url.strip()
    if not target.startswith(("http://", "https://")):
        target = "https://" + target
    if not is_safe_url(target):
        return False, "", "", "Only http:// and https:// URLs are allowed."
    ok_host, reason = _is_public_host(target)
    if not ok_host:
        return False, "", "", reason

    req = urllib.request.Request(
        target,
        headers={"User-Agent": "RYNIS-Research/0.9 (Desktop Assistant)"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            ctype = str(resp.headers.get("Content-Type") or "").lower()
            if "text/html" not in ctype and "text/plain" not in ctype and ctype:
                return False, "", "", f"Unsupported content type: {ctype}"
            raw = resp.read(1_500_000).decode("utf-8", errors="replace")
    except Exception as exc:
        return False, "", "", f"Failed to fetch webpage: {exc}"

    parser = _TextExtractor()
    try:
        parser.feed(raw)
    except Exception:
        pass
    title = re.sub(r"\s+", " ", " ".join(parser.title_parts)).strip()[:120] or urlparse(target).netloc
    text = re.sub(r"\s+", " ", " ".join(parser.chunks)).strip()
    if len(text) > max_chars:
        text = text[:max_chars] + " ..."
    return True, title, text, ""


def save_research_note(
    research_dir: Path,
    title: str,
    url: str,
    summary: str,
    *,
    overwrite: bool = False,
) -> tuple[bool, str, Path | None]:
    """Save a Markdown research note cleanly inside `data/research/`."""
    research_dir.mkdir(parents=True, exist_ok=True)
    slug = re.sub(r"[^a-zA-Z0-9_\-]+", "_", title.strip())[:48].strip("_") or "research_note"
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    path = research_dir / (f"{slug}.md" if overwrite else f"{slug}_{stamp}.md")
    if path.exists() and not overwrite:
        return False, f"File already exists: {path}", None
    body = (
        f"# {title.strip()}\n\n"
        f"- **Source:** {url.strip()}\n"
        f"- **Saved:** {datetime.now(timezone.utc).isoformat()}\n\n"
        f"## Summary\n\n{summary.strip()}\n"
    )
    path.write_text(body, encoding="utf-8")
    return True, f"Saved research note: {path}", path
