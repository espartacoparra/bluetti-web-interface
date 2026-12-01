"""Entry point for the packaged executables (PyInstaller builds bluetti-monitor.exe and bluetti-monitor-silent.exe).

Double-clicking the executable runs `serve` with no arguments, like ./bluetti-monitor.sh does.
"""

from __future__ import annotations

import os
import sys

SUBCOMMANDS = {"scan", "serve"}


def with_default_command(argv: list[str]) -> list[str]:
    """No subcommand, or only serve options: default to `serve`."""
    if not argv or argv[0] not in SUBCOMMANDS and argv[0].startswith("-"):
        return ["serve", *argv]
    return list(argv)


def _ensure_std_streams() -> None:
    # A windowed build (no console) has sys.stdout/stderr set to None; logging and
    # print would then fail. Send them to devnull; the UI shows status anyway.
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")


if __name__ == "__main__":
    _ensure_std_streams()
    from bluetti_monitor.cli import main

    raise SystemExit(main(with_default_command(sys.argv[1:])))
