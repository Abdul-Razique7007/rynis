"""100% offline Windows SAPI fallback TTS with voice, rate & volume support.

Zero extra Python packages required and instant cancel/interrupt by terminating
the speech worker subprocess. Always raises loudly if synthesis fails.
"""

from __future__ import annotations

import base64
import logging
import os
import subprocess
import threading

from rynis.modules.voice_engine.profiles import speed_percent_to_sapi_rate

_logger = logging.getLogger(__name__)


class WindowsSAPITTSProvider:
    """Offline Windows speech synthesis supporting Male/Female SAPI voices."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[str] | None = None

    def speak_blocking(
        self,
        text: str,
        cancel_event: threading.Event | None = None,
        voice_name: str | None = None,
        speed_percent: int = 0,
        volume_percent: int = 95,
    ) -> None:
        if not text.strip():
            return
        if cancel_event is not None and cancel_event.is_set():
            return

        encoded_text = base64.b64encode(text.encode("utf-8")).decode("ascii")
        encoded_voice = base64.b64encode((voice_name or "").encode("utf-8")).decode("ascii")
        rate = speed_percent_to_sapi_rate(speed_percent)
        volume = max(0, min(100, int(volume_percent)))

        ps_script = (
            "Add-Type -AssemblyName System.Speech; "
            "$t = [System.Text.Encoding]::UTF8.GetString([System.Convert]::FromBase64String($env:RYNIS_SPEAK_B64)); "
            "$v = [System.Text.Encoding]::UTF8.GetString([System.Convert]::FromBase64String($env:RYNIS_VOICE_B64)); "
            "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
            "if ($v) { try { $s.SelectVoice($v) } catch {} }; "
            f"$s.Rate = {rate}; $s.Volume = {volume}; "
            "$s.Speak($t); $s.Dispose()"
        )
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        env = os.environ.copy()
        env["RYNIS_SPEAK_B64"] = encoded_text
        env["RYNIS_VOICE_B64"] = encoded_voice

        with self._lock:
            self._proc = subprocess.Popen(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps_script],
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                text=True,
                creationflags=creationflags,
            )
            proc = self._proc

        try:
            while proc.poll() is None:
                if cancel_event is not None and cancel_event.is_set():
                    self.stop()
                    return
                threading.Event().wait(0.05)
            if proc.returncode not in (0, None) and (cancel_event is None or not cancel_event.is_set()):
                err = (proc.stderr.read() if proc.stderr else "").strip()
                detail = err or f"exit code {proc.returncode}"
                _logger.warning("Windows SAPI failed: %s", detail)
                raise RuntimeError(f"Offline Windows SAPI failed ({detail}).")
        finally:
            with self._lock:
                if self._proc is proc:
                    self._proc = None

    def stop(self) -> None:
        with self._lock:
            proc = self._proc
            self._proc = None
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=1.5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
