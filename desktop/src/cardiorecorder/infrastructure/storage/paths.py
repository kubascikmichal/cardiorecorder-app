"""Where the app keeps its files."""

import os
import sys
from pathlib import Path

DATA_DIR_ENV = "CARDIORECORDER_DATA_DIR"


def data_dir() -> Path:
    """Per-user data folder; `CARDIORECORDER_DATA_DIR` overrides it."""
    if override := os.environ.get(DATA_DIR_ENV):
        return Path(override)
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
        return base / "CardioRecorder"
    base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / "cardiorecorder"


def recordings_dir() -> Path:
    return data_dir() / "recordings"


def examples_dir() -> Path:
    return data_dir() / "examples"
