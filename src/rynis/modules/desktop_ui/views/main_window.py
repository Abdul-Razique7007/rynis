"""Main Windows 11 desktop shell window hosting all 4 modes & settings."""

from __future__ import annotations

import ctypes
import os

from PySide6.QtCore import QEasingCurve, QPointF, QPropertyAnimation, Qt, QTimer
from PySide6.QtGui import (
    QColor,
    QKeySequence,
    QLinearGradient,
    QPainter,
    QPen,
    QRadialGradient,
    QShortcut,
)
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QPushButton,
    QStackedWidget,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from rynis.core.models import (
    AnimationIntensity,
    AppearanceConfig,
    BrainStatus,
    CoreState,
    InterfaceMode,
)
from rynis.modules.screen_vision.contracts import VisionStatus
from rynis.modules.desktop_ui.controllers.app_controller import AppController
from rynis.modules.desktop_ui.theme import (
    STATE_META,
    build_palette,
    build_stylesheet,
    make_icon,
)
from rynis.modules.desktop_ui.views.modes import (
    CommandCenterView,
    MinimalModeView,
    NeuralModeView,
    OrbModeView,
)
from rynis.modules.desktop_ui.views.panels import (
    LauncherPanel,
    MemoryActivityPanel,
    ScreenVisionPanel,
    SecurityPanel,
    SystemStatusPanel,
)
from rynis.modules.desktop_ui.views.assistant_view import PersonalAssistantView
from rynis.modules.desktop_ui.views.avatar_view import AvatarStudioView
from rynis.modules.desktop_ui.views.automation_view import AutomationDashboardView
from rynis.modules.desktop_ui.views.control_view import PCControlView
from rynis.modules.desktop_ui.views.intel_hub_view import WebAndFileHubView
from rynis.modules.desktop_ui.views.memory_view import MemoryManagerView
from rynis.modules.desktop_ui.views.pc_intel_view import PCIntelligenceView
from rynis.modules.desktop_ui.views.recorder_view import RecordingPermissionsView
from rynis.modules.desktop_ui.views.settings_view import SettingsView
from rynis.modules.desktop_ui.views.tool_debug_view import ToolDebuggerView
from rynis.modules.desktop_ui.views.vision_view import VisionControlCenterView
from rynis.modules.desktop_ui.views.voice_studio_view import VoiceStudioView
from rynis.modules.desktop_ui.widgets.glass_panel import StatusBadge


def _apply_windows_dark_titlebar(hwnd: int) -> None:
    """Enable native Windows 11 dark DWM caption bar while keeping Snap Layouts."""
    if os.name != "nt":
        return
    try:
        dwmapi = ctypes.windll.dwmapi
        value = ctypes.c_int(1)
        # DWMWA_USE_IMMERSIVE_DARK_MODE = 20 (Win10 20H1+ / Win11)
        dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(value), ctypes.sizeof(value))
        # DWMWA_CAPTION_COLOR = 35 (Win11) — obsidian #050914 in COLORREF (0x00BBGGRR)
        caption_color = ctypes.c_int(0x00140905)
        dwmapi.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(caption_color), ctypes.sizeof(caption_color))
    except Exception:
        pass


class _AmbientBackdrop(QWidget):
    """Paints deep obsidian/midnight gradient + optional subtle lattice grid."""

    def __init__(self, appearance: AppearanceConfig, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._appearance = appearance

    def set_appearance(self, appearance: AppearanceConfig) -> None:
        self._appearance = appearance
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w = float(self.width())
        h = float(self.height())
        pal = build_palette(self._appearance)

        base = QLinearGradient(0, 0, w, h)
        base.setColorAt(0.0, QColor(pal.bg_deep))
        base.setColorAt(0.55, QColor(pal.bg_mid))
        base.setColorAt(1.0, QColor(pal.bg_deep))
        p.fillRect(self.rect(), base)

        # Ambient corner glow pools
        g1 = QRadialGradient(QPointF(w * 0.22, h * 0.18), max(w, h) * 0.55)
        ac = QColor(pal.accent)
        ac.setAlphaF(0.11)
        az = QColor(pal.accent)
        az.setAlphaF(0.0)
        g1.setColorAt(0.0, ac)
        g1.setColorAt(1.0, az)
        p.fillRect(self.rect(), g1)

        g2 = QRadialGradient(QPointF(w * 0.82, h * 0.80), max(w, h) * 0.52)
        sc = QColor(pal.secondary)
        sc.setAlphaF(0.10)
        sz = QColor(pal.secondary)
        sz.setAlphaF(0.0)
        g2.setColorAt(0.0, sc)
        g2.setColorAt(1.0, sz)
        p.fillRect(self.rect(), g2)

        if self._appearance.show_grid_overlay:
            grid_c = QColor(pal.accent)
            grid_c.setAlphaF(0.045)
            p.setPen(QPen(grid_c, 1.0))
            step = 48
            x = 0
            while x < self.width():
                p.drawLine(x, 0, x, self.height())
                x += step
            y = 0
            while y < self.height():
                p.drawLine(0, y, self.width(), y)
                y += step

        p.end()


class _UtilityHubPage(QWidget):
    """Dedicated Security / Vision / Launcher quick view from nav rail."""

    def __init__(
        self,
        controller: AppController,
        kind: str,
        on_security,
        on_memory=None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(14)

        if kind == "security":
            title = QLabel("SECURITY & PERMISSIONS")
            title.setStyleSheet("font-size: 18px; font-weight: 700; letter-spacing: 2px;")
            layout.addWidget(title)
            row = QHBoxLayout()
            row.setSpacing(14)
            row.addWidget(SecurityPanel(controller), stretch=1)
            mem_panel = MemoryActivityPanel(controller)
            if on_memory is not None:
                mem_panel.openMemoryRequested.connect(on_memory)
            row.addWidget(mem_panel, stretch=2)
            layout.addLayout(row, stretch=1)
        elif kind == "vision":
            title = QLabel("SCREEN VISION & SYSTEM MONITOR")
            title.setStyleSheet("font-size: 18px; font-weight: 700; letter-spacing: 2px;")
            layout.addWidget(title)
            row = QHBoxLayout()
            row.setSpacing(14)
            vision = ScreenVisionPanel(controller)
            vision.inspectSecurityRequested.connect(on_security)
            row.addWidget(vision, stretch=2)
            row.addWidget(SystemStatusPanel(controller, show_charts=True), stretch=1)
            layout.addLayout(row, stretch=1)
        elif kind == "launcher":
            title = QLabel("APPLICATION LAUNCHER")
            title.setStyleSheet("font-size: 18px; font-weight: 700; letter-spacing: 2px;")
            layout.addWidget(title)
            layout.addWidget(LauncherPanel(controller, columns=4))
            mem_panel = MemoryActivityPanel(controller)
            if on_memory is not None:
                mem_panel.openMemoryRequested.connect(on_memory)
            layout.addWidget(mem_panel, stretch=1)


class MainWindow(QMainWindow):
    """RYNIS primary desktop window with instant 4-mode switching & persistence."""

    def __init__(self, controller: AppController) -> None:
        super().__init__()
        self.controller = controller
        self._nav_buttons: dict[str, QPushButton] = {}
        self._mode_pills: dict[InterfaceMode, QPushButton] = {}
        self._fade_anim: QPropertyAnimation | None = None
        self._tray_icon: QSystemTrayIcon | None = None
        self._force_quit = False
        self._active_page = "home"

        self.setWindowTitle("RYNIS — Personal AI Operating Environment")
        self.setWindowIcon(make_icon("rynis_logo", controller.appearance.accent_color, 64))
        self.setMinimumSize(520, 600)
        self.resize(controller.appearance.window_width, controller.appearance.window_height)

        # Ambient root backdrop
        self._backdrop = _AmbientBackdrop(controller.appearance)
        self.setCentralWidget(self._backdrop)

        outer = QHBoxLayout(self._backdrop)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Left navigation rail
        self._nav_rail = self._build_nav_rail()
        outer.addWidget(self._nav_rail)

        # Right content column (top bar + page stack + toast + status bar)
        right_col = QVBoxLayout()
        right_col.setContentsMargins(0, 0, 0, 0)
        right_col.setSpacing(0)

        right_col.addWidget(self._build_top_bar())

        # Stacked main workspace
        self._stack = QStackedWidget()
        self._opacity = QGraphicsOpacityEffect(self._stack)
        self._opacity.setOpacity(1.0)
        self._stack.setGraphicsEffect(self._opacity)

        self.neural_view = NeuralModeView(controller)
        self.neural_view.openSecurityRequested.connect(lambda: self.navigate("security"))
        self.orb_view = OrbModeView(controller)
        self.command_view = CommandCenterView(controller)
        self.command_view.openSecurityRequested.connect(lambda: self.navigate("security"))
        self.command_view.openVisionRequested.connect(lambda: self.navigate("vision"))
        self.command_view.openMemoryRequested.connect(lambda: self.navigate("memory"))
        self.minimal_view = MinimalModeView(controller)
        self.minimal_view.openSettingsRequested.connect(lambda: self.navigate("settings"))

        self.settings_view = SettingsView(controller)
        self.voice_studio_view = VoiceStudioView(controller)
        self.security_page = _UtilityHubPage(
            controller, "security", lambda: self.navigate("security"), lambda: self.navigate("memory")
        )
        self.vision_page = VisionControlCenterView(controller)
        self.control_page = PCControlView(controller)
        self.automation_page = AutomationDashboardView(controller)
        self.recorder_page = RecordingPermissionsView(controller)
        self.tool_debug_page = ToolDebuggerView(controller)
        self.pc_intel_page = PCIntelligenceView(controller)
        self.assistant_page = PersonalAssistantView(controller)
        self.avatar_page = AvatarStudioView(controller)
        self.intel_hub_page = WebAndFileHubView(controller)
        self.memory_page = MemoryManagerView(controller)
        self.launcher_page = _UtilityHubPage(
            controller, "launcher", lambda: self.navigate("security"), lambda: self.navigate("memory")
        )

        self._mode_widgets: dict[InterfaceMode, QWidget] = {
            InterfaceMode.NEURAL: self.neural_view,
            InterfaceMode.ORB: self.orb_view,
            InterfaceMode.COMMAND: self.command_view,
            InterfaceMode.MINIMAL: self.minimal_view,
        }
        self._pages: dict[str, QWidget] = {
            "voice_studio": self.voice_studio_view,
            "control": self.control_page,
            "recording": self.recorder_page,
            "tool_debug": self.tool_debug_page,
            "automation": self.automation_page,
            "pc_intel": self.pc_intel_page,
            "assistant": self.assistant_page,
            "avatar": self.avatar_page,
            "intel_hub": self.intel_hub_page,
            "memory": self.memory_page,
            "settings": self.settings_view,
            "security": self.security_page,
            "vision": self.vision_page,
            "launcher": self.launcher_page,
        }

        for w in self._mode_widgets.values():
            self._stack.addWidget(w)
        for w in self._pages.values():
            self._stack.addWidget(w)

        right_col.addWidget(self._stack, stretch=1)

        # Inline non-blocking toast banner for honest status notices
        self._toast = QFrame()
        self._toast.setObjectName("GlassPanelAccent")
        self._toast.setVisible(False)
        tl = QHBoxLayout(self._toast)
        tl.setContentsMargins(14, 8, 14, 8)
        self._toast_lbl = QLabel("")
        self._toast_lbl.setWordWrap(True)
        tl.addWidget(self._toast_lbl, stretch=1)
        close_toast = QPushButton("Dismiss")
        close_toast.setFixedHeight(26)
        close_toast.clicked.connect(lambda: self._toast.setVisible(False))
        tl.addWidget(close_toast)

        toast_wrap = QHBoxLayout()
        toast_wrap.setContentsMargins(16, 4, 16, 4)
        toast_wrap.addWidget(self._toast)
        right_col.addLayout(toast_wrap)

        self._toast_timer = QTimer(self)
        self._toast_timer.setSingleShot(True)
        self._toast_timer.timeout.connect(lambda: self._toast.setVisible(False))

        right_col.addWidget(self._build_status_bar())
        outer.addLayout(right_col, stretch=1)

        # Global window kill-switch shortcut matching policy
        ks_hotkey = controller.backend.policy.kill_switch_hotkey
        self._ks_shortcut = QShortcut(QKeySequence(ks_hotkey), self)
        self._ks_shortcut.activated.connect(controller.toggle_kill_switch)

        # Connect controller signals
        controller.appearanceChanged.connect(self._on_appearance_changed)
        controller.coreStateChanged.connect(self._on_core_state_changed)
        controller.killSwitchChanged.connect(self._on_kill_switch_changed)
        controller.telemetryUpdated.connect(self._on_telemetry)
        controller.noticeEmitted.connect(self._show_toast)
        controller.voiceMuteChanged.connect(lambda _m: self._refresh_backend_status())
        controller.voiceListeningChanged.connect(lambda _l: self._refresh_backend_status())
        controller.voiceSpeakingChanged.connect(lambda _s: self._refresh_backend_status())
        controller.voiceConversationChanged.connect(lambda _c: self._refresh_backend_status())
        controller.voiceConfigChanged.connect(lambda _v: self._refresh_backend_status())
        controller.micAvailabilityChanged.connect(lambda _a, _l: self._sync_mic_pill())
        controller.brainStatusChanged.connect(lambda _s: self._refresh_backend_status())
        controller.visionStatusChanged.connect(lambda _s: self._refresh_backend_status())
        controller.controlStatusChanged.connect(self._sync_pc_pill)
        controller.memoryUpdated.connect(self._refresh_backend_status)
        controller.recordingStateChanged.connect(self._sync_rec_top_pill)
        controller.playRecordingRequested.connect(self._open_and_play_recording)
        controller.killSwitchChanged.connect(lambda _a: self._sync_pc_pill())
        self._sync_pc_pill()
        self._sync_mic_pill()
        self._refresh_backend_status()

        # Apply initial styling & show saved mode
        self._apply_theme(controller.appearance)
        self._switch_widget(self._mode_widgets[controller.appearance.mode], animate=False)
        self._sync_nav_buttons()
        self._sync_mode_pills(controller.appearance.mode)
        self._on_core_state_changed(controller.core_state, "startup")
        self._init_tray()

        if controller.appearance.window_maximized:
            self.setWindowState(self.windowState() | Qt.WindowState.WindowMaximized)

    # ------------------------------------------------------------------
    # Builders
    # ------------------------------------------------------------------
    def _build_nav_rail(self) -> QFrame:
        rail = QFrame()
        rail.setObjectName("NavRail")
        rail.setFixedWidth(186)
        layout = QVBoxLayout(rail)
        layout.setContentsMargins(12, 16, 12, 14)
        layout.setSpacing(6)

        brand_row = QHBoxLayout()
        brand_row.setSpacing(10)
        self._logo_lbl = QLabel()
        self._logo_lbl.setPixmap(
            make_icon("rynis_logo", self.controller.appearance.accent_color, 30).pixmap(30, 30)
        )
        brand_row.addWidget(self._logo_lbl)
        title = QLabel("RYNIS")
        title.setObjectName("TitleLabel")
        brand_row.addWidget(title)
        brand_row.addStretch(1)
        layout.addLayout(brand_row)

        sub = QLabel("PERSONAL AI OS • WIN11")
        sub.setObjectName("MutedLabel")
        sub.setStyleSheet("font-size: 9.5px; letter-spacing: 1.2px; padding-left: 2px;")
        layout.addWidget(sub)
        layout.addSpacing(12)

        nav_items = (
            ("home", "Workspace", "neural"),
            ("avatar", "3D Avatar", "neural"),
            ("assistant", "Assistant", "neural"),
            ("pc_intel", "PC Intel", "command"),
            ("intel_hub", "Web && Files", "apps"),
            ("automation", "Automation", "command"),
            ("recording", "Rec && Perms", "vision"),
            ("tool_debug", "Tools Debug", "settings"),
            ("control", "PC Control", "command"),
            ("vision", "Vision && PC", "vision"),
            ("voice_studio", "Voice Studio", "mic"),
            ("memory", "Memory", "memory"),
            ("launcher", "App Launcher", "apps"),
            ("security", "Security Gate", "shield"),
            ("settings", "Appearance", "settings"),
        )
        for key, label, icon_name in nav_items:
            btn = QPushButton(f"  {label}")
            btn.setProperty("nav", True)
            btn.setIcon(make_icon(icon_name, "#B8C7DC", 18))
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _=False, k=key: self.navigate(k))
            self._nav_buttons[key] = btn
            layout.addWidget(btn)

        layout.addStretch(1)

        # Quick footer info
        hint = QLabel("RYNIS Ultimate • Win11\nSafety Gate Enforced")
        hint.setObjectName("MutedLabel")
        hint.setStyleSheet("font-size: 10.5px; padding: 6px 4px;")
        layout.addWidget(hint)
        return rail

    def _build_top_bar(self) -> QFrame:
        bar = QFrame()
        bar.setObjectName("TopBar")
        bar.setFixedHeight(54)
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(16, 8, 16, 8)
        layout.setSpacing(10)

        # Instant mode switcher pills
        pill_strip = QHBoxLayout()
        pill_strip.setSpacing(4)
        mode_labels = (
            (InterfaceMode.NEURAL, "Neural"),
            (InterfaceMode.ORB, "Orb"),
            (InterfaceMode.COMMAND, "Command"),
            (InterfaceMode.MINIMAL, "Minimal"),
        )
        for mode, label in mode_labels:
            pill = QPushButton(label)
            pill.setProperty("pill", True)
            pill.setCursor(Qt.CursorShape.PointingHandCursor)
            pill.clicked.connect(lambda _=False, m=mode: self._select_mode(m))
            self._mode_pills[mode] = pill
            pill_strip.addWidget(pill)
        layout.addLayout(pill_strip)

        layout.addStretch(1)

        self._core_pill = StatusBadge("IDLE", "#22E6F5")
        layout.addWidget(self._core_pill)

        self._rec_top_pill = StatusBadge("● REC", "#FB7185")
        self._rec_top_pill.setVisible(False)
        layout.addWidget(self._rec_top_pill)

        self._mic_pill = QPushButton("MIC: OFF")
        self._mic_pill.setProperty("pill", True)
        self._mic_pill.setCursor(Qt.CursorShape.PointingHandCursor)
        self._mic_pill.setToolTip("Click to re-check microphone availability")
        self._mic_pill.clicked.connect(lambda: self.controller.refresh_audio_availability(notify=True))
        layout.addWidget(self._mic_pill)

        self._pc_toggle_pill = QPushButton("PC: OFF")
        self._pc_toggle_pill.setProperty("pill", True)
        self._pc_toggle_pill.setCursor(Qt.CursorShape.PointingHandCursor)
        self._pc_toggle_pill.setToolTip("Toggle real Windows PC automation tools ON / OFF")
        self._pc_toggle_pill.clicked.connect(self.controller.toggle_pc_control)
        layout.addWidget(self._pc_toggle_pill)

        self._ks_top_btn = QPushButton("KILL SWITCH")
        self._ks_top_btn.setObjectName("KillSwitchBtn")
        self._ks_top_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._ks_top_btn.setToolTip(
            f"Emergency halt ({self.controller.backend.policy.kill_switch_hotkey})"
        )
        self._ks_top_btn.clicked.connect(self.controller.toggle_kill_switch)
        layout.addWidget(self._ks_top_btn)
        return bar

    def _build_status_bar(self) -> QFrame:
        bar = QFrame()
        bar.setObjectName("StatusBarFrame")
        bar.setFixedHeight(28)
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(14, 0, 14, 0)
        layout.setSpacing(14)

        self._sb_mode = QLabel("MODE: NEURAL")
        self._sb_mode.setStyleSheet("font-size: 10.5px; font-weight: 700; color: #94A3B8;")
        layout.addWidget(self._sb_mode)

        self._sb_telemetry = QLabel("CPU --%  •  RAM --%")
        self._sb_telemetry.setStyleSheet("font-size: 10.5px; color: #94A3B8;")
        layout.addWidget(self._sb_telemetry)

        layout.addStretch(1)

        self._sb_backend = QLabel("AI: Not Connected  •  Voice: Ready  •  Vision: Off")
        self._sb_backend.setStyleSheet("font-size: 10.5px; color: #7A8CA8;")
        layout.addWidget(self._sb_backend)
        return bar

    def _refresh_backend_status(self) -> None:
        ai_lbl = {
            BrainStatus.UNCONFIGURED: "Key Missing",
            BrainStatus.READY: "Ready",
            BrainStatus.THINKING: "Thinking...",
            BrainStatus.CONNECTED: "Connected",
            BrainStatus.ERROR: "Error",
        }[self.controller.brain_status]
        if self.controller.kill_switch_active:
            voice_lbl = "Halted"
        elif self.controller.is_speaking:
            voice_lbl = "Speaking"
        elif not self.controller.mic_available:
            vm = self.controller.voice.voice_mode.value.title()
            voice_lbl = f"No Mic (TTS: {vm})"
        elif self.controller.voice.muted:
            voice_lbl = "Muted"
        elif self.controller.is_listening:
            voice_lbl = "Listening"
        elif self.controller.is_conversation_active:
            voice_lbl = "Conv Mode"
        elif self.controller.voice.wake_word_enabled:
            voice_lbl = "Wake Active"
        else:
            vm = self.controller.voice.voice_mode.value.title()
            voice_lbl = f"{vm} ({self.controller.voice.language.value})"
        vision_lbl = {
            VisionStatus.IDLE: "Opt-in Ready",
            VisionStatus.CAPTURED: "Captured",
            VisionStatus.ANALYZING: "Analyzing...",
            VisionStatus.COMPLETE: "Ready",
            VisionStatus.CANCELLED: "Cancelled",
            VisionStatus.ERROR: "Error",
        }[self.controller.vision_status]
        mem_cnt = self.controller.backend.memory_store.count()
        self._sb_backend.setText(f"AI: {ai_lbl}  •  Voice: {voice_lbl}  •  Vision: {vision_lbl}  •  Mem: {mem_cnt}")

    def _init_tray(self) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        tray = QSystemTrayIcon(
            make_icon("rynis_logo", self.controller.appearance.accent_color, 32), self
        )
        tray.setToolTip("RYNIS Desktop Assistant")
        menu = QMenu()
        menu.addAction("Show RYNIS", self._restore_from_tray)
        menu.addSeparator()
        for mode in InterfaceMode:
            menu.addAction(
                f"Mode: {mode.value.title()}",
                lambda m=mode: (self._restore_from_tray(), self._select_mode(m)),
            )
        menu.addSeparator()
        menu.addAction("Appearance Settings", lambda: (self._restore_from_tray(), self.navigate("settings")))
        menu.addAction("Quit RYNIS", self._quit_app)
        tray.setContextMenu(menu)
        tray.activated.connect(
            lambda reason: self._restore_from_tray()
            if reason == QSystemTrayIcon.ActivationReason.DoubleClick
            else None
        )
        tray.show()
        self._tray_icon = tray

    def _restore_from_tray(self) -> None:
        self.showNormal()
        self.activateWindow()
        self.raise_()

    def _quit_app(self) -> None:
        self._force_quit = True
        self.close()

    # ------------------------------------------------------------------
    # Navigation, Transitions & Theme Sync
    # ------------------------------------------------------------------
    def _select_mode(self, mode: InterfaceMode) -> None:
        self._active_page = "home"
        if self.controller.appearance.mode != mode:
            self.controller.set_mode(mode)
        else:
            self._switch_widget(self._mode_widgets[mode], animate=True)
        self._sync_nav_buttons()
        self._sync_mode_pills(mode)

    def navigate(self, page_key: str) -> None:
        self._active_page = page_key
        if page_key == "home":
            target = self._mode_widgets[self.controller.appearance.mode]
        else:
            target = self._pages[page_key]
        self._switch_widget(target, animate=True)
        self._sync_nav_buttons()

    def _switch_widget(self, target: QWidget, animate: bool = True) -> None:
        if self._stack.currentWidget() is target:
            return
        self._stack.setCurrentWidget(target)
        if not animate or self.controller.appearance.animation_intensity == AnimationIntensity.OFF:
            self._opacity.setOpacity(1.0)
            return
        if self._fade_anim is not None:
            self._fade_anim.stop()
        self._opacity.setOpacity(0.18)
        anim = QPropertyAnimation(self._opacity, b"opacity", self)
        anim.setDuration(220)
        anim.setStartValue(0.18)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.start()
        self._fade_anim = anim

    def _apply_theme(self, appearance: AppearanceConfig) -> None:
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(build_stylesheet(appearance))
        self._backdrop.set_appearance(appearance)
        icon = make_icon("rynis_logo", appearance.accent_color, 30)
        self._logo_lbl.setPixmap(icon.pixmap(30, 30))
        self.setWindowIcon(make_icon("rynis_logo", appearance.accent_color, 64))
        if self._tray_icon is not None:
            self._tray_icon.setIcon(make_icon("rynis_logo", appearance.accent_color, 32))

        # Auto-collapse nav rail slightly on very compact widths
        self._nav_rail.setVisible(self.width() >= 760 or self._active_page == "settings")

    def _sync_nav_buttons(self) -> None:
        for key, btn in self._nav_buttons.items():
            btn.setProperty("active", key == self._active_page)
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def _sync_mode_pills(self, active: InterfaceMode) -> None:
        for mode, pill in self._mode_pills.items():
            pill.setProperty("active", mode == active and self._active_page == "home")
            pill.style().unpolish(pill)
            pill.style().polish(pill)
        self._sb_mode.setText(f"MODE: {active.value.upper()}")

    # ------------------------------------------------------------------
    # Controller Callbacks
    # ------------------------------------------------------------------
    def _on_appearance_changed(self, appearance: AppearanceConfig) -> None:
        self._apply_theme(appearance)
        if self._active_page == "home":
            self._switch_widget(self._mode_widgets[appearance.mode], animate=True)
        self._sync_mode_pills(appearance.mode)

    def _open_and_play_recording(self, path_str: str) -> None:
        from pathlib import Path

        self.navigate("recording")
        p = Path(path_str)
        if p.is_file():
            self.recorder_page._load_preview(p)

    def _sync_rec_top_pill(self, active: bool, paused: bool, privacy_paused: bool, _status: str) -> None:
        self._rec_top_pill.setVisible(active)
        if not active:
            return
        if privacy_paused:
            self._rec_top_pill.setText("● REC PAUSED (PRIVACY)")
            self._rec_top_pill.set_color("#FBBF24")
        elif paused:
            self._rec_top_pill.setText("● REC PAUSED")
            self._rec_top_pill.set_color("#FBBF24")
        else:
            self._rec_top_pill.setText("● RECORDING")
            self._rec_top_pill.set_color("#FB7185")

    def _sync_mic_pill(self) -> None:
        if self.controller.mic_available:
            self._mic_pill.setText("MIC: READY")
            self._mic_pill.setProperty("active", True)
            self._mic_pill.setToolTip(f"Microphone ready: {self.controller.mic_label} (click to re-check)")
        else:
            self._mic_pill.setText("NO MIC")
            self._mic_pill.setProperty("active", False)
            self._mic_pill.setToolTip(
                "Microphone not detected — No Microphone Mode active. "
                "Speakers, TTS, typed chat, PC Control & Memory work normally. Click to re-check."
            )
        self._mic_pill.style().unpolish(self._mic_pill)
        self._mic_pill.style().polish(self._mic_pill)
        self._refresh_backend_status()

    def _sync_pc_pill(self) -> None:
        eng = self.controller.backend.pc_control
        if eng.emergency_stop_active:
            self._pc_toggle_pill.setText("PC: STOP")
            self._pc_toggle_pill.setProperty("active", False)
        elif eng.control_enabled:
            self._pc_toggle_pill.setText("PC: ON")
            self._pc_toggle_pill.setProperty("active", True)
        else:
            self._pc_toggle_pill.setText("PC: OFF")
            self._pc_toggle_pill.setProperty("active", False)
        self._pc_toggle_pill.style().unpolish(self._pc_toggle_pill)
        self._pc_toggle_pill.style().polish(self._pc_toggle_pill)

    def _on_core_state_changed(self, state: CoreState, _reason: str) -> None:
        label, color, _desc = STATE_META[state]
        self._core_pill.setText("HALTED" if self.controller.kill_switch_active else label)
        self._core_pill.set_color("#FB7185" if self.controller.kill_switch_active else color)

    def _on_kill_switch_changed(self, active: bool) -> None:
        self._ks_top_btn.setProperty("engaged", active)
        self._ks_top_btn.setText("HALTED — RELEASE" if active else "KILL SWITCH")
        self._ks_top_btn.style().unpolish(self._ks_top_btn)
        self._ks_top_btn.style().polish(self._ks_top_btn)
        self._on_core_state_changed(self.controller.core_state, "kill_switch")

    def _on_telemetry(self, snap) -> None:
        cpu = f"{snap.cpu_percent:.0f}%" if snap.cpu_percent is not None else "--%"
        ram = f"{snap.memory_percent:.0f}%" if snap.memory_percent is not None else "--%"
        self._sb_telemetry.setText(f"CPU {cpu}  •  RAM {ram}")

    def _show_toast(self, title: str, message: str) -> None:
        self._toast_lbl.setText(f"<b>{title}:</b> {message}")
        self._toast.setVisible(True)
        self._toast_timer.start(4800)

    # ------------------------------------------------------------------
    # Native Events
    # ------------------------------------------------------------------
    def showEvent(self, event) -> None:
        super().showEvent(event)
        _apply_windows_dark_titlebar(int(self.winId()))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        # Responsive sidebar adaptation for compact Minimal Mode windows
        show_rail = self.width() >= 760 or self._active_page == "settings"
        if hasattr(self, "_nav_rail"):
            self._nav_rail.setVisible(show_rail)

    def closeEvent(self, event) -> None:
        is_max = bool(self.windowState() & Qt.WindowState.WindowMaximized)
        geom = self.normalGeometry() if is_max else self.geometry()
        try:
            self.controller.save_window_geometry(geom.width(), geom.height(), is_max)
        except Exception:
            pass
        self.controller.stop()
        if self._tray_icon is not None:
            self._tray_icon.hide()
        event.accept()
