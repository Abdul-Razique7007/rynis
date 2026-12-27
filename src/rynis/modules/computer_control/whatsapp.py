"""Real WhatsApp Desktop & WhatsApp Web automation controller (approval-gated).

Safety & honesty guarantees:
- Detects real WhatsApp Desktop installation (Get-StartApps UWP AppID, Start Menu
  shortcut, local exe, or `whatsapp:` protocol).
- Falls back to offering WhatsApp Web ONLY when Desktop is not installed (or requested).
- NEVER sends a message without explicit user confirmation of recipient + message.
- NEVER falsely claims a message was sent/delivered without real verification.
"""

from __future__ import annotations

import threading
import time
import webbrowser
from dataclasses import dataclass

from rynis.modules.computer_control.app_registry import WindowsAppRegistry, has_uri_protocol
from rynis.modules.computer_control.apps_windows import focus_window
from rynis.modules.computer_control.input_win32 import execute_shortcut, press_key, type_text
from rynis.modules.screen_vision.windows_inspector import get_active_window, list_visible_windows

WHATSAPP_WEB_URL = "https://web.whatsapp.com"


@dataclass(frozen=True)
class WhatsAppStatus:
    installed: bool
    launch_kind: str  # "uwp" | "exe" | "shortcut" | "uri" | "none"
    target: str
    is_running: bool
    window_title: str
    login_state: str  # "likely_logged_in" | "likely_logged_out" | "unknown"
    web_running: bool = False


@dataclass(frozen=True)
class WhatsAppDraft:
    contact: str
    message: str
    use_web: bool
    confirmation_prompt: str


class WhatsAppController:
    """Real Windows WhatsApp detection, launcher & approval-gated message sender."""

    def __init__(self, registry: WindowsAppRegistry) -> None:
        self._registry = registry

    def detect_status(self) -> WhatsAppStatus:
        rec = self._registry.find("whatsapp")
        installed = rec is not None
        launch_kind = rec.kind if rec else "none"
        target = rec.target if rec else ""

        if not installed and has_uri_protocol("whatsapp"):
            installed = True
            launch_kind = "uri"
            target = "whatsapp:"

        is_running = False
        web_running = False
        win_title = ""
        login_state = "unknown"
        for w in list_visible_windows():
            tl = w.title.lower()
            pl = w.process_name.lower()
            if "whatsapp" in tl or "whatsapp" in pl:
                win_title = w.title
                if any(b in pl for b in ("chrome", "msedge", "firefox", "brave")):
                    web_running = True
                else:
                    is_running = True
                if any(k in tl for k in ("sign in", "log in", "login", "qr", "link device")):
                    login_state = "likely_logged_out"
                else:
                    login_state = "likely_logged_in"
                break

        return WhatsAppStatus(
            installed=installed,
            launch_kind=launch_kind,
            target=target,
            is_running=is_running,
            window_title=win_title,
            login_state=login_state,
            web_running=web_running,
        )

    def open_whatsapp(self, *, allow_web_fallback: bool = False) -> tuple[bool, str, bool]:
        """Open real WhatsApp Desktop if installed, else explain/offer WhatsApp Web."""
        status = self.detect_status()
        if status.is_running:
            win = next((w for w in list_visible_windows() if "whatsapp" in w.title.lower() or "whatsapp" in w.process_name.lower()), None)
            if win is not None:
                ok_f, msg_f = focus_window(win)
                return ok_f, f"WhatsApp is already running. {msg_f}", ok_f

        if status.installed:
            if status.launch_kind == "uri":
                try:
                    import os

                    os.startfile("whatsapp:")  # type: ignore[attr-defined]
                except Exception as exc:
                    return False, f"Failed to launch WhatsApp via URI: {exc}", False
                time.sleep(2.5)
                after = self.detect_status()
                if after.is_running:
                    return True, f"Opened WhatsApp Desktop (verified: '{after.window_title}').", True
                return False, "Launched 'whatsapp:' URI, but no WhatsApp Desktop window was detected.", False
            return self._registry.launch("whatsapp", verify_timeout_s=6.0)

        if not allow_web_fallback:
            return (
                False,
                "WhatsApp Desktop is not installed on this PC. Would you like me to open WhatsApp Web "
                "(https://web.whatsapp.com) instead?",
                False,
            )
        try:
            webbrowser.open(WHATSAPP_WEB_URL, new=2)
            time.sleep(2.0)
            return (
                True,
                "WhatsApp Desktop is not installed — opened WhatsApp Web in your default browser. "
                "Please sign in via QR code if not already logged in.",
                False,  # Web page load/login cannot be confirmed without inspecting tab
            )
        except Exception as exc:
            return False, f"Could not open WhatsApp Web: {exc}", False

    def prepare_message(self, contact: str, message: str) -> tuple[WhatsAppDraft | None, str]:
        c = contact.strip()
        m = message.strip()
        if not c:
            return None, "Recipient contact name is required."
        if not m:
            return None, "Message text cannot be empty."
        status = self.detect_status()
        use_web = not status.installed
        mode_lbl = "WhatsApp Web" if use_web else "WhatsApp Desktop"
        prompt = (
            f"Confirm sending message via {mode_lbl}:\n\n"
            f"Recipient: {c}\n"
            f"Message: {m}\n\n"
            "Send this message now?"
        )
        return WhatsAppDraft(contact=c, message=m, use_web=use_web, confirmation_prompt=prompt), ""

    def send_prepared_message(
        self,
        draft: WhatsAppDraft,
        *,
        confirmed: bool = False,
        cancel_event: threading.Event | None = None,
    ) -> tuple[bool, str, bool]:
        """Execute sending ONLY after explicit user confirmation.

        Returns honest `(ok, message, verified)` — never claims delivery without
        real confirmation of the opened chat/message state.
        """
        if not confirmed:
            return False, "Blocked: WhatsApp message cannot be sent without explicit user confirmation.", False

        status = self.detect_status()
        if not (status.is_running or status.web_running):
            ok_open, msg_open, _ver = self.open_whatsapp(allow_web_fallback=draft.use_web)
            if not ok_open:
                return False, f"Cannot send message — {msg_open}", False
            time.sleep(1.5)
            status = self.detect_status()

        if status.login_state == "likely_logged_out":
            return (
                False,
                "WhatsApp appears to be logged out (sign-in / QR screen detected). "
                "Please log in first before asking RYNIS to send a message.",
                False,
            )

        # Ensure WhatsApp window is focused before sending keystrokes
        target_win = next(
            (w for w in list_visible_windows() if "whatsapp" in w.title.lower() or "whatsapp" in w.process_name.lower()),
            None,
        )
        if target_win is None:
            return False, "WhatsApp window was not found to focus.", False
        focus_window(target_win)
        time.sleep(0.45)

        fg = get_active_window()
        if fg is None or "whatsapp" not in (fg.title + " " + fg.process_name).lower():
            return (
                False,
                "Stopped safely: WhatsApp window is not focused, so no keystrokes were typed into another app.",
                False,
            )

        try:
            # 1. Search contact (Ctrl+F works in both WhatsApp Desktop & Web)
            execute_shortcut("ctrl+f")
            time.sleep(0.35)
            execute_shortcut("ctrl+a")
            type_text(draft.contact, cancel_event=cancel_event, delay_ms=10)
            time.sleep(0.85)
            press_key("enter")
            time.sleep(0.75)

            # Re-verify WhatsApp is still the active window before typing the message!
            fg2 = get_active_window()
            if fg2 is None or "whatsapp" not in (fg2.title + " " + fg2.process_name).lower():
                return (
                    False,
                    "Stopped safely: focus left WhatsApp before composing the message.",
                    False,
                )

            # 2. Compose & send message
            type_text(draft.message, cancel_event=cancel_event, delay_ms=10)
            if cancel_event is not None and cancel_event.is_set():
                return False, "Cancelled before pressing Enter to send.", False
            time.sleep(0.25)
            press_key("enter")
            time.sleep(0.5)
        except Exception as exc:
            return False, f"WhatsApp automation failed while sending: {exc}", False

        # Honest verification: we verified the window stayed focused and keys fired,
        # but we CANNOT confirm server/UI message bubble delivery without screenshot OCR!
        return (
            True,
            f"Typed recipient '{draft.contact}' and message into WhatsApp and pressed Enter. "
            "Delivery could NOT be independently confirmed automatically — please verify visually "
            "(or use Screen Vision > Analyze Screen to check).",
            False,
        )

    def stage_chat_and_message(
        self,
        contact: str,
        message: str,
        *,
        allow_web_fallback: bool = True,
        cancel_event: threading.Event | None = None,
    ) -> tuple[bool, str, bool]:
        """Open WhatsApp, search contact, verify WhatsApp stays focused, and type message WITHOUT sending.

        Returns `(ok, message, contact_verified)`.
        """
        c = contact.strip()
        m = message.strip()
        if not c or not m:
            return False, "Both contact name and message text are required.", False

        status = self.detect_status()
        if not (status.is_running or status.web_running):
            ok_open, msg_open, _ver = self.open_whatsapp(allow_web_fallback=allow_web_fallback)
            if not ok_open:
                return False, msg_open, False
            time.sleep(1.8)
            status = self.detect_status()

        if status.login_state == "likely_logged_out":
            return (
                False,
                "WhatsApp appears logged out (QR / Sign-in screen detected). Log in first, then retry.",
                False,
            )

        win = next(
            (w for w in list_visible_windows() if "whatsapp" in w.title.lower() or "whatsapp" in w.process_name.lower()),
            None,
        )
        if win is None:
            return False, "WhatsApp window not found — cannot search contact safely.", False

        focus_window(win)
        time.sleep(0.45)
        fg = get_active_window()
        if fg is None or "whatsapp" not in (fg.title + " " + fg.process_name).lower():
            return False, "Stopped safely: WhatsApp window could not be focused.", False

        try:
            execute_shortcut("ctrl+f")
            time.sleep(0.35)
            execute_shortcut("ctrl+a")
            type_text(c, cancel_event=cancel_event, delay_ms=10)
            time.sleep(0.95)
            press_key("enter")
            time.sleep(0.85)

            fg2 = get_active_window()
            if fg2 is None or "whatsapp" not in (fg2.title + " " + fg2.process_name).lower():
                return False, "Focus left WhatsApp after selecting contact — aborted safely.", False

            # Honest contact check: Desktop/Web window title sometimes reflects active chat name
            contact_verified = c.lower() in fg2.title.lower()

            type_text(m, cancel_event=cancel_event, delay_ms=10)
            time.sleep(0.25)
        except Exception as exc:
            return False, f"Failed staging WhatsApp message: {exc}", False

        if contact_verified:
            return (
                True,
                f"Opened chat matching '{c}' (title verified) and typed '{m}' WITHOUT sending.",
                True,
            )
        return (
            True,
            f"Searched '{c}' in WhatsApp and typed '{m}' WITHOUT sending. "
            "Please visually verify the recipient chat header matches your intended contact before approving Send.",
            False,
        )

    def attach_and_send_with_approval(
        self,
        *,
        contact: str,
        message: str,
        attachment_path: str | None = None,
        copy_file_to_clipboard=None,
        confirmed: bool = False,
        cancel_event: threading.Event | None = None,
    ) -> tuple[bool, str, bool]:
        """Attach optional MP4 (via clipboard file paste) and press Enter ONLY after final confirmation."""
        if not confirmed:
            return (
                False,
                "Blocked: Final Send Confirmation is required before sending any message or MP4 attachment.",
                False,
            )
        win = next(
            (w for w in list_visible_windows() if "whatsapp" in w.title.lower() or "whatsapp" in w.process_name.lower()),
            None,
        )
        if win is None:
            return False, "WhatsApp window is no longer open.", False
        focus_window(win)
        time.sleep(0.4)
        fg = get_active_window()
        if fg is None or "whatsapp" not in (fg.title + " " + fg.process_name).lower():
            return False, "Stopped safely: WhatsApp window is not focused.", False

        try:
            if attachment_path and copy_file_to_clipboard is not None:
                from pathlib import Path

                p = Path(attachment_path)
                if not p.is_file():
                    return False, f"Attachment MP4 not found: {p}", False
                copied = bool(copy_file_to_clipboard(str(p)))
                if not copied:
                    return False, "Failed to stage MP4 file onto clipboard for WhatsApp attachment.", False
                time.sleep(0.25)
                execute_shortcut("ctrl+v")
                time.sleep(1.5)  # Allow WhatsApp video attachment preview modal to load
                fg_check = get_active_window()
                if fg_check is None or "whatsapp" not in (fg_check.title + " " + fg_check.process_name).lower():
                    return False, "Stopped safely: focus left WhatsApp while attaching video.", False
                if cancel_event is not None and cancel_event.is_set():
                    return False, "Cancelled before sending attachment.", False
                press_key("enter")
                time.sleep(0.7)
            else:
                if cancel_event is not None and cancel_event.is_set():
                    return False, "Cancelled before pressing Enter to send.", False
                press_key("enter")
                time.sleep(0.5)
        except Exception as exc:
            return False, f"WhatsApp send failed: {exc}", False

        attach_note = f" + attachment '{attachment_path}'" if attachment_path else ""
        return (
            True,
            f"Send keystroke executed in WhatsApp for '{contact}' ('{message}'{attach_note}). "
            "Delivery cannot be verified automatically — please confirm visually in WhatsApp.",
            False,
        )
