"""Clean audio playback protocol so voice_engine stays independent of PySide6."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Protocol


class AudioPlayerProtocol(Protocol):
    """Playback backend interface plugged in by Desktop UI (QtMultimedia)."""

    def play_file(
        self,
        path: Path,
        on_finished: Callable[[], None] | None = None,
        on_error: Callable[[str], None] | None = None,
        on_progress: Callable[[float], None] | None = None,
    ) -> None: ...

    def pause(self) -> None: ...

    def resume(self) -> None: ...

    def stop(self) -> None: ...

    def is_playing(self) -> bool: ...

    def is_paused(self) -> bool: ...
