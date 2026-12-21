"""Devices: the headsets, how they are set up, and the live signal of one."""

from collections.abc import Sequence

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from cardiorecorder.application import messages as m
from cardiorecorder.domain.streams import DiscoveredStream
from cardiorecorder.presentation import texts
from cardiorecorder.presentation.headset_controls import ChannelNamesDialog, ImpedancePanel
from cardiorecorder.presentation.model import AppModel
from cardiorecorder.presentation.plots import StackedPlot, TimedBuffer
from cardiorecorder.presentation.widgets import (
    TranslatedWidget,
    card,
    fill_combo,
    label,
    set_visible_text,
)

PREVIEW_SECONDS = 5.0


class DevicesTab(TranslatedWidget):
    def __init__(self, model: AppModel) -> None:
        super().__init__()
        self._model = model
        self._shown: DiscoveredStream | None = None
        self._buffer: TimedBuffer | None = None
        self._status = m.SignalStatus()
        self._rows: Sequence[DiscoveredStream] = ()

        split = QSplitter(Qt.Orientation.Horizontal)
        split.addWidget(self._build_list())
        split.addWidget(self._build_signal())
        split.setSizes([560, 560])
        split.setChildrenCollapsible(False)
        box = QVBoxLayout(self)
        box.addWidget(split)

        model.streams_changed.connect(self.refresh)
        model.signal_data.connect(self._on_data)
        model.signal_status.connect(self._on_status)
        model.impedance_status.connect(self._on_impedance_status)
        for changed in (
            model.recording_changed,
            model.ecg_changed,
        ):
            changed.connect(self._enable_setup)
        self.refresh()

    def _build_list(self) -> QWidget:
        title = label(title=True)
        self.text(title.setText, lambda: self.tr("Headsets"))
        self._search = QPushButton()
        self.text(self._search.setText, lambda: self.tr("Search again"))
        self._search.clicked.connect(self._model.search)
        self._found = label()
        row = QHBoxLayout()
        row.addWidget(self._search)
        row.addWidget(self._found, 1)
        self.table = QTableWidget(0, 3)
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.itemSelectionChanged.connect(self._on_selected)
        self._empty = label()
        self._bluetooth = label()
        hint = label(note=True)
        self.text(
            hint.setText,
            lambda: self.tr(
                "A headset connects over Bluetooth when you open or record its signal. It can be "
                "connected to one program only: close BrainAccess Board and the tablet app."
            ),
        )
        return card(title, row, self._bluetooth, self._empty, self.table, hint, stretch=4)

    def _build_signal(self) -> QWidget:
        self._signal_title = label(title=True)
        self._signal_error = label()
        self.impedance = QPushButton()
        self.impedance.setCheckable(True)
        self.text(self.impedance.setText, lambda: self.tr("Check impedance"))
        self.impedance.toggled.connect(self._on_impedance)
        self.names = QPushButton()
        self.text(self.names.setText, lambda: self.tr("Channel names…"))
        self.names.clicked.connect(self._on_names)
        self._battery = label()
        controls = QHBoxLayout()
        controls.addWidget(self.impedance)
        controls.addWidget(self.names)
        controls.addWidget(self._battery, 1)
        self.plot = StackedPlot()
        self.contacts = ImpedancePanel()
        self._pages = QStackedWidget()
        self._pages.addWidget(self.plot)
        self._pages.addWidget(self.contacts)
        return card(self._signal_title, controls, self._signal_error, self._pages, stretch=3)

    # ------------------------------------------------------------- streams
    def refresh(self) -> None:
        model = self._model
        self._search.setEnabled(not model.searching)
        if model.searching:
            self._found.setText(self.tr("Searching…"))
        elif model.search_error:
            self._found.setText(texts.error(model.search_error))
        else:
            self._found.setText(self.tr("Headsets found: {n}").format(n=len(model.streams)))
        nothing = self.tr(
            "No headsets found. Switch the headset on, make sure that no other program is "
            "connected to it, and search again."
        )
        empty = not model.streams and not model.searching
        set_visible_text(self._empty, nothing if empty else "")
        problem = self.tr("Bluetooth can’t be used: {message}")
        blocked = model.bluetooth_error and not model.searching
        set_visible_text(
            self._bluetooth, problem.format(message=model.bluetooth_error) if blocked else ""
        )
        self._fill_table()
        if self._shown is not None and not model.searching and self._shown not in model.streams:
            now = model.updated(self._shown)
            self._show_signal(now if now in model.streams else None)
        self._show_status()

    def _fill_table(self) -> None:
        self.table.setHorizontalHeaderLabels(
            [
                self.tr("Name"),
                self.tr("Channels"),
                self.tr("Rate (Hz)"),
            ]
        )
        if self._rows == self._model.streams and self.table.rowCount():
            self._enable_setup()
            return
        self._rows = self._model.streams
        self.table.blockSignals(True)
        self.table.setRowCount(len(self._rows))
        for i, s in enumerate(self._rows):
            for column, value in ((0, s.name), (1, str(s.channel_count))):
                self.table.setItem(i, column, QTableWidgetItem(value))
            rate = QComboBox()
            fill_combo(rate, [(str(r), r) for r in s.sample_rates], int(s.nominal_srate))
            rate.currentIndexChanged.connect(
                lambda _, s=s, c=rate: self._model.set_rate(s, c.currentData())
            )
            self.table.setCellWidget(i, 2, rate)
        self.table.clearSelection()
        if self._shown in self._rows:
            self.table.selectRow(self._rows.index(self._shown))
        self.table.blockSignals(False)
        self._enable_setup()

    # -------------------------------------------------------------- signal
    def _on_selected(self) -> None:
        rows = self.table.selectionModel().selectedRows()
        if rows and self._rows[rows[0].row()] != self._shown:
            self._show_signal(self._rows[rows[0].row()])

    def _show_signal(self, stream: DiscoveredStream | None) -> None:
        self._shown = stream
        self._status = m.SignalStatus(stream)
        self._buffer = None
        self._leave_impedance()
        if stream is not None:
            fs = stream.nominal_srate or 100.0
            self._buffer = TimedBuffer(stream.channel_count, fs, PREVIEW_SECONDS)
            self._model.send(m.ShowSignal(self._model.settings.use(stream)))
        else:
            self._model.send(m.ShowSignal(None))
        self._draw()
        self._show_status()

    def _on_data(self, data: m.SignalData) -> None:
        if self._buffer is None or data.stream != self._shown:
            return
        self._buffer.append(data.timestamps, data.data)
        if self.isVisible():
            self._draw()

    def _draw(self) -> None:
        b = self._buffer
        if b is None or self._shown is None or not len(b.times):
            self.plot.clear()
            return
        end = float(b.times[-1])
        labels = self._shown.labels
        self.plot.show_data(labels, b.times, b.data, end - PREVIEW_SECONDS, end)

    def _on_status(self, status: m.SignalStatus) -> None:
        if status.stream == self._shown:
            self._status = status
            self._show_status()

    # ------------------------------------------------------------- headset
    def _enable_setup(self) -> None:
        """A headset in use keeps its settings."""
        free = not self._model.in_use
        for i in range(self.table.rowCount()):
            rate = self.table.cellWidget(i, 2)
            if rate is not None:
                rate.setEnabled(free)
        selected = self._shown is not None
        for w in (self.impedance, self.names):
            w.setVisible(selected)
            w.setEnabled(free)

    def _on_impedance(self, on: bool) -> None:
        if self._shown is None:
            return
        if not on:
            self._show_signal(self._shown)
            return
        self._pages.setCurrentWidget(self.contacts)
        self._on_impedance_status(m.ImpedanceStatus(self._shown))
        self._model.send(m.ShowImpedance(self._shown))
        self._show_status()

    def _leave_impedance(self) -> None:
        self.impedance.blockSignals(True)
        self.impedance.setChecked(False)
        self.impedance.blockSignals(False)
        self._pages.setCurrentWidget(self.plot)

    def _on_impedance_status(self, status: m.ImpedanceStatus) -> None:
        if not self.impedance.isChecked() or self._shown is None:
            return
        if status.stream is None:
            # A recording or an analysis needed the headset: back to its signal.
            self._show_signal(self._shown)
        elif status.stream == self._shown:
            self.contacts.show_status(status, self._shown.labels)

    def _on_names(self) -> None:
        if self._shown is None:
            return
        dialog = ChannelNamesDialog(self._shown, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._model.set_channel_names(self._shown, dialog.chosen())

    def _show_status(self) -> None:
        self._enable_setup()
        battery = self._status.battery
        text = self.tr("Battery: {percent} %")
        set_visible_text(self._battery, "" if battery is None else text.format(percent=battery))
        if self._shown is None:
            self._signal_title.setText(self.tr("Click a headset to see its signal."))
            set_visible_text(self._signal_error, "")
            return
        measuring = self.impedance.isChecked()
        title = self.tr("Impedance: {name}") if measuring else self.tr("Live signal: {name}")
        self._signal_title.setText(title.format(name=self._shown.name))
        problem = "" if measuring else texts.link(self._status.link, self._status.error)
        set_visible_text(self._signal_error, problem)
