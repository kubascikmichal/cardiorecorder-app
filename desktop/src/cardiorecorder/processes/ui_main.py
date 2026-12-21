"""Composition root of the UI process (P0)."""

import sys

from PySide6 import __version__ as pyside_version
from PySide6.QtCore import QLockFile, QTimer
from PySide6.QtWidgets import QApplication, QMessageBox

from cardiorecorder import __version__
from cardiorecorder.application.settings import Theme
from cardiorecorder.infrastructure.engine_process import EngineProcess
from cardiorecorder.infrastructure.storage.library import FileLibrary
from cardiorecorder.infrastructure.storage.paths import data_dir, examples_dir, recordings_dir
from cardiorecorder.infrastructure.storage.settings_json import JsonSettingsStore
from cardiorecorder.presentation import texts
from cardiorecorder.presentation.i18n import LanguageManager, default_language
from cardiorecorder.presentation.main_window import MainWindow
from cardiorecorder.presentation.model import AppModel
from cardiorecorder.presentation.theme import apply_theme

SMOKE_FAILED = 2
ALREADY_RUNNING = 3


def _runtime_info() -> str:
    return (
        f"CardioRecorder {__version__} · Python {sys.version.split()[0]} · PySide6 {pyside_version}"
    )


def run(lang: str | None, demo: bool, smoke_seconds: float | None) -> int:
    app = QApplication(sys.argv[:1])
    app.setApplicationName("CardioRecorder")
    app.setApplicationVersion(__version__)

    store = JsonSettingsStore(data_dir() / "settings.json")
    languages = LanguageManager(app)
    languages.set_language(lang or store.load().language or default_language())
    apply_theme(app, store.load().theme)

    # Two apps on the same data folder would take each other's recording for a crashed one.
    data_dir().mkdir(parents=True, exist_ok=True)
    lock = QLockFile(str(data_dir() / "app.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(100):
        if smoke_seconds is None:
            QMessageBox.warning(None, "CardioRecorder", texts.already_running())
        return ALREADY_RUNNING

    engine = EngineProcess(demo)
    model = AppModel(engine, FileLibrary(recordings_dir(), examples_dir()), store)

    def apply_settings() -> None:
        languages.set_language(model.settings.language or default_language())
        apply_theme(app, model.settings.theme)

    def follow_system() -> None:
        if model.settings.theme is Theme.SYSTEM:
            apply_theme(app, Theme.SYSTEM)

    app.styleHints().colorSchemeChanged.connect(follow_system)
    window = MainWindow(model, _runtime_info(), apply_settings)
    window.show()

    if smoke_seconds is not None:
        # CI smoke test: pass if the engine child process sent heartbeats.
        QTimer.singleShot(
            int(smoke_seconds * 1000),
            lambda: app.exit(0 if model.heartbeats_seen > 0 else SMOKE_FAILED),
        )

    try:
        return app.exec()
    finally:
        model.close()
        engine.stop()
        lock.unlock()
