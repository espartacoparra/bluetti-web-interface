"""Tests for locating bundled resources in source and frozen (PyInstaller) runs."""

import sys
from pathlib import Path

from bluetti_monitor import paths


def test_web_dir_points_at_package_assets_from_source(monkeypatch):
    monkeypatch.setattr(sys, "frozen", False, raising=False)

    web = paths.web_dir()

    assert web.name == "web"
    assert (web / "index.html").is_file()


def test_web_dir_uses_meipass_when_frozen(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)

    assert paths.web_dir() == Path(tmp_path) / "bluetti_monitor" / "web"


def test_default_db_is_data_folder_next_to_project_from_source(monkeypatch):
    monkeypatch.setattr(sys, "frozen", False, raising=False)

    db = paths.default_db_path()

    assert db.name == "bluetti-monitor.sqlite3"
    assert db.parent.name == "data"
    assert (db.parent.parent / "pyproject.toml").is_file()


def test_default_db_is_next_to_executable_when_frozen(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "bluetti-monitor.exe"))

    assert paths.default_db_path() == tmp_path / "data" / "bluetti-monitor.sqlite3"
