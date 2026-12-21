"""Live ECG: one lead or 12 leads, measurements, rhythm and findings to review."""

from functools import partial

import numpy as np
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QGridLayout,
    QHBoxLayout,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from cardiorecorder.application import messages as m
from cardiorecorder.domain.streams import DiscoveredStream
from cardiorecorder.presentation import texts
from cardiorecorder.presentation.ecg_views import (
    TWELVE_LEAD_GRID,
    FindingsView,
    HrvView,
    MeasurementsView,
    RhythmPlots,
    beat_counts_html,
)
from cardiorecorder.presentation.guides import EcgGuide
from cardiorecorder.presentation.model import AppModel
from cardiorecorder.presentation.plots import TimedBuffer, TracePlot
from cardiorecorder.presentation.widgets import (
    TranslatedWidget,
    card,
    dot,
    fill_combo,
    label,
    number,
    scrolled,
    set_visible_text,
)
from cardiorecorder.processing.ecg.leads import (
    EcgSetup,
    Electrode,
    SingleLead,
    TwelveLeadSetup,
)
from cardiorecorder.processing.ecg.processor import EcgQuality
from cardiorecorder.processing.ecg.rhythm import RhythmIrregularity

TRACE_SECONDS = 10.0
_REQUIRED = (Electrode.LA, Electrode.LL)
_BAD = (EcgQuality.FLAT, EcgQuality.NOISY)
_RANGES_UV = (500.0, 1000.0, 2000.0, 4000.0)


def _range_text(range_uv: float, digits: int) -> str:
    return f"±{number(range_uv / 1000, digits)} mV"


class _WiringEditor(TranslatedWidget):
    """Which channel holds which electrode."""

    def __init__(self) -> None:
        super().__init__()
        self._labels: tuple[str, ...] = ()
        self.setup: EcgSetup = SingleLead(0)
        self.plus, self.minus = QComboBox(), QComboBox()
        self.plus.currentIndexChanged.connect(self._on_single)
        self.minus.currentIndexChanged.connect(self._on_single)
        self._plus_label, self._minus_label = label(), label()
        self.text(self._plus_label.setText, lambda: self.tr("Lead +"))
        self._minus_label.setText("−")
        single = QWidget()
        row = QHBoxLayout(single)
        row.setContentsMargins(0, 0, 0, 0)
        for w in (self._plus_label, self.plus, self._minus_label, self.minus):
            row.addWidget(w)
        row.addStretch(1)

        twelve = QWidget()
        grid = QGridLayout(twelve)
        grid.setContentsMargins(0, 0, 0, 0)
        self.electrodes: dict[Electrode, QComboBox] = {}
        for i, e in enumerate(Electrode):
            combo = self.electrodes[e] = QComboBox()
            combo.currentIndexChanged.connect(lambda _, e=e: self._on_electrode(e))
            name = label(title=True)
            name.setText(e.value)
            grid.addWidget(name, i // 4, 2 * (i % 4))
            grid.addWidget(combo, i // 4, 2 * (i % 4) + 1)
        self.detection = QComboBox()
        self.detection.currentIndexChanged.connect(self._on_detection)
        detection_label = label()
        self.text(detection_label.setText, lambda: self.tr("Beats detected in"))
        grid.addWidget(detection_label, 0, 8)
        grid.addWidget(self.detection, 0, 9)
        grid.setColumnStretch(10, 1)

        self._pages = QStackedWidget()
        self._pages.addWidget(single)
        self._pages.addWidget(twelve)
        self._hint = label(note=True)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.addWidget(self._pages)
        box.addWidget(self._hint)

    def edit(self, setup: EcgSetup, labels: tuple[str, ...]) -> None:
        self.setup, self._labels = setup, labels
        self.refresh()

    def refresh(self) -> None:
        channels = list(enumerate(self._labels))
        items: list[tuple[str, object]] = [(name, i) for i, name in channels]
        s = self.setup
        if isinstance(s, SingleLead):
            self._pages.setCurrentIndex(0)
            fill_combo(self.plus, items, s.plus)
            others = [(n, i) for n, i in items if i != s.plus]
            reference = (self.tr("reference electrode"), None)
            fill_combo(self.minus, [reference, *others], s.minus)
            self._hint.setText(
                self.tr(
                    "Gel electrodes: + below the left collarbone or on the left lower ribs, − "
                    "below the right collarbone (Lead I/II). Put the headset’s reference and bias "
                    "electrodes on the body too, e.g. on the right lower ribs. The patient sits "
                    "still and relaxed."
                )
            )
            return
        self._pages.setCurrentIndex(1)
        unused = (self.tr("not used"), None)
        for e, combo in self.electrodes.items():
            choices = items if e in _REQUIRED else [unused, *items]
            fill_combo(combo, choices, s.channel.get(e))
        fill_combo(self.detection, [(x.value, x) for x in s.standard_leads], s.detection)
        self._hint.setText(
            self.tr(
                "Headset REF electrode on the right arm (RA), bias on the right leg (RL). "
                "Channels: LA left arm, LL left leg; V1 4th intercostal space right of the "
                "sternum, V2 the same left of the sternum, V4 5th space on the mid-clavicular "
                "line, V3 between V2 and V4, V5 anterior and V6 mid-axillary line at the level of "
                "V4. Limb electrodes on the wrists and ankles, or on the torso close to the limbs "
                "(Mason–Likar; changes the limb leads a little)."
            )
        )

    def _on_single(self) -> None:
        plus, minus = self.plus.currentData(), self.minus.currentData()
        if plus is not None:
            self.setup = SingleLead(plus, None if minus == plus else minus)
            self.refresh()

    def _on_electrode(self, e: Electrode) -> None:
        if not isinstance(self.setup, TwelveLeadSetup):
            return
        channel = self.electrodes[e].currentData()
        # A channel can only hold one electrode: take it away from the other one.
        wiring = {k: c for k, c in self.setup.channel.items() if c != channel and k is not e}
        if channel is not None:
            wiring[e] = channel
        if all(r in wiring for r in _REQUIRED):
            ordered = {k: wiring[k] for k in Electrode if k in wiring}
            self.setup = TwelveLeadSetup(ordered, self.setup.detection)
            if self.setup.detection not in self.setup.standard_leads:
                self.setup = TwelveLeadSetup(ordered)
        self.refresh()

    def _on_detection(self) -> None:
        if isinstance(self.setup, TwelveLeadSetup) and self.detection.currentData() is not None:
            self.setup = TwelveLeadSetup(self.setup.channel, self.detection.currentData())


class _LeadsView(TranslatedWidget):
    """One lead large with its RR intervals, or the 12-lead grid with a rhythm strip."""

    def __init__(self) -> None:
        super().__init__()
        self._status = m.EcgStatus()
        self.single = TracePlot(8.0, 160)
        self._rr = RhythmPlots()
        self._rr_title = label(title=True)
        self.text(self._rr_title.setText, lambda: self.tr("RR intervals over time"))
        single = QWidget()
        box = QVBoxLayout(single)
        box.setContentsMargins(0, 0, 0, 0)
        box.addWidget(self.single, 3)
        box.addWidget(self._rr_title)
        box.addWidget(self._rr.tachogram, 2)

        self._ranges = QButtonGroup(self)
        scale = QHBoxLayout()
        scale_label, note = label(), label(note=True)
        self.text(scale_label.setText, lambda: self.tr("Scale"))
        self.text(
            note.setText,
            lambda: self.tr("Grid: 0.2 s × 0.5 mV, same scale for all leads."),
        )
        scale.addWidget(scale_label)
        for i, r in enumerate(_RANGES_UV):
            button = QPushButton()
            button.setCheckable(True)
            button.setChecked(r == 1000.0)
            digits = 1 if r < 1000 else 0
            self.text(button.setText, partial(_range_text, r, digits))
            self._ranges.addButton(button, i)
            scale.addWidget(button)
        scale.addWidget(note, 1)
        self.leads = {lead: TracePlot(2.5) for row in TWELVE_LEAD_GRID for lead in row}
        self.strip = TracePlot(TRACE_SECONDS)
        twelve = QWidget()
        box = QVBoxLayout(twelve)
        box.setContentsMargins(0, 0, 0, 0)
        box.addLayout(scale)
        grid = QGridLayout()
        grid.setSpacing(4)
        for r, row in enumerate(TWELVE_LEAD_GRID):
            for c, lead in enumerate(row):
                grid.addWidget(self.leads[lead], r, c)
        grid.addWidget(self.strip, 3, 0, 1, 4)
        box.addLayout(grid, 1)

        self._pages = QStackedWidget()
        self._pages.addWidget(single)
        self._pages.addWidget(twelve)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self._pages)

    def show_status(self, s: m.EcgStatus) -> None:
        self._status = s
        self._pages.setCurrentIndex(0 if s.standard_leads is None else 1)
        if s.standard_leads is None:
            self._rr.set_placeholder(self.tr("Waiting for data…"))
            self._rr.show_beats(s.beat_times, s.beat_rr, s.start_time)
            self.single.caption = s.lead_names[0] if s.lead_names else ""
            return
        for lead, plot in self.leads.items():
            present = lead in s.standard_leads
            quality = None
            if present and s.lead_quality:
                quality = s.lead_quality[s.standard_leads.index(lead)]
            plot.caption = lead.value if present else f"{lead.value}: –"
            plot.warn = quality in _BAD
        name = s.lead_names[s.detection_lead] if s.lead_names else ""
        self.strip.caption = self.tr("Rhythm strip: {lead}").format(lead=name)

    def show_traces(self, b: TimedBuffer) -> None:
        s = self._status
        recent = s.beat_times[-40:]
        if s.standard_leads is None:
            if b.data.shape[1]:
                self.single.show_data(b.times, b.data[:, 0], recent)
            return
        scale = _RANGES_UV[self._ranges.checkedId()]
        none = np.zeros(0)
        for lead, plot in self.leads.items():
            plot.range_uv = scale
            if lead in s.standard_leads:
                plot.show_data(b.times, b.data[:, s.standard_leads.index(lead)], none)
            else:
                plot.show_data(none, np.zeros(0, np.float32), none)
        self.strip.range_uv = scale
        self.strip.show_data(b.times, b.data[:, s.detection_lead], recent)


class EcgTab(TranslatedWidget):
    def __init__(self, model: AppModel) -> None:
        super().__init__()
        self._model = model
        self._buffer: TimedBuffer | None = None
        self._edited: DiscoveredStream | None = None
        self._was_running = False
        self.device = QComboBox()
        self.device.currentIndexChanged.connect(self.refresh)
        self.wiring = _WiringEditor()
        self._none, self._error = label(), label()
        self._build()
        model.streams_changed.connect(self.refresh)
        model.ecg_changed.connect(self._on_status)
        model.ecg_trace.connect(self._on_trace)
        self.refresh()

    def _build(self) -> None:
        device_label = label()
        self.text(device_label.setText, lambda: self.tr("ECG device"))
        self._modes = QButtonGroup(self)
        self.one, self.twelve = QPushButton(), QPushButton()
        self.text(self.one.setText, lambda: self.tr("One lead"))
        self.text(self.twelve.setText, lambda: self.tr("12 leads"))
        guide = QPushButton()
        self.text(guide.setText, lambda: self.tr("Electrode placement…"))
        guide.clicked.connect(lambda: EcgGuide(self.twelve.isChecked(), self).exec())
        self.start, self.stop = QPushButton(), QPushButton()
        self.start.setObjectName("primary")
        self.text(self.start.setText, lambda: self.tr("Start"))
        self.text(self.stop.setText, lambda: self.tr("Stop"))
        self.start.clicked.connect(self._on_start)
        self.stop.clicked.connect(lambda: self._model.send(m.StopEcg()))
        row = QHBoxLayout()
        row.addWidget(device_label)
        row.addWidget(self.device)
        for i, button in enumerate((self.one, self.twelve)):
            button.setCheckable(True)
            self._modes.addButton(button, i)
            row.addWidget(button)
        self._modes.idClicked.connect(self._on_mode)
        row.addWidget(guide)
        row.addStretch(1)
        row.addWidget(self.start)
        row.addWidget(self.stop)

        box = QVBoxLayout(self)
        setup = card(row, self.wiring)
        setup.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        box.addWidget(setup)
        box.addWidget(self._none)
        box.addWidget(self._error)
        box.addWidget(self._build_results(), 1)
        box.addStretch(0)

    def _build_results(self) -> QWidget:
        self.views = QButtonGroup(self)
        self._pages = QStackedWidget()
        view_row = QHBoxLayout()
        for i in range(4):
            button = QPushButton()
            button.setCheckable(True)
            button.setChecked(i == 0)
            self.views.addButton(button, i)
            view_row.addWidget(button)
        view_row.addStretch(1)
        self.views.idClicked.connect(self._on_view)
        self._leads = _LeadsView()
        self._measurements = MeasurementsView()
        self._findings, self._active = FindingsView(), FindingsView()
        for w in (self._leads, scrolled(self._measurements)):
            self._pages.addWidget(w)
        self._pages.addWidget(scrolled(self._build_rhythm()))
        self._pages.addWidget(scrolled(self._findings))
        left = QVBoxLayout()
        left.addLayout(view_row)
        left.addWidget(card(self._pages, stretch=0), 1)

        rate_title, now_title = label(title=True), label(title=True)
        self.text(rate_title.setText, lambda: self.tr("Heart rate (beats/min)"))
        self.text(now_title.setText, lambda: self.tr("Findings to review now"))
        self.heart_rate, self._quality, self._counts = label(big=True), label(), label()
        side = QVBoxLayout()
        side.addWidget(card(rate_title, self.heart_rate, self._quality, self._counts))
        side.addWidget(card(now_title, scrolled(self._active), stretch=1), 1)
        self._results = QWidget()
        results = QHBoxLayout(self._results)
        results.setContentsMargins(0, 0, 0, 0)
        results.addLayout(left, 5)
        results.addLayout(side, 2)
        return self._results

    def _build_rhythm(self) -> QWidget:
        self._rhythm, self._hrv = RhythmPlots(), HrvView()
        titles = [label(title=True) for _ in range(3)]
        self.text(titles[0].setText, lambda: self.tr("RR intervals over time"))
        self.text(titles[1].setText, lambda: self.tr("Heart rate variability"))
        self.text(titles[2].setText, lambda: self.tr("Poincaré plot (RRₙ vs RRₙ₊₁)"))
        self._irregularity = label(note=True)
        page = QWidget()
        grid = QGridLayout(page)
        grid.addWidget(titles[0], 0, 0, 1, 2)
        grid.addWidget(self._rhythm.tachogram, 1, 0, 1, 2)
        grid.addWidget(titles[1], 2, 0)
        grid.addWidget(titles[2], 2, 1)
        grid.addWidget(self._hrv, 3, 0)
        grid.addWidget(self._rhythm.poincare, 3, 1)
        grid.addWidget(self._irregularity, 4, 0, 1, 2)
        return page

    # ------------------------------------------------------------- actions
    @property
    def _stream(self) -> DiscoveredStream | None:
        data = self.device.currentData()
        return data if isinstance(data, DiscoveredStream) else None

    def _on_mode(self, index: int) -> None:
        if (stream := self._stream) is not None:
            setup = self._model.settings.ecg_setup(stream, twelve_lead=index == 1)
            self.wiring.edit(setup, stream.labels)
            self._show_mode()

    def _show_mode(self) -> None:
        twelve = isinstance(self.wiring.setup, TwelveLeadSetup)
        (self.twelve if twelve else self.one).setChecked(True)

    def _on_start(self) -> None:
        stream = self._stream
        if stream is None:
            return
        setup = self.wiring.setup
        self._model.change_settings(lambda s: s.with_ecg(stream, setup))
        self._model.send(m.StartEcg(self._model.settings.use(stream)))

    def _on_view(self, index: int) -> None:
        self._pages.setCurrentIndex(index)
        self._show_results()

    # ------------------------------------------------------------- display
    def refresh(self) -> None:
        devices = self._model.streams
        chosen = self._model.updated(self._stream) or (devices[0] if devices else None)
        fill_combo(self.device, [(s.name, s) for s in devices], chosen)
        stream = self._stream
        if stream is not None and stream != self._edited:
            self.wiring.edit(self._model.settings.ecg_setup(stream), stream.labels)
            self._show_mode()
        self._edited = stream
        text = self.tr("No headset found: switch it on and search in Devices.")
        set_visible_text(self._none, "" if devices else text)
        self._show_all()

    def _on_trace(self, trace: m.EcgTrace) -> None:
        if self._buffer is not None and self._buffer.data.shape[1] == trace.leads.shape[1]:
            self._buffer.append(trace.times, trace.leads)
            if self.isVisible() and self._pages.currentIndex() == 0:
                self._leads.show_traces(self._buffer)

    def _on_status(self) -> None:
        s = self._model.ecg
        if s.running and not self._was_running and s.stream is not None:
            fs = s.stream.nominal_srate
            self._buffer = TimedBuffer(len(s.lead_names), fs, TRACE_SECONDS)
        self._was_running = s.running
        self._show_all()

    def _show_all(self) -> None:
        s = self._model.ecg
        stream = self._stream
        self.start.setVisible(not s.running)
        self.start.setEnabled(stream is not None)
        self.stop.setVisible(s.running)
        self.device.setEnabled(not s.running)
        self.wiring.setVisible(not s.running and stream is not None)
        for button in (self.one, self.twelve):
            button.setVisible(stream is not None)
            button.setEnabled(not s.running)
        if stream is not None and stream.channel_count < 2:
            self.twelve.setEnabled(False)
        problem = texts.link(s.link, s.error) if s.stream is not None else ""
        set_visible_text(self._error, problem if s.running or s.error else "")
        self._results.setVisible(self._buffer is not None)
        if self._buffer is not None:
            self._show_results()

    def _show_results(self) -> None:
        s = self._model.ecg
        names = (
            self.tr("Leads"),
            self.tr("Measurements"),
            self.tr("Rhythm and HRV"),
            self.tr("Findings ({n})").format(n=len(s.findings)),
        )
        for i, name in enumerate(names):
            self.views.button(i).setText(name)
        self.heart_rate.setText(number(s.heart_rate))
        text, color = texts.ecg_quality(s.quality)
        self._quality.setText(dot(color) + text)
        self._counts.setText(beat_counts_html(self.tr("Beats"), s.class_counts))
        self._active.show_findings(s.active_findings, s.start_time, s.limits)
        self._leads.show_status(s)
        page = self._pages.currentIndex()
        if page == 0 and self._buffer is not None:
            self._leads.show_traces(self._buffer)
        elif page == 1:
            self._measurements.show_measurements(s.measurements, s.standard_leads, s.limits)
        elif page == 2:
            self._rhythm.set_placeholder(self.tr("Waiting for data…"))
            self._rhythm.show_beats(s.beat_times, s.beat_rr, s.start_time)
            self._hrv.show_hrv(
                [(self.tr("Last minute"), s.hrv_recent), (self.tr("Since start"), s.hrv_all)]
            )
            self._irregularity.setText(self._irregularity_text(s.irregularity))
        elif page == 3:
            self._findings.show_findings(s.findings[::-1], s.start_time, s.limits)

    def _irregularity_text(self, r: RhythmIrregularity | None) -> str:
        if r is None:
            return ""
        return self.tr(
            "RR irregularity (last {n}): nRMSSD {rmssd} · entropy {entropy} · turning points "
            "{points} (random: {low}–{high})"
        ).format(
            n=r.intervals,
            rmssd=number(r.n_rmssd, 2),
            entropy=number(r.entropy, 2),
            points=r.turning_points,
            low=number(r.tp_low),
            high=number(r.tp_high),
        )
