"""Main window: disclaimer, recording controls, the screens and the engine's state."""

from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from cardiorecorder.presentation.battery_alerts import BatteryAlerts
from cardiorecorder.presentation.devices import DevicesTab
from cardiorecorder.presentation.ecg import EcgTab
from cardiorecorder.presentation.licences import LICENCES
from cardiorecorder.presentation.model import AppModel
from cardiorecorder.presentation.recording_controls import RecordingControls
from cardiorecorder.presentation.recordings import RecordingsTab
from cardiorecorder.presentation.settings_dialog import SettingsPanel
from cardiorecorder.presentation.theme import colors
from cardiorecorder.presentation.widgets import TranslatedWidget, label


class MainWindow(TranslatedWidget):
    def __init__(
        self, model: AppModel, runtime_info: str, apply_settings: Callable[[], None]
    ) -> None:
        """`apply_settings` puts the saved language and theme into effect."""
        super().__init__()
        self.model, self._apply_settings = model, apply_settings
        self.setWindowTitle("CardioRecorder")
        self.resize(1200, 780)

        self.banner = label()
        self.banner.setObjectName("banner")
        self.text(
            self.banner.setText,
            lambda: self.tr(
                "Informative only. This software is not a medical device and must not be "
                "used for diagnosis or treatment decisions."
            ),
        )
        settings = QPushButton()
        self.text(settings.setText, lambda: self.tr("Settings"))
        settings.clicked.connect(self._open_settings)
        top = QHBoxLayout()
        top.addWidget(self.banner, 1)
        top.addWidget(RecordingControls(model))
        top.addWidget(settings)

        self.devices = DevicesTab(model)
        self.ecg = EcgTab(model)
        self.recordings = RecordingsTab(model)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)  # no frame with a background of its own
        self.tabs.tabBar().setDrawBase(False)
        for tab in self._tabs():
            self.tabs.addTab(tab, "")

        self.engine_label = label(note=True)
        self.engine_label.setWordWrap(False)
        info = label(note=True)
        info.setText(runtime_info)
        info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        licences = QPushButton()
        self.text(licences.setText, lambda: self.tr("Licences"))
        licences.clicked.connect(self._open_licences)
        bottom = QHBoxLayout()
        bottom.addWidget(self.engine_label)
        bottom.addStretch(1)
        info.setWordWrap(False)
        bottom.addWidget(info)
        bottom.addWidget(licences)

        box = QVBoxLayout(self)
        box.addLayout(top)
        self.battery_alerts = BatteryAlerts(model)
        box.addWidget(self.battery_alerts)
        box.addWidget(self.tabs, 1)
        box.addLayout(bottom)
        model.engine_changed.connect(self._show_engine)
        self.refresh()
        model.search()

    def _tabs(self) -> tuple[QWidget, ...]:
        return (self.devices, self.ecg, self.recordings)

    def refresh(self) -> None:
        names = (
            self.tr("Devices"),
            self.tr("ECG"),
            self.tr("Recordings"),
        )
        for i, name in enumerate(names):
            self.tabs.setTabText(i, name)
        self._show_engine()

    def _show_engine(self) -> None:
        beat = self.model.last_beat
        state = self.model.engine_state
        ok = state in ("running", "starting")
        text = {
            "starting": self.tr("Engine: starting…"),
            "running": self.tr("Engine: running (PID {pid})").format(pid=beat.pid if beat else "–"),
            "silent": self.tr("Engine: not responding"),
            "stopped": self.tr(
                "Engine: stopped. Restart the app; a recording is kept up to this moment."
            ),
        }[state]
        if self.model.settings_error:
            ok = False
            text = self.tr("Settings could not be saved: {message}").format(
                message=self.model.settings_error
            )
        color = colors().muted if ok else colors().bad
        self.engine_label.setText(f'<span style="color:{color}">{text}</span>')

    # ------------------------------------------------------------- dialogs
    def _dialog(self, title: str, content: QWidget) -> QDialog:
        dialog = QDialog(self)
        dialog.setWindowTitle(title)
        buttons = QDialogButtonBox()
        close = buttons.addButton(self.tr("Close"), QDialogButtonBox.ButtonRole.RejectRole)
        self._close_button = close
        buttons.rejected.connect(dialog.reject)
        box = QVBoxLayout(dialog)
        box.addWidget(content, 1)
        box.addWidget(buttons)
        return dialog

    def _open_settings(self) -> None:
        dialog: QDialog

        def apply() -> None:
            self._apply_settings()
            dialog.setWindowTitle(self.tr("Settings"))
            self._close_button.setText(self.tr("Close"))

        dialog = self._dialog(self.tr("Settings"), SettingsPanel(self.model, apply))
        dialog.exec()

    def _open_licences(self) -> None:
        text = QPlainTextEdit(LICENCES)
        text.setReadOnly(True)
        dialog = self._dialog(self.tr("Licences"), text)
        dialog.resize(640, 480)
        dialog.exec()

    # --------------------------------------------------------------- close
    def confirm_close(self) -> bool:
        if not self.model.is_recording:
            return True
        question = QMessageBox(self)
        question.setIcon(QMessageBox.Icon.Question)
        question.setWindowTitle(self.tr("Recording is running"))
        question.setText(self.tr("Finish the recording and close the app?"))
        finish = question.addButton(self.tr("Finish and close"), QMessageBox.ButtonRole.AcceptRole)
        keep = question.addButton(self.tr("Keep recording"), QMessageBox.ButtonRole.RejectRole)
        question.setDefaultButton(keep)
        question.exec()
        return question.clickedButton() is finish

    def closeEvent(self, event: QCloseEvent) -> None:
        if self.confirm_close():
            self.model.close()
            event.accept()
        else:
            event.ignore()
