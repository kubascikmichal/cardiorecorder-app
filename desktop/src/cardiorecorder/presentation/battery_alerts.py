"""Bar that says a headset's battery is running out. The rest of the time it isn't there."""

from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QPushButton, QVBoxLayout

from cardiorecorder.domain.battery import Battery
from cardiorecorder.presentation import texts
from cardiorecorder.presentation.model import AppModel
from cardiorecorder.presentation.widgets import TranslatedWidget, label


class BatteryAlerts(TranslatedWidget):
    def __init__(self, model: AppModel) -> None:
        super().__init__()
        self._low: dict[str, Battery] = {}
        self.message = label()
        dismiss = QPushButton()
        self.text(dismiss.setText, lambda: self.tr("OK"))
        dismiss.clicked.connect(self._dismiss)
        frame = QFrame()
        frame.setObjectName("alert")
        row = QHBoxLayout(frame)
        row.addWidget(self.message, 1)
        row.addWidget(dismiss)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.addWidget(frame)
        model.battery_alert.connect(self._on_alert)
        model.battery_fine.connect(self._on_fine)
        self.refresh()

    def _on_alert(self, name: str, battery: Battery) -> None:
        self._low[name] = battery
        self.refresh()
        QApplication.beep()
        QApplication.alert(self)  # draws attention in the task bar

    def _on_fine(self, name: str) -> None:
        if self._low.pop(name, None) is not None:
            self.refresh()

    def _dismiss(self) -> None:
        self._low.clear()
        self.refresh()

    def refresh(self) -> None:
        lines = [texts.battery_low(name, b) for name, b in sorted(self._low.items())]
        self.message.setText("\n".join(f"⚠ {line}" for line in lines))
        self.setVisible(bool(lines))
