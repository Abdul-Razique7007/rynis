"""QtMultimedia playback adapter plugged into the decoupled VoiceEngine.

Ensures native Windows 11 MP3 playback, selectable output speakers, monotonic
playback tokens, real Pause / Resume / Stop controls, live volume, and real
playback progress callbacks for spoken-text highlighting.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QObject, QUrl, Signal
from PySide6.QtMultimedia import QAudioDevice, QAudioOutput, QMediaDevices, QMediaPlayer


@dataclass(frozen=True)
class SpeakerDevice:
    """Discovered real Windows audio output device."""

    device_id: str
    description: str
    is_default: bool


class QtAudioPlayer(QObject):
    """Thread-safe QMediaPlayer wrapper implementing AudioPlayerProtocol."""

    _playRequested = Signal(int, str)
    _pauseRequested = Signal()
    _resumeRequested = Signal()
    _stopRequested = Signal()
    _deviceRequested = Signal(str)
    _volumeRequested = Signal(float)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._audio_output = QAudioOutput(self)
        self._audio_output.setVolume(0.95)
        self._audio_output.setMuted(False)
        self._player = QMediaPlayer(self)
        self._player.setAudioOutput(self._audio_output)

        self._token = 0
        self._active_token = 0
        self._volume = 0.95
        self._on_finished: Callable[[], None] | None = None
        self._on_error: Callable[[str], None] | None = None
        self._on_progress: Callable[[float], None] | None = None
        self._playing = False
        self._paused = False
        self._selected_device_id: str | None = None

        self._player.mediaStatusChanged.connect(self._handle_status)
        self._player.positionChanged.connect(self._handle_position)
        self._player.errorOccurred.connect(self._handle_error)
        self._playRequested.connect(self._do_play)
        self._pauseRequested.connect(self._do_pause)
        self._resumeRequested.connect(self._do_resume)
        self._stopRequested.connect(self._do_stop)
        self._deviceRequested.connect(self._do_set_device)
        self._volumeRequested.connect(self._do_set_volume)

    def set_volume(self, volume: float) -> None:
        clamped = max(0.0, min(1.0, float(volume)))
        self._volume = clamped
        self._volumeRequested.emit(clamped)

    def _do_set_volume(self, volume: float) -> None:
        self._audio_output.setVolume(volume)
        self._audio_output.setMuted(volume <= 0.001)

    @staticmethod
    def list_output_devices() -> list[SpeakerDevice]:
        default_dev = QMediaDevices.defaultAudioOutput()
        default_id = bytes(default_dev.id()).decode("utf-8", errors="replace") if not default_dev.isNull() else ""
        devices: list[SpeakerDevice] = []
        for dev in QMediaDevices.audioOutputs():
            dev_id = bytes(dev.id()).decode("utf-8", errors="replace")
            devices.append(
                SpeakerDevice(
                    device_id=dev_id,
                    description=dev.description() or "Unknown Output",
                    is_default=(dev_id == default_id),
                )
            )
        return devices

    def active_output_name(self) -> str:
        dev: QAudioDevice = self._audio_output.device()
        if dev.isNull():
            return "No Speaker Detected"
        return dev.description() or "Default Audio Output"

    def set_output_device(self, device_id: str | None) -> None:
        self._selected_device_id = device_id
        self._deviceRequested.emit(device_id or "")

    def _do_set_device(self, device_id: str) -> None:
        if not device_id:
            default_dev = QMediaDevices.defaultAudioOutput()
            if not default_dev.isNull():
                self._audio_output.setDevice(default_dev)
            return
        for dev in QMediaDevices.audioOutputs():
            if bytes(dev.id()).decode("utf-8", errors="replace") == device_id:
                self._audio_output.setDevice(dev)
                return
        default_dev = QMediaDevices.defaultAudioOutput()
        if not default_dev.isNull():
            self._audio_output.setDevice(default_dev)

    def play_file(
        self,
        path: Path,
        on_finished: Callable[[], None] | None = None,
        on_error: Callable[[str], None] | None = None,
        on_progress: Callable[[float], None] | None = None,
    ) -> None:
        self._token += 1
        token = self._token
        self._on_finished = on_finished
        self._on_error = on_error
        self._on_progress = on_progress
        self._playing = True
        self._paused = False
        self._playRequested.emit(token, str(path))

    def pause(self) -> None:
        if self._playing and not self._paused:
            self._paused = True
            self._pauseRequested.emit()

    def resume(self) -> None:
        if self._playing and self._paused:
            self._paused = False
            self._resumeRequested.emit()

    def stop(self) -> None:
        self._token += 1
        self._playing = False
        self._paused = False
        self._stopRequested.emit()

    def is_playing(self) -> bool:
        return self._playing

    def is_paused(self) -> bool:
        return self._paused

    def _do_play(self, token: int, file_path: str) -> None:
        if token != self._token:
            return
        self._active_token = token
        self._audio_output.setVolume(self._volume)
        self._audio_output.setMuted(self._volume <= 0.001)
        self._player.stop()
        self._player.setSource(QUrl.fromLocalFile(file_path))
        self._player.play()

    def _do_pause(self) -> None:
        if self._player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self._player.pause()

    def _do_resume(self) -> None:
        if self._player.playbackState() == QMediaPlayer.PlaybackState.PausedState:
            self._player.play()

    def _do_stop(self) -> None:
        self._active_token = self._token
        self._player.stop()
        self._player.setSource(QUrl())
        self._on_finished = None
        self._on_error = None
        self._on_progress = None

    def _handle_position(self, position_ms: int) -> None:
        if self._active_token != self._token or self._on_progress is None:
            return
        dur = self._player.duration()
        if dur > 0:
            self._on_progress(max(0.0, min(1.0, position_ms / float(dur))))

    def _handle_status(self, status: QMediaPlayer.MediaStatus) -> None:
        if self._active_token != self._token:
            return
        if status == QMediaPlayer.MediaStatus.EndOfMedia:
            self._playing = False
            self._paused = False
            if self._on_progress is not None:
                self._on_progress(1.0)
            cb = self._on_finished
            self._on_finished = None
            self._on_error = None
            self._on_progress = None
            if cb is not None:
                cb()
        elif status == QMediaPlayer.MediaStatus.InvalidMedia:
            self._playing = False
            self._paused = False
            err_cb = self._on_error
            self._on_error = None
            self._on_finished = None
            self._on_progress = None
            if err_cb is not None:
                err_cb("Invalid or unreadable synthesized audio file.")

    def _handle_error(self, _error: QMediaPlayer.Error, error_string: str) -> None:
        if self._active_token != self._token:
            return
        self._playing = False
        self._paused = False
        err_cb = self._on_error
        self._on_error = None
        self._on_finished = None
        self._on_progress = None
        if err_cb is not None:
            err_cb(error_string or "QtMultimedia playback error.")
