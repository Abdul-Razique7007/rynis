"""Official Gemini REST API provider (zero extra dependencies, secret-safe).

Security guarantees:
- Reads `GEMINI_API_KEY` from environment variable or gitignored `.env`.
- Sends key via `x-goog-api-key` HTTP header (never in URL query string).
- Never logs, prints, or returns the API key in error messages.
"""

from __future__ import annotations

import base64
import json
import logging
import socket
import ssl
import time
import urllib.error
import urllib.request
from typing import Any

from rynis.core.config import get_api_key
from rynis.core.logging_setup import redact_text
from rynis.core.models import DEFAULT_GEMINI_MODEL
from rynis.modules.ai_brain.providers.base import (
    BrainError,
    BrainResponse,
    ConversationTurn,
    ToolEventCallback,
    ToolExecutor,
)
from rynis.modules.web_research.service import WebResearchService

_logger = logging.getLogger(__name__)

# Single curated list of current official Gemini generateContent models.
# Users can also click "Refresh Models" to query /v1beta/models live.
GEMINI_MODELS: tuple[tuple[str, str], ...] = (
    (DEFAULT_GEMINI_MODEL, "Gemini 3.5 Flash-Lite (Fast, free-tier recommended)"),
    ("gemini-3.8-flash", "Gemini 3.8 Flash (High capability)"),
    ("gemini-flash-latest", "Gemini Flash Latest (Auto-updated alias)"),
)

_API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"


class GeminiProvider:
    """Zero-dependency Gemini API client supporting multi-turn chat & web grounding."""

    def __init__(self, key_env_name: str = "GEMINI_API_KEY", timeout_seconds: float = 45.0) -> None:
        self._key_env_name = key_env_name
        self._timeout = timeout_seconds

    def is_configured(self) -> bool:
        return bool(get_api_key(self._key_env_name))

    def _require_key(self) -> str:
        key = get_api_key(self._key_env_name)
        if not key:
            raise BrainError(
                "missing_key",
                "GEMINI_API_KEY is not configured. Add it to your local .env file or Windows "
                "environment variables and restart RYNIS (or press Test Connection).",
            )
        return key

    def generate(
        self,
        *,
        turns: list[ConversationTurn],
        system_instruction: str,
        model: str = DEFAULT_GEMINI_MODEL,
        temperature: float = 0.7,
        max_output_tokens: int = 2048,
        enable_web_search: bool = True,
        tool_declarations: list[dict[str, Any]] | None = None,
        tool_executor: ToolExecutor | None = None,
        on_tool_event: ToolEventCallback | None = None,
    ) -> BrainResponse:
        api_key = self._require_key()
        if not turns:
            raise BrainError("empty_prompt", "Cannot send an empty conversation to Gemini.")

        gen_config: dict[str, Any] = {"maxOutputTokens": max_output_tokens}
        # Gemini 3.5 Flash-Lite ignores or rejects custom temperature overrides
        if model.strip() != "gemini-3.5-flash-lite":
            gen_config["temperature"] = temperature

        contents: list[dict[str, Any]] = [
            {"role": turn.role, "parts": [{"text": turn.text}]} for turn in turns
        ]
        use_fn_tools = bool(tool_declarations and tool_executor and not enable_web_search)
        payload: dict[str, Any] = {
            "system_instruction": {"parts": [{"text": system_instruction}]},
            "contents": contents,
            "generationConfig": gen_config,
        }
        if use_fn_tools:
            payload["tools"] = [{"function_declarations": tool_declarations}]
        elif enable_web_search:
            payload["tools"] = [{"google_search": {}}]

        start = time.monotonic()
        executed_tools: list[dict[str, Any]] = []
        used_search = enable_web_search and not use_fn_tools

        max_tool_rounds = 6 if use_fn_tools else 1
        data: dict[str, Any] = {}

        for _round in range(max_tool_rounds):
            try:
                data = self._post_json(model=model, api_key=api_key, payload=payload)
            except BrainError as exc:
                err_low = str(exc).lower()
                if used_search and exc.status_code == 400 and "search" in err_low:
                    _logger.info("Retrying Gemini request without google_search grounding tool.")
                    payload.pop("tools", None)
                    used_search = False
                    data = self._post_json(model=model, api_key=api_key, payload=payload)
                elif exc.status_code == 400 and "temperature" in err_low:
                    payload["generationConfig"].pop("temperature", None)
                    data = self._post_json(model=model, api_key=api_key, payload=payload)
                else:
                    raise

            if not use_fn_tools or tool_executor is None:
                break

            fn_calls = self._extract_function_calls(data)
            if not fn_calls:
                break

            # Preserve exact model turn parts (including thoughtSignature for Gemini 3!)
            model_content = (data.get("candidates") or [{}])[0].get("content") or {}
            model_parts = model_content.get("parts") or []
            contents.append({"role": "model", "parts": model_parts})

            response_parts: list[dict[str, Any]] = []
            for call_name, call_args in fn_calls:
                result = tool_executor(call_name, call_args)
                executed_tools.append({"tool": call_name, "args": call_args, "result": result})
                if on_tool_event is not None:
                    on_tool_event(call_name, call_args, result)
                response_parts.append(
                    {
                        "functionResponse": {
                            "name": call_name,
                            "response": {"result": result},
                        }
                    }
                )
            contents.append({"role": "user", "parts": response_parts})
            payload["contents"] = contents

        latency_ms = int((time.monotonic() - start) * 1000)
        text, raw_sources = self._extract_text_and_sources(data, allow_empty=bool(executed_tools))
        if not text and executed_tools:
            text = " | ".join(
                f"{tc['tool']}: {tc['result'].get('message', '')}" for tc in executed_tools
            )
        sources = WebResearchService.normalize_sources(raw_sources)
        return BrainResponse(
            text=text,
            model=model,
            latency_ms=latency_ms,
            used_web_search=used_search and bool(sources),
            sources=sources,
            tool_calls=executed_tools,
        )

    @staticmethod
    def _extract_function_calls(data: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
        candidates = data.get("candidates") or []
        if not candidates:
            return []
        parts = (candidates[0].get("content") or {}).get("parts") or []
        calls: list[tuple[str, dict[str, Any]]] = []
        for part in parts:
            if isinstance(part, dict) and "functionCall" in part:
                fc = part["functionCall"]
                if isinstance(fc, dict) and fc.get("name"):
                    args = fc.get("args") if isinstance(fc.get("args"), dict) else {}
                    calls.append((str(fc["name"]), args))
        return calls

    def generate_with_image(
        self,
        *,
        prompt: str,
        image_bytes: bytes,
        mime_type: str = "image/png",
        system_instruction: str,
        model: str = DEFAULT_GEMINI_MODEL,
        max_output_tokens: int = 2048,
        context_notes: list[str] | None = None,
    ) -> BrainResponse:
        """Send an ephemeral screenshot image to Gemini's multimodal generateContent API."""
        api_key = self._require_key()
        if not image_bytes:
            raise BrainError("empty_image", "Screenshot image buffer is empty.")

        encoded = base64.b64encode(image_bytes).decode("ascii")
        parts: list[dict[str, Any]] = []
        if context_notes:
            ctx_text = "Recent visual context from this session:\n" + "\n".join(context_notes)
            parts.append({"text": ctx_text})
        parts.append({"text": prompt})
        parts.append({"inline_data": {"mime_type": mime_type, "data": encoded}})

        payload: dict[str, Any] = {
            "system_instruction": {"parts": [{"text": system_instruction}]},
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {"maxOutputTokens": max_output_tokens},
        }
        start = time.monotonic()
        data = self._post_json(model=model, api_key=api_key, payload=payload)
        latency_ms = int((time.monotonic() - start) * 1000)
        text, raw_sources = self._extract_text_and_sources(data)
        sources = WebResearchService.normalize_sources(raw_sources)
        return BrainResponse(
            text=text,
            model=model,
            latency_ms=latency_ms,
            used_web_search=False,
            sources=sources,
        )

    def list_available_models(self) -> list[tuple[str, str]]:
        """Query Google's live /v1beta/models endpoint for generateContent models."""
        api_key = self._require_key()
        request = urllib.request.Request(
            f"{_API_BASE}?pageSize=100",
            method="GET",
            headers={"x-goog-api-key": api_key},
        )
        ctx = ssl.create_default_context()
        try:
            with urllib.request.urlopen(request, timeout=self._timeout, context=ctx) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
        except urllib.error.HTTPError as exc:
            self._raise_for_http_error(exc, api_key)
            raise
        except socket.timeout as exc:
            raise BrainError("timeout", "Timed out listing Gemini models.") from exc
        except urllib.error.URLError as exc:
            reason = redact_text(str(exc.reason)).replace(api_key, "[REDACTED]")
            raise BrainError("network_error", f"Could not reach Gemini API: {reason}") from exc

        models: list[tuple[str, str]] = []
        for entry in data.get("models") or []:
            if not isinstance(entry, dict):
                continue
            methods = entry.get("supportedGenerationMethods") or []
            if "generateContent" not in methods:
                continue
            raw_name = str(entry.get("name") or "").strip()
            model_id = raw_name.removeprefix("models/")
            if not model_id or not model_id.startswith("gemini"):
                continue
            display = str(entry.get("displayName") or model_id).strip()
            models.append((model_id, f"{display} ({model_id})"))
        return models

    def test_connection(self, model: str = DEFAULT_GEMINI_MODEL) -> tuple[bool, str]:
        """Verify API key validity and model reachability with a minimal prompt."""
        try:
            response = self.generate(
                turns=[ConversationTurn(role="user", text="Reply with only: RYNIS OK")],
                system_instruction="You are RYNIS. Reply briefly as instructed.",
                model=model,
                temperature=0.0,
                max_output_tokens=24,
                enable_web_search=False,
            )
            return True, f"Connected to {response.model} ({response.latency_ms} ms)."
        except BrainError as exc:
            return False, str(exc)

    def _post_json(self, *, model: str, api_key: str, payload: dict[str, Any]) -> dict[str, Any]:
        safe_model = model.strip()
        if not safe_model or "/" in safe_model or ".." in safe_model:
            raise BrainError("invalid_model", f"Invalid Gemini model name: {model!r}")

        url = f"{_API_BASE}/{safe_model}:generateContent"
        body = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            url,
            data=body,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "x-goog-api-key": api_key,
            },
        )
        ctx = ssl.create_default_context()
        try:
            with urllib.request.urlopen(request, timeout=self._timeout, context=ctx) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
            return json.loads(raw)
        except urllib.error.HTTPError as exc:
            self._raise_for_http_error(exc, api_key)
            raise  # unreachable
        except socket.timeout as exc:
            raise BrainError("timeout", "Gemini API request timed out. Check your connection and retry.") from exc
        except urllib.error.URLError as exc:
            reason = redact_text(str(exc.reason)).replace(api_key, "[REDACTED]")
            raise BrainError(
                "network_error",
                f"Could not reach Gemini API (check internet connection): {reason}",
            ) from exc
        except json.JSONDecodeError as exc:
            raise BrainError("invalid_response", f"Gemini returned invalid JSON: {exc}") from exc

    @staticmethod
    def _raise_for_http_error(exc: urllib.error.HTTPError, api_key: str) -> None:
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
            if "api key" in detail.lower() or status == 401:
                raise BrainError(
                    "invalid_key",
                    "Gemini API key was rejected (401/403). Verify GEMINI_API_KEY in .env.",
                    status,
                )
            raise BrainError("forbidden", f"Gemini API access denied ({status}): {detail}", status)
        if status == 429:
            raise BrainError(
                "rate_limited",
                "Gemini API rate limit or quota exceeded (429). Wait a moment and retry.",
                status,
            )
        if status == 404:
            raise BrainError(
                "model_not_found",
                f"Gemini model not found (404): {detail or 'Model unavailable.'} "
                "Click 'Refresh Models' in Settings -> AI Brain (Gemini) to select an active model.",
                status,
            )
        raise BrainError(
            "api_error",
            f"Gemini API error ({status}): {detail or 'Request failed.'}",
            status,
        )

    @staticmethod
    def _extract_text_and_sources(
        data: dict[str, Any],
        allow_empty: bool = False,
    ) -> tuple[str, list[dict[str, str]]]:
        candidates = data.get("candidates") or []
        if not candidates:
            feedback = data.get("promptFeedback") or {}
            block_reason = feedback.get("blockReason")
            if block_reason:
                raise BrainError(
                    "safety_blocked",
                    f"Request was blocked by Gemini safety policy ({block_reason}).",
                )
            if allow_empty:
                return "", []
            raise BrainError("empty_response", "Gemini returned no response candidates.")

        first = candidates[0]
        finish_reason = str(first.get("finishReason") or "")
        if finish_reason == "SAFETY":
            raise BrainError(
                "safety_blocked",
                "Response was stopped by Gemini safety filters. Try rephrasing your question.",
            )

        content = first.get("content") or {}
        parts = content.get("parts") or []
        text_chunks = [str(p.get("text")) for p in parts if isinstance(p, dict) and p.get("text")]
        reply_text = "\n".join(text_chunks).strip()
        if not reply_text and not allow_empty:
            raise BrainError("empty_response", "Gemini returned an empty response body.")

        # Extract verified grounding web citations when present
        raw_sources: list[dict[str, str]] = []
        grounding = first.get("groundingMetadata") or {}
        for chunk in grounding.get("groundingChunks") or []:
            web = chunk.get("web") if isinstance(chunk, dict) else None
            if isinstance(web, dict) and web.get("uri"):
                raw_sources.append(
                    {
                        "title": str(web.get("title") or ""),
                        "url": str(web.get("uri") or ""),
                    }
                )
        return reply_text, raw_sources
