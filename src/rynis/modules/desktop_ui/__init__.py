"""Module 1: Desktop UI (PySide6).

Provides RYNIS's next-generation desktop operating environment with four
switchable interface modes sharing one backend.
"""

from rynis.modules.desktop_ui.app import create_desktop_session, launch_desktop_app

__all__ = ["create_desktop_session", "launch_desktop_app"]
