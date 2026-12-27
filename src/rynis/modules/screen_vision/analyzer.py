"""Decoupled Screen Vision analyzer service (no PySide6 imports).

Sends real ephemeral PNG screenshots to the configured multimodal Gemini model,
tracks in-memory analysis history & visual context, supports cancellation, and
never saves screenshots to disk or fakes responses.
"""

from __future__ import annotations

import logging
import threading
import uuid
from collections import deque
from typing import Protocol

from rynis.core.models import BrainConfig
from rynis.modules.ai_brain.providers.base import BrainError, BrainResponse
from rynis.modules.ai_brain.providers.gemini_provider import GeminiProvider
from rynis.modules.screen_vision.contracts import (
    CaptureFrame,
    VisionAction,
    VisionAnalysisRecord,
    VisionStatus,
)
from rynis.modules.screen_vision.prompts import (
    VISION_SYSTEM_INSTRUCTION,
    build_vision_prompt,
)

_logger = logging.getLogger(__name__)


class MultimodalProviderProtocol(Protocol):
    def is_configured(self) -> bool: ...

    def generate_with_image(
        self,
        *,
        prompt: str,
        image_bytes: bytes,
        mime_type: str,
        system_instruction: str,
        model: str,
        max_output_tokens: int,
        context_notes: list[str] | None = None,
    ) -> BrainResponse: ...


class ScreenVisionAnalyzer:
    """Thread-safe multimodal screen analysis & OCR orchestrator."""

    def __init__(
        self,
        config: BrainConfig,
        provider: MultimodalProviderProtocol | None = None,
    ) -> None:
        self._config = config.model_copy(deep=True)
        self._provider: MultimodalProviderProtocol = provider or GeminiProvider()
        self._lock = threading.RLock()
        self._cancel_event = threading.Event()
        self._status = VisionStatus.IDLE
        self._history: deque[VisionAnalysisRecord] = deque(maxlen=25)
        self._visual_context: list[str] = []
        self._last_error: str | None = None

    @property
    def status(self) -> VisionStatus:
        with self._lock:
            return self._status

    @property
    def last_error(self) -> str | None:
        with self._lock:
            return self._last_error

    @property
    def history(self) -> list[VisionAnalysisRecord]:
        with self._lock:
            return list(self._history)

    @property
    def is_configured(self) -> bool:
        return self._provider.is_configured()

    def update_config(self, config: BrainConfig) -> None:
        with self._lock:
            self._config = config.model_copy(deep=True)

    def cancel(self) -> None:
        """Cancel the in-flight vision analysis cleanly."""
        self._cancel_event.set()
        with self._lock:
            if self._status == VisionStatus.ANALYZING:
                self._status = VisionStatus.CANCELLED

    def reset_context(self) -> None:
        with self._lock:
            self._visual_context.clear()

    def clear_history(self) -> None:
        with self._lock:
            self._history.clear()
            self._visual_context.clear()
            self._last_error = None
            if self._status != VisionStatus.ANALYZING:
                self._status = VisionStatus.IDLE

    def analyze(
        self,
        frame: CaptureFrame,
        action: VisionAction = VisionAction.ANALYZE,
        custom_question: str = "",
    ) -> VisionAnalysisRecord:
        """Analyze an ephemeral CaptureFrame using the real Gemini vision model."""
        if not frame.png_bytes:
            raise BrainError("empty_image", "No screenshot captured yet. Capture a screen, window, or region first.")

        self._cancel_event.clear()
        with self._lock:
            cfg = self._config.model_copy(deep=True)
            context_notes = list(self._visual_context[-4:]) if action == VisionAction.ASK else []
            self._status = VisionStatus.ANALYZING
            self._last_error = None

        prompt = build_vision_prompt(action, custom_question)
        meta_header = f"Source: {frame.source_label} ({frame.width}x{frame.height})"
        if frame.window_title:
            meta_header += f" | Active Window: {frame.window_title}"
        if frame.active_app:
            meta_header += f" | App: {frame.active_app}"
        full_prompt = f"{meta_header}\n\n{prompt}"

        try:
            response = self._provider.generate_with_image(
                prompt=full_prompt,
                image_bytes=frame.png_bytes,
                mime_type="image/png",
                system_instruction=VISION_SYSTEM_INSTRUCTION,
                model=cfg.model,
                max_output_tokens=cfg.max_output_tokens,
                context_notes=context_notes,
            )
        except BrainError as exc:
            if self._cancel_event.is_set():
                raise BrainError("cancelled", "Screen analysis cancelled.") from exc
            with self._lock:
                self._status = VisionStatus.ERROR
                self._last_error = str(exc)
            _logger.warning("Screen Vision error [%s]: %s", exc.code, exc)
            raise
        except Exception as exc:
            if self._cancel_event.is_set():
                raise BrainError("cancelled", "Screen analysis cancelled.") from exc
            msg = f"Unexpected Screen Vision error: {exc}"
            with self._lock:
                self._status = VisionStatus.ERROR
                self._last_error = msg
            raise BrainError("unexpected", msg) from exc

        if self._cancel_event.is_set():
            with self._lock:
                self._status = VisionStatus.CANCELLED
            raise BrainError("cancelled", "Screen analysis cancelled.")

        ocr_text = response.text if action == VisionAction.OCR else ""
        analysis_text = "" if action == VisionAction.OCR else response.text

        record = VisionAnalysisRecord(
            record_id=uuid.uuid4().hex[:8],
            action=action,
            prompt=custom_question.strip() if action == VisionAction.ASK else action.value.replace("_", " ").title(),
            response_text=analysis_text,
            ocr_text=ocr_text,
            model=response.model,
            latency_ms=response.latency_ms,
            source_label=frame.source_label,
            window_title=frame.window_title,
        )

        with self._lock:
            self._history.appendleft(record)
            short_ctx = response.text[:350].replace("\n", " ")
            self._visual_context.append(f"Previous [{action.value}]: {short_ctx}")
            if len(self._visual_context) > 6:
                self._visual_context = self._visual_context[-6:]
            self._status = VisionStatus.COMPLETE
            self._last_error = None

        return record
