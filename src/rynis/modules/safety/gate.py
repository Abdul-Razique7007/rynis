"""Zero-trust Safety Gate enforcing permissions, path allowlists & emergency stop."""

from __future__ import annotations

import threading
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path


class RiskLevel(str, Enum):
    """Risk classification for every desktop control action."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


@dataclass(frozen=True)
class SafetyDecision:
    """Result returned before any side-effecting desktop action executes."""

    allowed: bool
    requires_confirmation: bool
    risk: RiskLevel
    reason: str


@dataclass(frozen=True)
class AuditRecord:
    """Immutable safety decision audit entry."""

    action: str
    risk: str
    decision: str  # "allow" | "confirm" | "deny"
    reason: str
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


def default_approved_roots(project_data_dir: Path | None = None) -> list[Path]:
    """Safe user-owned directories allowed for file/folder automation (OneDrive-aware)."""
    home = Path.home()
    roots: list[Path] = [
        home / "Downloads",
        home / "Documents",
        home / "Desktop",
        home / "Pictures",
    ]
    # Include OneDrive-redirected Desktop/Documents/Pictures when present on Windows 11
    import os

    for env_key in ("OneDriveConsumer", "OneDrive", "OneDriveCommercial"):
        od = os.environ.get(env_key, "").strip()
        if od:
            for sub in ("Desktop", "Documents", "Pictures"):
                cand = Path(od) / sub
                if cand.exists():
                    roots.append(cand)
    if project_data_dir is not None:
        roots.append(project_data_dir)
    seen: set[str] = set()
    unique: list[Path] = []
    for r in roots:
        res = r.resolve()
        k = str(res).lower()
        if k not in seen:
            seen.add(k)
            unique.append(res)
    return unique


_FORBIDDEN_FILENAMES = frozenset({".env", ".env.local", "credentials.json", "id_rsa", "id_ed25519"})


class SafetyGate:
    """Central zero-trust guard invoked before every PC Control action."""

    def __init__(
        self,
        approved_roots: list[Path] | None = None,
        project_data_dir: Path | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self._approved_roots: list[Path] = [
            p.resolve() for p in (approved_roots or default_approved_roots(project_data_dir))
        ]
        self._control_enabled = False
        self._emergency_stop = False
        self._audit: deque[AuditRecord] = deque(maxlen=200)

    @property
    def approved_roots(self) -> list[Path]:
        with self._lock:
            return list(self._approved_roots)

    @property
    def control_enabled(self) -> bool:
        with self._lock:
            return self._control_enabled

    @property
    def emergency_stop_active(self) -> bool:
        with self._lock:
            return self._emergency_stop

    @property
    def audit_log(self) -> list[AuditRecord]:
        with self._lock:
            return list(self._audit)

    def set_control_enabled(self, enabled: bool) -> None:
        with self._lock:
            self._control_enabled = bool(enabled)
        self._record("control_toggle", RiskLevel.LOW, "allow", f"PC Control set to {'ON' if enabled else 'OFF'}.")

    def set_emergency_stop(self, active: bool) -> None:
        with self._lock:
            self._emergency_stop = bool(active)
            if active:
                self._control_enabled = False
        self._record(
            "emergency_stop",
            RiskLevel.CRITICAL if active else RiskLevel.LOW,
            "deny" if active else "allow",
            "Emergency STOP engaged — all PC actions halted." if active else "Emergency STOP released.",
        )

    def set_approved_roots(self, roots: list[Path]) -> None:
        with self._lock:
            self._approved_roots = [Path(r).resolve() for r in roots]

    def is_path_approved(self, target: Path) -> tuple[bool, str]:
        """Strictly verify target resolves inside an approved root and is not sensitive."""
        try:
            resolved = target.expanduser().resolve()
        except Exception as exc:
            return False, f"Invalid path: {exc}"

        if resolved.name.lower() in _FORBIDDEN_FILENAMES or resolved.name.lower().endswith((".key", ".pem")):
            return False, f"Access blocked for sensitive file '{resolved.name}'."

        # Block Windows system directories even if somehow misconfigured
        win_dir = Path("C:/Windows").resolve()
        if resolved == win_dir or win_dir in resolved.parents:
            return False, "System directory access (C:\\Windows) is forbidden."

        with self._lock:
            roots = list(self._approved_roots)

        for root in roots:
            if resolved == root or root in resolved.parents:
                return True, f"Inside approved root: {root}"
        return False, f"Path '{resolved}' is outside user-approved folders."

    def evaluate(
        self,
        *,
        action_name: str,
        risk: RiskLevel,
        requires_confirmation: bool = False,
        target_path: Path | None = None,
        reason_hint: str = "",
        confirmed: bool = False,
    ) -> SafetyDecision:
        """Evaluate whether a desktop control action may execute now."""
        with self._lock:
            stopped = self._emergency_stop
            enabled = self._control_enabled

        if stopped:
            return self._deny(action_name, risk, "Blocked: Emergency STOP is active.")
        if not enabled:
            return self._deny(action_name, risk, "Blocked: PC Control is OFF. Enable Control in PC Control dashboard.")
        if risk == RiskLevel.CRITICAL and not confirmed:
            return self._deny(action_name, risk, reason_hint or "Critical action denied by zero-trust safety policy.")

        if target_path is not None:
            ok, path_msg = self.is_path_approved(target_path)
            if not ok:
                return self._deny(action_name, RiskLevel.CRITICAL, path_msg)

        if requires_confirmation and not confirmed:
            msg = reason_hint or f"Action '{action_name}' requires explicit user confirmation."
            self._record(action_name, risk, "confirm", msg)
            return SafetyDecision(False, True, risk, msg)

        msg = reason_hint or "Allowed by Safety Gate."
        self._record(action_name, risk, "allow", msg)
        return SafetyDecision(True, False, risk, msg)

    def _deny(self, action_name: str, risk: RiskLevel, reason: str) -> SafetyDecision:
        self._record(action_name, risk, "deny", reason)
        return SafetyDecision(False, False, risk, reason)

    def _record(self, action: str, risk: RiskLevel, decision: str, reason: str) -> None:
        with self._lock:
            self._audit.appendleft(
                AuditRecord(action=action, risk=risk.value, decision=decision, reason=reason)
            )
