"""Desktop UI application bootstrap for RYNIS."""

from __future__ import annotations

import sys

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from rynis.core.backend import RynisBackend
from rynis.modules.desktop_ui.controllers.app_controller import AppController
from rynis.modules.desktop_ui.views.main_window import MainWindow


def create_desktop_session(
    backend: RynisBackend | None = None,
) -> tuple[RynisBackend, AppController, MainWindow]:
    """Construct the connected backend, controller, and main window."""
    active_backend = backend or RynisBackend()
    controller = AppController(active_backend)
    window = MainWindow(controller)
    controller.start()
    return active_backend, controller, window


def launch_desktop_app(argv: list[str] | None = None) -> int:
    """Launch the RYNIS PySide6 desktop interface."""
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName("RYNIS")
    app.setOrganizationName("RYNIS")

    _backend, _controller, window = create_desktop_session()
    window.show()
    return app.exec()
