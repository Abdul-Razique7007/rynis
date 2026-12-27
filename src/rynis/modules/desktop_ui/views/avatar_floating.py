"""Floating Desktop Avatar & Full-Screen Avatar presentation windows."""

from __future__ import annotations

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from rynis.modules.desktop_ui.controllers.app_controller import AppController
from rynis.modules.desktop_ui.widgets.avatar_widget import RynisAvatarWidget


class FloatingAvatarWindow(QWidget):
    """Compact always-on-top draggable desktop avatar staying visible over other apps."""

    def __init__(self, controller: AppController) -> None:
        super().__init__(None)
        self._controller = controller
        self._drag_pos: QPoint | None = None

        self.setWindowTitle("RYNIS Floating Avatar")
        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, False)
        self.setStyleSheet("background: #050914; border: 1px solid rgba(34,230,245,0.45); border-radius: 12px;")
        self.resize(290, 360)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(4)

        top = QHBoxLayout()
        self._title = QLabel(f"RYNIS • {controller.avatar_config.active_name}")
        self._title.setStyleSheet("font-size: 11px; font-weight: 700; color: #22E6F5; border: none;")
        top.addWidget(self._title, stretch=1)
        close_btn = QPushButton("×")
        close_btn.setFixedSize(22, 22)
        close_btn.clicked.connect(self.hide)
        top.addWidget(close_btn)
        layout.addLayout(top)

        self.avatar = RynisAvatarWidget(self)
        layout.addWidget(self.avatar, stretch=1)

        controller.avatarConfigChanged.connect(self._on_cfg)
        controller.avatarStateChanged.connect(self.avatar.apply_state)
        self._on_cfg(controller.avatar_config)

    def _on_cfg(self, cfg) -> None:
        self._title.setText(f"RYNIS • {cfg.active_name}")
        self.avatar.apply_config(cfg)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, event) -> None:
        if self._drag_pos is not None and event.buttons() == Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_pos)

    def mouseReleaseEvent(self, _event) -> None:
        self._drag_pos = None


class FullscreenAvatarWindow(QWidget):
    """Full HD (1920x1080 friendly) frameless fullscreen Avatar interaction mode."""

    def __init__(self, controller: AppController) -> None:
        super().__init__(None)
        self._controller = controller
        self.setWindowTitle("RYNIS Full-Screen 3D Avatar")
        self.setStyleSheet("background: #050914;")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.avatar = RynisAvatarWidget(self)
        layout.addWidget(self.avatar, stretch=1)

        bar = QHBoxLayout()
        bar.setContentsMargins(18, 10, 18, 10)
        hint = QLabel("Press Esc or click Exit Full-Screen to return to RYNIS Workspace.")
        hint.setStyleSheet("color: #94A3B8; font-size: 12px;")
        bar.addWidget(hint, stretch=1)
        exit_btn = QPushButton("Exit Full-Screen")
        exit_btn.setProperty("accent", True)
        exit_btn.clicked.connect(self.hide)
        bar.addWidget(exit_btn)
        layout.addLayout(bar)

        QShortcut(QKeySequence("Escape"), self).activated.connect(self.hide)

        controller.avatarConfigChanged.connect(self.avatar.apply_config)
        controller.avatarStateChanged.connect(self.avatar.apply_state)
        self.avatar.apply_config(controller.avatar_config)
