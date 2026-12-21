"""The parts of the BrainAccess Python SDK this app uses."""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from cardiorecorder.infrastructure.storage.paths import data_dir

LOG_FILE = "brainaccess.log"


@dataclass(frozen=True, slots=True)
class Sdk:
    scan: Callable[[], list[Any]]
    """Headsets that advertise now, with `name`. Blocks for 5 seconds."""
    manager: Callable[[], Any]
    """A new `EEGManager`: the connection to one headset."""


def load_sdk() -> Sdk:
    """Raises an ImportError or a BrainAccessException when the SDK can't work here."""
    # Loads a native library, so only the engine does it, and only when it searches.
    from brainaccess import core
    from brainaccess.core.eeg_manager import EEGManager
    from brainaccess.core.log_level import LogLevel

    core.init()
    _configure_log(core, LogLevel.WARNING, data_dir() / LOG_FILE)
    return Sdk(core.scan, EEGManager)


def _configure_log(core: Any, level: Any, path: Path) -> None:
    # The default is a file in the current folder, which may not be writable.
    if len(str(path).encode()) < 200:
        path.parent.mkdir(parents=True, exist_ok=True)
        core.set_config_fields(log_path=str(path), log_level=level)
    else:
        core.set_config_fields(enable_logs=False)
