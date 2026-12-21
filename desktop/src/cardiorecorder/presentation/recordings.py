"""Recordings: list, signal viewer and offline analysis."""

from dataclasses import dataclass
from html import escape
from pathlib import Path

import numpy as np
from numpy.typing import NDArray
from PySide6.QtCore import QDateTime, QLocale, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSlider,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from cardiorecorder.domain.recording import RecordedStream, Recording, SessionInfo, SessionStatus
from cardiorecorder.presentation import texts
from cardiorecorder.presentation.analysis_views import EcgAnalysisView
from cardiorecorder.presentation.model import AppModel
from cardiorecorder.presentation.plots import StackedPlot
from cardiorecorder.presentation.widgets import (
    TranslatedWidget,
    card,
    clock,
    fill_combo,
    label,
    number,
    set_visible_text,
)
from cardiorecorder.processing.offline import (
    EcgAnalysis,
    analyze,
    display_filter,
    display_stream,
)

WINDOWS_S = (5.0, 10.0, 30.0, 60.0)
_SLIDER_STEP_S = 0.1


@dataclass(frozen=True, slots=True, eq=False)
class _Loaded:
    recording: Recording
    display: tuple[RecordedStream, ...]
    """Per stream what is shown: derived leads for a 12-lead ECG, else the stream itself."""
    filtered: tuple[NDArray[np.float32], ...]


def _load(model: AppModel, session_id: str) -> _Loaded:
    recording = model.library.load(session_id)
    display = tuple(display_stream(s) for s in recording.streams)
    return _Loaded(recording, display, tuple(display_filter(s) for s in display))


class _SignalPlot(StackedPlot):
    def __init__(self, tab: "RecordingsTab") -> None:
        super().__init__()
        self._tab = tab

    def wheelEvent(self, event: QWheelEvent) -> None:
        self._tab.move_window(-event.angleDelta().y() / 1200)
        event.accept()


class RecordingsTab(TranslatedWidget):
    def __init__(self, model: AppModel) -> None:
        super().__init__()
        self._model = model
        self._open: SessionInfo | None = None
        self._loaded: _Loaded | None = None
        self._error = ""
        self._stream = 0
        self._analyses: dict[int, EcgAnalysis | str | None] = {}
        """Per stream: the result, an error text, or None while it runs."""
        self._shown_analysis: object = None
        split = QSplitter(Qt.Orientation.Horizontal)
        split.addWidget(self._build_list())
        split.addWidget(self._build_detail())
        split.setSizes([300, 820])
        split.setChildrenCollapsible(False)
        box = QVBoxLayout(self)
        box.addWidget(split)
        model.recordings_changed.connect(self._fill_list)
        model.recording_changed.connect(self._show_buttons)
        self.refresh()

    # --------------------------------------------------------------- build
    def _build_list(self) -> QWidget:
        title = label(title=True)
        self.text(title.setText, lambda: self.tr("Recordings on this computer"))
        self._empty = label(note=True)
        self.list = QListWidget()
        self.list.setWordWrap(True)
        self.list.itemSelectionChanged.connect(self._on_selected)
        return card(title, self._empty, self.list, stretch=2)

    def _build_detail(self) -> QWidget:
        self._title, self._details, self._note = label(title=True), label(note=True), label()
        self._message = label()
        self._delete, self._export = QPushButton(), QPushButton()
        self.text(self._delete.setText, lambda: self.tr("Delete…"))
        self.text(self._export.setText, lambda: self.tr("Export…"))
        self._delete.clicked.connect(self._on_delete)
        self._export.clicked.connect(self._on_export)
        self._views = QButtonGroup(self)
        self.signal, self.analysis = QPushButton(), QPushButton()
        self.text(self.signal.setText, lambda: self.tr("Signal"))
        self.text(self.analysis.setText, lambda: self.tr("Analysis"))
        self.streams = QComboBox()
        self.streams.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.streams.currentIndexChanged.connect(self._on_stream)
        buttons = QHBoxLayout()
        buttons.addWidget(self.streams)
        for i, button in enumerate((self.signal, self.analysis)):
            button.setCheckable(True)
            button.setChecked(i == 0)
            self._views.addButton(button, i)
            buttons.addWidget(button)
        self._views.idClicked.connect(self._on_view)
        buttons.addStretch(1)
        buttons.addWidget(self._export)
        buttons.addWidget(self._delete)
        self._pages = QStackedWidget()
        self._pages.addWidget(self._build_signal())
        self._analysis_note = label(note=True)
        self.text(
            self._analysis_note.setText,
            lambda: self.tr(
                "Offline analysis with the same methods as the live screens. Informative only."
            ),
        )
        self._analysis_area = QScrollArea()
        self._analysis_area.setWidgetResizable(True)
        page = QWidget()
        box = QVBoxLayout(page)
        box.setContentsMargins(0, 0, 0, 0)
        box.addWidget(self._analysis_note)
        box.addWidget(self._analysis_area, 1)
        self._pages.addWidget(page)
        return card(
            self._title,
            self._details,
            self._note,
            self._message,
            buttons,
            self._pages,
            stretch=5,
        )

    def _build_signal(self) -> QWidget:
        self._windows = QButtonGroup(self)
        row = QHBoxLayout()
        for i, seconds in enumerate(WINDOWS_S):
            button = QPushButton(f"{seconds:.0f} s")
            button.setCheckable(True)
            button.setChecked(seconds == 10.0)
            self._windows.addButton(button, i)
            row.addWidget(button)
        self._windows.idClicked.connect(lambda _: self._set_window())
        for text, fraction in (("◀", -0.9), ("▶", 0.9)):
            button = QPushButton(text)
            button.clicked.connect(lambda _, f=fraction: self.move_window(f))
            row.addWidget(button)
        self._range = label()
        self._range.setWordWrap(False)
        row.addWidget(self._range)
        row.addStretch(1)
        self.markers = QComboBox()
        self.markers.setMaximumWidth(320)
        self.markers.activated.connect(self._on_marker)
        row.addWidget(self.markers)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.valueChanged.connect(self._draw)
        self.plot = _SignalPlot(self)
        page = QWidget()
        box = QVBoxLayout(page)
        box.setContentsMargins(0, 0, 0, 0)
        box.addLayout(row)
        box.addWidget(self.slider)
        box.addWidget(self.plot, 1)
        return page

    # ---------------------------------------------------------------- list
    def refresh(self) -> None:
        self._fill_list()
        self._shown_analysis = None  # its texts are built once: build them again
        self._show_detail()

    def _name(self, s: SessionInfo) -> str:
        examples = {
            "example-ecg12": self.tr("Example · ECG, 12 leads"),
            "example-ecg1": self.tr("Example · ECG, one lead"),
        }
        return examples.get(s.id) or s.label or s.id

    def _fill_list(self) -> None:
        recordings, examples = self._model.library.recordings(), self._model.library.examples()
        empty = self.tr("No recordings yet. Press ● Record at the top.")
        set_visible_text(self._empty, "" if recordings else empty)
        self.list.blockSignals(True)
        self.list.clear()
        for s in recordings:
            self._add_item(s)
        if examples:
            header = QListWidgetItem(self.tr("Examples"))
            header.setFlags(Qt.ItemFlag.NoItemFlags)
            font = header.font()
            font.setBold(True)
            header.setFont(font)
            self.list.addItem(header)
            for s in examples:
                self._add_item(s)
        self.list.blockSignals(False)

    def _add_item(self, s: SessionInfo) -> None:
        active = s.id == self._model.recording.id
        second = f"{_date(s.created)} · {clock(s.duration_s)}"
        if active:
            second = self.tr("recording now")
        elif s.status is SessionStatus.INTERRUPTED:
            second += " · " + self.tr("interrupted")
        item = QListWidgetItem(f"{self._name(s)}\n{second}")
        item.setData(Qt.ItemDataRole.UserRole, s)
        if active:
            item.setFlags(Qt.ItemFlag.NoItemFlags)
        self.list.addItem(item)
        if self._open is not None and s.id == self._open.id:
            item.setSelected(True)

    # ---------------------------------------------------------------- open
    def _on_selected(self) -> None:
        items = self.list.selectedItems()
        session = items[0].data(Qt.ItemDataRole.UserRole) if items else None
        if isinstance(session, SessionInfo) and session != self._open:
            self._open_session(session)

    def _open_session(self, s: SessionInfo) -> None:
        self._open, self._loaded, self._error = s, None, ""
        self._analyses, self._stream, self._shown_analysis = {}, 0, None
        self.signal.setChecked(True)
        self._pages.setCurrentIndex(0)

        def done(loaded: _Loaded) -> None:
            if self._open is s:
                self._loaded = loaded
                items = [(x.info.name, i) for i, x in enumerate(loaded.recording.streams)]
                fill_combo(self.streams, items, 0)
                self._show_markers()
                self.slider.setValue(0)
                self._set_window()
                self._show_detail()

        def failed(message: str) -> None:
            if self._open is s:
                self._error = message
                self._show_detail()

        self._model.background.run(lambda: _load(self._model, s.id), done, failed)
        self._show_detail()

    def _close(self) -> None:
        self._open, self._loaded = None, None
        self._show_detail()

    def _show_detail(self) -> None:
        s, loaded = self._open, self._loaded
        has_data = loaded is not None and bool(loaded.recording.streams)
        self._pages.setVisible(has_data)
        for w in (self.streams, self.signal, self.analysis):
            w.setVisible(has_data)
        self._show_buttons()
        if s is None:
            self._title.setText(self.tr("Pick a recording on the left."))
            for text in (self._details, self._note, self._message):
                text.hide()
            return
        self._title.setText(escape(self._name(s)))
        parts = [_date(s.created), clock(s.duration_s), f"{number(s.bytes / 1e6, 1)} MB"]
        if s.sha256:
            parts.append(f"SHA-256 {s.sha256[:12]}…")
        set_visible_text(self._details, " · ".join(parts))
        self._details.setToolTip(s.sha256)
        set_visible_text(self._note, escape(s.note))
        messages = []
        if s.is_example:
            messages.append(
                self.tr(
                    "Synthetic data made by the app, not a person: to try the viewer and the "
                    "analysis. Markers starting with “sim:” say what was simulated."
                )
            )
        if s.status is SessionStatus.INTERRUPTED:
            messages.append(
                self.tr(
                    "This recording was interrupted (app closed or computer off). Data up to the "
                    "interruption is kept."
                )
            )
        if self._error:
            messages.append(escape(texts.error(self._error)))
        elif loaded is None:
            messages.append(self.tr("Loading…"))
        elif not has_data:
            messages.append(self.tr("The recording contains no signal data (only markers)."))
        set_visible_text(self._message, "<br>".join(messages))
        if has_data:
            self._show_markers()
            self._draw()
            if self._pages.currentIndex() == 1:
                self._show_analysis()

    def _show_buttons(self) -> None:
        s = self._open
        self._export.setVisible(s is not None)
        self._delete.setVisible(s is not None and not s.is_example)

    # -------------------------------------------------------------- signal
    @property
    def _window(self) -> float:
        return WINDOWS_S[self._windows.checkedId()]

    def _set_window(self) -> None:
        if self._loaded is None:
            return
        last = max(0.0, self._loaded.recording.duration - self._window)
        self.slider.setRange(0, int(last / _SLIDER_STEP_S))
        self.slider.setPageStep(int(self._window / _SLIDER_STEP_S))
        self._draw()

    def move_window(self, fraction: float) -> None:
        step = fraction * self._window / _SLIDER_STEP_S
        self.slider.setValue(self.slider.value() + round(step))

    def go_to(self, time: float) -> None:
        """Shows the signal around `time` (recording clock)."""
        if self._loaded is None:
            return
        self.signal.setChecked(True)
        self._pages.setCurrentIndex(0)
        since = time - self._loaded.recording.start
        self.slider.setValue(int((since - self._window / 2) / _SLIDER_STEP_S))

    def _show_markers(self) -> None:
        if self._loaded is None:
            return
        rec = self._loaded.recording
        items: list[tuple[str, object]] = [
            (self.tr("Go to marker ({n})").format(n=len(rec.markers)), None)
        ]
        items += [(f"{clock(x.time - rec.start)} · {x.text}", x.time) for x in rec.markers]
        fill_combo(self.markers, items, None)
        self.markers.setVisible(bool(rec.markers))

    def _on_marker(self) -> None:
        time = self.markers.currentData()
        if isinstance(time, float):
            self.go_to(time)

    def _draw(self) -> None:
        if self._loaded is None or not self._loaded.recording.streams:
            return
        rec = self._loaded.recording
        start = self.slider.value() * _SLIDER_STEP_S
        end = start + self._window
        total = number(rec.duration, 1)
        self._range.setText(
            f"{number(start, 1)} – {number(min(end, rec.duration), 1)} s / {total} s"
        )
        stream = self._loaded.display[self._stream]
        analysis = self._analyses.get(self._stream)
        beats = analysis.beats if isinstance(analysis, EcgAnalysis) else ()
        self.plot.beats = np.array([b.time for b in beats]) - rec.start
        self.plot.markers = [(x.time - rec.start, x.text) for x in rec.markers]
        self.plot.show_data(
            stream.info.labels,
            stream.timestamps - rec.start,
            self._loaded.filtered[self._stream],
            start,
            end,
        )

    # ------------------------------------------------------------ analysis
    def _on_stream(self, index: int) -> None:
        self._stream = max(0, index)
        self._draw()
        if self._pages.currentIndex() == 1:
            self._show_analysis()

    def _on_view(self, index: int) -> None:
        self._pages.setCurrentIndex(index)
        if index == 1:
            self._show_analysis()
        else:
            self._draw()

    def _show_analysis(self) -> None:
        """Runs the analysis of the stream once, in the background."""
        if self._loaded is None:
            return
        loaded, index = self._loaded, self._stream
        if index not in self._analyses:
            self._analyses[index] = None
            rec = loaded.recording

            def done(result: EcgAnalysis | str) -> None:
                if self._loaded is loaded:
                    self._analyses[index] = result
                    if self._pages.currentIndex() == 1:
                        self._show_analysis()

            self._model.background.run(lambda: analyze(rec.streams[index]), done, done)
        result = self._analyses[index]
        if result is not None and result is self._shown_analysis:
            return
        self._shown_analysis = result
        self._analysis_area.setWidget(self._analysis_widget(result, loaded.recording.start))

    def _analysis_widget(self, result: EcgAnalysis | str | None, t0: float) -> QWidget:
        if result is None or isinstance(result, str):
            w = label()
            w.setAlignment(Qt.AlignmentFlag.AlignTop)
            w.setText(self.tr("Analysing…") if result is None else escape(texts.error(result)))
            return w
        view = EcgAnalysisView(result, t0)
        view.go_to.connect(self.go_to)
        return view

    # ------------------------------------------------------ delete, export
    def _on_delete(self) -> None:
        s = self._open
        if s is None or s.is_example:
            return
        question = QMessageBox(self)
        question.setIcon(QMessageBox.Icon.Warning)
        question.setWindowTitle(self.tr("Delete recording?"))
        question.setTextFormat(Qt.TextFormat.PlainText)
        question.setText(
            self.tr("{name} will be deleted from this computer. This cannot be undone.").format(
                name=self._name(s)
            )
        )
        delete = question.addButton(self.tr("Delete"), QMessageBox.ButtonRole.DestructiveRole)
        cancel = question.addButton(self.tr("Cancel"), QMessageBox.ButtonRole.RejectRole)
        question.setDefaultButton(cancel)
        question.exec()
        if question.clickedButton() is not delete:
            return
        try:
            self._model.library.delete(s.id)
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, self.windowTitle(), texts.error(str(e)))
        self._close()
        self._fill_list()

    def _on_export(self) -> None:
        s = self._open
        if s is None:
            return
        folder = QFileDialog.getExistingDirectory(self, self.tr("Export to folder"))
        if not folder:
            return
        try:
            target = self._model.library.export(s.id, Path(folder))
        except OSError as e:
            QMessageBox.warning(self, self.tr("Export"), texts.error(str(e)))
            return
        text = self.tr("Exported to {folder}").format(folder=target)
        QMessageBox.information(self, self.tr("Export"), text)


def _date(iso: str) -> str:
    when = QDateTime.fromString(iso, Qt.DateFormat.ISODateWithMs)
    if not when.isValid():
        return iso
    return QLocale().toString(when.toLocalTime(), QLocale.FormatType.ShortFormat)
