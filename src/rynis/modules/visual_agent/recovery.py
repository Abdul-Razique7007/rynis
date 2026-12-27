"""Intelligent Failure Recovery Advisor — diagnoses errors & suggests real alternatives."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RecoveryDiagnosis:
    category: str
    explanation: str
    alternative: str
    user_action: str
    can_retry: bool


class FailureRecoveryAdvisor:
    """Classifies automation failures honestly instead of casually refusing."""

    @staticmethod
    def diagnose(error_text: str) -> RecoveryDiagnosis:
        low = error_text.strip().lower()

        if "pc control is off" in low:
            return RecoveryDiagnosis(
                category="control_disabled",
                explanation="PC Control safety toggle is currently OFF.",
                alternative="Read-only inspection and planning remain available.",
                user_action="Click 'PC: OFF' in the top bar (or 'Enable Control' in PC Control).",
                can_retry=True,
            )
        if "permission" in low:
            return RecoveryDiagnosis(
                category="missing_permission",
                explanation="Required scoped permission has not been granted yet.",
                alternative="Grant temporary permission for this single task only.",
                user_action="Open 'Rec & Perms' or approve the permission dialog when prompted.",
                can_retry=True,
            )
        if "encoder" in low or "ffmpeg" in low or "opencv" in low:
            return RecoveryDiagnosis(
                category="missing_encoder",
                explanation="No real MP4 video encoder (ffmpeg / opencv / imageio-ffmpeg) is installed.",
                alternative="Screenshot capture & Vision analysis still work without an encoder.",
                user_action="Run: D:\\Rynis\\.venv\\Scripts\\pip.exe install \"imageio[ffmpeg]\"",
                can_retry=False,
            )
        if "whatsapp desktop is not installed" in low:
            return RecoveryDiagnosis(
                category="whatsapp_not_installed",
                explanation="WhatsApp Desktop app was not found via Get-StartApps or Start Menu.",
                alternative="Use WhatsApp Web (https://web.whatsapp.com) in your default browser.",
                user_action="Approve opening WhatsApp Web or install WhatsApp from Microsoft Store.",
                can_retry=True,
            )
        if "logged out" in low or "qr" in low or "sign in" in low:
            return RecoveryDiagnosis(
                category="login_required",
                explanation="The application requires user sign-in or QR linking.",
                alternative="RYNIS never bypasses authentication.",
                user_action="Complete sign-in / QR scan directly inside the app window, then retry.",
                can_retry=False,
            )
        if "not found" in low and ("application" in low or "app" in low):
            return RecoveryDiagnosis(
                category="missing_app",
                explanation="The requested application was not found in Start Menu, Desktop, App Paths, or Get-StartApps.",
                alternative="Try refreshing the app registry or opening the web version in your browser.",
                user_action="Click 'Refresh App Registry' or verify the app is installed on Windows.",
                can_retry=True,
            )
        if "focus" in low or "foreground" in low:
            return RecoveryDiagnosis(
                category="focus_lost",
                explanation="Target application lost window focus, so RYNIS stopped safely to avoid typing into the wrong app.",
                alternative="Re-focus the target window before retrying the action.",
                user_action="Bring the intended window to the front and retry.",
                can_retry=True,
            )
        if "disk" in low:
            return RecoveryDiagnosis(
                category="low_disk",
                explanation="Insufficient free disk space to safely save the recording/file.",
                alternative="Choose another drive in 'Save Folder' inside Rec & Perms.",
                user_action="Free at least 250 MB or switch recordings folder to another drive.",
                can_retry=False,
            )
        if "unexpected" in low or "no visual" in low:
            return RecoveryDiagnosis(
                category="unexpected_screen_change",
                explanation="The desktop did not respond as expected after the action.",
                alternative="Capture a fresh screenshot and inspect via Screen Vision or adjust the target element.",
                user_action="Check the open window visually before continuing.",
                can_retry=True,
            )
        if "denied" in low or "cancelled" in low:
            return RecoveryDiagnosis(
                category="user_denied",
                explanation="Action was cancelled or denied by the user.",
                alternative="No action was taken.",
                user_action="Re-run when you are ready to approve.",
                can_retry=False,
            )
        if "uiautomation" in low or "pywinauto" in low:
            return RecoveryDiagnosis(
                category="missing_uia",
                explanation="Optional Windows UI Automation package is not installed.",
                alternative="Falling back to Gemini Vision visual grounding & Win32 window checks.",
                user_action="Optionally install 'pip install uiautomation' for direct UIA tree inspection.",
                can_retry=False,
            )

        return RecoveryDiagnosis(
            category="unknown",
            explanation=error_text or "An unexpected error occurred.",
            alternative="Inspect the execution log & active screen to diagnose further.",
            user_action="Review the error details and retry if safe.",
            can_retry=False,
        )
