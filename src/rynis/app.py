"""Primary entry point for RYNIS."""

from __future__ import annotations

import sys
from pathlib import Path

# Support launching directly via `python src/rynis/app.py` as well as `python -m rynis.app`
_SRC_DIR = Path(__file__).resolve().parents[1]
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from rynis.modules.desktop_ui.app import launch_desktop_app  # noqa: E402


def main() -> int:
    return launch_desktop_app(sys.argv)


if __name__ == "__main__":
    raise SystemExit(main())
