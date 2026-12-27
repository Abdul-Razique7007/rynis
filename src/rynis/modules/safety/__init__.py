"""Module 10: Safety and Permissions.

Provides the zero-trust `SafetyGate` and granular `PermissionManager` enforcing
Control ON/OFF, Emergency STOP, task-scoped temporary grants, approved folder
allowlists, confirmation rules, and audit logging.
"""

from rynis.modules.safety.gate import (
    AuditRecord,
    RiskLevel,
    SafetyDecision,
    SafetyGate,
    default_approved_roots,
)
from rynis.modules.safety.permissions import (
    SCOPE_LABELS,
    GrantMode,
    PermissionEvent,
    PermissionManager,
    PermissionPromptCallback,
    PermissionScope,
)

__all__ = [
    "SCOPE_LABELS",
    "AuditRecord",
    "GrantMode",
    "PermissionEvent",
    "PermissionManager",
    "PermissionPromptCallback",
    "PermissionScope",
    "RiskLevel",
    "SafetyDecision",
    "SafetyGate",
    "default_approved_roots",
]
