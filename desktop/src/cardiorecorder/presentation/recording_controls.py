"""Recording controls in the top bar."""

from collections.abc import Sequence
from html import escape

from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from cardiorecorder.application import messages as m
from cardiorecorder.domain.streams import DiscoveredStream
from cardiorecorder.presentation.model import AppModel
from cardiorecorder.presentation.theme import colors
from cardiorecorder.presentation.widgets import TranslatedWidget, clock, label, set_visible_text

MAX_NAMES = 1
"""Devices without data named in the top bar; more would push the disclaimer aside."""


class StartRecordingDialog(QDialog):
    def __init__(self, model: AppModel, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(self.tr("New recording"))
        self.setMinimumWidth(460)
        self.label = QLineEdit()
        self.label.setMaxLength(60)
        self.note = QPlainTextEdit()
        self.note.setFixedHeight(70)
        self._streams: Sequence[tuple[QCheckBox, DiscoveredStream]] = [
            (QCheckBox(s.name), s) for s in model.streams
        ]
        box = QVBoxLayout(self)

        def add(text: str, *, note: bool = False) -> None:
            w = label(note=note)
            w.setText(text)
            box.addWidget(w)

        add(self.tr("Label (optional)"))
        box.addWidget(self.label)
        add(self.tr("Use a code, not the patient’s name."), note=True)
        add(self.tr("Note (optional)"))
        box.addWidget(self.note)
        add(self.tr("Headsets to record"))
        for check, _ in self._streams:
            check.setChecked(True)
            check.toggled.connect(self._update)
            box.addWidget(check)
        if not self._streams:
            add(
                self.tr("No headsets found yet. Headsets you open live are recorded too."),
                note=True,
            )
        add(
            self.tr(
                "The raw signals are recorded with event markers into one XDF file on this "
                "computer. Headsets you open live during the recording are added."
            ),
            note=True,
        )
        buttons = QDialogButtonBox()
        self.start = buttons.addButton(self.tr("Record"), QDialogButtonBox.ButtonRole.AcceptRole)
        self.start.setObjectName("primary")
        buttons.addButton(self.tr("Cancel"), QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        box.addWidget(buttons)
        self._update()

    def _update(self) -> None:
        self.start.setEnabled(not self._streams or bool(self.chosen()))

    def chosen(self) -> list[DiscoveredStream]:
        return [s for check, s in self._streams if check.isChecked()]


class RecordingControls(TranslatedWidget):
    def __init__(self, model: AppModel) -> None:
        super().__init__()
        self._model = model
        self.start, self.marker, self.stop = QPushButton(), QPushButton(), QPushButton()
        self.text(self.start.setText, lambda: "● " + self.tr("Record…"))
        self.start.setObjectName("record")
        self.text(self.marker.setText, lambda: self.tr("Marker"))
        self.text(self.stop.setText, lambda: self.tr("Stop recording"))
        self.marker_text = QLineEdit()
        self.marker_text.setMaxLength(100)
        self.marker_text.setFixedWidth(150)
        self.text(self.marker_text.setPlaceholderText, lambda: self.tr("Marker text (optional)"))
        self.status = label()
        self.status.setWordWrap(False)
        self.start.clicked.connect(self._on_start)
        self.marker.clicked.connect(self._on_marker)
        self.marker_text.returnPressed.connect(self._on_marker)
        self.stop.clicked.connect(lambda: model.send(m.StopRecording()))
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        for w in (self.status, self.marker_text, self.marker, self.stop, self.start):
            row.addWidget(w)
        model.recording_changed.connect(self.refresh)
        self.refresh()

    def _on_start(self) -> None:
        dialog = StartRecordingDialog(self._model, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            uses = tuple(self._model.settings.use(s) for s in dialog.chosen())
            text, note = dialog.label.text().strip(), dialog.note.toPlainText().strip()[:500]
            self._model.send(m.StartRecording(text, note, uses))

    def _on_marker(self) -> None:
        self._model.send(m.AddMarker(self.marker_text.text().strip() or "Marker"))
        self.marker_text.clear()

    def refresh(self) -> None:
        r, c = self._model.recording, colors()
        active = bool(r.id)
        self.start.setVisible(not active)
        for w in (self.marker, self.marker_text, self.stop):
            w.setVisible(active)
        if not active:
            stopped = self.tr("Recording stopped: {message}").format(message=r.error)
            bad = f'<span style="color:{c.bad}">{escape(stopped)}</span>'
            set_visible_text(self.status, bad if r.error else "")
            return
        silent = [s.name for s in r.streams if s.link is not m.LinkState.OK]
        if not r.streams:
            details = self.tr("nothing to record yet: open a live view")
        elif silent:
            names = ", ".join(silent[:MAX_NAMES]) + (", …" if len(silent) > MAX_NAMES else "")
            details = self.tr("no data from: {names}").format(names=names)
        else:
            details = self.tr("headsets: {n}").format(n=len(r.streams))
        details += " · " + self.tr("markers: {n}").format(n=r.markers)
        warn = c.warning if silent or not r.streams else c.muted
        self.status.show()
        self.status.setText(
            f'<b style="color:{c.bad}">● REC {clock(r.elapsed_s)}</b><br>'
            f'<span style="color:{warn}">{escape(details)}</span>'
        )
