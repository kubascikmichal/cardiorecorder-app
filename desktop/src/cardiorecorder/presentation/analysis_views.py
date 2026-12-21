"""Results of the offline analysis of one recorded stream."""

from html import escape

import numpy as np
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QSlider, QVBoxLayout, QWidget

from cardiorecorder.presentation.ecg_views import (
    FindingsView,
    HrvView,
    MeasurementsView,
    RhythmPlots,
    beat_counts_html,
)
from cardiorecorder.presentation.plots import XYPlot
from cardiorecorder.presentation.widgets import clock, label, number
from cardiorecorder.processing.ecg.findings import EcgLimits
from cardiorecorder.processing.ecg.leads import TwelveLeadSetup
from cardiorecorder.processing.offline import (
    SEGMENT_SECONDS,
    EcgAnalysis,
)

MAX_LINKS = 60


class _AnalysisView(QWidget):
    """Built once per result; the recordings screen builds a new one when the language changes."""

    go_to = Signal(float)
    """Recording clock time to show in the signal view."""

    def __init__(self) -> None:
        super().__init__()
        self._box = QVBoxLayout(self)
        self._box.setSpacing(8)

    def _line(self, text: str, *, title: bool = False) -> None:
        w = label(title=title)
        w.setText(text)
        w.linkActivated.connect(lambda href: self.go_to.emit(float(href)))
        self._box.addWidget(w)


class EcgAnalysisView(_AnalysisView):
    def __init__(self, a: EcgAnalysis, t0: float) -> None:
        super().__init__()
        self._a, self._t0 = a, t0
        self._limits = EcgLimits()
        ok = number(a.quality_ok_pct)
        if isinstance(a.setup, TwelveLeadSetup):
            text = self.tr("12 leads · beats: {n} · good signal {ok} % of the time")
        else:
            text = self.tr("Lead {lead} · beats: {n} · good signal {ok} % of the time")
        self._line(escape(text.format(lead=a.lead_label, n=len(a.beats), ok=ok)), title=True)
        self._line(self.tr("Findings to review"), title=True)
        findings = FindingsView(clickable=True)
        findings.show_findings(a.findings, t0, self._limits)
        findings.opened.connect(self.go_to)
        self._box.addWidget(findings)
        self._line(beat_counts_html(self.tr("Beats"), a.class_counts))
        if a.measurements:
            self._add_measurements()
        self._add_rhythm()

    def _add_measurements(self) -> None:
        a = self._a
        self._when = label(title=True)
        self._slider = QSlider(Qt.Orientation.Horizontal)
        self._slider.setRange(0, len(a.measurements) - 1)
        self._slider.setPageStep(1)
        self._slider.valueChanged.connect(self._show_measurement)
        row = QHBoxLayout()
        row.addWidget(self._when)
        for text, step in (("◀", -1), ("▶", 1)):
            button = QPushButton(text)
            button.clicked.connect(
                lambda _, step=step: self._slider.setValue(self._slider.value() + step)
            )
            row.addWidget(button)
        row.addWidget(self._slider, 1)
        self._box.addLayout(row)
        self._measurements = MeasurementsView()
        self._box.addWidget(self._measurements)
        self._slider.setValue(len(a.measurements) - 1)
        self._show_measurement(self._slider.value())
        self._line(self.tr("PR, QRS and QTc over time (ms)"), title=True)
        times = np.array([x.time - self._t0 for x in a.measurements])
        for name, attribute in (
            (self.tr("PR (ms)"), "pr_ms"),
            (self.tr("QRS (ms)"), "qrs_ms"),
            (self.tr("QTc Bazett (ms)"), "qtc_bazett_ms"),
        ):
            values = np.array([getattr(x, attribute) for x in a.measurements], dtype=np.float64)
            self._line(name)
            plot = XYPlot(100)
            plot.placeholder = self.tr("Not enough values")
            plot.show_data(times, values, " ms")
            self._box.addWidget(plot)

    def _show_measurement(self, index: int) -> None:
        a = self._a
        m = a.measurements[index]
        self._when.setText(self.tr("Median beat at {time}").format(time=clock(m.time - self._t0)))
        self._measurements.show_measurements(m, a.setup.standard_leads, self._limits)

    def _add_rhythm(self) -> None:
        a = self._a
        self._line(self.tr("Heart rate variability"), title=True)
        columns = [(self.tr("Whole recording"), a.hrv)]
        if len(a.segments) > 1:
            minutes = int(SEGMENT_SECONDS / 60)
            columns += [
                (f"{i * minutes}–{(i + 1) * minutes} min", h) for i, (_, h) in enumerate(a.segments)
            ]
        hrv = HrvView()
        hrv.show_hrv(columns[:7])
        self._box.addWidget(hrv)
        self._line(self.tr("Heart rate over time"), title=True)
        rate = XYPlot(170)
        rate.placeholder = self.tr("Not enough values")
        rate.show_data(a.hr_times - self._t0, a.hr, " /min")
        self._box.addWidget(rate)
        self._line(self.tr("Poincaré plot (RRₙ vs RRₙ₊₁)"), title=True)
        plots = RhythmPlots()
        plots.set_placeholder(self.tr("Not enough values"))
        rr = np.array([b.rr for b in a.beats], dtype=np.float64)
        plots.show_beats(np.array([b.time for b in a.beats]), rr, self._t0)
        plots.tachogram.deleteLater()
        self._box.addWidget(plots.poincare)
