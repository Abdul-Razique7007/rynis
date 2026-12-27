"""Privacy & sensitivity heuristics for Screen Vision.

Never silently records or uploads screenshots; flags password managers,
credentials, banking, sign-in, and private browsing windows before capture.
"""

from __future__ import annotations

_SENSITIVE_PROCESSES = (
    "1password",
    "bitwarden",
    "keepass",
    "lastpass",
    "dashlane",
    "keychain",
    "credential",
)

_SENSITIVE_TITLE_KEYWORDS = (
    "password",
    "passcode",
    "pin code",
    "sign in",
    "sign-in",
    "log in",
    "login",
    "two-factor",
    "2fa",
    "authenticator",
    "credential",
    "secret key",
    "api key",
    "recovery phrase",
    "seed phrase",
    "incognito",
    "inprivate",
    "private browsing",
    "banking",
    "credit card",
    "checkout",
    "payment",
    ".env",
    "bitwarden",
    "1password",
    "keepass",
    "lastpass",
)


def check_sensitive_window(title: str, process_name: str = "") -> tuple[bool, str]:
    """Return (is_sensitive, reason) for a visible window title/process."""
    proc_low = process_name.lower()
    title_low = title.lower()

    for token in _SENSITIVE_PROCESSES:
        if token in proc_low:
            return True, f"Sensitive application detected ({process_name})."

    for keyword in _SENSITIVE_TITLE_KEYWORDS:
        if keyword in title_low:
            return True, f"Window title mentions sensitive content ('{keyword}')."

    return False, ""
