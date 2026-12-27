"""Qt controller bridging `RynisBackend` and `VoiceEngine` to all desktop UI views."""

from __future__ import annotations

import threading
import time
from collections import deque

from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice, QMimeData, QObject, QPointF, QRect, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtMultimedia import QMediaDevices

from rynis.core.backend import LauncherItem, RynisBackend
from rynis.core.tool_bootstrap import build_central_tool_registry
from rynis.core.models import (
    AnimationIntensity,
    AppearanceConfig,
    BackgroundStyle,
    BrainConfig,
    BrainStatus,
    CoreState,
    InterfaceMode,
    ModuleStatus,
    SystemSnapshot,
    TTSProviderType,
    VoiceConfig,
    VoiceMode,
    VoiceRole,
)
from rynis.modules.ai_brain.providers.base import BrainError, BrainResponse
from rynis.modules.avatar_3d import (
    AvatarConfig,
    detect_expression,
    sample_viseme,
    text_to_viseme_sequence,
)
from PySide6.QtWidgets import QMessageBox

from rynis.modules.computer_control.contracts import ActionResult, ControlPlan
from rynis.modules.desktop_ui.controllers.qt_audio_player import QtAudioPlayer, SpeakerDevice
from rynis.modules.desktop_ui.widgets.region_selector import RegionSelectorOverlay
from rynis.modules.screen_vision.contracts import (
    CaptureFrame,
    DisplayInfo,
    VisionAction,
    VisionAnalysisRecord,
    VisionStatus,
    WindowInfo,
)
from rynis.modules.screen_vision.privacy import check_sensitive_window
from rynis.modules.screen_vision.windows_inspector import (
    get_active_window,
    list_visible_windows,
)
from rynis.modules.voice_engine.audio_io import AudioDeviceError, MicrophoneDevice
from rynis.modules.voice_engine.engine import TEST_VOICE_PHRASE, VoiceCallbacks, VoiceEngine
from rynis.modules.voice_engine.profiles import InstalledSAPIVoice, detect_windows_sapi_voices
from rynis.modules.voice_engine.stt.google_stt import TranscriptionResult
from rynis.modules.memory import MemoryRecord, detect_memory_candidate
from rynis.modules.pc_intelligence.service import PCIntelligenceReport
from rynis.modules.safety.permissions import GrantMode, PermissionScope, SCOPE_LABELS
from rynis.modules.screen_vision.recorder import (
    RecordingConfig,
    RecordingLibraryItem,
    check_disk_space_ok,
    compute_target_dimensions,
    delete_recording as _delete_rec_file,
    list_recordings as _list_rec_files,
    rename_recording as _rename_rec_file,
)
from rynis.modules.task_automation.contracts import AutomationStep, AutomationTask
from rynis.modules.wake_word.detector import WakeMatch


class AppController(QObject):
    """Single source of truth for Qt views — shared across all 4 modes."""

    appearanceChanged = Signal(object)  # AppearanceConfig
    voiceConfigChanged = Signal(object)  # VoiceConfig
    brainConfigChanged = Signal(object)  # BrainConfig
    brainStatusChanged = Signal(object)  # BrainStatus
    brainThinkingChanged = Signal(bool)
    brainTestFinished = Signal(bool, str)
    brainModelsLoaded = Signal(object)  # list[tuple[str, str]]
    coreStateChanged = Signal(object, str)  # CoreState, reason
    killSwitchChanged = Signal(bool)
    chatUpdated = Signal()
    tasksUpdated = Signal()
    activityUpdated = Signal()
    telemetryUpdated = Signal(object)  # SystemSnapshot
    noticeEmitted = Signal(str, str)  # title, message

    # Thread-safe voice UI signals
    voiceLevelChanged = Signal(float)
    voiceStatusChanged = Signal(str)
    voiceSpeakingChanged = Signal(bool)
    voicePausedChanged = Signal(bool)
    speechProgressChanged = Signal(str, float)  # message_id, progress 0.0..1.0
    voiceListeningChanged = Signal(bool)
    voiceConversationChanged = Signal(bool)
    voiceMuteChanged = Signal(bool)
    voiceErrorOccurred = Signal(str, str)
    audioDevicesChanged = Signal()
    micAvailabilityChanged = Signal(bool, str)  # available, label
    activeSpeakerChanged = Signal(str, str, str)  # gender, label, role

    # Screen Vision signals
    visionFrameChanged = Signal(object)  # CaptureFrame | None
    visionStatusChanged = Signal(object)  # VisionStatus
    visionResultReady = Signal(object)  # VisionAnalysisRecord
    visionHistoryUpdated = Signal()

    # PC Control signals
    controlStatusChanged = Signal()
    controlHistoryUpdated = Signal()

    # Long-term Memory signals
    memoryUpdated = Signal()

    # Personal Assistant & Proactivity signals
    assistantUpdated = Signal()

    # 3D Human Avatar signals
    avatarConfigChanged = Signal(object)  # AvatarConfig
    avatarStateChanged = Signal(object)  # dict payload for avatar rig

    # Central Tool Registry / Developer Debugger signals
    toolDebugUpdated = Signal()
    playRecordingRequested = Signal(str)  # absolute path to MP4

    # Autonomous Task Automation signals
    automationDraftChanged = Signal(object)  # AutomationTask | None
    automationUpdated = Signal(object)  # AutomationTask
    automationFinished = Signal(object)  # AutomationTask
    automationPlanningChanged = Signal(bool)
    automationError = Signal(str)

    # Scoped Permissions & Screen Video Recording signals
    permissionsChanged = Signal()
    recordingStateChanged = Signal(bool, bool, bool, str)  # active, paused, privacy_paused, status
    recordingCompleted = Signal(bool, str, str)  # ok, path_str, message
    recordingTimerChanged = Signal(str)  # formatted MM:SS
    recordingConfigChanged = Signal(object)  # RecordingConfig
    recordingsLibraryUpdated = Signal()
    workflowActionChanged = Signal(str)

    # Internal thread-crossing signals from VoiceEngine worker threads
    _rawVoiceState = Signal(object, str)
    _rawVoiceTranscript = Signal(object, str)
    _rawVoiceWake = Signal(object)
    _rawVoiceError = Signal(str, str)
    _rawActiveSpeaker = Signal(str, str, str)
    _rawVoiceCommand = Signal(str)
    _rawVoicePaused = Signal(bool)
    _rawSpeechProgress = Signal(str, float)
    _rawControlStep = Signal(object)  # ActionResult
    _rawControlDone = Signal(object, object)  # ControlPlan, list[ActionResult]
    _rawToolEvent = Signal(str, object, object)  # tool_name, args, result
    _rawConfirmRequest = Signal(str, object)  # prompt, threading.Event + result holder
    _rawFailureRequest = Signal(object, str, object)  # AutomationStep, error, holder
    _rawAutoDraft = Signal(object)  # AutomationTask
    _rawAutoUpdate = Signal(object)  # AutomationTask
    _rawAutoDone = Signal(object)  # AutomationTask
    _rawPermPrompt = Signal(object, str, object)  # PermissionScope, reason, holder
    _rawClipboardFile = Signal(str, object)  # file_path, holder
    _rawRecControl = Signal(str, str, object)  # "start"|"stop"|"pause"|"resume", label, holder
    _rawCaptureScreen = Signal(int, object)  # display_index, holder
    _rawWorkflowMsg = Signal(str)
    _rawBrainReply = Signal(object, bool)  # BrainResponse, speak_reply
    _rawBrainError = Signal(str, bool)  # message, speak_reply
    _rawBrainTest = Signal(bool, str)
    _rawBrainModels = Signal(object, str)  # list, error_msg
    _rawVisionResult = Signal(object)  # VisionAnalysisRecord
    _rawVisionError = Signal(str, str)  # code, message

    def __init__(self, backend: RynisBackend, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.backend = backend
        self.cpu_history: deque[float] = deque(maxlen=40)
        self.mem_history: deque[float] = deque(maxlen=40)
        self._last_snapshot: SystemSnapshot | None = None
        self._voice_status = "Ready — tap Listen or test speech."
        self._is_speaking = False
        self._is_paused = False
        self._is_listening = False
        self._conv_active = False
        self._mic_available = False
        self._mic_label = "Microphone not detected"
        self._media_devices: QMediaDevices | None = None
        try:
            self._media_devices = QMediaDevices(self)
            self._media_devices.audioInputsChanged.connect(self._on_audio_inputs_changed)
        except Exception:
            self._media_devices = None

        # Qt multimedia adapter + decoupled VoiceEngine
        self._audio_player = QtAudioPlayer(self)
        self._audio_player.set_volume(self.backend.voice.speech_volume / 100.0)
        if self.backend.voice.output_device_id:
            self._audio_player.set_output_device(self.backend.voice.output_device_id)
        callbacks = VoiceCallbacks(
            on_state=lambda s, r: self._rawVoiceState.emit(s, r),
            on_status=lambda msg: self.voiceStatusChanged.emit(msg),
            on_level=lambda lvl: self.voiceLevelChanged.emit(lvl),
            on_transcript=lambda res, src: self._rawVoiceTranscript.emit(res, src),
            on_speaking_changed=lambda spk: self._on_raw_speaking(spk),
            on_paused_changed=lambda p: self._rawVoicePaused.emit(p),
            on_progress=lambda mid, prog: self._rawSpeechProgress.emit(mid, prog),
            on_active_speaker=lambda g, lbl, role: self._rawActiveSpeaker.emit(g, lbl, role),
            on_voice_command=lambda cmd: self._rawVoiceCommand.emit(cmd),
            on_wake_word=lambda match: self._rawVoiceWake.emit(match),
            on_error=lambda code, msg: self._rawVoiceError.emit(code, msg),
        )
        self.voice_engine = VoiceEngine(
            config=self.backend.voice,
            player=self._audio_player,
            callbacks=callbacks,
        )
        self.voice_engine.set_external_ai_active(self.backend.ai_brain.is_configured)

        # Marshal worker-thread events cleanly onto Qt main thread
        self._rawVoiceState.connect(self._on_voice_state, Qt.ConnectionType.QueuedConnection)
        self._rawVoiceTranscript.connect(self._on_voice_transcript, Qt.ConnectionType.QueuedConnection)
        self._rawVoiceWake.connect(self._on_voice_wake, Qt.ConnectionType.QueuedConnection)
        self._rawVoiceError.connect(self._on_voice_error, Qt.ConnectionType.QueuedConnection)
        self._rawActiveSpeaker.connect(self.activeSpeakerChanged.emit, Qt.ConnectionType.QueuedConnection)
        self._rawVoiceCommand.connect(self._on_voice_command, Qt.ConnectionType.QueuedConnection)
        self._rawVoicePaused.connect(self._on_raw_paused, Qt.ConnectionType.QueuedConnection)
        self._rawSpeechProgress.connect(self._on_avatar_speech_progress, Qt.ConnectionType.QueuedConnection)
        self._rawSpeechProgress.connect(self.speechProgressChanged.emit, Qt.ConnectionType.QueuedConnection)
        self._avatar_visemes: list[str] = []
        self._avatar_last_text = ""
        self._rawBrainReply.connect(self._on_brain_reply, Qt.ConnectionType.QueuedConnection)
        self._rawBrainError.connect(self._on_brain_error, Qt.ConnectionType.QueuedConnection)
        self._rawBrainTest.connect(self._on_brain_test, Qt.ConnectionType.QueuedConnection)
        self._rawBrainModels.connect(self._on_brain_models_loaded, Qt.ConnectionType.QueuedConnection)
        self._rawVisionResult.connect(self._on_vision_result, Qt.ConnectionType.QueuedConnection)
        self._rawVisionError.connect(self._on_vision_error, Qt.ConnectionType.QueuedConnection)
        self._rawControlStep.connect(self._on_control_step, Qt.ConnectionType.QueuedConnection)
        self._rawControlDone.connect(self._on_control_done, Qt.ConnectionType.QueuedConnection)
        self._rawToolEvent.connect(self._on_tool_event, Qt.ConnectionType.QueuedConnection)
        self._rawConfirmRequest.connect(self._on_confirm_request, Qt.ConnectionType.QueuedConnection)
        self._rawFailureRequest.connect(self._on_failure_request, Qt.ConnectionType.QueuedConnection)
        self._rawAutoDraft.connect(self._on_auto_draft_ready, Qt.ConnectionType.QueuedConnection)
        self._rawAutoUpdate.connect(self._on_auto_update, Qt.ConnectionType.QueuedConnection)
        self._rawAutoDone.connect(self._on_auto_done, Qt.ConnectionType.QueuedConnection)
        self._rawPermPrompt.connect(self._on_perm_prompt_ui, Qt.ConnectionType.QueuedConnection)
        self._rawClipboardFile.connect(self._on_clipboard_file_ui, Qt.ConnectionType.QueuedConnection)
        self._rawRecControl.connect(self._on_rec_control_ui, Qt.ConnectionType.QueuedConnection)
        self._rawCaptureScreen.connect(self._on_capture_screen_ui, Qt.ConnectionType.QueuedConnection)
        self._rawWorkflowMsg.connect(self.workflowActionChanged.emit, Qt.ConnectionType.QueuedConnection)
        self._rec_timer = QTimer(self)
        self._rec_timer.setInterval(67)  # adjusted dynamically to 15/30/60 FPS
        self._rec_timer.timeout.connect(self._capture_recording_frame)
        self._rec_target_size: tuple[int, int] = (0, 0)
        self._rec_capture_rect: tuple[int, int, int, int] = (0, 0, 1280, 720)
        self._rec_config = RecordingConfig()
        self._rec_disk_tick = 0
        self._rec_auto_for_task = False
        self._workflow_busy = False
        self.backend.pc_control.set_screenshot_callback(self._screenshot_for_control)
        # Build single CentralToolRegistry exposing ALL genuinely implemented RYNIS tools to Gemini
        self.central_tools = build_central_tool_registry(
            backend=self.backend,
            pc_registry=self.backend.tool_registry,
            confirm_cb=self._confirm_on_ui_thread,
            rec_start_cb=self._tool_start_recording,
            rec_pause_cb=self._tool_pause_recording,
            rec_resume_cb=self._tool_resume_recording,
            rec_stop_cb=self._tool_stop_recording,
            rec_play_cb=self._tool_play_recording,
            capture_screen_cb=self._tool_capture_screen,
            copy_files_cb=self._copy_files_to_clipboard_blocking,
            preview_file_cb=self._tool_preview_file,
        )
        self.backend.ai_brain._tool_declarations = self.central_tools.gemini_declarations()
        self.backend.ai_brain._tool_executor = self._execute_tool_from_brain
        self.voiceStatusChanged.connect(self._store_voice_status)
        self._brain_busy = False
        self._current_frame: CaptureFrame | None = None
        self._region_overlay: RegionSelectorOverlay | None = None

        self._telemetry_timer = QTimer(self)
        self._telemetry_timer.setInterval(2000)
        self._telemetry_timer.timeout.connect(self.refresh_telemetry)
        self._proactivity_timer = QTimer(self)
        self._proactivity_timer.setInterval(30_000)  # Low-CPU 30s advisory check
        self._proactivity_timer.timeout.connect(self._run_proactivity_check)
        self.refresh_audio_availability(notify=False)

    def start(self) -> None:
        self.refresh_telemetry()
        self.refresh_audio_availability(notify=False)
        self._telemetry_timer.start()
        self._proactivity_timer.start()
        if (
            self._mic_available
            and self.backend.voice.wake_word_enabled
            and not self.backend.voice.muted
            and not self.backend.kill_switch_active
        ):
            self.voice_engine.start_wake_word()

    def stop(self) -> None:
        self._telemetry_timer.stop()
        self._proactivity_timer.stop()
        self.voice_engine.shutdown()

    @property
    def appearance(self) -> AppearanceConfig:
        return self.backend.appearance

    @property
    def brain(self) -> BrainConfig:
        return self.backend.brain

    @property
    def brain_status(self) -> BrainStatus:
        return self.backend.ai_brain.status

    @property
    def is_brain_thinking(self) -> bool:
        return self._brain_busy

    @property
    def voice(self) -> VoiceConfig:
        return self.backend.voice

    @property
    def voice_status(self) -> str:
        return self._voice_status

    @property
    def is_speaking(self) -> bool:
        return self._is_speaking

    @property
    def is_paused(self) -> bool:
        return self._is_paused

    @property
    def is_listening(self) -> bool:
        return self._is_listening

    @property
    def is_conversation_active(self) -> bool:
        return self._conv_active

    @property
    def mic_available(self) -> bool:
        return self._mic_available

    @property
    def mic_label(self) -> str:
        return self._mic_label

    @property
    def core_state(self) -> CoreState:
        return self.backend.core_state

    @property
    def kill_switch_active(self) -> bool:
        return self.backend.kill_switch_active

    @property
    def last_snapshot(self) -> SystemSnapshot | None:
        return self._last_snapshot

    # ------------------------------------------------------------------
    # Theme & Mode Controls
    # ------------------------------------------------------------------
    def set_mode(self, mode: InterfaceMode) -> None:
        if mode == self.backend.appearance.mode:
            return
        updated = self.backend.set_mode(mode)
        self.appearanceChanged.emit(updated)
        self.activityUpdated.emit()
        self.tasksUpdated.emit()

    def update_appearance(self, **changes: object) -> None:
        updated = self.backend.update_appearance(**changes)
        self.appearanceChanged.emit(updated)
        self.activityUpdated.emit()

    def set_background_style(self, style: BackgroundStyle) -> None:
        self.update_appearance(background_style=style)

    def set_animation_intensity(self, intensity: AnimationIntensity) -> None:
        self.update_appearance(animation_intensity=intensity)

    def restore_default_appearance(self) -> None:
        updated = self.backend.restore_default_appearance()
        self.appearanceChanged.emit(updated)
        self.activityUpdated.emit()
        self.noticeEmitted.emit(
            "Appearance Restored",
            "Default RYNIS theme restored without clearing session data or voice settings.",
        )

    def save_window_geometry(self, width: int, height: int, maximized: bool) -> None:
        self.backend.set_window_geometry(width, height, maximized)

    # ------------------------------------------------------------------
    # Voice Engine & Wake Word Controls
    # ------------------------------------------------------------------
    def update_voice(self, **changes: object) -> None:
        updated = self.backend.update_voice(**changes)
        self.voice_engine.update_config(updated)
        if "speech_volume" in changes:
            self._audio_player.set_volume(updated.speech_volume / 100.0)
        if "output_device_id" in changes:
            self._audio_player.set_output_device(updated.output_device_id)
            self.audioDevicesChanged.emit()
        self.voiceConfigChanged.emit(updated)
        if "muted" in changes:
            self.voiceMuteChanged.emit(updated.muted)
        self.activityUpdated.emit()

    def set_voice_mode(self, mode: VoiceMode) -> None:
        updated = self.backend.set_voice_mode(mode)
        self.voice_engine.update_config(updated)
        self.voiceConfigChanged.emit(updated)
        self.activityUpdated.emit()
        self._store_voice_status(f"Voice mode switched to {mode.value.upper()}.")
        self.voiceStatusChanged.emit(self._voice_status)

    def swap_dual_voice_roles(self) -> None:
        updated = self.backend.swap_dual_voice_roles()
        self.voice_engine.update_config(updated)
        self.voiceConfigChanged.emit(updated)
        self.activityUpdated.emit()

    def restore_default_voice(self) -> None:
        updated = self.backend.restore_default_voice()
        self.voice_engine.update_config(updated)
        self._audio_player.set_volume(updated.speech_volume / 100.0)
        self.voiceConfigChanged.emit(updated)
        self.activityUpdated.emit()
        self.noticeEmitted.emit("Voice Studio Restored", "Default Male, Female & Dual voice settings restored.")

    def preview_voice(self, gender: str) -> None:
        if self.kill_switch_active:
            self.noticeEmitted.emit("Kill Switch Engaged", "Release the Kill Switch to preview voices.")
            return
        self.backend.log_activity("voice", f"Previewing {gender.upper()} voice profile.")
        self.activityUpdated.emit()
        self.voice_engine.preview_voice(gender)

    def preview_dual_mode(self) -> None:
        if self.kill_switch_active:
            self.noticeEmitted.emit("Kill Switch Engaged", "Release the Kill Switch to preview Dual Voice Mode.")
            return
        self.backend.log_activity("voice", "Previewing Dual Voice Mode (sequential, zero overlap).")
        self.activityUpdated.emit()
        self.voice_engine.preview_dual_mode()

    def get_installed_sapi_voices(self) -> list[InstalledSAPIVoice]:
        return detect_windows_sapi_voices()

    def _on_voice_command(self, cmd: str) -> None:
        if cmd == "male":
            self.set_voice_mode(VoiceMode.MALE)
            self.noticeEmitted.emit("Voice Command", "Switched to Male Voice mode.")
        elif cmd == "female":
            self.set_voice_mode(VoiceMode.FEMALE)
            self.noticeEmitted.emit("Voice Command", "Switched to Female Voice mode.")
        elif cmd == "dual":
            self.set_voice_mode(VoiceMode.DUAL)
            self.noticeEmitted.emit("Voice Command", "Switched to Dual Voice mode (both voices).")
        elif cmd == "swap":
            self.swap_dual_voice_roles()
            self.noticeEmitted.emit("Voice Command", "Swapped Dual Voice role assignments.")

    def list_speakers(self) -> list[SpeakerDevice]:
        return self._audio_player.list_output_devices()

    def set_speaker_device(self, device_id: str | None) -> None:
        self.update_voice(output_device_id=device_id)
        spk_name = self._audio_player.active_output_name()
        self._store_voice_status(f"Speaker output set to: {spk_name}")
        self.voiceStatusChanged.emit(self._voice_status)

    def _on_audio_inputs_changed(self) -> None:
        self.refresh_audio_availability(notify=True)

    @staticmethod
    def _probe_qt_microphone() -> tuple[bool, str]:
        """Detect live Windows microphones safely via QtMultimedia (never crashes)."""
        try:
            inputs = QMediaDevices.audioInputs()
            if not inputs:
                return False, "Microphone not detected"
            default_in = QMediaDevices.defaultAudioInput()
            if not default_in.isNull():
                return True, default_in.description() or "Default Microphone"
            return True, inputs[0].description() or "Microphone Detected"
        except Exception:
            return False, "Microphone not detected"

    def refresh_audio_availability(self, *, notify: bool = False) -> tuple[bool, str]:
        """Check microphone presence and auto-switch between Voice & No Microphone Mode."""
        prev = self._mic_available
        avail, label = self._probe_qt_microphone()
        self._mic_available = avail
        self._mic_label = label
        if not avail:
            self._is_listening = False
            self._conv_active = False
            self.voiceListeningChanged.emit(False)
            self.voiceConversationChanged.emit(False)
            self.voice_engine.set_mic_available(False, label)
            self._store_voice_status(
                "Microphone not detected — No Microphone Mode active (speakers & typed chat ready)."
            )
            self.voiceStatusChanged.emit(self._voice_status)
        else:
            self.voice_engine.set_mic_available(True, label)
            if notify and not prev:
                msg = f"Microphone connected: {label}. Voice input is now enabled."
                self._store_voice_status(msg)
                self.voiceStatusChanged.emit(msg)
                self.backend.log_activity("voice", msg)
                self.noticeEmitted.emit("Microphone Detected", msg)
        if notify and prev and not avail:
            msg = "Microphone disconnected — switched gracefully to No Microphone Mode. Speakers & typed chat remain active."
            self.backend.log_activity("voice", msg, level="warning")
            self.noticeEmitted.emit("No Microphone Mode", msg)
        self.micAvailabilityChanged.emit(avail, label)
        self.audioDevicesChanged.emit()
        self.activityUpdated.emit()
        return avail, label

    def get_audio_device_summary(self) -> tuple[bool, str, bool, str]:
        """Return real (mic_ok, mic_label, speaker_ok, speaker_label)."""
        speakers = self._audio_player.list_output_devices()
        spk_name = self._audio_player.active_output_name()
        spk_ok = bool(speakers) and "No Speaker" not in spk_name
        spk_label = spk_name if spk_ok else "No Speaker Detected"
        return self._mic_available, self._mic_label, spk_ok, spk_label

    def test_voice_output(self) -> None:
        """Speak the official RYNIS voice verification sentence."""
        self.speak_test_phrase(TEST_VOICE_PHRASE)

    def test_microphone(self) -> None:
        """Run a real Windows microphone access check + live level meter."""
        avail, label = self.refresh_audio_availability(notify=False)
        if not avail:
            msg = "Microphone not detected. Speakers, TTS, typed AI chat, PC Control & Memory remain active."
            self._store_voice_status(msg)
            self.voiceStatusChanged.emit(msg)
            self.noticeEmitted.emit("No Microphone Mode", msg)
            return
        ok, msg = self.check_microphone()
        self.audioDevicesChanged.emit()
        self.voiceStatusChanged.emit(msg)
        if ok:
            self.noticeEmitted.emit("Microphone Ready", msg)
            self.start_mic_meter()
        else:
            self.noticeEmitted.emit("Microphone Not Ready", msg)

    def request_microphone(self) -> None:
        """Primary mic button action: toggle real listening (Listen Once)."""
        if self.kill_switch_active:
            self.noticeEmitted.emit(
                "Kill Switch Engaged",
                "Release the Emergency Kill Switch before activating the microphone.",
            )
            return
        if not self._mic_available:
            msg = "Microphone not detected. Type your message below — AI replies will still play on speakers."
            self._store_voice_status("Microphone not detected")
            self.voiceStatusChanged.emit("Microphone not detected")
            self.noticeEmitted.emit("No Microphone Mode", msg)
            return
        if self.voice.muted:
            self.noticeEmitted.emit(
                "Microphone Muted",
                "Unmute the microphone first to start voice input.",
            )
            return
        if self._conv_active:
            self.toggle_conversation_mode()
            return
        if self._is_listening:
            self.voice_engine.stop_listening()
            self._is_listening = False
            self.voiceListeningChanged.emit(False)
            self._store_voice_status("Listening stopped.")
            return
        self._is_listening = True
        self.voiceListeningChanged.emit(True)
        self.voice_engine.listen_once()

    def toggle_mute(self) -> None:
        new_muted = not self.voice.muted
        if new_muted:
            self._conv_active = False
            self._is_listening = False
            self.voiceConversationChanged.emit(False)
            self.voiceListeningChanged.emit(False)
            self.voice_engine.stop_conversation_mode()
            self.voice_engine.stop_listening()
            self.voice_engine.stop_wake_word()
        self.update_voice(muted=new_muted)
        if not self._mic_available:
            self._store_voice_status("Microphone not detected")
        else:
            self._store_voice_status("Microphone muted." if new_muted else "Microphone unmuted — ready.")
        self.voiceStatusChanged.emit(self._voice_status)

    def toggle_auto_speak(self) -> None:
        new_val = not self.voice.auto_speak
        self.update_voice(auto_speak=new_val)
        state = "ON" if new_val else "OFF"
        self._store_voice_status(f"Auto-Speak turned {state}.")
        self.voiceStatusChanged.emit(self._voice_status)

    def pause_speaking(self) -> None:
        self.voice_engine.pause_speaking()

    def resume_speaking(self) -> None:
        self.voice_engine.resume_speaking()

    def toggle_pause_resume(self) -> None:
        self.voice_engine.toggle_pause_resume()

    def replay_last_speech(self) -> None:
        if self.kill_switch_active:
            self.noticeEmitted.emit("Kill Switch Engaged", "Release the Kill Switch to play audio.")
            return
        if not self.voice_engine.replay_last():
            self.noticeEmitted.emit("Nothing to Replay", "Send a message or click Test Voice first.")

    def speak_message_by_id(self, message_id: str) -> None:
        if self.kill_switch_active:
            self.noticeEmitted.emit("Kill Switch Engaged", "Release the Kill Switch to play audio.")
            return
        msg = next((m for m in self.backend.chat_history if m.message_id == message_id), None)
        if msg is None:
            return
        role = VoiceRole.SYSTEM if msg.plan_steps else VoiceRole.CONVERSATIONAL
        self.voice_engine.speak_async(
            msg.text,
            role=role,
            message_id=msg.message_id,
            allow_repeat=True,
        )

    def stop_speaking(self) -> None:
        self.voice_engine.stop_speaking()
        self._is_speaking = False
        self._is_paused = False
        self.voicePausedChanged.emit(False)
        self.voiceSpeakingChanged.emit(False)

    def toggle_conversation_mode(self) -> None:
        if self.kill_switch_active:
            self.noticeEmitted.emit(
                "Kill Switch Engaged",
                "Release the Emergency Kill Switch before starting Voice Conversation Mode.",
            )
            return
        if self._conv_active:
            self._conv_active = False
            self.voiceConversationChanged.emit(False)
            self.voice_engine.stop_conversation_mode()
            return
        if not self._mic_available:
            self._store_voice_status("Microphone not detected")
            self.voiceStatusChanged.emit("Microphone not detected")
            self.noticeEmitted.emit(
                "No Microphone Mode",
                "Microphone not detected. Continuous voice mode will activate automatically once a mic is connected.",
            )
            return
        if self.voice.muted:
            self.noticeEmitted.emit(
                "Microphone Muted",
                "Unmute the microphone first to start Voice Conversation Mode.",
            )
            return
        self._conv_active = True
        self.voiceConversationChanged.emit(True)
        self.voice_engine.start_conversation_mode()

    def speak_test_phrase(
        self,
        text: str,
        force_provider: TTSProviderType | None = None,
        role: VoiceRole = VoiceRole.CONVERSATIONAL,
    ) -> None:
        if not text.strip():
            return
        if self.kill_switch_active:
            self.noticeEmitted.emit("Kill Switch Engaged", "Release the Kill Switch to test speech output.")
            return
        spk_name = self._audio_player.active_output_name()
        msg = f"Testing voice on speaker: {spk_name}"
        self._store_voice_status(msg)
        self.voiceStatusChanged.emit(msg)
        self.backend.log_activity("voice", f"{msg} ({len(text.strip())} chars).")
        self.activityUpdated.emit()
        self.voice_engine.speak_async(text, force_provider=force_provider, role=role)

    def list_microphones(self) -> list[MicrophoneDevice]:
        try:
            return self.voice_engine.list_microphones()
        except AudioDeviceError as exc:
            if exc.code != "no_device":
                self.noticeEmitted.emit("Microphone Error", str(exc))
            return []

    def check_microphone(self) -> tuple[bool, str]:
        ok, msg = self.voice_engine.check_microphone()
        self._store_voice_status(msg)
        self.backend.log_activity("voice", msg, level="info" if ok else "warning")
        self.activityUpdated.emit()
        return ok, msg

    def start_mic_meter(self) -> None:
        self.voice_engine.start_mic_meter(duration_seconds=5.0)

    def _on_raw_speaking(self, speaking: bool) -> None:
        self._is_speaking = speaking
        self.voiceSpeakingChanged.emit(speaking)
        if not speaking:
            self._emit_avatar_state(speaking=False, progress=0.0)
        else:
            # Refresh viseme sequence from VoiceEngine's current spoken text
            txt = getattr(self.voice_engine, "_last_spoken_text", "")
            if txt:
                self._avatar_last_text = txt
                self._avatar_visemes = text_to_viseme_sequence(txt)
            self._emit_avatar_state(speaking=True, progress=0.02)

    def _on_raw_paused(self, paused: bool) -> None:
        self._is_paused = paused
        self.voicePausedChanged.emit(paused)
        self._emit_avatar_state(speaking=self._is_speaking and not paused, progress=0.0)

    @property
    def avatar_config(self) -> AvatarConfig:
        return self.backend.avatar_store.config

    def update_avatar_config(self, **changes: object) -> AvatarConfig:
        cfg = self.backend.avatar_store.update(**changes)
        self.avatarConfigChanged.emit(cfg)
        return cfg

    def select_avatar_gender(self, gender: str) -> None:
        g = "male" if gender.lower() == "male" else "female"
        self.update_avatar_config(gender=g)
        self.set_voice_mode(VoiceMode.MALE if g == "male" else VoiceMode.FEMALE)

    def preview_avatar_expression(self, expr_name: str) -> None:
        presets = {
            "happy": {"expression": "happy", "smile": 0.78, "browUp": 0.24, "browFurrow": 0.0, "headTilt": 0.06},
            "listening": {"expression": "listening", "smile": 0.18, "browUp": 0.45, "browFurrow": 0.0, "headTilt": 0.10, "listening": True},
            "thinking": {"expression": "thinking", "smile": 0.05, "browUp": 0.20, "browFurrow": 0.35, "headTilt": -0.08, "thinking": True},
            "concerned": {"expression": "concerned", "smile": 0.0, "browUp": 0.14, "browFurrow": 0.72, "headTilt": -0.05},
        }
        payload = {"speaking": False, "jawOpen": 0.0, "lipWidth": 0.0, "viseme": "sil", "listening": False, "thinking": False}
        payload.update(presets.get(expr_name, {"expression": "neutral", "smile": 0.14, "browUp": 0.05, "browFurrow": 0.0, "headTilt": 0.0}))
        self.avatarStateChanged.emit(payload)

    def _on_avatar_speech_progress(self, _message_id: str, progress: float) -> None:
        self._emit_avatar_state(speaking=self._is_speaking and not self._is_paused, progress=progress)

    def _emit_avatar_state(self, *, speaking: bool, progress: float) -> None:
        cfg = self.avatar_config
        if speaking and cfg.lip_sync_enabled:
            vf = sample_viseme(self._avatar_visemes, progress, is_speaking=True, is_paused=self._is_paused)
        else:
            vf = sample_viseme([], 0.0, is_speaking=False)
        expr = detect_expression(self.backend.core_state, self._avatar_last_text)
        self.avatarStateChanged.emit(
            {
                "viseme": vf.viseme,
                "jawOpen": vf.jaw_open,
                "lipWidth": vf.lip_width,
                "expression": expr.name,
                "smile": expr.smile,
                "browUp": expr.brow_up,
                "browFurrow": expr.brow_furrow,
                "headTilt": expr.head_tilt,
                "speaking": speaking,
                "listening": self._is_listening,
                "thinking": self._brain_busy,
            }
        )

    def _store_voice_status(self, msg: str) -> None:
        self._voice_status = msg

    def _on_voice_state(self, state: CoreState, reason: str) -> None:
        listening = state == CoreState.LISTENING
        if listening != self._is_listening:
            self._is_listening = listening
            self.voiceListeningChanged.emit(listening)
        if state == CoreState.IDLE and self._conv_active and not self.voice_engine.is_conversation_active:
            self._conv_active = False
            self.voiceConversationChanged.emit(False)
        self.backend.set_core_state(state, reason=reason)
        self.coreStateChanged.emit(self.backend.core_state, reason)
        self.activityUpdated.emit()

    def _on_voice_transcript(self, result: TranscriptionResult, source: str) -> None:
        low = result.text.strip().lower()
        self.backend.record_user_prompt(f"[Voice • {result.language}] {result.text}", source=source)
        self.chatUpdated.emit()
        self.activityUpdated.emit()

        if low in ("mute", "mute mic", "mute microphone", "mic band karo") and not self.voice.muted:
            self.toggle_mute()
            return
        if low in ("stop", "stop speaking", "be quiet", "ruko", "chup", "shant"):
            return

        from rynis.modules.voice_engine.profiles import parse_voice_switch_command

        if parse_voice_switch_command(result.text) is not None:
            return

        self._maybe_prompt_memory(result.text, source="voice")

        if self.backend.ai_brain.is_configured:
            self._ask_brain_async(result.text, speak_reply=self.voice.auto_speak)
            return
        if self.run_control_command(result.text, from_chat=True):
            return
        self.backend.record_brain_error(
            "GEMINI_API_KEY is not configured yet. Add it to .env to get live AI answers."
        )
        self.chatUpdated.emit()

    def _on_voice_wake(self, match: WakeMatch) -> None:
        self.backend.log_activity("wake", f"Wake word triggered: '{match.matched_phrase}' (score {match.score}).")
        self.activityUpdated.emit()
        self.noticeEmitted.emit("Wake Word Detected", f"Heard '{match.matched_phrase}' — listening.")

    def _on_voice_error(self, code: str, message: str) -> None:
        self._is_listening = False
        self._is_speaking = False
        self._conv_active = False
        self.voiceListeningChanged.emit(False)
        self.voiceSpeakingChanged.emit(False)
        self.voiceConversationChanged.emit(False)
        self.voiceErrorOccurred.emit(code, message)
        self.backend.log_activity("voice", f"[{code}] {message}", level="error")
        self.activityUpdated.emit()
        self.noticeEmitted.emit("Voice Engine Error", message)

    # ------------------------------------------------------------------
    # Core State & Safety
    # ------------------------------------------------------------------
    def set_core_state(self, state: CoreState, reason: str = "UI state preview") -> None:
        prev = self.backend.core_state
        self.backend.set_core_state(state, reason=reason)
        self.activityUpdated.emit()
        if self.backend.core_state != prev or state == CoreState.IDLE:
            self.coreStateChanged.emit(self.backend.core_state, reason)
        elif self.backend.kill_switch_active:
            self.noticeEmitted.emit(
                "Kill Switch Engaged",
                "Release the Emergency Kill Switch before previewing active AI states.",
            )

    def toggle_kill_switch(self) -> None:
        active = self.backend.toggle_kill_switch()
        if active:
            self._conv_active = False
            self._is_listening = False
            self._is_speaking = False
            self.voice_engine.stop_conversation_mode()
            self.voice_engine.stop_listening()
            self.voice_engine.stop_wake_word()
            self.voice_engine.stop_speaking()
            if self.backend.screen_recorder.is_recording:
                self.stop_screen_recording()
            self.backend.permission_manager.revoke_all("Emergency Kill Switch engaged")
            self.permissionsChanged.emit()
            self.backend.automation_engine.emergency_stop()
            self.backend.pc_control.emergency_stop()
            self.controlStatusChanged.emit()
            self.controlHistoryUpdated.emit()
            self.voiceConversationChanged.emit(False)
            self.voiceListeningChanged.emit(False)
            self.voiceSpeakingChanged.emit(False)
        else:
            self.backend.pc_control.release_emergency_stop()
            self.controlStatusChanged.emit()
            if self._mic_available and self.voice.wake_word_enabled and not self.voice.muted:
                self.voice_engine.start_wake_word()
        self.killSwitchChanged.emit(active)
        self.coreStateChanged.emit(self.backend.core_state, "kill_switch")
        self.activityUpdated.emit()
        if active:
            self.noticeEmitted.emit(
                "Kill Switch Engaged",
                "Voice, wake word, preview states, and app launcher actions are halted.",
            )
        else:
            self.noticeEmitted.emit("Kill Switch Released", "Normal desktop operation resumed.")

    # ------------------------------------------------------------------
    # AI Brain Controls (Async, Non-blocking UI)
    # ------------------------------------------------------------------
    def update_brain(self, **changes: object) -> None:
        updated = self.backend.update_brain(**changes)
        self.brainConfigChanged.emit(updated)
        self.brainStatusChanged.emit(self.backend.ai_brain.status)
        self.activityUpdated.emit()

    def test_brain_connection(self) -> None:
        self.brainStatusChanged.emit(BrainStatus.THINKING)
        self.voice_engine.set_external_ai_active(self.backend.ai_brain.is_configured)

        def _worker() -> None:
            ok, msg = self.backend.ai_brain.test_connection()
            self._rawBrainTest.emit(ok, msg)

        threading.Thread(target=_worker, daemon=True, name="rynis-brain-test").start()

    def _on_brain_test(self, ok: bool, msg: str) -> None:
        self.voice_engine.set_external_ai_active(self.backend.ai_brain.is_configured)
        self.brainStatusChanged.emit(self.backend.ai_brain.status)
        self.brainTestFinished.emit(ok, msg)
        self.backend.log_activity("brain", msg, level="info" if ok else "error")
        self.activityUpdated.emit()
        self.noticeEmitted.emit("AI Brain Connected" if ok else "AI Brain Error", msg)

    def refresh_gemini_models(self) -> None:
        def _worker() -> None:
            try:
                models = self.backend.ai_brain.list_available_models()
                self._rawBrainModels.emit(models, "")
            except Exception as exc:
                self._rawBrainModels.emit([], str(exc))

        threading.Thread(target=_worker, daemon=True, name="rynis-list-models").start()

    def _on_brain_models_loaded(self, models: list[tuple[str, str]], error: str) -> None:
        if error:
            self.noticeEmitted.emit("Model List Error", error)
            return
        if models:
            self.brainModelsLoaded.emit(models)
            self.noticeEmitted.emit(
                "Models Refreshed",
                f"Loaded {len(models)} active generateContent model(s) from Gemini API.",
            )

    def _execute_tool_from_brain(self, name: str, args: dict) -> dict:
        result = self.central_tools.execute(name, args)
        self.toolDebugUpdated.emit()
        return result

    def run_debug_tool(self, tool_name: str, args: dict | None = None) -> None:
        def _worker() -> None:
            res = self.central_tools.execute(tool_name, args or {})
            self._rawToolEvent.emit(tool_name, args or {}, res)
            self.toolDebugUpdated.emit()

        threading.Thread(target=_worker, daemon=True, name="rynis-tool-probe").start()

    def _on_capture_screen_ui(self, display_index: int, holder: dict) -> None:
        ok = self.capture_display(display_index)
        frame = self._current_frame if ok else None
        holder["ok"] = ok
        holder["frame"] = frame
        holder["msg"] = (
            f"Captured {frame.source_label} ({frame.width}x{frame.height} px)."
            if frame is not None
            else "Failed to capture desktop display."
        )
        evt = holder.get("event")
        if isinstance(evt, threading.Event):
            evt.set()

    def _tool_capture_screen(self, display_index: int = 0) -> dict:
        holder: dict[str, object] = {"event": threading.Event(), "ok": False, "frame": None, "msg": ""}
        self._rawCaptureScreen.emit(display_index, holder)
        evt: threading.Event = holder["event"]  # type: ignore[assignment]
        evt.wait(timeout=10.0)
        ok = bool(holder.get("ok"))
        return {"ok": ok, "verified": ok, "message": str(holder.get("msg")), "_frame": holder.get("frame")}

    def _tool_start_recording(self, label: str, resolution: str, fps: int) -> dict:
        if resolution in ("720p", "1080p", "original"):
            self.update_recording_config(resolution=resolution)
        if fps in (15, 30, 60):
            self.update_recording_config(fps=fps)
        info = self._rec_control_blocking("start", label or "rynis_rec")
        ok = bool(info.get("ok"))
        return {"ok": ok, "verified": ok, "path": str(info.get("path") or ""), "message": str(info.get("msg") or "")}

    def _tool_pause_recording(self) -> dict:
        if not self.backend.screen_recorder.is_recording:
            return {"ok": False, "verified": False, "message": "No active recording to pause."}
        self._rec_control_blocking("pause")
        return {"ok": True, "verified": True, "message": "Screen recording paused."}

    def _tool_resume_recording(self) -> dict:
        if not self.backend.screen_recorder.is_recording:
            return {"ok": False, "verified": False, "message": "No active recording to resume."}
        self._rec_control_blocking("resume")
        return {"ok": True, "verified": True, "message": "Screen recording resumed."}

    def _tool_stop_recording(self) -> dict:
        info = self._rec_control_blocking("stop")
        ok = bool(info.get("ok"))
        return {
            "ok": ok,
            "verified": ok,
            "path": str(info.get("path") or ""),
            "size_bytes": int(info.get("size_bytes") or 0),
            "message": str(info.get("msg") or ""),
        }

    def _tool_play_recording(self, filename: str = "") -> dict:
        from rynis.modules.screen_vision.recorder import list_recordings

        items = list_recordings(self.backend.recordings_dir)
        if not items:
            return {"ok": False, "verified": False, "message": f"No saved MP4 recordings found in {self.backend.recordings_dir}."}
        target = None
        if filename:
            low = filename.lower()
            target = next((i for i in items if i.name.lower() == low or low in i.name.lower()), None)
            if target is None:
                return {"ok": False, "verified": False, "message": f"Recording '{filename}' not found."}
        else:
            target = items[0]
        self.playRecordingRequested.emit(str(target.path))
        return {"ok": True, "verified": True, "path": str(target.path), "message": f"Opened '{target.name}' in Video Preview player."}

    def _on_confirm_request(self, prompt: str, holder: dict) -> None:
        reply = QMessageBox.warning(
            None,
            "RYNIS PC Control Confirmation",
            f"RYNIS requests permission for:\n\n{prompt}\n\nAllow this action?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        holder["allowed"] = reply == QMessageBox.StandardButton.Yes
        evt = holder.get("event")
        if isinstance(evt, threading.Event):
            evt.set()

    def _on_tool_event(self, tool_name: str, _args: object, result: object) -> None:
        res_dict = result if isinstance(result, dict) else {}
        ok = bool(res_dict.get("ok"))
        msg = str(res_dict.get("message") or "")
        self.set_core_state(CoreState.EXECUTING if ok else CoreState.ERROR, f"tool: {tool_name}")
        self.controlStatusChanged.emit()
        self.controlHistoryUpdated.emit()
        self.backend.log_activity("tool", f"[{tool_name}] {msg}", level="info" if ok else "warning")
        self.activityUpdated.emit()

    def _ask_brain_async(self, text: str, *, speak_reply: bool) -> None:
        if self._brain_busy:
            self.noticeEmitted.emit("AI Brain Busy", "RYNIS is still thinking about the previous message.")
            return
        self._brain_busy = True
        self.brainThinkingChanged.emit(True)
        self.brainStatusChanged.emit(BrainStatus.THINKING)
        self.set_core_state(CoreState.THINKING, "AI Brain reasoning")

        def _worker() -> None:
            try:
                response = self.backend.ai_brain.ask(
                    text,
                    on_tool_event=lambda n, a, r: self._rawToolEvent.emit(n, a, r),
                )
                self._rawBrainReply.emit(response, speak_reply)
            except BrainError as exc:
                self._rawBrainError.emit(str(exc), speak_reply)
            except Exception as exc:
                self._rawBrainError.emit(f"Unexpected AI error: {exc}", speak_reply)

        threading.Thread(target=_worker, daemon=True, name="rynis-ai-brain").start()

    def _on_brain_reply(self, response: BrainResponse, speak_reply: bool) -> None:
        self._brain_busy = False
        self.brainThinkingChanged.emit(False)
        ai_msg = self.backend.record_brain_response(response)
        self.brainStatusChanged.emit(self.backend.ai_brain.status)
        self.chatUpdated.emit()
        self.tasksUpdated.emit()
        self.activityUpdated.emit()

        if speak_reply and self.voice.auto_speak and not self.kill_switch_active:
            role = VoiceRole.SYSTEM if response.plan_steps else VoiceRole.CONVERSATIONAL
            self.voice_engine.speak_async(
                ai_msg.text,
                role=role,
                message_id=ai_msg.message_id,
            )
        else:
            self.set_core_state(CoreState.IDLE, "AI reply ready")

    def _on_brain_error(self, message: str, speak_reply: bool) -> None:
        self._brain_busy = False
        self.brainThinkingChanged.emit(False)
        self.backend.record_brain_error(message)
        self.brainStatusChanged.emit(self.backend.ai_brain.status)
        self.set_core_state(CoreState.ERROR, "AI Brain error")
        self.chatUpdated.emit()
        self.activityUpdated.emit()
        self.noticeEmitted.emit("AI Brain Error", message)
        if speak_reply and not self.kill_switch_active:
            self.voice_engine.speak_async(message, role=VoiceRole.SYSTEM)

    # ------------------------------------------------------------------
    # Shared Session Data
    # ------------------------------------------------------------------
    # ------------------------------------------------------------------
    # Windows PC Control Engine (Guarded, Async, Non-blocking UI)
    # ------------------------------------------------------------------
    def _screenshot_for_control(self) -> tuple[bool, str]:
        screens = QGuiApplication.screens()
        if not screens:
            return False, "No display available."
        return True, "Triggered screen capture via Vision Control Center."

    def toggle_pc_control(self) -> None:
        eng = self.backend.pc_control
        if eng.emergency_stop_active:
            eng.release_emergency_stop()
            eng.set_control_enabled(True)
            if self.kill_switch_active:
                self.backend.toggle_kill_switch()
                self.killSwitchChanged.emit(False)
        else:
            eng.set_control_enabled(not eng.control_enabled)
        self.controlStatusChanged.emit()
        self.controlHistoryUpdated.emit()
        self.activityUpdated.emit()

    def emergency_stop_control(self) -> None:
        if self.backend.screen_recorder.is_recording:
            self.stop_screen_recording()
        self.backend.permission_manager.revoke_all("Emergency STOP engaged")
        self.permissionsChanged.emit()
        self.backend.automation_engine.emergency_stop()
        self.backend.pc_control.emergency_stop()
        if not self.kill_switch_active:
            self.backend.toggle_kill_switch()
            self.killSwitchChanged.emit(True)
        if self._mic_available:
            self.set_core_state(CoreState.IDLE, "emergency stop")
        else:
            self.set_core_state(CoreState.IDLE, "emergency stop (no mic mode)")
        self.controlStatusChanged.emit()
        self.controlHistoryUpdated.emit()
        if self.backend.automation_engine.active_task is not None:
            self.automationUpdated.emit(self.backend.automation_engine.active_task)
        self.noticeEmitted.emit("EMERGENCY STOP", "All PC Control automation halted immediately.")

    def clear_control_history(self) -> None:
        self.backend.pc_control.clear_history()
        self.controlHistoryUpdated.emit()

    def run_control_command(self, text: str, *, from_chat: bool = False) -> bool:
        """Parse and execute a natural-language PC control command safely.

        Returns True if handled as a PC control command (or policy block /
        clarification), False if it should flow to the Gemini AI Brain.
        """
        eng = self.backend.pc_control
        plan = eng.parse_command(text)
        if plan is None:
            return False

        if plan.blocked_reason:
            self.backend.record_brain_error(plan.blocked_reason)
            self.chatUpdated.emit()
            self.controlHistoryUpdated.emit()
            self.noticeEmitted.emit("Safety Gate Blocked", plan.blocked_reason)
            return True

        if plan.ambiguous:
            self.backend.record_brain_error(plan.clarification)
            self.chatUpdated.emit()
            self.controlHistoryUpdated.emit()
            self.noticeEmitted.emit("Clarification Needed", plan.clarification)
            return True

        if len(plan.actions) == 1 and plan.actions[0].action_type.value == "screenshot":
            if not eng.control_enabled:
                msg = "PC Control is OFF. Enable Control in PC Control dashboard to run screenshot commands."
                self.noticeEmitted.emit("PC Control OFF", msg)
                if from_chat:
                    self.backend.record_brain_error(msg)
                    self.chatUpdated.emit()
                return True
            ok = self.capture_display(0)
            msg = "Captured primary desktop screenshot into memory." if ok else "Screenshot capture failed."
            eng._log("screenshot", "Capture primary screen", "VERIFIED" if ok else "FAILED", msg)
            self.controlHistoryUpdated.emit()
            self.noticeEmitted.emit("Screenshot", msg)
            return True

        confirm_prompts = [a.confirmation_prompt for a in plan.actions if a.requires_confirmation]
        confirmed = False
        if confirm_prompts:
            reply = QMessageBox.warning(
                None,
                "RYNIS Safety Confirmation",
                "This command requires explicit permission:\n\n• "
                + "\n• ".join(confirm_prompts)
                + "\n\nAllow RYNIS to proceed?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if reply != QMessageBox.StandardButton.Yes:
                self.noticeEmitted.emit("Action Cancelled", "User denied confirmation.")
                return True
            confirmed = True

        self.set_core_state(CoreState.EXECUTING, f"executing: {text[:32]}")
        self.controlStatusChanged.emit()

        def _worker() -> None:
            results = eng.execute_plan(
                plan,
                confirmed=confirmed,
                on_step=lambda r: self._rawControlStep.emit(r),
            )
            self._rawControlDone.emit(plan, results)

        threading.Thread(target=_worker, daemon=True, name="rynis-pc-control").start()
        return True

    def _on_control_step(self, result: ActionResult) -> None:
        self.controlStatusChanged.emit()
        self.controlHistoryUpdated.emit()
        self.backend.log_activity(
            "control",
            result.message,
            level="info" if result.ok else "warning",
        )
        self.activityUpdated.emit()

    def _on_control_done(self, plan: ControlPlan, results: list[ActionResult]) -> None:
        self.controlStatusChanged.emit()
        self.controlHistoryUpdated.emit()
        all_ok = bool(results) and all(r.ok for r in results)
        summary = " | ".join(r.message for r in results) or "No actions executed."
        self.backend.add_task(
            f"PC Control: {plan.raw_command[:32]}",
            "completed" if all_ok else "pending",
            summary[:120],
        )
        self.tasksUpdated.emit()
        self.set_core_state(CoreState.IDLE if all_ok else CoreState.ERROR, "pc control finished")
        self.noticeEmitted.emit("PC Control Complete" if all_ok else "PC Control Notice", summary[:180])
        if self.voice.auto_speak and not self.kill_switch_active:
            spoken = results[-1].message if results else "Done."
            self.voice_engine.speak_async(spoken, role=VoiceRole.SYSTEM)

    def send_message(self, text: str) -> None:
        cleaned = text.strip()
        if not cleaned:
            return
        if self.kill_switch_active:
            self.noticeEmitted.emit("Kill Switch Engaged", "Release the Kill Switch before sending prompts.")
            return
        self.backend.record_user_prompt(cleaned, source="desktop_ui")
        self.chatUpdated.emit()
        self.activityUpdated.emit()
        self._maybe_prompt_memory(cleaned, source="chat")
        # Explicit typed plan command routes to Autonomous Task Planner (review before run!)
        low_clean = cleaned.lower()
        for prefix in ("/plan ", "plan:", "automate:"):
            if low_clean.startswith(prefix):
                goal = cleaned[len(prefix) :].strip()
                self.draft_automation_task(goal)
                self.noticeEmitted.emit(
                    "Drafting Plan",
                    "Review, edit, and approve your plan in the Automation dashboard before execution.",
                )
                return

        # Natural Hindi/Hinglish/English compound recording & WhatsApp intents
        intent = self.backend.task_orchestrator.detect_compound_intent(cleaned)
        if intent.kind == "start_recording":
            ok, msg, _p = self.start_screen_recording(ask_permission=True)
            self.noticeEmitted.emit("Screen Recording", msg)
            if self.voice.auto_speak and not self.kill_switch_active:
                self.voice_engine.speak_async(msg, role=VoiceRole.SYSTEM)
            return
        if intent.kind == "stop_recording":
            res = self.stop_screen_recording()
            self.noticeEmitted.emit("Screen Recording", res.message)
            if self.voice.auto_speak and not self.kill_switch_active:
                self.voice_engine.speak_async(res.message, role=VoiceRole.SYSTEM)
            return
        if intent.kind == "record_whatsapp_send":
            self.run_recorded_whatsapp_workflow(intent.contact, intent.message)
            self.noticeEmitted.emit(
                "WhatsApp Recording Workflow",
                f"Started permission-gated workflow for '{intent.contact}' ('{intent.message}'). "
                "Final confirmation is required before sending.",
            )
            return
        # Use Gemini AI Brain with real ToolRegistry function calling when configured;
        # fall back to offline rule parser only when Gemini key is absent.
        if self.backend.ai_brain.is_configured:
            self._ask_brain_async(cleaned, speak_reply=self.voice.auto_speak)
            return
        if self.run_control_command(cleaned, from_chat=True):
            return
        self._ask_brain_async(cleaned, speak_reply=self.voice.auto_speak)

    def clear_chat(self) -> None:
        self.backend.clear_chat()
        self.chatUpdated.emit()
        self.activityUpdated.emit()

    def clear_activity(self) -> None:
        self.backend.clear_activity()
        self.activityUpdated.emit()

    # ------------------------------------------------------------------
    # Granular Permission Manager & Real MP4 Screen Recording
    # ------------------------------------------------------------------
    def grant_permission(self, scope: PermissionScope, mode: GrantMode, reason: str = "Granted in UI") -> None:
        self.backend.permission_manager.grant(scope, mode, reason)
        self.permissionsChanged.emit()
        self.backend.log_activity("security", f"Permission {SCOPE_LABELS[scope]} -> {mode.value}.")
        self.activityUpdated.emit()

    def revoke_permission(self, scope: PermissionScope) -> None:
        self.backend.permission_manager.revoke(scope, "Revoked by user")
        if scope == PermissionScope.SCREEN_RECORDING and self.backend.screen_recorder.is_recording:
            self.stop_screen_recording()
        self.permissionsChanged.emit()
        self.backend.log_activity("security", f"Revoked permission: {SCOPE_LABELS[scope]}.", level="warning")
        self.activityUpdated.emit()

    def revoke_all_permissions(self) -> None:
        if self.backend.screen_recorder.is_recording:
            self.stop_screen_recording()
        self.backend.permission_manager.revoke_all("Revoked all permissions by user")
        self.permissionsChanged.emit()
        self.noticeEmitted.emit("Permissions Revoked", "All active & temporary permissions were revoked.")

    def _prompt_permission_blocking(self, scope: PermissionScope, reason: str) -> str:
        holder: dict[str, object] = {"event": threading.Event(), "decision": "deny"}
        self._rawPermPrompt.emit(scope, reason, holder)
        evt: threading.Event = holder["event"]  # type: ignore[assignment]
        evt.wait(timeout=120.0)
        return str(holder.get("decision") or "deny")

    def _on_perm_prompt_ui(self, scope: PermissionScope, reason: str, holder: dict) -> None:
        box = QMessageBox(None)
        box.setWindowTitle("RYNIS Permission Request")
        box.setIcon(QMessageBox.Icon.Question)
        box.setText(
            f"RYNIS requests permission:\n\n"
            f"• Permission: {SCOPE_LABELS[scope]}\n"
            f"• Task / Reason: {reason}\n\n"
            "Grant temporary access for this task only, for this session, or deny?"
        )
        btn_task = box.addButton("Allow for This Task", QMessageBox.ButtonRole.AcceptRole)
        btn_sess = box.addButton("Allow for Session", QMessageBox.ButtonRole.ActionRole)
        box.addButton("Deny", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        clicked = box.clickedButton()
        if clicked is btn_task:
            holder["decision"] = "task"
        elif clicked is btn_sess:
            holder["decision"] = "session"
        else:
            holder["decision"] = "deny"
        evt = holder.get("event")
        if isinstance(evt, threading.Event):
            evt.set()

    def _copy_file_to_clipboard_blocking(self, file_path: str) -> bool:
        holder: dict[str, object] = {"event": threading.Event(), "ok": False}
        self._rawClipboardFile.emit(file_path, holder)
        evt: threading.Event = holder["event"]  # type: ignore[assignment]
        evt.wait(timeout=10.0)
        return bool(holder.get("ok", False))

    def _raw_copy_files(self, file_paths: list[str], holder: dict) -> None:
        try:
            cb = QGuiApplication.clipboard()
            if cb is not None:
                mime = QMimeData()
                mime.setUrls([QUrl.fromLocalFile(p) for p in file_paths])
                cb.setMimeData(mime)
                holder["ok"] = True
        except Exception:
            holder["ok"] = False
        evt = holder.get("event")
        if isinstance(evt, threading.Event):
            evt.set()

    def _copy_files_to_clipboard_blocking(self, file_paths: list[str]) -> bool:
        if not file_paths:
            return False
        if len(file_paths) == 1:
            return self._copy_file_to_clipboard_blocking(file_paths[0])
        # Use JSON-encoded sentinel list on existing signal for clean cross-thread paste
        import json

        holder: dict[str, object] = {"event": threading.Event(), "ok": False}
        self._rawClipboardFile.emit("__MULTI__:" + json.dumps(file_paths), holder)
        evt: threading.Event = holder["event"]  # type: ignore[assignment]
        evt.wait(timeout=10.0)
        return bool(holder.get("ok", False))

    def _on_clipboard_file_ui(self, file_path: str, holder: dict) -> None:
        if file_path.startswith("__MULTI__:"):
            import json

            try:
                paths = json.loads(file_path[len("__MULTI__:") :])
            except Exception:
                paths = []
            self._raw_copy_files(paths, holder)
            return
        try:
            cb = QGuiApplication.clipboard()
            if cb is not None:
                mime = QMimeData()
                mime.setUrls([QUrl.fromLocalFile(file_path)])
                cb.setMimeData(mime)
                holder["ok"] = True
        except Exception:
            holder["ok"] = False
        evt = holder.get("event")
        if isinstance(evt, threading.Event):
            evt.set()

    def _tool_preview_file(self, path_str: str) -> dict:
        import os
        from rynis.modules.file_transfer import inspect_file

        ok, meta, warnings, msg = inspect_file(self.backend.safety_gate, path_str)
        if not ok or meta is None:
            return {"ok": False, "verified": False, "message": msg}
        if meta.extension == ".mp4":
            self.playRecordingRequested.emit(meta.path)
            return {"ok": True, "verified": True, "warnings": warnings, "message": f"Opened '{meta.name}' in Video Preview. {msg}"}
        if os.name == "nt":
            try:
                os.startfile(meta.path)  # type: ignore[attr-defined]
                return {"ok": True, "verified": True, "warnings": warnings, "message": f"Opened '{meta.name}' in default viewer. {msg}"}
            except Exception as exc:
                return {"ok": False, "verified": False, "message": f"Could not preview '{meta.name}': {exc}"}
        return {"ok": True, "verified": True, "warnings": warnings, "message": msg}

    def _on_rec_control_ui(self, action: str, label: str, holder: dict) -> None:
        if action == "start":
            ok, msg, path = self.start_screen_recording(label=label, ask_permission=False)
            holder["ok"] = ok
            holder["msg"] = msg
            holder["path"] = str(path) if path else ""
        elif action == "stop":
            res = self.stop_screen_recording()
            holder["ok"] = res.ok
            holder["msg"] = res.message
            holder["path"] = str(res.path) if res.path else ""
            holder["size_bytes"] = res.size_bytes
        elif action == "pause":
            self.pause_screen_recording()
            holder["ok"] = True
            holder["msg"] = "Recording paused."
        elif action == "resume":
            self.resume_screen_recording()
            holder["ok"] = True
            holder["msg"] = "Recording resumed."
        evt = holder.get("event")
        if isinstance(evt, threading.Event):
            evt.set()

    def _rec_control_blocking(self, action: str, label: str = "rynis_rec") -> dict:
        holder: dict[str, object] = {"event": threading.Event(), "ok": False, "msg": "", "path": "", "size_bytes": 0}
        self._rawRecControl.emit(action, label, holder)
        evt: threading.Event = holder["event"]  # type: ignore[assignment]
        evt.wait(timeout=15.0)
        return holder

    @property
    def recording_config(self) -> RecordingConfig:
        return self._rec_config

    def update_recording_config(self, **changes: object) -> RecordingConfig:
        from dataclasses import replace

        self._rec_config = replace(self._rec_config, **changes)
        self.recordingConfigChanged.emit(self._rec_config)
        return self._rec_config

    def set_recordings_dir(self, folder: str) -> None:
        p = Path(folder).expanduser().resolve()
        p.mkdir(parents=True, exist_ok=True)
        self.backend.recordings_dir = p
        self.backend.screen_recorder.set_output_dir(p)
        self.recordingsLibraryUpdated.emit()

    def list_recordings(self) -> list[RecordingLibraryItem]:
        return _list_rec_files(self.backend.recordings_dir)

    def rename_recording(self, path: Path, new_name: str) -> tuple[bool, str]:
        ok, msg, _new_p = _rename_rec_file(path, new_name)
        if ok:
            self.recordingsLibraryUpdated.emit()
        return ok, msg

    def delete_recording(self, path: Path) -> tuple[bool, str]:
        ok, msg = _delete_rec_file(path, confirmed=True)
        if ok:
            self.recordingsLibraryUpdated.emit()
        return ok, msg

    def select_recording_region_interactive(self) -> None:
        screens = QGuiApplication.screens()
        if not screens:
            return
        idx = self._rec_config.monitor_index if 0 <= self._rec_config.monitor_index < len(screens) else 0
        screen = screens[idx]
        frozen = screen.grabWindow(0)
        if frozen.isNull():
            self.noticeEmitted.emit("Screen Recorder", "Could not grab screen for region selection.")
            return
        geom = screen.geometry()
        overlay = RegionSelectorOverlay(frozen, geom)
        self._region_overlay = overlay

        def _on_selected(rect: QRect) -> None:
            reg = (geom.x() + rect.x(), geom.y() + rect.y(), max(20, rect.width()), max(20, rect.height()))
            self.update_recording_config(capture_mode="region", region=reg)
            self.noticeEmitted.emit("Region Selected", f"Recording region set: {reg[2]}x{reg[3]} px.")
            self._region_overlay = None

        overlay.regionSelected.connect(_on_selected)
        overlay.cancelled.connect(lambda: setattr(self, "_region_overlay", None))
        overlay.show()

    def _resolve_recording_geometry(self) -> tuple[int, int, int, int] | None:
        cfg = self._rec_config
        screens = QGuiApplication.screens()
        if not screens:
            return None
        if cfg.capture_mode == "region" and cfg.region is not None:
            return cfg.region
        if cfg.capture_mode == "window" and cfg.window_hwnd:
            wins = list_visible_windows()
            win = next((w for w in wins if w.hwnd == cfg.window_hwnd), None)
            if win is not None and win.width > 20 and win.height > 20:
                return (win.x, win.y, win.width, win.height)
        idx = cfg.monitor_index if 0 <= cfg.monitor_index < len(screens) else 0
        g = screens[idx].geometry()
        return (g.x(), g.y(), g.width(), g.height())

    @staticmethod
    def _draw_cursor_overlay(img: QImage, cap_rect: tuple[int, int, int, int]) -> None:
        import ctypes
        import os

        if os.name != "nt":
            return
        try:
            x, y = AppController._win_cursor_xy()
            rx, ry, rw, rh = cap_rect
            if not (rx <= x <= rx + rw and ry <= y <= ry + rh):
                return
            sx = img.width() / max(1.0, float(rw))
            sy = img.height() / max(1.0, float(rh))
            px = (x - rx) * sx
            py = (y - ry) * sy
            left_down = bool(ctypes.windll.user32.GetAsyncKeyState(0x01) & 0x8000)
            right_down = bool(ctypes.windll.user32.GetAsyncKeyState(0x02) & 0x8000)

            p = QPainter(img)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            if left_down or right_down:
                ring_c = QColor("#22E6F5" if left_down else "#F472B6")
                ring_c.setAlphaF(0.75)
                p.setPen(QPen(ring_c, 2.5))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawEllipse(QPointF(px, py), 14.0, 14.0)
            arrow = QPolygonF(
                [
                    QPointF(px, py),
                    QPointF(px, py + 15.0),
                    QPointF(px + 4.5, py + 11.5),
                    QPointF(px + 10.5, py + 11.5),
                ]
            )
            p.setPen(QPen(QColor("#0F172A"), 1.2))
            p.setBrush(QColor("#FFFFFF"))
            p.drawPolygon(arrow)
            p.end()
        except Exception:
            pass

    @staticmethod
    def _win_cursor_xy() -> tuple[int, int]:
        from rynis.modules.computer_control.input_win32 import get_cursor_pos

        return get_cursor_pos()

    def start_screen_recording(
        self,
        *,
        label: str = "rynis_rec",
        ask_permission: bool = True,
    ) -> tuple[bool, str, object]:
        if self.kill_switch_active:
            msg = "Kill Switch is active — cannot start recording."
            self.noticeEmitted.emit("Recording Blocked", msg)
            return False, msg, None

        if ask_permission:
            ok_p, p_msg = self.backend.permission_manager.require(
                PermissionScope.SCREEN_RECORDING,
                f"Record {self._rec_config.capture_mode} video to MP4 in {self.backend.recordings_dir}",
                prompt_callback=self._on_perm_prompt_sync,
            )
            self.permissionsChanged.emit()
            if not ok_p:
                self.recordingStateChanged.emit(False, False, False, p_msg)
                return False, p_msg, None

        cap_rect = self._resolve_recording_geometry()
        if cap_rect is None:
            msg = "No display available for recording."
            self.recordingStateChanged.emit(False, False, False, msg)
            return False, msg, None

        rx, ry, rw, rh = cap_rect
        w, h = compute_target_dimensions(rw, rh, self._rec_config.resolution)
        fps = self._rec_config.fps

        # Graceful audio note (video-only works with zero microphone!)
        audio_input: str | None = None
        if self._rec_config.record_mic and not self._mic_available:
            self.noticeEmitted.emit(
                "Video-Only Recording",
                "Microphone not detected — recording video without microphone audio.",
            )

        ok, msg, path = self.backend.screen_recorder.start(
            w,
            h,
            label=label,
            fps=fps,
            audio_input=audio_input,
        )
        if not ok:
            self.recordingStateChanged.emit(False, False, False, msg)
            self.noticeEmitted.emit("Recording Error", msg)
            return False, msg, None

        self._rec_capture_rect = cap_rect
        self._rec_target_size = (w, h)
        self._rec_disk_tick = 0
        self._rec_timer.setInterval(max(16, int(round(1000.0 / max(2, fps)))))
        self._capture_recording_frame()
        self._rec_timer.start()
        self.recordingStateChanged.emit(True, False, False, msg)
        self.recordingTimerChanged.emit("00:00")
        self.backend.log_activity("recording", msg)
        self.activityUpdated.emit()
        return True, msg, path

    def restart_screen_recording(self) -> None:
        if self.backend.screen_recorder.is_recording:
            self.stop_screen_recording()
        self.start_screen_recording(ask_permission=False)

    def _on_perm_prompt_sync(self, scope: PermissionScope, reason: str) -> str:
        holder: dict[str, object] = {"decision": "deny"}
        self._on_perm_prompt_ui(scope, reason, holder)
        return str(holder.get("decision") or "deny")

    def _capture_recording_frame(self) -> None:
        rec = self.backend.screen_recorder
        if not rec.is_recording:
            self._rec_timer.stop()
            return

        # Periodic disk space guard (~every 3s)
        self._rec_disk_tick += 1
        if self._rec_disk_tick % max(15, self._rec_config.fps * 3) == 0:
            ok_d, _mb, d_msg = check_disk_space_ok(self.backend.recordings_dir, min_free_mb=150.0)
            if not ok_d:
                self.stop_screen_recording()
                self.noticeEmitted.emit("Recording Stopped (Disk Full)", d_msg)
                return

        cap_rect = self._resolve_recording_geometry() or self._rec_capture_rect
        rx, ry, rw, rh = cap_rect
        center = QRect(rx, ry, max(1, rw), max(1, rh)).center()
        screen = QGuiApplication.screenAt(center) or QGuiApplication.primaryScreen()
        if screen is None:
            return
        sg = screen.geometry()
        pix = screen.grabWindow(0, rx - sg.x(), ry - sg.y(), max(2, rw), max(2, rh))
        if pix.isNull():
            return

        w, h = self._rec_target_size
        img = pix.toImage().scaled(
            w,
            h,
            Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.FastTransformation,
        ).convertToFormat(QImage.Format.Format_RGB888)

        if self._rec_config.show_cursor:
            self._draw_cursor_overlay(img, cap_rect)

        bpl = img.bytesPerLine()
        row_bytes = w * 3
        raw_view = bytes(img.bits())
        if bpl == row_bytes:
            rgb = raw_view[: row_bytes * h]
        else:
            rgb = b"".join(raw_view[y * bpl : y * bpl + row_bytes] for y in range(h))
        rec.push_rgb_frame(rgb)
        timer_str = rec.formatted_timer()
        status = (
            f"PAUSED (sensitive window detected) • {timer_str}"
            if rec.is_privacy_paused
            else f"{'PAUSED' if rec.is_paused else 'RECORDING'} • {timer_str} • {rec.frames_written} frames"
        )
        self.recordingTimerChanged.emit(timer_str)
        self.recordingStateChanged.emit(True, rec.is_paused, rec.is_privacy_paused, status)

    def pause_screen_recording(self) -> None:
        self.backend.screen_recorder.pause()
        self.recordingStateChanged.emit(True, True, False, "Recording paused by user.")

    def resume_screen_recording(self) -> None:
        self.backend.screen_recorder.resume()
        self.recordingStateChanged.emit(True, False, False, "Recording resumed.")

    def stop_screen_recording(self):
        self._rec_timer.stop()
        res = self.backend.screen_recorder.stop()
        self.recordingTimerChanged.emit("00:00")
        self.recordingStateChanged.emit(False, False, False, res.message)
        self.recordingCompleted.emit(res.ok, str(res.path) if res.path else "", res.message)
        self.recordingsLibraryUpdated.emit()
        self.backend.log_activity("recording", res.message, level="info" if res.ok else "warning")
        self.activityUpdated.emit()
        return res

    # ------------------------------------------------------------------
    # End-to-End Recorded Workflows (Notepad Test & WhatsApp Record+Send)
    # ------------------------------------------------------------------
    def _request_task_permissions(self, scopes: tuple[PermissionScope, ...], task_label: str) -> tuple[bool, str]:
        for scope in scopes:
            ok, msg = self.backend.permission_manager.require(
                scope,
                task_label,
                prompt_callback=self._prompt_permission_blocking,
            )
            self.permissionsChanged.emit()
            if not ok:
                return False, msg
        return True, "All task permissions granted."

    def run_recorded_notepad_test(self) -> None:
        """Test 1: Record Notepad opening, typing a test sentence, save MP4 & verify."""
        if self._workflow_busy:
            self.noticeEmitted.emit("Workflow Busy", "Another recorded workflow is already running.")
            return
        if not self.backend.task_orchestrator.try_acquire("notepad_record_workflow"):
            self.noticeEmitted.emit(
                "Orchestrator Busy",
                f"Another module holds the execution lock: {self.backend.task_orchestrator.active_owner}.",
            )
            return
        self._workflow_busy = True

        def _worker() -> None:
            rec_started = False
            try:
                self._rawWorkflowMsg.emit("Requesting temporary permissions...")
                ok_p, p_msg = self._request_task_permissions(
                    (
                        PermissionScope.SCREEN_RECORDING,
                        PermissionScope.APP_ACCESS,
                        PermissionScope.KEYBOARD_CONTROL,
                        PermissionScope.FILE_ACCESS,
                    ),
                    "Record Notepad Test Workflow",
                )
                if not ok_p:
                    self._rawWorkflowMsg.emit(p_msg)
                    return

                self._rawWorkflowMsg.emit("Starting MP4 screen recording...")
                rec_info = self._rec_control_blocking("start", "notepad_test")
                if not rec_info.get("ok"):
                    self._rawWorkflowMsg.emit(str(rec_info.get("msg")))
                    return
                rec_started = True
                time.sleep(0.5)

                self._rawWorkflowMsg.emit("Opening Notepad (real verification)...")
                from rynis.modules.computer_control.apps_windows import open_application
                from rynis.modules.computer_control.input_win32 import type_text

                ok_open, open_msg, ver_open = open_application("notepad", verify_timeout_s=5.0)
                if not ok_open or not ver_open:
                    self._rawWorkflowMsg.emit(f"Notepad launch failed: {open_msg}")
                    return

                time.sleep(0.8)
                self._rawWorkflowMsg.emit("Typing test sentence into Notepad...")
                type_text("Hello from RYNIS — real recorded Notepad automation test.")
                time.sleep(1.2)

                self._rawWorkflowMsg.emit("Stopping & verifying MP4 recording...")
                stop_info = self._rec_control_blocking("stop")
                rec_started = False
                self._rawWorkflowMsg.emit(f"Finished: {stop_info.get('msg')}")
            except Exception as exc:
                self._rawWorkflowMsg.emit(f"Workflow error: {exc}")
            finally:
                if rec_started:
                    self._rec_control_blocking("stop")
                self.backend.permission_manager.end_task_scope("Notepad test workflow ended")
                self.backend.task_orchestrator.release()
                self.permissionsChanged.emit()
                self._workflow_busy = False

        threading.Thread(target=_worker, daemon=True, name="rynis-wf-notepad").start()

    def run_recorded_whatsapp_workflow(self, contact: str, message: str = "Hi") -> None:
        """Test 2: Open WhatsApp, record process, find contact, type message, ask FINAL Send Confirmation."""
        c = contact.strip()
        m = message.strip() or "Hi"
        if not c:
            self.noticeEmitted.emit("Missing Recipient", "Enter the exact WhatsApp contact name first.")
            return
        if self._workflow_busy:
            self.noticeEmitted.emit("Workflow Busy", "Another recorded workflow is already running.")
            return
        if not self.backend.task_orchestrator.try_acquire("notepad_record_workflow"):
            self.noticeEmitted.emit(
                "Orchestrator Busy",
                f"Another module holds the execution lock: {self.backend.task_orchestrator.active_owner}.",
            )
            return
        self._workflow_busy = True

        def _worker() -> None:
            rec_started = False
            try:
                self._rawWorkflowMsg.emit("Requesting temporary permissions for WhatsApp + Recording...")
                ok_p, p_msg = self._request_task_permissions(
                    (
                        PermissionScope.SCREEN_RECORDING,
                        PermissionScope.APP_ACCESS,
                        PermissionScope.KEYBOARD_CONTROL,
                        PermissionScope.FILE_ACCESS,
                    ),
                    f"Record WhatsApp workflow for '{c}' (approve before send)",
                )
                if not ok_p:
                    self._rawWorkflowMsg.emit(p_msg)
                    return

                self._rawWorkflowMsg.emit("Starting MP4 screen recording...")
                rec_info = self._rec_control_blocking("start", "whatsapp_task")
                if not rec_info.get("ok"):
                    self._rawWorkflowMsg.emit(str(rec_info.get("msg")))
                    return
                rec_started = True
                time.sleep(0.5)

                self._rawWorkflowMsg.emit(f"Opening WhatsApp & finding '{c}' (WITHOUT sending)...")
                wa = self.backend.pc_control._whatsapp
                ok_st, st_msg, ver_contact = wa.stage_chat_and_message(
                    c,
                    m,
                    allow_web_fallback=True,
                )
                time.sleep(1.0)

                self._rawWorkflowMsg.emit("Stopping & verifying MP4 recording...")
                stop_info = self._rec_control_blocking("stop")
                rec_started = False
                mp4_path = str(stop_info.get("path") or "")
                mp4_kb = float(stop_info.get("size_bytes") or 0) / 1024.0

                if not ok_st:
                    self._rawWorkflowMsg.emit(f"Stopped before send: {st_msg} | Recording: {stop_info.get('msg')}")
                    return

                contact_warn = (
                    "✓ Contact title matched."
                    if ver_contact
                    else "⚠ Contact title could NOT be auto-verified — please visually inspect WhatsApp before clicking Yes!"
                )
                attach_label = f"{mp4_path} ({mp4_kb:.1f} KB)" if stop_info.get("ok") and mp4_path else "No valid MP4 recorded"
                final_prompt = (
                    "FINAL SEND CONFIRMATION\n\n"
                    f"Recipient: {c}\n"
                    f"Message: {m}\n"
                    f"Attachment: {attach_label}\n"
                    f"Check: {contact_warn}\n\n"
                    "Send this message & recording NOW?"
                )
                approved = self._confirm_on_ui_thread(final_prompt)
                if not approved:
                    self._rawWorkflowMsg.emit(
                        f"Cancelled by user before sending. Recording saved: {mp4_path or 'none'}"
                    )
                    return

                self._rawWorkflowMsg.emit("Sending approved message & MP4 attachment...")
                _ok_s, send_msg, _ver_s = wa.attach_and_send_with_approval(
                    contact=c,
                    message=m,
                    attachment_path=mp4_path if stop_info.get("ok") and mp4_path else None,
                    copy_file_to_clipboard=self._copy_file_to_clipboard_blocking,
                    confirmed=True,
                )
                self._rawWorkflowMsg.emit(send_msg)
            except Exception as exc:
                self._rawWorkflowMsg.emit(f"WhatsApp workflow error: {exc}")
            finally:
                if rec_started:
                    self._rec_control_blocking("stop")
                self.backend.permission_manager.end_task_scope("WhatsApp workflow ended")
                self.backend.task_orchestrator.release()
                self.permissionsChanged.emit()
                self._workflow_busy = False

        threading.Thread(target=_worker, daemon=True, name="rynis-wf-whatsapp").start()

    # ------------------------------------------------------------------
    # PC Intelligence, Personal Assistant & Smart Proactivity
    # ------------------------------------------------------------------
    def get_pc_intelligence_report(self) -> PCIntelligenceReport:
        snap = self._last_snapshot or self.backend.get_system_snapshot()
        return self.backend.pc_intel.build_report(snap, include_processes=True)

    def build_daily_briefing(self) -> str:
        snap = self._last_snapshot or self.backend.get_system_snapshot()
        drives = self.backend.pc_intel.list_drives()
        gpu = self.backend.pc_intel.probe_gpu()
        score, advisories = self.backend.pc_intel.evaluate_health(snap, drives, gpu)
        return self.backend.assistant_store.build_daily_briefing(
            memory_count=self.backend.memory_store.count(),
            health_score=score,
            advisories=advisories,
            mic_available=self._mic_available,
        )

    def add_reminder(self, title: str, due_at: str = "", priority: str = "normal") -> None:
        try:
            self.backend.assistant_store.add_reminder(title, due_at=due_at, priority=priority)
            self.assistantUpdated.emit()
        except ValueError as exc:
            self.noticeEmitted.emit("Reminder Error", str(exc))

    def set_reminder_completed(self, reminder_id: str, completed: bool) -> None:
        self.backend.assistant_store.set_reminder_completed(reminder_id, completed)
        self.assistantUpdated.emit()

    def delete_reminder(self, reminder_id: str) -> None:
        self.backend.assistant_store.delete_reminder(reminder_id)
        self.assistantUpdated.emit()

    def add_project(self, name: str, notes: str = "") -> None:
        try:
            self.backend.assistant_store.add_project(name, notes=notes)
            self.assistantUpdated.emit()
        except ValueError as exc:
            self.noticeEmitted.emit("Project Error", str(exc))

    def delete_project(self, project_id: str) -> None:
        self.backend.assistant_store.delete_project(project_id)
        self.assistantUpdated.emit()

    def mark_notifications_read(self) -> None:
        self.backend.assistant_store.mark_all_notifications_read()
        self.assistantUpdated.emit()

    def clear_notifications(self) -> None:
        self.backend.assistant_store.clear_notifications()
        self.assistantUpdated.emit()

    def _run_proactivity_check(self) -> None:
        if self._last_snapshot is None:
            return
        drives = self.backend.pc_intel.list_drives()
        alerts = self.backend.proactivity.check(
            self._last_snapshot,
            drives,
            assistant=self.backend.assistant_store,
        )
        for alert in alerts:
            self.backend.assistant_store.add_notification(alert.title, alert.message, alert.level)
            self.noticeEmitted.emit(alert.title, alert.message)
        if alerts:
            self.assistantUpdated.emit()

    # ------------------------------------------------------------------
    # Autonomous AI Task Automation Engine (Step 8)
    # ------------------------------------------------------------------
    def _confirm_on_ui_thread(self, prompt: str) -> bool:
        holder: dict[str, object] = {"event": threading.Event(), "allowed": False}
        self._rawConfirmRequest.emit(prompt, holder)
        evt: threading.Event = holder["event"]  # type: ignore[assignment]
        evt.wait(timeout=120.0)
        return bool(holder.get("allowed", False))

    def _ask_failure_decision(self, step: AutomationStep, err_msg: str) -> str:
        holder: dict[str, object] = {"event": threading.Event(), "decision": "abort"}
        self._rawFailureRequest.emit(step, err_msg, holder)
        evt: threading.Event = holder["event"]  # type: ignore[assignment]
        evt.wait(timeout=120.0)
        return str(holder.get("decision") or "abort")

    def _on_failure_request(self, step: AutomationStep, err_msg: str, holder: dict) -> None:
        box = QMessageBox(None)
        box.setWindowTitle("Task Step Failed — Recovery")
        box.setIcon(QMessageBox.Icon.Warning)
        box.setText(f"Step failed: {step.description}\n\n{err_msg}\n\nHow should RYNIS proceed?")
        retry_btn = box.addButton("Retry Step", QMessageBox.ButtonRole.AcceptRole)
        skip_btn = box.addButton("Skip Step", QMessageBox.ButtonRole.ActionRole)
        box.addButton("Abort Task", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        clicked = box.clickedButton()
        if clicked is retry_btn:
            holder["decision"] = "retry"
        elif clicked is skip_btn:
            holder["decision"] = "skip"
        else:
            holder["decision"] = "abort"
        evt = holder.get("event")
        if isinstance(evt, threading.Event):
            evt.set()

    def draft_automation_task(self, goal: str, *, use_ai: bool = True) -> None:
        cleaned = goal.strip()
        if not cleaned:
            self.automationError.emit("Please enter an instruction first.")
            return
        self.automationPlanningChanged.emit(True)

        def _worker() -> None:
            task = self.backend.automation_planner.create_plan(cleaned, use_ai=use_ai)
            self._rawAutoDraft.emit(task)

        threading.Thread(target=_worker, daemon=True, name="rynis-auto-plan").start()

    def _on_auto_draft_ready(self, task: AutomationTask) -> None:
        self.automationPlanningChanged.emit(False)
        if task.blocked_reason:
            self.automationError.emit(task.blocked_reason)
            self.backend.log_activity("automation", f"Plan blocked: {task.blocked_reason}", level="warning")
            self.activityUpdated.emit()
            return
        self.backend.automation_engine.stage_draft(task)
        self.automationDraftChanged.emit(task)
        self.backend.log_activity(
            "automation",
            f"Drafted {task.total_steps}-step plan ({task.planner_source}): {task.goal}",
        )
        self.activityUpdated.emit()

    def update_automation_draft_step(self, step_id: str, *, description: str | None = None, args: dict | None = None) -> None:
        if self.backend.automation_engine.update_draft_step(step_id, description=description, args=args):
            self.automationDraftChanged.emit(self.backend.automation_engine.draft_task)

    def remove_automation_draft_step(self, step_id: str) -> None:
        if self.backend.automation_engine.remove_draft_step(step_id):
            self.automationDraftChanged.emit(self.backend.automation_engine.draft_task)

    def move_automation_draft_step(self, step_id: str, delta: int) -> None:
        if self.backend.automation_engine.move_draft_step(step_id, delta):
            self.automationDraftChanged.emit(self.backend.automation_engine.draft_task)

    def cancel_automation_draft(self) -> None:
        self.backend.automation_engine.cancel_draft()
        self.automationDraftChanged.emit(None)
        self.activityUpdated.emit()

    def approve_automation_draft(self) -> None:
        if self.kill_switch_active:
            self.noticeEmitted.emit("Kill Switch Engaged", "Release the Kill Switch before running tasks.")
            return
        if not self.backend.pc_control.control_enabled:
            reply = QMessageBox.question(
                None,
                "Enable PC Control?",
                "PC Control is currently OFF. Enable PC Control so RYNIS can execute this approved plan?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return
            self.backend.pc_control.set_control_enabled(True)
            self.controlStatusChanged.emit()

        # Optional auto-recording of approved autonomous tasks
        self._rec_auto_for_task = False
        if self._rec_config.auto_record_tasks and not self.backend.screen_recorder.is_recording:
            ok_rec, _rmsg, _rpath = self.start_screen_recording(label="auto_task", ask_permission=True)
            self._rec_auto_for_task = bool(ok_rec)

        ok, msg = self.backend.automation_engine.approve_and_start(
            on_update=lambda t: self._rawAutoUpdate.emit(t),
            on_finished=lambda t: self._rawAutoDone.emit(t),
            confirmation_callback=self._confirm_on_ui_thread,
            failure_callback=self._ask_failure_decision,
            run_async=True,
        )
        if not ok:
            self.automationError.emit(msg)
            return
        self.set_core_state(CoreState.EXECUTING, "autonomous task")
        self.automationDraftChanged.emit(None)
        self.noticeEmitted.emit("Automation Started", msg)

    def pause_automation(self) -> None:
        if self.backend.automation_engine.pause():
            task = self.backend.automation_engine.active_task
            if task is not None:
                self.automationUpdated.emit(task)
            self.noticeEmitted.emit("Task Paused", "Execution paused before the next step.")

    def resume_automation(self) -> None:
        if self.backend.automation_engine.resume():
            task = self.backend.automation_engine.active_task
            if task is not None:
                self.automationUpdated.emit(task)
            self.noticeEmitted.emit("Task Resumed", "Autonomous execution resumed.")

    def emergency_stop_automation(self) -> None:
        self.backend.automation_engine.emergency_stop()
        self.emergency_stop_control()

    def clear_automation_history(self) -> None:
        self.backend.automation_engine.clear_history()

    def _on_auto_update(self, task: AutomationTask) -> None:
        self.automationUpdated.emit(task)
        self.controlStatusChanged.emit()
        self.controlHistoryUpdated.emit()

    def _on_auto_done(self, task: AutomationTask) -> None:
        if self._rec_auto_for_task and self.backend.screen_recorder.is_recording:
            res = self.stop_screen_recording()
            self._rec_auto_for_task = False
            if res.ok and res.path is not None:
                task.context["recording_path"] = str(res.path)
                self.backend.automation_engine._save_history()
        self.automationFinished.emit(task)
        self.backend.add_task(
            f"Auto: {task.goal[:32]}",
            "completed" if task.status.value == "completed" else "pending",
            task.summary[:120],
        )
        self.tasksUpdated.emit()
        self.backend.log_activity(
            "automation",
            task.summary,
            level="info" if task.status.value == "completed" else "warning",
        )
        self.activityUpdated.emit()
        self.set_core_state(
            CoreState.IDLE if task.status.value != "failed" else CoreState.ERROR,
            f"automation {task.status.value}",
        )
        self.noticeEmitted.emit(f"Task {task.status.value.title()}", task.summary[:180])
        if self.voice.auto_speak and not self.kill_switch_active:
            self.voice_engine.speak_async(task.summary, role=VoiceRole.SYSTEM)

    # ------------------------------------------------------------------
    # Long-Term Memory (Approval-Gated, Local SQLite)
    # ------------------------------------------------------------------
    def list_memories(self, search: str = "", category: str = "") -> list[MemoryRecord]:
        return self.backend.memory_store.list_all(search=search, category=category)

    def add_memory(self, content: str, category: str = "fact", source: str = "user") -> tuple[bool, str]:
        try:
            rec = self.backend.memory_store.add(content, category=category, source=source, approved=True)
        except ValueError as exc:
            self.backend.log_activity("memory", f"Blocked memory save: {exc}", level="warning")
            self.activityUpdated.emit()
            return False, str(exc)
        self.backend.log_activity("memory", f"Saved [{rec.category}] memory ({rec.source}).")
        self.memoryUpdated.emit()
        self.activityUpdated.emit()
        return True, f"Saved memory [{rec.category}]: {rec.content}"

    def update_memory(self, memory_id: str, content: str, category: str | None = None) -> tuple[bool, str]:
        try:
            rec = self.backend.memory_store.update(memory_id, content, category)
        except (ValueError, KeyError) as exc:
            return False, str(exc)
        self.backend.log_activity("memory", f"Updated memory '{memory_id}' [{rec.category}].")
        self.memoryUpdated.emit()
        self.activityUpdated.emit()
        return True, f"Updated memory [{rec.category}]."

    def delete_memory(self, memory_id: str) -> tuple[bool, str]:
        deleted = self.backend.memory_store.delete(memory_id)
        if not deleted:
            return False, "Memory entry was not found."
        self.backend.log_activity("memory", f"Deleted memory '{memory_id}'.")
        self.memoryUpdated.emit()
        self.activityUpdated.emit()
        return True, "Deleted saved memory."

    def clear_all_memories(self) -> int:
        removed = self.backend.memory_store.clear_all(confirmed=True)
        self.backend.log_activity("memory", f"Cleared {removed} long-term memory entry/entries.", level="warning")
        self.memoryUpdated.emit()
        self.activityUpdated.emit()
        return removed

    def toggle_wake_word(self) -> None:
        self.update_voice(wake_word_enabled=not self.voice.wake_word_enabled)

    def _maybe_prompt_memory(self, user_text: str, source: str = "chat") -> None:
        candidate = detect_memory_candidate(user_text)
        if candidate is None:
            return
        # Skip prompting if already stored verbatim (case-insensitive)
        existing = self.backend.memory_store.list_all()
        if any(r.content.lower() == candidate.content.lower() for r in existing):
            return
        reply = QMessageBox.question(
            None,
            "Save to Long-Term Memory?",
            "RYNIS detected a personal preference or fact you may want remembered:\n\n"
            f"[{candidate.category.upper()}] {candidate.content}\n\n"
            "Save this to your local Long-Term Memory database?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            ok, msg = self.add_memory(candidate.content, category=candidate.category, source=source)
            self.noticeEmitted.emit("Memory Saved" if ok else "Memory Blocked", msg)

    # ------------------------------------------------------------------
    # Screen Vision (Opt-in, In-Memory, Privacy-First)
    # ------------------------------------------------------------------
    @property
    def current_vision_frame(self) -> CaptureFrame | None:
        return self._current_frame

    @property
    def vision_status(self) -> VisionStatus:
        if self._current_frame is not None and self.backend.screen_vision.status == VisionStatus.IDLE:
            return VisionStatus.CAPTURED
        return self.backend.screen_vision.status

    @property
    def vision_history(self) -> list[VisionAnalysisRecord]:
        return self.backend.screen_vision.history

    @staticmethod
    def list_displays() -> list[DisplayInfo]:
        screens = QGuiApplication.screens()
        primary = QGuiApplication.primaryScreen()
        result: list[DisplayInfo] = []
        for idx, scr in enumerate(screens):
            geom = scr.geometry()
            result.append(
                DisplayInfo(
                    index=idx,
                    name=scr.name() or f"Display {idx + 1}",
                    width=geom.width(),
                    height=geom.height(),
                    x=geom.x(),
                    y=geom.y(),
                    device_pixel_ratio=float(scr.devicePixelRatio()),
                    is_primary=(scr is primary),
                )
            )
        return result

    @staticmethod
    def list_capture_windows() -> list[WindowInfo]:
        return list_visible_windows()

    @staticmethod
    def _pixmap_to_png_bytes(pixmap: QPixmap, max_width: int = 1920) -> tuple[bytes, int, int]:
        scaled = (
            pixmap.scaledToWidth(max_width, Qt.TransformationMode.SmoothTransformation)
            if pixmap.width() > max_width
            else pixmap
        )
        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        scaled.save(buf, "PNG")
        raw = bytes(buf.data())
        buf.close()
        return raw, scaled.width(), scaled.height()

    def _store_capture(
        self,
        pixmap: QPixmap,
        *,
        source_kind: str,
        source_label: str,
        active_app: str = "",
        window_title: str = "",
        is_sensitive: bool = False,
        sensitive_reason: str = "",
    ) -> None:
        if self._current_frame is not None:
            self._current_frame.wipe()
        png_bytes, w, h = self._pixmap_to_png_bytes(pixmap)
        frame = CaptureFrame(
            png_bytes=png_bytes,
            width=w,
            height=h,
            source_kind=source_kind,
            source_label=source_label,
            active_app=active_app,
            window_title=window_title,
            is_sensitive=is_sensitive,
            sensitive_reason=sensitive_reason,
        )
        self._current_frame = frame
        self.backend.screen_vision.reset_context()
        self.backend.log_activity("vision", f"Captured {source_label} ({w}x{h} px, in-memory).")
        self.activityUpdated.emit()
        self.visionFrameChanged.emit(frame)
        self.visionStatusChanged.emit(VisionStatus.CAPTURED)

    def capture_display(self, display_index: int = 0) -> bool:
        screens = QGuiApplication.screens()
        if not screens:
            self.noticeEmitted.emit("Screen Vision", "No display detected.")
            return False
        idx = display_index if 0 <= display_index < len(screens) else 0
        screen = screens[idx]
        pix = screen.grabWindow(0)
        if pix.isNull():
            self.noticeEmitted.emit("Screen Vision", f"Failed to capture Display {idx + 1}.")
            return False
        fg = get_active_window()
        win_title = fg.title if fg else ""
        app_name = fg.process_name if fg else ""
        sensitive, reason = (fg.is_sensitive, fg.sensitive_reason) if fg else (False, "")
        self._store_capture(
            pix,
            source_kind="screen",
            source_label=f"Display {idx + 1} ({screen.name()})",
            active_app=app_name,
            window_title=win_title,
            is_sensitive=sensitive,
            sensitive_reason=reason,
        )
        return True

    def capture_window(self, window: WindowInfo) -> bool:
        screen = QGuiApplication.screenAt(QRect(window.x, window.y, window.width, window.height).center())
        if screen is None:
            screen = QGuiApplication.primaryScreen()
        if screen is None:
            return False
        s_geom = screen.geometry()
        rel_x = window.x - s_geom.x()
        rel_y = window.y - s_geom.y()
        pix = screen.grabWindow(0, rel_x, rel_y, window.width, window.height)
        if pix.isNull():
            self.noticeEmitted.emit("Screen Vision", f"Could not capture window '{window.title}'.")
            return False
        self._store_capture(
            pix,
            source_kind="window",
            source_label=f"Window: {window.title[:36]}",
            active_app=window.process_name,
            window_title=window.title,
            is_sensitive=window.is_sensitive,
            sensitive_reason=window.sensitive_reason,
        )
        return True

    def capture_region_interactive(self, display_index: int = 0) -> None:
        screens = QGuiApplication.screens()
        if not screens:
            return
        idx = display_index if 0 <= display_index < len(screens) else 0
        screen = screens[idx]
        frozen = screen.grabWindow(0)
        if frozen.isNull():
            self.noticeEmitted.emit("Screen Vision", "Could not grab display for region selection.")
            return
        geom = screen.geometry()
        overlay = RegionSelectorOverlay(frozen, geom)
        self._region_overlay = overlay

        def _on_selected(rect: QRect) -> None:
            sx = frozen.width() / max(1, geom.width())
            sy = frozen.height() / max(1, geom.height())
            crop_rect = QRect(
                int(rect.x() * sx),
                int(rect.y() * sy),
                int(rect.width() * sx),
                int(rect.height() * sy),
            )
            cropped = frozen.copy(crop_rect)
            fg = get_active_window()
            title = fg.title if fg else ""
            proc = fg.process_name if fg else ""
            sens, reason = check_sensitive_window(title, proc)
            self._store_capture(
                cropped,
                source_kind="region",
                source_label=f"Region ({cropped.width()}x{cropped.height()})",
                active_app=proc,
                window_title=title,
                is_sensitive=sens,
                sensitive_reason=reason,
            )
            self._region_overlay = None

        overlay.regionSelected.connect(_on_selected)
        overlay.cancelled.connect(lambda: setattr(self, "_region_overlay", None))
        overlay.show()

    def discard_vision_capture(self) -> None:
        if self._current_frame is not None:
            self._current_frame.wipe()
            self._current_frame = None
        self.backend.screen_vision.reset_context()
        self.visionFrameChanged.emit(None)
        self.visionStatusChanged.emit(VisionStatus.IDLE)

    def analyze_vision_frame(self, action: VisionAction, custom_question: str = "") -> None:
        if self.kill_switch_active:
            self.noticeEmitted.emit("Kill Switch Engaged", "Release the Kill Switch before analyzing screens.")
            return
        frame = self._current_frame
        if frame is None or not frame.png_bytes:
            self.noticeEmitted.emit("Screen Vision", "Capture a screen, window, or region first.")
            return
        self.visionStatusChanged.emit(VisionStatus.ANALYZING)
        self.set_core_state(CoreState.THINKING, "analyzing screen")

        def _worker() -> None:
            try:
                rec = self.backend.screen_vision.analyze(
                    frame, action=action, custom_question=custom_question
                )
                self._rawVisionResult.emit(rec)
            except BrainError as exc:
                self._rawVisionError.emit(exc.code, str(exc))
            except Exception as exc:
                self._rawVisionError.emit("unexpected", f"Vision analysis failed: {exc}")

        threading.Thread(target=_worker, daemon=True, name="rynis-screen-vision").start()

    def cancel_vision_analysis(self) -> None:
        self.backend.screen_vision.cancel()
        self.visionStatusChanged.emit(VisionStatus.CANCELLED)
        self.set_core_state(CoreState.IDLE, "vision cancelled")
        self.noticeEmitted.emit("Screen Vision", "Analysis cancelled.")

    def clear_vision_history(self) -> None:
        self.backend.screen_vision.clear_history()
        self.visionHistoryUpdated.emit()
        self.visionStatusChanged.emit(self.vision_status)

    def _on_vision_result(self, record: VisionAnalysisRecord) -> None:
        self.visionStatusChanged.emit(VisionStatus.COMPLETE)
        self.visionResultReady.emit(record)
        self.visionHistoryUpdated.emit()
        self.set_core_state(CoreState.IDLE, "vision complete")
        self.backend.add_task(
            f"Vision: {record.action.value.replace('_', ' ').title()}",
            "completed",
            f"{record.source_label} ({record.latency_ms} ms)",
        )
        self.backend.log_activity("vision", f"Analyzed {record.source_label} ({record.latency_ms} ms).")
        self.tasksUpdated.emit()
        self.activityUpdated.emit()

    def _on_vision_error(self, code: str, message: str) -> None:
        if code == "cancelled":
            self.visionStatusChanged.emit(VisionStatus.CANCELLED)
            self.set_core_state(CoreState.IDLE, "vision cancelled")
            return
        self.visionStatusChanged.emit(VisionStatus.ERROR)
        self.set_core_state(CoreState.ERROR, "vision error")
        self.backend.log_activity("vision", f"[{code}] {message}", level="error")
        self.activityUpdated.emit()
        self.noticeEmitted.emit("Screen Vision Error", message)

    def request_screen_vision(self) -> None:
        self.capture_display(0)

    def launch_app(self, key: str) -> None:
        ok, msg = self.backend.launch_item(key)
        self.activityUpdated.emit()
        self.tasksUpdated.emit()
        if not ok:
            self.noticeEmitted.emit("Launcher", msg)

    def get_launcher_items(self) -> tuple[LauncherItem, ...]:
        return self.backend.get_launcher_items()

    def get_module_statuses(self) -> list[ModuleStatus]:
        return self.backend.get_module_statuses()

    def get_secret_presence(self) -> dict[str, bool]:
        return self.backend.get_secret_presence()

    def refresh_telemetry(self) -> None:
        snap = self.backend.get_system_snapshot()
        self._last_snapshot = snap
        if snap.cpu_percent is not None:
            self.cpu_history.append(snap.cpu_percent)
        if snap.memory_percent is not None:
            self.mem_history.append(snap.memory_percent)
        self.telemetryUpdated.emit(snap)
