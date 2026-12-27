"""Central Unified Tool Registry exposing every genuinely implemented RYNIS tool to Gemini.

Provides:
- Single source of truth for Gemini `function_declarations`
- Per-tool metadata: unique name, category, description, schema, permission scope,
  timeout, real availability check, execution handler & honest verification flag
- Live telemetry & call log powering the Developer Tool Debugger Panel
- ZERO fake tools — every entry wraps an actual implemented backend method
"""

from __future__ import annotations

import concurrent.futures
import logging
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from rynis.modules.safety.permissions import PermissionScope

_logger = logging.getLogger(__name__)

ToolHandler = Callable[[dict[str, Any]], dict[str, Any]]
AvailabilityCheck = Callable[[], tuple[bool, str]]


@dataclass(frozen=True)
class ToolSpec:
    """Declarative specification for one real Gemini-callable RYNIS tool."""

    name: str
    category: str
    description: str
    parameters: dict[str, Any]
    permission_scope: PermissionScope | None
    timeout_seconds: float
    handler: ToolHandler
    availability_check: AvailabilityCheck | None = None
    requires_final_confirmation: bool = False

    def is_available(self) -> tuple[bool, str]:
        if self.availability_check is None:
            return True, "Ready"
        try:
            return self.availability_check()
        except Exception as exc:
            return False, f"Unavailable ({exc})"

    def to_gemini_declaration(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "parameters": self.parameters,
        }


@dataclass(frozen=True)
class ToolCallRecord:
    """Recorded execution snapshot for Developer Debugger inspection."""

    tool_name: str
    args: dict[str, Any]
    result: dict[str, Any]
    ok: bool
    verified: bool
    error: str
    duration_ms: int
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class CentralToolRegistry:
    """Central registry connecting ALL real RYNIS capabilities to Gemini function calling."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._tools: dict[str, ToolSpec] = {}
        self._history: deque[ToolCallRecord] = deque(maxlen=60)
        self._last_record: ToolCallRecord | None = None

    def register(self, spec: ToolSpec) -> None:
        with self._lock:
            self._tools[spec.name] = spec

    def list_specs(self) -> list[ToolSpec]:
        with self._lock:
            return sorted(self._tools.values(), key=lambda s: (s.category, s.name))

    def get(self, name: str) -> ToolSpec | None:
        with self._lock:
            return self._tools.get(name)

    def count(self) -> int:
        with self._lock:
            return len(self._tools)

    @property
    def last_record(self) -> ToolCallRecord | None:
        with self._lock:
            return self._last_record

    @property
    def history(self) -> list[ToolCallRecord]:
        with self._lock:
            return list(self._history)

    def gemini_declarations(self) -> list[dict[str, Any]]:
        """Return official Gemini `function_declarations` for every registered tool."""
        with self._lock:
            return [spec.to_gemini_declaration() for spec in self._tools.values()]

    def execute(self, name: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
        """Validate, timeout-guard, execute, log, and return honest structured tool result."""
        params = dict(args or {})
        spec = self.get(name)
        if spec is None:
            payload = {
                "ok": False,
                "verified": False,
                "tool": name,
                "message": f"Tool '{name}' is not registered in RYNIS CentralToolRegistry.",
            }
            self._record(name, params, payload, ok=False, verified=False, error=payload["message"], duration_ms=0)
            return payload

        avail, avail_note = spec.is_available()
        if not avail:
            payload = {
                "ok": False,
                "verified": False,
                "tool": name,
                "message": f"Tool '{name}' is currently unavailable: {avail_note}",
            }
            self._record(name, params, payload, ok=False, verified=False, error=avail_note, duration_ms=0)
            return payload

        start = time.monotonic()
        err_msg = ""
        try:
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                fut = pool.submit(spec.handler, params)
                result = fut.result(timeout=max(1.0, float(spec.timeout_seconds)))
            if not isinstance(result, dict):
                result = {"ok": bool(result), "verified": False, "tool": name, "message": str(result)}
            result.setdefault("tool", name)
            result.setdefault("ok", False)
            result.setdefault("verified", False)
            if not result.get("ok"):
                err_msg = str(result.get("message") or "Tool returned ok=False")
        except concurrent.futures.TimeoutError:
            err_msg = f"Tool '{name}' timed out after {spec.timeout_seconds:.1f}s."
            result = {"ok": False, "verified": False, "tool": name, "message": err_msg}
        except Exception as exc:
            err_msg = f"Tool '{name}' raised {exc.__class__.__name__}: {exc}"
            _logger.exception("CentralToolRegistry error executing %s", name)
            result = {"ok": False, "verified": False, "tool": name, "message": err_msg}

        dur_ms = int((time.monotonic() - start) * 1000)
        public_result = {k: v for k, v in result.items() if not str(k).startswith("_")}
        self._record(
            name,
            params,
            public_result,
            ok=bool(public_result.get("ok")),
            verified=bool(public_result.get("verified")),
            error=err_msg,
            duration_ms=dur_ms,
        )
        return public_result

    def _record(
        self,
        name: str,
        args: dict[str, Any],
        result: dict[str, Any],
        *,
        ok: bool,
        verified: bool,
        error: str,
        duration_ms: int,
    ) -> None:
        rec = ToolCallRecord(
            tool_name=name,
            args=dict(args),
            result={k: v for k, v in result.items() if not str(k).startswith("_")},
            ok=ok,
            verified=verified,
            error=error,
            duration_ms=duration_ms,
        )
        with self._lock:
            self._last_record = rec
            self._history.appendleft(rec)
