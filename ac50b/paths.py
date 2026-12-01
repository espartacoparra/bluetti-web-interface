"""Locate bundled resources both from source and from a frozen (PyInstaller) build."""

from __future__ import annotations

import sys
from pathlib import Path


def web_dir() -> Path:
    """Directory with the Spanish UI (index.html, app.js, ...)."""
    if getattr(sys, "frozen", False):
        # PyInstaller unpacks bundled data under _MEIPASS (see the spec's --add-data).
        return Path(sys._MEIPASS) / "ac50b" / "web"  # type: ignore[attr-defined]
    return Path(__file__).resolve().parent / "web"


def default_db_path() -> Path:
    """Statistics database: data/ac50b.sqlite3 next to the executable or the project."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent / "data" / "ac50b.sqlite3"
    return Path(__file__).resolve().parent.parent / "data" / "ac50b.sqlite3"

