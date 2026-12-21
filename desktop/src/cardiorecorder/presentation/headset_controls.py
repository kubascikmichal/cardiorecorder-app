"""What can be set up and checked on a headset connected over Bluetooth."""

import math
from html import escape

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QGridLayout,
    QLabel,
    QLineEdit,
    QVBoxLayout,
    QWidget,
)

from cardiorecorder.application import messages as m
from cardiorecorder.domain.streams import DiscoveredStream
from cardiorecorder.presentation import texts
from cardiorecorder.presentation.theme import colors
from cardiorecorder.presentation.widgets import (
    TranslatedWidget,
    dot,
    label,
    number,
    scrolled,
    set_visible_text,
)
from cardiorecorder.processing.impedance import GEL

ROWS = 8


class ImpedancePanel(TranslatedWidget):
    def __init__(self) -> None:
        super().__init__()
        self._status = m.ImpedanceStatus()
        self._labels: tuple[str, ...] = ()
        self.values: list[QLabel] = []
        self._message = label()
        self._grid = QGridLayout()
        self._grid.setHorizontalSpacing(24)
        content = QWidget()
        inner = QVBoxLayout(content)
        inner.setContentsMargins(0, 0, 0, 0)
        inner.addLayout(self._grid)
        inner.addStretch(1)
        self._note = label(note=True)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.addWidget(self._message)
        box.addWidget(scrolled(content), 1)
        box.addWidget(self._note)

    def show_status(self, status: m.ImpedanceStatus, labels: tuple[str, ...]) -> None:
        self._status, self._labels = status, labels
        self.refresh()

    def refresh(self) -> None:
        s = self._status
        limits = GEL
        message = texts.link(s.link, s.error)
        if not message and not s.kohm:
            message = self.tr("Measuring…")
        set_visible_text(self._message, message)
        while len(self.values) < len(s.kohm):
            w, i = QLabel(), len(self.values)
            w.setTextFormat(Qt.TextFormat.RichText)
            self._grid.addWidget(w, i % ROWS, i // ROWS)
            self.values.append(w)
        for i, w in enumerate(self.values):
            w.setVisible(i < len(s.kohm))
            if i < len(s.kohm):
                text, color = texts.impedance(limits.level(s.kohm[i]))
                value = number(s.kohm[i] if math.isfinite(s.kohm[i]) else None)
                name = self._labels[i] if i < len(self._labels) else str(i + 1)
                w.setText(f"{dot(color)}<b>{escape(name)}</b>&nbsp; {value} kΩ · {text}")
        self._note.setText(
            self.tr("Good is below {good} kΩ, usable below {fair} kΩ.").format(
                good=number(limits.good_below), fair=number(limits.fair_below)
            )
        )


class ChannelNamesDialog(QDialog):
    """Which electrode is plugged into which channel."""

    def __init__(self, stream: DiscoveredStream, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(self.tr("Channel names: {name}").format(name=stream.name))
        hint = label(note=True)
        hint.setText(
            self.tr(
                "Name each channel after its electrode, for example LA, LL, V1. Check the leads in "
                "ECG after changing the names."
            )
        )
        self._default = tuple(f"Ch{i + 1}" for i in range(stream.channel_count))
        self.names = [QLineEdit(name) for name in stream.labels]
        grid = QGridLayout()
        for i, edit in enumerate(self.names):
            edit.setMaxLength(20)
            edit.setPlaceholderText(self._default[i])
            edit.textChanged.connect(self._update)
            number_of = QLabel(str(i + 1))
            grid.addWidget(number_of, i % ROWS, 2 * (i // ROWS))
            grid.addWidget(edit, i % ROWS, 2 * (i // ROWS) + 1)
        self._problem = label()
        buttons = QDialogButtonBox()
        self.save = buttons.addButton(self.tr("Save"), QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton(self.tr("Cancel"), QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        box = QVBoxLayout(self)
        box.addWidget(hint)
        box.addLayout(grid)
        box.addWidget(self._problem)
        box.addWidget(buttons)
        self._update()

    def chosen(self) -> tuple[str, ...]:
        """An empty name means the number of the channel."""
        return tuple(
            edit.text().strip() or default
            for edit, default in zip(self.names, self._default, strict=True)
        )

    def _update(self) -> None:
        unique = len({name.lower() for name in self.chosen()}) == len(self.names)
        self.save.setEnabled(unique)
        problem = self.tr("Each name can be used only once.")
        text = f'<span style="color:{colors().bad}">{problem}</span>'
        set_visible_text(self._problem, "" if unique else text)
