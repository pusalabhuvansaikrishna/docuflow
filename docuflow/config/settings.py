"""Persistent application settings, stored as JSON in the user's local app-data folder."""
from __future__ import annotations

import json
import os
import sys
import threading
from copy import deepcopy
from pathlib import Path
from typing import Any, Callable

from docuflow import APP_NAME


def app_data_dir() -> Path:
    """Per-user writable data folder (settings, history, logs, temp).

    ``DOCUFLOW_HOME`` overrides the location (used by tests and portable setups).
    """
    override = os.environ.get("DOCUFLOW_HOME")
    if override:
        base = Path(override)
    elif sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / APP_NAME
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support" / APP_NAME
    else:  # Linux / BSD: XDG base directory spec
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / APP_NAME.lower()
    base.mkdir(parents=True, exist_ok=True)
    return base


def temp_root() -> Path:
    path = app_data_dir() / "temp"
    path.mkdir(parents=True, exist_ok=True)
    return path


def logs_dir() -> Path:
    path = app_data_dir() / "logs"
    path.mkdir(parents=True, exist_ok=True)
    return path


def app_root() -> Path:
    """Folder containing bundled resources (the PyInstaller bundle dir when frozen)."""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parents[2]


def vendor_dir() -> Path:
    """Optional folder with bundled third-party executables (see build.ps1 -BundleTools)."""
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).parent
        if sys.platform == "darwin" and exe_dir.name == "MacOS":  # Docuflow.app/Contents/MacOS
            return exe_dir.parent / "Resources" / "vendor"
        return exe_dir / "vendor"
    return app_root() / "vendor"


def default_output_dir() -> Path:
    docs = Path.home() / "Documents"
    return (docs if docs.exists() else Path.home()) / f"{APP_NAME} Output"


DEFAULTS: dict[str, Any] = {
    "theme": "light",                      # light | dark
    "output_mode": "custom",               # custom | next_to_original
    "output_dir": str(default_output_dir()),
    "pdf_compression_preset": "medium",    # low | medium | high | custom
    "image_quality": 85,
    "image_format": "jpg",
    "default_dpi": 150,
    "cleanup_temp": True,
    "batch_continue_on_error": True,
    "batch_open_folder_when_done": False,
    "office_engine": "auto",               # auto | libreoffice | msoffice
    "tool_paths": {},                      # user overrides: {"ghostscript": "C:/.../gswin64c.exe", ...}
    "window_geometry": None,
    "update_check": True,                  # look for a new GitHub release at most once a day
    "update_last_check": 0.0,              # unix time of the last automatic check
    "update_skipped_version": "",          # "Skip this version" in the update dialog
    "update_pending": "",                  # version being installed; checked at the next start
}


class Settings:
    """Thread-safe JSON-backed settings with change listeners."""

    def __init__(self, path: Path | None = None):
        self.path = path or (app_data_dir() / "settings.json")
        self._lock = threading.RLock()
        self._data: dict[str, Any] = deepcopy(DEFAULTS)
        self._listeners: list[Callable[[str, Any], None]] = []
        self.load()

    def load(self) -> None:
        with self._lock:
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    for key, value in raw.items():
                        if key in DEFAULTS:
                            self._data[key] = value
            except FileNotFoundError:
                pass
            except (OSError, ValueError):
                # Corrupt settings file: keep defaults, preserve the broken file for inspection.
                try:
                    self.path.replace(self.path.with_suffix(".corrupt.json"))
                except OSError:
                    pass

    def save(self) -> None:
        with self._lock:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._data, indent=2), encoding="utf-8")
            os.replace(tmp, self.path)

    def get(self, key: str, default: Any = None) -> Any:
        with self._lock:
            if key in self._data:
                return deepcopy(self._data[key])
            return default if default is not None else deepcopy(DEFAULTS.get(key))

    def set(self, key: str, value: Any, save: bool = True) -> None:
        with self._lock:
            if self._data.get(key) == value:
                return
            self._data[key] = value
            if save:
                self.save()
        for listener in list(self._listeners):
            listener(key, value)

    def tool_path(self, key: str) -> str | None:
        return (self.get("tool_paths") or {}).get(key) or None

    def set_tool_path(self, key: str, value: str | None) -> None:
        paths = dict(self.get("tool_paths") or {})
        if value:
            paths[key] = value
        else:
            paths.pop(key, None)
        self.set("tool_paths", paths)

    def subscribe(self, listener: Callable[[str, Any], None]) -> None:
        self._listeners.append(listener)


_settings: Settings | None = None


def settings() -> Settings:
    global _settings
    if _settings is None:
        _settings = Settings()
    return _settings
