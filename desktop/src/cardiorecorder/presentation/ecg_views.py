"""ECG tables and plots shared by the live screen and the recordings."""

from collections.abc import Mapping, Sequence
from html import escape

import numpy as np
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QGridLayout, QLabel, QVBoxLayout

from cardiorecorder.presentation import texts
from cardiorecorder.presentation.plots import BeatPlot, Values, XYPlot
from cardiorecorder.presentation.theme import colors
from cardiorecorder.presentation.widgets import (
    TranslatedWidget,
    clock,
    dot,
    label,
    number,
    set_visible_text,
    table_html,
)
from cardiorecorder.processing.ecg.findings import EcgLimits, Finding, Severity
from cardiorecorder.processing.ecg.hrv import HrvSummary, normal_intervals
from cardiorecorder.processing.ecg.leads import Lead
from cardiorecorder.processing.ecg.measurements import EcgMeasurements
from cardiorecorder.processing.ecg.processor import BeatClass

TWELVE_LEAD_GRID = (
    (Lead.I, Lead.AVR, Lead.V1, Lead.V4),
    (Lead.II, Lead.AVL, Lead.V2, Lead.V5),
    (Lead.III, Lead.AVF, Lead.V3, Lead.V6),
)


class FindingsView(TranslatedWidget):
    """Findings with severity, text, count and time. `opened` gives the start of a clicked one."""

    opened = Signal(float)

    def __init__(self, clickable: bool = False, with_note: bool = True) -> None:
        super().__init__()
        self._clickable = clickable
        self._findings: Sequence[Finding] = ()
        self._t0 = 0.0
        self._limits = EcgLimits()
        self._list = label()
        self._list.linkActivated.connect(lambda href: self.opened.emit(float(href)))
        note = label(note=True)
        self.text(
            note.setText,
            lambda: self.tr(
                "Automatic measurements outside the set limits, for a qualified person to "
                "review. Not a diagnosis; no alarms. Limits are placeholders to be agreed with "
                "the clinic."
            ),
        )
        note.setVisible(with_note)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.addWidget(self._list)
        box.addWidget(note)
        box.addStretch(1)
        self.refresh()

    def show_findings(self, findings: Sequence[Finding], t0: float, limits: EcgLimits) -> None:
        self._findings, self._t0, self._limits = findings, t0, limits
        self.refresh()

    def refresh(self) -> None:
        if not self._findings:
            self._list.setText(self.tr("Nothing outside the limits so far."))
            return
        self._list.setText("".join(self._html(f) for f in self._findings))

    def _html(self, f: Finding) -> str:
        c = colors()
        review = f.severity is Severity.REVIEW
        severity = self.tr("Review") if review else self.tr("Note")
        text = escape(texts.finding(f, self._limits))
        if f.kind.is_event and f.count > 1:
            text += f" · ×{f.count}"
        when = clock(f.start - self._t0)
        if f.end - f.start >= 1:
            when += f"–{clock(f.end - self._t0)}"
        if self._clickable:
            when = f'<a href="{f.start!r}">{when}</a>'
        if f.active:
            when += " · " + self.tr("ongoing")
        mark = dot(c.warning if review else c.neutral)
        return (
            f'<p style="margin:0 0 6px 0">{mark}<b>{severity}</b> · {text}<br>'
            f'<span style="color:{c.muted}">{when}</span></p>'
        )


class MeasurementsView(TranslatedWidget):
    """Intervals, axes and ST levels of a median beat, with its curves."""

    def __init__(self) -> None:
        super().__init__()
        self._m: EcgMeasurements | None = None
        self._standard: Sequence[Lead] | None = None
        self._limits = EcgLimits()
        self._table, self._irregular = label(), label()
        self._st, self._note = label(), label(note=True)
        self._median_title = label(title=True)
        self._plots: list[BeatPlot] = []
        self._plot_grid = QGridLayout()
        self._plot_grid.setSpacing(2)
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        left = QVBoxLayout()
        left.addWidget(self._table)
        left.addWidget(self._irregular)
        left.addStretch(1)
        right = QVBoxLayout()
        right.addWidget(self._median_title)
        right.addLayout(self._plot_grid, 1)
        grid.addLayout(left, 0, 0)
        grid.addLayout(right, 0, 1)
        grid.addWidget(self._st, 1, 0, 1, 2)
        grid.addWidget(self._note, 2, 0, 1, 2)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 2)
        self.refresh()

    def show_measurements(
        self, m: EcgMeasurements | None, standard: Sequence[Lead] | None, limits: EcgLimits
    ) -> None:
        self._m, self._standard, self._limits = m, standard, limits
        self.refresh()

    def refresh(self) -> None:
        m = self._m
        for w in (self._median_title, self._st, self._note):
            w.setVisible(m is not None)
        if m is None:
            self._irregular.hide()
            self._table.setText(
                self.tr("Measurements appear after 10 s with at least 4 usual beats.")
            )
            self._show_beats([], [])
            return
        self._table.setText(self._table_html(m))
        irregular = self.tr(
            "Irregular RR in these 10 s: PR, QT and ST are not measured from the median beat."
        )
        warning = f'<span style="color:{colors().warning}">{escape(irregular)}</span>'
        set_visible_text(self._irregular, "" if m.regular else warning)
        self._st.setText(self._st_html(m))
        self._note.setText(
            self.tr(
                "Computer measurements from the median beat (usual beats: {n}, last 10 s), "
                "updated every 10 s. To be checked by a qualified reader. In one lead, QRS and "
                "QT are often shorter than in 12 leads."
            ).format(n=m.beats_used)
        )
        self._show_median(m)

    def _table_html(self, m: EcgMeasurements) -> str:
        lim = self._limits

        def outside(v: float | None, low: float, high: float) -> bool:
            return v is not None and not low <= v <= high

        rate_warn = outside(m.heart_rate, lim.bradycardia_bpm, lim.tachycardia_bpm)
        pr_warn = outside(m.pr_ms, lim.pr_short_ms, lim.pr_long_ms)
        qtc_warn = outside(m.qtc_bazett_ms, lim.qtc_short_ms, lim.qtc_long_ms)
        p_wave = self.tr("found") if m.p_wave else self.tr("not found")
        rows: list[tuple[str, tuple[str, bool]]] = [
            (self.tr("Mean HR (bpm)"), (number(m.heart_rate), rate_warn)),
            (self.tr("RR (ms)"), (number(m.rr_ms), False)),
            (self.tr("P wave"), (p_wave, not m.p_wave)),
            (self.tr("P duration (ms)"), (number(m.p_duration_ms), False)),
            (self.tr("PR (ms)"), (number(m.pr_ms), pr_warn)),
            (self.tr("QRS (ms)"), (number(m.qrs_ms), m.qrs_ms >= lim.qrs_wide_ms)),
            (self.tr("QT (ms)"), (number(m.qt_ms), False)),
            (self.tr("QTc Bazett (ms)"), (number(m.qtc_bazett_ms), qtc_warn)),
            (self.tr("QTc Fridericia (ms)"), (number(m.qtc_fridericia_ms), False)),
        ]
        if m.qrs_axis is not None:
            axes = " / ".join(number(a) for a in (m.p_axis, m.qrs_axis, m.t_axis))
            warn = outside(m.qrs_axis, lim.axis_left_deg, lim.axis_right_deg)
            rows.append((self.tr("Axis P / QRS / T (°)"), (axes, warn)))
        if m.sokolow_lyon is not None:
            value = (number(m.sokolow_lyon / 1000, 1), m.sokolow_lyon >= lim.sokolow_lyon_uv)
            rows.append((self.tr("Sokolow–Lyon (mV)"), value))
        title = self.tr("Intervals")
        return f"<b>{title}</b>" + table_html(rows)

    def _st_html(self, m: EcgMeasurements) -> str:
        lim = self._limits

        def beyond(i: int, v: float) -> bool:
            lead = self._standard[i] if self._standard else None
            if lead is Lead.AVR:
                return False
            high = lead in (Lead.V2, Lead.V3)
            up = lim.st_elevation_v2v3_uv if high else lim.st_elevation_uv
            return v >= up or v <= -lim.st_depression_uv

        def mv(v: float) -> str:
            return number(0.0 if abs(v) < 5 else v / 1000, 2)

        j = [(mv(x.st_j), beyond(i, x.st_j)) for i, x in enumerate(m.leads)]
        j60 = [(mv(x.st_60), False) for x in m.leads]
        title = self.tr("ST level (mV) at J and J+60 ms")
        header = ["", *(x.lead for x in m.leads)]
        return f"<b>{title}</b>" + table_html([("J", *j), ("J+60", *j60)], header)

    def _show_median(self, m: EcgMeasurements) -> None:
        if m.median.size == 0:
            self._show_beats([], [])
            return
        range_uv = max(500.0, 1.1 * float(np.abs(m.median).max()))
        self._median_title.setText(
            self.tr("Median beat (P onset, QRS onset, J point, T end)")
            + f" · ±{number(range_uv / 1000, 1)} mV"
        )
        standard = list(self._standard or ())
        if len(standard) == 12:
            cells = [
                (standard.index(lead), r, c)
                for r, row in enumerate(TWELVE_LEAD_GRID)
                for c, lead in enumerate(row)
            ]
        else:
            cells = [(i, i // 4, i % 4) for i in range(len(m.leads))]
        points = [i for i in (m.p_onset, m.qrs_onset, m.qrs_end, m.t_end) if i is not None]
        self._show_beats([m.leads[i].lead for i, _, _ in cells], [(r, c) for _, r, c in cells])
        for plot, (i, _, _) in zip(self._plots, cells, strict=True):
            plot.show_beat(m.leads[i].lead, m.median[i], m.fs, range_uv, points)

    def _show_beats(self, names: Sequence[str], places: Sequence[tuple[int, int]]) -> None:
        if len(names) == len(self._plots):
            return
        for plot in self._plots:
            self._plot_grid.removeWidget(plot)
            plot.deleteLater()
        self._plots = [BeatPlot(100 if len(names) > 1 else 220) for _ in names]
        for plot, (row, column) in zip(self._plots, places, strict=True):
            self._plot_grid.addWidget(plot, row, column)


class HrvView(TranslatedWidget):
    """HRV numbers in columns, one per time window."""

    def __init__(self) -> None:
        super().__init__()
        self._columns: Sequence[tuple[str, HrvSummary | None]] = ()
        self._table = label()
        note = label(note=True)
        self.text(
            note.setText,
            lambda: self.tr(
                "Intervals with missed or extra beats are left out. Below 2 minutes the values "
                "are only approximate."
            ),
        )
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.addWidget(self._table)
        box.addWidget(note)
        box.addStretch(1)

    def show_hrv(self, columns: Sequence[tuple[str, HrvSummary | None]]) -> None:
        self._columns = columns
        self.refresh()

    def refresh(self) -> None:
        values = [h for _, h in self._columns]

        def row(name: str, attribute: str, digits: int = 0) -> list[str]:
            return [name, *(number(getattr(h, attribute, None), digits) for h in values)]

        counts = ["–" if h is None else f"{h.nn_count}/{h.intervals}" for h in values]
        rows = [
            row(self.tr("Mean HR (bpm)"), "mean_hr"),
            row(self.tr("SDNN (ms)"), "sdnn"),
            row(self.tr("RMSSD (ms)"), "rmssd"),
            row(self.tr("pNN50 (%)"), "pnn50", 1),
            row(self.tr("SD1 (ms)"), "sd1"),
            row(self.tr("SD2 (ms)"), "sd2"),
            [self.tr("Normal / all intervals"), *counts],
        ]
        self._table.setText(table_html(rows, ["", *(name for name, _ in self._columns)]))


class RhythmPlots:
    """RR tachogram and Poincaré plot of the normal intervals."""

    def __init__(self, tachogram_height: int = 160, poincare_height: int = 260) -> None:
        self.tachogram = XYPlot(tachogram_height)
        self.poincare = XYPlot(poincare_height, dots=True, over_time=False)
        self.poincare.square = True

    def show_beats(self, times: Values, rr: Values, t0: float) -> None:
        """`rr` in s, NaN when unknown."""
        known = np.isfinite(rr)
        times, rr = times[known], rr[known]
        ok = np.array(normal_intervals(rr.tolist()), dtype=np.bool_)
        ms = np.where(ok, rr * 1000, np.nan) if len(rr) else rr
        self.tachogram.show_data(times - t0, ms, " ms")
        self.poincare.show_data(ms[:-1], ms[1:], " ms")

    def set_placeholder(self, text: str) -> None:
        self.tachogram.placeholder = self.poincare.placeholder = text


def beat_counts_html(title: str, counts: Mapping[BeatClass, int]) -> str:
    rows = [(texts.beat_class(b), str(counts.get(b, 0))) for b in BeatClass]
    return f"<b>{escape(title)}</b>" + table_html(rows)


def selectable(w: QLabel) -> QLabel:
    w.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return w
