"""Shared RYNIS backend facade independent of any GUI toolkit.

All four desktop interface modes share a single `RynisBackend` instance so
switching themes/modes never resets messages, tasks, activity, or state.
"""

from __future__ import annotations

import logging
import os
import subprocess
from collections import deque
from dataclasses import dataclass
from pathlib import Path

from rynis.core.config import (
    CONFIG_DIR,
    PROJECT_ROOT,
    SETTINGS_PATH,
    default_appearance,
    get_secret_presence,
    load_config,
    load_permission_policy,
    resolve_data_dir,
    save_config,
)
from rynis.core.events import EventBus
from rynis.core.logging_setup import configure_logging
from rynis.core.models import (
    ActivityEntry,
    AnimationIntensity,
    AppearanceConfig,
    BackgroundStyle,
    BrainConfig,
    BrainStatus,
    ChatMessage,
    CoreState,
    InterfaceMode,
    ModuleStatus,
    PermissionPolicySnapshot,
    RynisConfig,
    SystemSnapshot,
    TaskEntry,
    VoiceConfig,
    VoiceMode,
)
from rynis.core.system_monitor import SystemMonitor
from rynis.modules.ai_brain.brain import AIBrain
from rynis.modules.ai_brain.providers.base import BrainResponse
from rynis.modules.avatar_3d import AvatarConfigStore
from rynis.modules.screen_vision.analyzer import ScreenVisionAnalyzer
from rynis.modules.screen_vision.contracts import VisionStatus
from rynis.modules.computer_control.engine import PCControlEngine
from rynis.modules.computer_control.tool_registry import ToolRegistry
from rynis.modules.file_intelligence.service import FileIntelligenceService
from rynis.modules.file_transfer import FileTransferManager
from rynis.modules.memory.store import MemoryStore
from rynis.modules.pc_intelligence.service import PCIntelligenceService
from rynis.modules.personal_assistant.proactivity import ProactivityMonitor
from rynis.modules.personal_assistant.store import PersonalAssistantStore
from rynis.modules.safety.gate import SafetyGate
from rynis.modules.safety.permissions import PermissionManager
from rynis.modules.screen_vision.recorder import ScreenRecorder
from rynis.modules.task_automation.engine import AutonomousTaskEngine
from rynis.modules.task_automation.planner import AutonomousTaskPlanner
from rynis.modules.visual_agent import (
    TaskOrchestrator,
    VisualActionCoordinator,
    VisualStateObserver,
)

_logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class LauncherItem:
    """Safe allowlisted Windows 11 application launcher entry."""

    key: str
    label: str
    subtitle: str
    kind: str  # "uri" | "exe" | "folder"
    target: str


SAFE_LAUNCHER_ITEMS: tuple[LauncherItem, ...] = (
    LauncherItem("explorer", "Explorer", "Windows File Explorer", "exe", "explorer.exe"),
    LauncherItem("terminal", "Terminal", "Windows Terminal shell", "exe", "wt.exe"),
    LauncherItem("notepad", "Notepad", "Windows Notepad", "exe", "notepad.exe"),
    LauncherItem("calc", "Calculator", "Windows Calculator", "exe", "calc.exe"),
    LauncherItem("taskmgr", "Task Mgr", "Windows Task Manager", "exe", "taskmgr.exe"),
    LauncherItem("settings", "Settings", "Windows 11 Settings", "uri", "ms-settings:"),
    LauncherItem("rynis_root", "RYNIS Dir", "Open project workspace", "folder", str(PROJECT_ROOT)),
    LauncherItem("rynis_cfg", "Config Dir", "Open YAML config folder", "folder", str(CONFIG_DIR)),
)

_MODULE_CATALOG: tuple[tuple[str, str, int, str, str], ...] = (
    ("desktop_ui", "Desktop UI", 1, "Step 2", "PySide6 multi-mode interface shell"),
    ("ai_brain", "AI Brain", 2, "Step 4", "Gemini conversational engine & task planner"),
    ("voice_engine", "Voice Engine", 3, "Step 3", "Real mic STT, natural TTS & Voice Studio"),
    ("screen_vision", "Screen Vision", 4, "Step 5", "Opt-in multi-monitor capture, OCR & Gemini Vision"),
    ("computer_control", "Computer Control", 5, "Step 6", "Guarded Win32 mouse, keyboard, app & file control"),
    ("memory", "Long-term Memory", 6, "Step 7", "Persistent local SQLite memory with privacy gate"),
    ("wake_word", "Wake Word", 7, "Step 7", "Low-CPU local VAD 'Hey RYNIS' keyword spotter"),
    ("web_research", "Web Research", 8, "Step 4", "Google Search grounding with source links"),
    ("task_automation", "Task Automation", 9, "Step 8", "Approved multi-step workflows with recovery & Pause/Stop"),
    ("safety", "Safety & Permissions", 10, "Step 2 / M2", "Zero-trust policy gate & audit log"),
)


class RynisBackend:
    """Backend state & services shared across every RYNIS UI mode."""

    def __init__(self, settings_path: Path = SETTINGS_PATH) -> None:
        self.settings_path = settings_path
        self.config: RynisConfig = load_config(settings_path=settings_path)
        self.data_dir: Path = resolve_data_dir(self.config)
        self.log_path: Path = configure_logging(self.config.logging, self.data_dir)
        self.event_bus = EventBus()
        self.system_monitor = SystemMonitor()
        self.policy: PermissionPolicySnapshot = load_permission_policy()
        self.safety_gate = SafetyGate(project_data_dir=self.data_dir)
        self.permission_manager = PermissionManager()
        self.recordings_dir = self.data_dir / "recordings"
        self.screen_recorder = ScreenRecorder(self.recordings_dir, fps=6)
        self.task_orchestrator = TaskOrchestrator()
        self.visual_observer = VisualStateObserver(self.config.brain)
        self.pc_control = PCControlEngine(self.safety_gate, project_root=PROJECT_ROOT)
        self.tool_registry = ToolRegistry(self.pc_control)
        self.visual_coordinator = VisualActionCoordinator(self.visual_observer, self.tool_registry)
        self.memory_store = MemoryStore(self.data_dir / "memory" / "rynis_memory.db")
        self.avatar_store = AvatarConfigStore(self.data_dir / "avatars" / "avatar_config.json")
        self.pc_intel = PCIntelligenceService()
        self.assistant_store = PersonalAssistantStore(self.data_dir / "assistant" / "rynis_assistant.db")
        self.proactivity = ProactivityMonitor(cooldown_seconds=300.0)
        self.file_intel = FileIntelligenceService(self.safety_gate, project_root=PROJECT_ROOT)
        self.file_transfer = FileTransferManager(self.safety_gate, project_root=PROJECT_ROOT)
        self.ai_brain = AIBrain(
            self.config.brain,
            tool_declarations=self.tool_registry.declarations(),
            tool_executor=self.tool_registry.execute,
            memory_context_provider=self.memory_store.format_context_block,
        )
        self.screen_vision = ScreenVisionAnalyzer(self.config.brain)
        self.automation_planner = AutonomousTaskPlanner(
            ai_brain=self.ai_brain,
            memory_context_provider=self.memory_store.format_context_block,
        )
        self.automation_engine = AutonomousTaskEngine(
            tool_registry=self.tool_registry,
            pc_control=self.pc_control,
            history_path=self.data_dir / "tasks" / "history.json",
        )

        self.core_state: CoreState = CoreState.IDLE
        self.kill_switch_active: bool = False
        self.chat_history: list[ChatMessage] = []
        self.activity_log: deque[ActivityEntry] = deque(maxlen=250)
        self.tasks: list[TaskEntry] = []

        self._bootstrap_session()

    def _bootstrap_session(self) -> None:
        self.add_task(
            "Core Kernel Initialized",
            "completed",
            f"Loaded {self.config.appearance.mode.value.upper()} mode configuration.",
        )
        self.add_task(
            "Safety Policy Loaded",
            "completed",
            f"Default policy: {self.policy.default_policy.upper()} | Kill switch: {self.policy.kill_switch_hotkey}",
        )
        if self.ai_brain.is_configured:
            self.add_task(
                "AI Brain Ready",
                "completed",
                f"Gemini model '{self.config.brain.model}' configured (key loaded securely).",
            )
            boot_msg = (
                "RYNIS is online. AI Brain (Gemini), Voice Studio, and Web Research grounding "
                "are ready. Computer automation and Screen Vision remain disabled."
            )
        else:
            self.add_task(
                "AI Brain Setup Needed",
                "pending",
                "Set GEMINI_API_KEY in .env (values never exposed) to enable live AI replies.",
            )
            boot_msg = (
                "RYNIS Desktop Environment online. Voice Studio (Step 3) is ready. "
                "To activate the AI Brain (Step 4), add GEMINI_API_KEY to your local .env file "
                "and check Settings -> AI Brain (Gemini)."
            )
        self.add_task(
            "Voice & Wake Word Ready",
            "completed",
            f"Step 3 active — mode: {self.config.voice.voice_mode.value}, lang: {self.config.voice.language.value}.",
        )
        self.add_task(
            "Screen Vision & Control",
            "not_connected",
            "Pending Milestone 5 — screen capture & automation are disabled.",
        )

        self.chat_history.append(
            ChatMessage(
                role="system",
                text=boot_msg,
                source="core",
            )
        )
        self.log_activity(
            "boot",
            f"RYNIS started in {self.config.appearance.mode.value.upper()} mode (no API keys exposed).",
        )
        _logger.info("RYNIS backend initialized (mode=%s)", self.config.appearance.mode.value)

    # ------------------------------------------------------------------
    # Appearance & Persistence
    # ------------------------------------------------------------------
    @property
    def appearance(self) -> AppearanceConfig:
        return self.config.appearance

    def update_appearance(self, **changes: object) -> AppearanceConfig:
        """Validate, apply, persist, and broadcast appearance updates."""
        current = self.config.appearance.model_dump()
        current.update(changes)
        updated = AppearanceConfig.model_validate(current)
        mode_changed = updated.mode != self.config.appearance.mode
        self.config.appearance = updated
        save_config(self.config, self.settings_path)
        if mode_changed:
            self.log_activity("theme", f"Switched interface mode to {updated.mode.value.upper()}.")
        else:
            changed_keys = ", ".join(sorted(changes.keys()))
            self.log_activity("theme", f"Updated appearance ({changed_keys}).")
        self.event_bus.publish("appearance.changed", {"appearance": updated})
        return updated

    def set_mode(self, mode: InterfaceMode) -> AppearanceConfig:
        return self.update_appearance(mode=mode)

    def restore_default_appearance(self) -> AppearanceConfig:
        defaults = default_appearance()
        self.config.appearance = defaults
        save_config(self.config, self.settings_path)
        self.log_activity("theme", "Restored default appearance settings.")
        self.event_bus.publish("appearance.changed", {"appearance": defaults})
        return defaults

    def set_window_geometry(self, width: int, height: int, maximized: bool) -> None:
        """Persist window size without polluting the activity log."""
        self.config.appearance.window_width = max(500, int(width))
        self.config.appearance.window_height = max(540, int(height))
        self.config.appearance.window_maximized = bool(maximized)
        save_config(self.config, self.settings_path)

    # ------------------------------------------------------------------
    # Voice Preferences Persistence
    # ------------------------------------------------------------------
    @property
    def voice(self) -> VoiceConfig:
        return self.config.voice

    def update_voice(self, **changes: object) -> VoiceConfig:
        """Validate, persist, and broadcast Voice Engine / Wake Word settings."""
        current = self.config.voice.model_dump()
        current.update(changes)
        updated = VoiceConfig.model_validate(current)
        self.config.voice = updated
        save_config(self.config, self.settings_path)
        changed_keys = ", ".join(sorted(changes.keys()))
        self.log_activity("voice", f"Updated voice settings ({changed_keys}).")
        self.event_bus.publish("voice.config_changed", {"voice": updated})
        return updated

    def set_voice_mode(self, mode: VoiceMode) -> VoiceConfig:
        updated = self.update_voice(voice_mode=mode)
        self.log_activity("voice", f"Voice mode switched to {mode.value.upper()}.")
        return updated

    def swap_dual_voice_roles(self) -> VoiceConfig:
        sys_g = self.config.voice.dual_system_gender
        conv_g = self.config.voice.dual_conversational_gender
        return self.update_voice(
            dual_system_gender=conv_g,
            dual_conversational_gender=sys_g,
        )

    def restore_default_voice(self) -> VoiceConfig:
        defaults = VoiceConfig()
        self.config.voice = defaults
        save_config(self.config, self.settings_path)
        self.log_activity("voice", "Restored default Voice Studio settings.")
        self.event_bus.publish("voice.config_changed", {"voice": defaults})
        return defaults

    def submit_voice_transcript(
        self,
        text: str,
        language: str,
        provider: str,
        source: str = "voice",
    ) -> tuple[ChatMessage, ChatMessage]:
        """Store a real transcribed voice message and append an honest AI-offline notice."""
        cleaned = text.strip()
        user_msg = ChatMessage(role="user", text=f"[Voice • {language}] {cleaned}", source=source)
        self.chat_history.append(user_msg)
        notice_msg = ChatMessage(
            role="system",
            text=(
                f"Transcribed via {provider}. AI Brain is not connected yet — "
                "message logged in session without fabricating an AI response."
            ),
            source="voice_engine",
        )
        self.chat_history.append(notice_msg)
        self.add_task(
            f"Voice Transcript ({language})",
            "completed",
            cleaned[:90] + ("..." if len(cleaned) > 90 else ""),
        )
        self.log_activity("voice", f"Transcribed ({language}): {cleaned[:80]}")
        self.event_bus.publish("chat.updated", {"user": user_msg, "system": notice_msg})
        return user_msg, notice_msg

    # ------------------------------------------------------------------
    # Core State & Kill Switch
    # ------------------------------------------------------------------
    def set_core_state(self, state: CoreState, reason: str = "UI state preview") -> None:
        if self.kill_switch_active and state not in (CoreState.IDLE, CoreState.ERROR):
            self.log_activity(
                "security",
                f"Blocked transition to {state.value.upper()} while kill switch is engaged.",
                level="warning",
            )
            return
        self.core_state = state
        self.log_activity("state", f"AI core state set to {state.value.upper()} ({reason}).")
        self.event_bus.publish("core.state_changed", {"state": state, "reason": reason})

    def toggle_kill_switch(self) -> bool:
        self.kill_switch_active = not self.kill_switch_active
        if self.kill_switch_active:
            self.core_state = CoreState.IDLE
            self.log_activity(
                "security",
                "Emergency Kill Switch ENGAGED — automation & preview states halted.",
                level="security",
            )
            self.event_bus.publish("core.state_changed", {"state": CoreState.IDLE, "reason": "kill_switch"})
        else:
            self.log_activity(
                "security",
                "Emergency Kill Switch released — interface preview resumed.",
                level="info",
            )
        self.event_bus.publish("safety.kill_switch", {"active": self.kill_switch_active})
        return self.kill_switch_active

    # ------------------------------------------------------------------
    # AI Brain Configuration & Conversation Recording
    # ------------------------------------------------------------------
    @property
    def brain(self) -> BrainConfig:
        return self.config.brain

    def update_brain(self, **changes: object) -> BrainConfig:
        """Validate, persist, and apply non-secret AI Brain preferences."""
        current = self.config.brain.model_dump()
        current.update(changes)
        updated = BrainConfig.model_validate(current)
        self.config.brain = updated
        self.ai_brain.update_config(updated)
        self.screen_vision.update_config(updated)
        save_config(self.config, self.settings_path)
        changed_keys = ", ".join(sorted(changes.keys()))
        self.log_activity("brain", f"Updated AI Brain settings ({changed_keys}).")
        self.event_bus.publish("brain.config_changed", {"brain": updated})
        return updated

    def record_user_prompt(self, text: str, source: str = "desktop_ui") -> ChatMessage:
        cleaned = text.strip()
        if not cleaned:
            raise ValueError("Message cannot be empty.")
        user_msg = ChatMessage(role="user", text=cleaned, source=source)
        self.chat_history.append(user_msg)
        self.log_activity("chat", f"Sent prompt ({len(cleaned)} chars) via {source}.")
        self.event_bus.publish("chat.updated", {"user": user_msg})
        return user_msg

    def record_brain_response(self, response: BrainResponse) -> ChatMessage:
        sources_payload = [{"title": s.title, "url": s.url} for s in response.sources]
        ai_msg = ChatMessage(
            role="assistant",
            text=response.text,
            source="ai_brain",
            sources=sources_payload,
            plan_steps=list(response.plan_steps),
            model=response.model,
        )
        self.chat_history.append(ai_msg)
        if response.tool_calls:
            for tc in response.tool_calls:
                res = tc.get("result") or {}
                status = "completed" if res.get("ok") else "pending"
                self.add_task(f"Tool: {tc.get('tool')}", status, str(res.get("message") or "")[:120])
        if response.plan_steps:
            for idx, step in enumerate(reversed(response.plan_steps), start=1):
                step_num = len(response.plan_steps) - idx + 1
                self.add_task(f"Plan Step {step_num}", "pending", step)
        src_note = f", {len(sources_payload)} source(s)" if sources_payload else ""
        self.log_activity(
            "brain",
            f"Reply from {response.model} ({response.latency_ms} ms{src_note}).",
        )
        self.event_bus.publish("chat.updated", {"assistant": ai_msg})
        return ai_msg

    def record_brain_error(self, message: str) -> ChatMessage:
        err_msg = ChatMessage(
            role="system",
            text=message,
            source="ai_brain_error",
            error=True,
        )
        self.chat_history.append(err_msg)
        self.log_activity("brain", message, level="error")
        self.event_bus.publish("chat.updated", {"error": err_msg})
        return err_msg

    # ------------------------------------------------------------------
    # Session Chat, Tasks, Activity
    # ------------------------------------------------------------------
    def submit_user_message(self, text: str) -> tuple[ChatMessage, ChatMessage]:
        """Store a real user message and append an honest Not Connected notice.

        Never fabricates fake AI answers.
        """
        cleaned = text.strip()
        if not cleaned:
            raise ValueError("Message cannot be empty.")
        user_msg = ChatMessage(role="user", text=cleaned, source="desktop_ui")
        self.chat_history.append(user_msg)
        notice_msg = ChatMessage(
            role="system",
            text=(
                "AI Brain is not connected yet (Milestone 2). "
                "Your message was saved in this session and will stay intact across mode switches."
            ),
            source="ai_brain_stub",
        )
        self.chat_history.append(notice_msg)
        self.log_activity("chat", f"Recorded message ({len(cleaned)} chars); AI Brain offline.")
        self.event_bus.publish("chat.updated", {"user": user_msg, "system": notice_msg})
        return user_msg, notice_msg

    def clear_chat(self) -> None:
        self.chat_history.clear()
        self.ai_brain.clear_context()
        state_note = (
            "Conversation context cleared. RYNIS AI Brain is ready."
            if self.ai_brain.is_configured
            else "Conversation cleared. Set GEMINI_API_KEY in .env to enable AI replies."
        )
        notice = ChatMessage(role="system", text=state_note, source="core")
        self.chat_history.append(notice)
        self.log_activity("chat", "Cleared session conversation & AI context.")
        self.event_bus.publish("chat.cleared", {})

    def add_task(self, title: str, status: str, detail: str) -> TaskEntry:
        entry = TaskEntry(title=title, status=status, detail=detail)
        self.tasks.insert(0, entry)
        self.event_bus.publish("tasks.updated", {"task": entry})
        return entry

    def log_activity(self, category: str, message: str, level: str = "info") -> ActivityEntry:
        entry = ActivityEntry(category=category, message=message, level=level)
        self.activity_log.appendleft(entry)
        self.event_bus.publish("activity.logged", {"entry": entry})
        return entry

    def clear_activity(self) -> None:
        self.activity_log.clear()
        self.log_activity("system", "Activity log cleared.")

    # ------------------------------------------------------------------
    # Telemetry, Modules & Diagnostics
    # ------------------------------------------------------------------
    def get_system_snapshot(self) -> SystemSnapshot:
        return self.system_monitor.snapshot()

    def get_module_statuses(self) -> list[ModuleStatus]:
        result: list[ModuleStatus] = []
        for key, display_name, order, milestone, description in _MODULE_CATALOG:
            cfg = self.config.modules.get(key)
            enabled = bool(cfg.enabled) if cfg else key in ("desktop_ui", "safety", "voice_engine")
            connected = key in ("desktop_ui", "safety", "voice_engine", "wake_word")
            if key == "desktop_ui":
                status_label = "Active"
            elif key == "safety":
                status_label = "Policy Loaded"
            elif key == "ai_brain":
                b_status = self.ai_brain.status
                connected = b_status in (BrainStatus.READY, BrainStatus.CONNECTED, BrainStatus.THINKING)
                enabled = self.config.brain.enabled
                status_label = {
                    BrainStatus.UNCONFIGURED: "Key Missing",
                    BrainStatus.READY: "Ready",
                    BrainStatus.THINKING: "Thinking",
                    BrainStatus.CONNECTED: "Connected",
                    BrainStatus.ERROR: "Error",
                }[b_status]
            elif key == "web_research":
                enabled = self.config.brain.enable_web_research
                connected = self.ai_brain.is_configured and self.config.brain.enable_web_research
                status_label = "Active" if connected else "Needs Key" if self.config.brain.enable_web_research else "Off"
            elif key == "screen_vision":
                enabled = True
                connected = self.screen_vision.is_configured
                vs = self.screen_vision.status
                status_label = {
                    VisionStatus.IDLE: "Opt-in Ready" if connected else "Needs Key",
                    VisionStatus.CAPTURED: "Captured",
                    VisionStatus.ANALYZING: "Analyzing",
                    VisionStatus.COMPLETE: "Ready",
                    VisionStatus.CANCELLED: "Cancelled",
                    VisionStatus.ERROR: "Error",
                }[vs]
            elif key == "computer_control":
                enabled = self.pc_control.control_enabled
                connected = True
                if self.pc_control.emergency_stop_active:
                    status_label = "Stopped"
                elif enabled:
                    status_label = "Control ON"
                else:
                    status_label = "OFF (Opt-in)"
            elif key == "memory":
                enabled = True
                connected = True
                cnt = self.memory_store.count()
                status_label = f"{cnt} Saved"
            elif key == "task_automation":
                enabled = True
                connected = True
                if self.automation_engine.is_paused:
                    status_label = "Paused"
                elif self.automation_engine.is_running:
                    status_label = "Running"
                else:
                    status_label = "Ready"
            elif key == "voice_engine":
                status_label = "Muted" if self.config.voice.muted else "Active"
                enabled = True
            elif key == "wake_word":
                status_label = "Listening" if self.config.voice.wake_word_enabled else "Ready"
                enabled = self.config.voice.wake_word_enabled
            else:
                status_label = "Not Connected"
            result.append(
                ModuleStatus(
                    key=key,
                    display_name=display_name,
                    order=order,
                    enabled=enabled,
                    connected=connected,
                    milestone=milestone,
                    description=description,
                    status_label=status_label,
                )
            )
        return result

    def get_secret_presence(self) -> dict[str, bool]:
        return get_secret_presence()

    def get_launcher_items(self) -> tuple[LauncherItem, ...]:
        return SAFE_LAUNCHER_ITEMS

    def launch_item(self, key: str) -> tuple[bool, str]:
        """Launch an allowlisted Windows app or project folder."""
        if self.kill_switch_active:
            msg = "Launch blocked: Emergency Kill Switch is active."
            self.log_activity("security", msg, level="warning")
            return False, msg

        item = next((i for i in SAFE_LAUNCHER_ITEMS if i.key == key), None)
        if item is None:
            return False, f"Unknown launcher item: {key}"

        try:
            if item.kind in ("uri", "folder"):
                os.startfile(item.target)  # type: ignore[attr-defined]
            elif item.target == "wt.exe":
                try:
                    subprocess.Popen(["wt.exe"])
                except FileNotFoundError:
                    subprocess.Popen(["powershell.exe"])
            else:
                subprocess.Popen([item.target])
            msg = f"Launched {item.label}."
            self.add_task(f"Launched {item.label}", "completed", f"Opened via safe allowlist ({item.target}).")
            self.log_activity("launcher", msg)
            return True, msg
        except Exception as exc:
            msg = f"Could not launch {item.label}: {exc}"
            _logger.warning(msg)
            self.log_activity("launcher", msg, level="error")
            return False, msg
