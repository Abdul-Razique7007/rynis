"""Official DeepSeek REST API provider (OpenAI-compatible, zero extra deps).

Security guarantees:
- Reads `DEEPSEEK_API_KEY` strictly from environment variable or gitignored `.env`.
- Sends key via `Authorization: Bearer` header (never in URL query string).
- Never logs, prints, or exposes the API key in error messages.
"""

from __future__ import annotations

import json
import socket
import ssl
import time
import urllib.error
import urllib.request
from typing import Any

from rynis.core.config import get_api_key
from rynis.core.logging_setup import redact_text
from rynis.modules.ai_brain.providers.base import (
    BrainError,
    BrainResponse,
    ConversationTurn,
)

DEEPSEEK_MODELS: tuple[tuple[str, str], ...] = (
    ("deepseek-chat", "DeepSeek Chat (Fast, recommended)"),
    ("deepseek-reasoner", "DeepSeek Reasoner (Deep reasoning)"),
)

_API_URL = "https://api.deepseek.com/chat/completions"


class DeepSeekProvider:
    """Zero-dependency DeepSeek API client supporting multi-turn conversation."""

    def __init__(self, key_env_name: str = "DEEPSEEK_API_KEY", timeout_seconds: float = 45.0) -> None:
        self._key_env_name = key_env_name
        self._timeout = timeout_seconds

    def is_configured(self) -> bool:
        return bool(get_api_key(self._key_env_name))

    def _require_key(self) -> str:
        key = get_api_key(self._key_env_name)
        if not key:
            raise BrainError(
                "missing_key",
                "DEEPSEEK_API_KEY is not configured. Add it to your local .env file or Windows "
                "environment variables (never paste keys in chat).",
            )
        return key

    def generate(
        self,
        *,
        turns: list[ConversationTurn],
        system_instruction: str,
        model: str = "deepseek-chat",
        temperature: float = 0.7,
        max_output_tokens: int = 2048,
        enable_web_search: bool = False,
    ) -> BrainResponse:
        del enable_web_search  # DeepSeek API does not provide built-in search grounding
        api_key = self._require_key()
        if not turns:
            raise BrainError("empty_prompt", "Cannot send an empty conversation to DeepSeek.")

        safe_model = model.strip()
        if safe_model not in {m[0] for m in DEEPSEEK_MODELS}:
            safe_model = "deepseek-chat"

        messages: list[dict[str, str]] = [{"role": "system", "content": system_instruction}]
        for turn in turns:
            role = "assistant" if turn.role == "model" else "user"
            messages.append({"role": role, "content": turn.text})

        payload: dict[str, Any] = {
            "model": safe_model,
            "messages": messages,
            "max_tokens": max_output_tokens,
            "stream": False,
        }
        # deepseek-reasoner ignores/rejects temperature in some versions
        if safe_model != "deepseek-reasoner":
            payload["temperature"] = temperature

        start = time.monotonic()
        data = self._post_json(api_key=api_key, payload=payload)
        latency_ms = int((time.monotonic() - start) * 1000)

        choices = data.get("choices") or []
        if not choices:
            raise BrainError("empty_response", "DeepSeek returned no response choices.")
        message = choices[0].get("message") or {}
        reply_text = str(message.get("content") or "").strip()
        if not reply_text:
            raise BrainError("empty_response", "DeepSeek returned an empty response body.")

        return BrainResponse(
            text=reply_text,
            model=safe_model,
            latency_ms=latency_ms,
            used_web_search=False,
            sources=[],
        )

    def test_connection(self, model: str = "deepseek-chat") -> tuple[bool, str]:
        safe_model = model if model in {m[0] for m in DEEPSEEK_MODELS} else "deepseek-chat"
        try:
            response = self.generate(
                turns=[ConversationTurn(role="user", text="Reply with only: RYNIS OK")],
                system_instruction="You are RYNIS. Reply briefly as instructed.",
                model=safe_model,
                temperature=0.0,
                max_output_tokens=24,
                enable_web_search=False,
            )
            return True, f"Connected to DeepSeek ({response.model}, {response.latency_ms} ms)."
        except BrainError as exc:
            return False, str(exc)

    def _post_json(self, *, api_key: str, payload: dict[str, Any]) -> dict[str, Any]:
        body = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            _API_URL,
            data=body,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {api_key}",
            },
        )
        ctx = ssl.create_default_context()
        try:
            with urllib.request.urlopen(request, timeout=self._timeout, context=ctx) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
            return json.loads(raw)
        except urllib.error.HTTPError as exc:
            status = int(exc.code)
            detail = ""
            try:
                raw_err = exc.read().decode("utf-8", errors="replace")
                parsed = json.loads(raw_err)
                detail = str(parsed.get("error", {}).get("message") or "").strip()
            except Exception:
                detail = str(exc.reason or "")
            detail = redact_text(detail).replace(api_key, "[REDACTED]")
            if status in (401, 403):
                raise BrainError(
                    "invalid_key",
                    "DeepSeek API key was rejected (401/403). Verify DEEPSEEK_API_KEY in .env.",
                    status,
                ) from exc
            if status == 429:
                raise BrainError(
                    "rate_limited",
                    "DeepSeek API rate limit or insufficient balance (429).",
                    status,
                ) from exc
            if status == 402:
                raise BrainError(
                    "quota_exceeded",
                    "DeepSeek account has insufficient balance (402).",
                    status,
                ) from exc
            raise BrainError(
                "api_error",
                f"DeepSeek API error ({status}): {detail or 'Request failed.'}",
                status,
            ) from exc
        except socket.timeout as exc:
            raise BrainError("timeout", "DeepSeek API request timed out. Check your connection.") from exc
        except urllib.error.URLError as exc:
            reason = redact_text(str(exc.reason)).replace(api_key, "[REDACTED]")
            raise BrainError(
                "network_error",
                f"Could not reach DeepSeek API (check internet connection): {reason}",
            ) from exc
        except json.JSONDecodeError as exc:
            raise BrainError("invalid_response", f"DeepSeek returned invalid JSON: {exc}") from exc
