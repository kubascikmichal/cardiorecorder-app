"""ECG pipeline, the same for live data and recordings.

- leads from the channels (one lead, or 12 leads from 8 electrodes);
- per lead a monitoring filter (50 Hz notch + 0.5-40 Hz) for display and beat detection, and a
  measurement filter (notch + 0.05-40 Hz, so the ST segment is kept) for the beat shapes;
- R peaks on the detection lead -> heart rate, HRV; signal quality per lead;
- every beat is compared with the session's usual beat;
- every 10 s a median beat of the usual beats is measured;
- findings: values outside the limits and rhythm patterns, for a qualified person to review.

Informative only: findings describe measurements, they are not diagnoses.
"""

import math
from collections import Counter, deque
from collections.abc import Sequence
from dataclasses import dataclass, replace
from enum import Enum
from itertools import pairwise

import numpy as np
from numpy.typing import NDArray

from cardiorecorder.domain.streams import SampleChunk
from cardiorecorder.processing.ecg.findings import EcgLimits, FindingKind, FindingTracker, Severity
from cardiorecorder.processing.ecg.hrv import HrvSummary, hrv_summary, normal_intervals
from cardiorecorder.processing.ecg.leads import EcgSetup, Lead, SingleLead
from cardiorecorder.processing.ecg.measurements import (
    POST_S,
    PRE_S,
    BeatWindow,
    EcgMeasurements,
    measure,
    qrs_bounds,
)
from cardiorecorder.processing.ecg.rhythm import RhythmIrregularity, irregularity
from cardiorecorder.processing.ecg.rpeaks import Beat, RPeakDetector
from cardiorecorder.processing.filters import (
    FilterBank,
    Floats,
    band_pass,
    high_pass,
    low_pass,
    mains_notch,
    round_half_up,
)

FLAT_SD_UV = 5.0
"""Standard deviation below this over 2 s: no ECG (R waves are about 0.5-2 mV)."""
NOISY_PTP_UV = 10_000.0
"""Peak-to-peak above this over 2 s: saturation or movement artefact."""
MEASURE_S = 10.0
RHYTHM_S = 5.0
MIN_MEASURE_BEATS = 4
LEARN_BEATS = 8
MIN_CORRELATION = 0.80
WIDER_MS = 30.0
PREMATURE_FRACTION = 0.80
MAX_RR_CV = 0.12
"""NN variation above which a 10 s window is too irregular for PR, QT and ST."""
MIN_NORMAL_FRACTION = 0.75
"""... and at least this share of the narrow beats must be usual ones (not premature)."""
_RING_S = 4.0
_REGIONS = (
    {Lead.II, Lead.III, Lead.AVF},
    {Lead.I, Lead.AVL, Lead.V5, Lead.V6},
    {Lead.V1, Lead.V2, Lead.V3, Lead.V4},
)
"""Neighbouring leads that look at the same region of the heart."""


class EcgQuality(Enum):
    STARTING = "starting"
    """Not enough data yet (first 2 s)."""
    OK = "ok"
    FLAT = "flat"
    """Almost no signal: electrode off or not connected."""
    NOISY = "noisy"
    """Saturated or very noisy: movement, loose electrode."""
    NO_BEATS = "no_beats"
    """Signal present but no heartbeat found for 3 s."""


class BeatClass(Enum):
    """How a beat compares with the usual beat of this session. Descriptive, not a diagnosis."""

    NORMAL = "normal"
    PREMATURE = "premature"
    """Usual shape, early."""
    WIDE = "wide"
    """Different or wider shape."""
    UNCLASSIFIED = "unclassified"
    """Noisy signal."""


_BAD = (EcgQuality.FLAT, EcgQuality.NOISY)


@dataclass(frozen=True, slots=True)
class ClassifiedBeat:
    beat: Beat
    kind: BeatClass
    qrs_ms: float | None
    correlation: float | None


@dataclass(frozen=True, slots=True, eq=False)
class EcgUpdate:
    """Filtered leads `[sample, lead]` of one chunk and the beats confirmed while processing it."""

    times: Floats
    leads: NDArray[np.float32]
    beats: tuple[Beat, ...]


class EcgProcessor:
    def __init__(
        self,
        channels: Sequence[str],
        fs: float,
        setup: EcgSetup | None = None,
        limits: EcgLimits | None = None,
        keep_median_beats: bool = False,
    ) -> None:
        self.setup = setup or SingleLead.default(len(channels))
        self.setup.check(len(channels))
        self.limits = limits or EcgLimits()
        self.lead_names = self.setup.lead_names(channels)
        self._fs = fs
        self._channels = len(channels)
        self._keep_median_beats = keep_median_beats
        self._det = self.setup.detection_lead
        self._standard = self.setup.standard_leads

        n = self.setup.lead_count
        self._monitor = FilterBank(mains_notch(fs) + band_pass(0.5, 40.0, fs), n)
        self._measure = FilterBank([*mains_notch(fs), high_pass(0.05, fs), low_pass(40.0, fs)], n)
        self._offset: Floats | None = None
        self._detector = RPeakDetector(fs)

        self._quality_window = max(2, int(2.0 * fs))
        self._ring = round_half_up(_RING_S * fs)
        self._pre, self._post = round_half_up(PRE_S * fs), round_half_up(POST_S * fs)
        # History: the last seconds of every lead, first row = sample number `_first`.
        self._first = 0
        self._samples = 0  # processed so far
        self._times: Floats = np.zeros(0)
        self._shown: Floats = np.zeros((0, n))
        self._shapes: NDArray[np.float32] = np.zeros((0, n), np.float32)
        self._last_time = math.nan

        self._waiting: deque[Beat] = deque()
        self._windows: deque[tuple[BeatWindow, BeatClass]] = deque(maxlen=40)
        self._last_beat_time = math.nan
        self._bad_since_last_beat = False

        self._qrs_half = round_half_up(0.08 * fs)
        self._template: Floats | None = None  # usual QRS [lead, sample], mean removed
        self._template_width = math.nan
        self._learning: list[tuple[Floats, float | None]] = []
        self._wide_run = 0
        self._next_second = self._next_rhythm = self._next_measure = math.nan

        self.beats: list[Beat] = []
        self.classified: list[ClassifiedBeat] = []
        """About 0.6 s behind `beats`."""
        self.findings = FindingTracker()
        self.measurements: EcgMeasurements | None = None
        self.measurement_history: list[EcgMeasurements] = []
        self.irregularity: RhythmIrregularity | None = None

    # ---------------------------------------------------------------- input

    def process(self, chunk: SampleChunk) -> EcgUpdate:
        if chunk.channel_count != self._channels:
            raise ValueError(f"expected {self._channels} channels, got {chunk.channel_count}")
        if chunk.sample_count == 0:
            return EcgUpdate(chunk.timestamps, np.zeros((0, self._shown.shape[1]), np.float32), ())
        raw = self.setup.derive(chunk.data)
        if self._offset is None:  # electrode DC offsets must not ring in the filters
            self._offset = raw[0].copy()
        x = raw - self._offset
        shown = self._monitor.process(x)
        out = shown.astype(np.float32)
        drop = max(0, len(self._times) - max(self._ring, self._quality_window))
        self._first += drop
        self._times = np.concatenate((self._times[drop:], chunk.timestamps))
        self._shown = np.concatenate((self._shown[drop:], shown))
        shapes = self._measure.process(x).astype(np.float32)
        self._shapes = np.concatenate((self._shapes[drop:], shapes))
        self._detector.load(out[:, self._det].astype(np.float64), chunk.timestamps)

        found = []
        for t in chunk.timestamps.tolist():
            self._samples += 1
            self._last_time = t
            if math.isnan(self._next_second):
                self._next_second = t + 1
                self._next_rhythm = t + RHYTHM_S
                self._next_measure = t + MEASURE_S
            beat = self._detector.step()
            if beat is not None:
                self._on_beat(beat)
                found.append(beat)
            self._cut_ready(t)
            if t >= self._next_second:
                self._every_second(t)
                self._next_second += 1.0
            if t >= self._next_rhythm:
                self._check_rhythm(t)
                self._next_rhythm += RHYTHM_S
            if t >= self._next_measure:
                self._measure_now(t)
                self._next_measure += MEASURE_S
        return EcgUpdate(chunk.timestamps, out, tuple(found))

    def finish(self) -> None:
        """Ends the analysis (recordings): closes open findings."""
        self._cut_ready(self._last_time)
        self.findings.finish()

    # ---------------------------------------------------------------- results

    @property
    def lead_quality(self) -> list[EcgQuality]:
        if self._samples < self._quality_window:
            return [EcgQuality.STARTING] * len(self.lead_names)
        end = self._samples - self._first
        x = self._shown[end - self._quality_window : end]
        sd, ptp = x.std(axis=0), np.ptp(x, axis=0)
        return [
            EcgQuality.FLAT
            if s < FLAT_SD_UV
            else EcgQuality.NOISY
            if p > NOISY_PTP_UV
            else EcgQuality.OK
            for s, p in zip(sd, ptp, strict=True)
        ]

    @property
    def quality(self) -> EcgQuality:
        """Detection-lead quality, plus NO_BEATS."""
        return self._overall(self.lead_quality)

    def _overall(self, leads: Sequence[EcgQuality]) -> EcgQuality:
        silent = not self.beats or self._last_time - self.beats[-1].time > 3.0
        if leads[self._det] is EcgQuality.OK and self._samples > 5 * self._fs and silent:
            return EcgQuality.NO_BEATS
        return leads[self._det]

    @property
    def heart_rate(self) -> float | None:
        """Beats per minute from the median of the last 5 normal RR intervals."""
        if self.quality is not EcgQuality.OK:
            return None
        rr = [b.rr for b in self.beats[-8:] if b.rr is not None]
        nn = [x for x, ok in zip(rr, normal_intervals(rr), strict=True) if ok][-5:]
        return 60.0 / sorted(nn)[len(nn) // 2] if nn else None

    def hrv(self, seconds: float | None = None) -> HrvSummary | None:
        """HRV over the beats of the last `seconds` (all beats when None)."""
        start = -math.inf if seconds is None else self._last_time - seconds
        return hrv_summary([b.rr for b in self.beats if b.time >= start and b.rr is not None])

    def class_counts(self) -> dict[BeatClass, int]:
        return dict(Counter(c.kind for c in self.classified))

    # ---------------------------------------------------------------- beats

    def _on_beat(self, b: Beat) -> None:
        self.beats.append(b)
        self._waiting.append(b)
        gap = b.time - self._last_beat_time
        if gap > self.limits.pause_seconds and not self._bad_since_last_beat:
            self.findings.event(
                FindingKind.PAUSE, self._last_beat_time, gap * 1000, Severity.REVIEW
            )
        self._last_beat_time = b.time
        self._bad_since_last_beat = False

    def _cut_ready(self, t: float) -> None:
        while self._waiting and t >= self._waiting[0].time + POST_S:
            self._cut(self._waiting.popleft())

    def _cut(self, b: Beat) -> None:
        end = self._samples - self._first
        start = max(0, end - self._ring)
        r = start + int(np.searchsorted(self._times[start:end], b.time, side="right")) - 1
        if r - self._pre < start or r + self._post > end - 1:
            return
        leads = self._shapes[r - self._pre : r + self._post + 1].T.copy()
        window = BeatWindow(b.time, b.rr, leads, self._pre)
        beat = self._classify(window, b)
        self._windows.append((window, beat.kind))
        self.classified.append(beat)
        self._on_classified(beat)

    def _classify(self, w: BeatWindow, b: Beat) -> ClassifiedBeat:
        quality = self.lead_quality
        if quality[self._det] is not EcgQuality.OK:
            return ClassifiedBeat(b, BeatClass.UNCLASSIFIED, None, None)
        use = [i for i, q in enumerate(quality) if q is EcgQuality.OK]
        bounds = qrs_bounds(w.leads[use], w.r, self._fs)
        width = None if bounds is None else (bounds[1] - bounds[0]) * 1000 / self._fs
        shape = w.leads[:, w.r - self._qrs_half : w.r + self._qrs_half + 1].astype(np.float64)
        shape -= shape.mean(axis=1, keepdims=True)
        if self._template is None:
            self._learn(shape, width)
            return ClassifiedBeat(b, BeatClass.NORMAL, width, None)

        v, usual = shape[use], self._template[use]
        energy = float(np.sum(v * v)) * float(np.sum(usual * usual))
        corr = float(np.sum(v * usual)) / math.sqrt(energy) if energy > 0 else 0.0
        kind = BeatClass.NORMAL
        if corr < MIN_CORRELATION or self._is_wide(width):
            kind = BeatClass.WIDE
        elif self._is_premature(w.rr):
            kind = BeatClass.PREMATURE
        else:
            self._template[use] = 0.95 * usual + 0.05 * v
            if width is not None and not math.isnan(self._template_width):
                self._template_width = 0.95 * self._template_width + 0.05 * width
        return ClassifiedBeat(b, kind, width, corr)

    def _learn(self, shape: Floats, width: float | None) -> None:
        self._learning.append((shape, width))
        if len(self._learning) < LEARN_BEATS:
            return
        shapes = np.sort(np.stack([s for s, _ in self._learning]), axis=0)
        self._template = shapes[len(shapes) // 2]
        widths = sorted(w for _, w in self._learning if w is not None)
        self._template_width = widths[len(widths) // 2] if widths else math.nan
        self._learning.clear()

    def _is_wide(self, width: float | None) -> bool:
        return (
            width is not None
            and width >= self.limits.qrs_wide_ms
            and width > self._template_width + WIDER_MS  # False while the usual width is NaN
        )

    def _is_premature(self, rr: float | None) -> bool:
        # Usual RR: median of the last narrow beats. Premature ones included, so a lasting rate
        # change becomes the new usual within a few beats.
        ref = sorted(
            c.beat.rr
            for c in self.classified[-8:]
            if c.kind in (BeatClass.NORMAL, BeatClass.PREMATURE) and c.beat.rr is not None
        )
        return rr is not None and len(ref) >= 3 and rr < PREMATURE_FRACTION * ref[len(ref) // 2]

    def _on_classified(self, c: ClassifiedBeat) -> None:
        t = c.beat.time
        irregular = self.findings.is_active(FindingKind.IRREGULAR_RHYTHM)
        if c.kind is BeatClass.WIDE:
            self._wide_run += 1
            self.findings.event(FindingKind.WIDE_BEATS, t, c.qrs_ms)
            return
        if self._wide_run >= 3:
            run = float(self._wide_run)
            self.findings.event(FindingKind.WIDE_BEAT_RUN, t, run, Severity.REVIEW)
        self._wide_run = 0
        if c.kind is BeatClass.PREMATURE and not irregular:
            self.findings.event(FindingKind.PREMATURE_BEATS, t)

    # ---------------------------------------------------------------- periodic checks

    def _every_second(self, t: float) -> None:
        leads = self.lead_quality
        quality = self._overall(leads)
        if quality in _BAD:
            self._bad_since_last_beat = True
        bad = [name for name, q in zip(self.lead_names, leads, strict=True) if q in _BAD]
        report = self.findings.state
        report(
            FindingKind.LEAD_SIGNAL,
            t,
            bool(bad),
            float(len(bad)),
            leads=bad,
            severity=Severity.NOTE,
            min_seconds=3.0,
        )

        # Rate over the last 10 s from the beat count (robust to irregular rhythms).
        lim = self.limits
        recent = [b.time for b in self.beats[-60:] if b.time > t - lim.rate_seconds]
        rate = None
        if quality is EcgQuality.OK and len(recent) >= 3:
            rate = 60.0 * (len(recent) - 1) / (recent[-1] - recent[0])
        fast = rate is not None and rate > lim.tachycardia_bpm
        slow = rate is not None and rate < lim.bradycardia_bpm
        fast_severity = Severity.REVIEW if rate is not None and rate > 150 else Severity.NOTE
        slow_severity = Severity.REVIEW if rate is not None and rate < 40 else Severity.NOTE
        report(
            FindingKind.FAST_RATE,
            t,
            fast,
            rate,
            severity=fast_severity,
            min_seconds=lim.rate_seconds,
        )
        report(
            FindingKind.SLOW_RATE,
            t,
            slow,
            rate,
            severity=slow_severity,
            min_seconds=lim.rate_seconds,
        )

        # During an irregular rhythm beats are "premature" all the time: leave them out.
        irregular_ends = [
            f.end for f in self.findings.all if f.kind is FindingKind.IRREGULAR_RHYTHM
        ]
        start = max([t - 60, *irregular_ends])
        minute = [
            c.kind
            for c in self.classified[-400:]
            if c.beat.time > start and c.kind is not BeatClass.UNCLASSIFIED
        ]
        ectopic = sum(k is not BeatClass.NORMAL for k in minute)
        pct = 100.0 * ectopic / len(minute) if len(minute) >= 20 else 0.0
        irregular = self.findings.is_active(FindingKind.IRREGULAR_RHYTHM)
        frequent = pct > lim.frequent_ectopy_pct and not irregular
        report(FindingKind.FREQUENT_ECTOPY, t, frequent, pct, severity=Severity.REVIEW)
        self.findings.tick(t)

    def _check_rhythm(self, t: float) -> None:
        self.irregularity = None
        if self.quality is EcgQuality.OK:
            narrow = (BeatClass.NORMAL, BeatClass.PREMATURE)
            self.irregularity = irregularity(
                [c.beat.rr for c in self.classified if c.kind in narrow and c.beat.rr is not None]
            )
        r = self.irregularity
        self.findings.state(
            FindingKind.IRREGULAR_RHYTHM,
            t,
            r is not None and r.irregular,
            r.n_rmssd * 100 if r else None,
            min_seconds=10.0,
        )

    def _measure_now(self, t: float) -> None:
        recent = [(w, k) for w, k in self._windows if w.time > t - MEASURE_S - POST_S]
        usual = [w for w, k in recent if k is BeatClass.NORMAL]
        m = None
        if len(usual) >= MIN_MEASURE_BEATS:
            m = measure(
                usual,
                self._fs,
                self.lead_names,
                self._standard,
                [q is EcgQuality.OK for q in self.lead_quality],
                detection_lead=self._det,
                regular=self._is_regular(recent, len(usual)),
            )
        self.measurements = m
        if m is not None:
            kept = m if self._keep_median_beats else replace(m, median=np.zeros((0, 0), np.float32))
            self.measurement_history.append(kept)
        self._measurement_findings(m, t)

    def _is_regular(self, recent: list[tuple[BeatWindow, BeatClass]], usual: int) -> bool:
        """RR variation between usual beats that follow usual beats (isolated ectopy left out)."""
        nn = [
            w.rr
            for (_, before), (w, kind) in pairwise(recent)
            if before is BeatClass.NORMAL and kind is BeatClass.NORMAL and w.rr is not None
        ]
        if len(nn) < 3 or float(np.std(nn, ddof=1) / np.mean(nn)) > MAX_RR_CV:
            return False
        narrow = sum(k in (BeatClass.NORMAL, BeatClass.PREMATURE) for _, k in recent)
        irregular = self.findings.is_active(FindingKind.IRREGULAR_RHYTHM)
        return usual >= MIN_NORMAL_FRACTION * narrow and not irregular

    def _measurement_findings(self, m: EcgMeasurements | None, t: float) -> None:
        lim, kinds = self.limits, FindingKind

        def report(
            kind: FindingKind,
            present: bool,
            value: float | None = None,
            *,
            leads: Sequence[str] = (),
            severity: Severity = Severity.NOTE,
        ) -> None:
            self.findings.state(kind, t, present, value, leads=leads, severity=severity)

        def above(value: float | None, limit: float) -> bool:
            return value is not None and value > limit

        def below(value: float | None, limit: float) -> bool:
            return value is not None and value < limit

        review = Severity.REVIEW
        pr, qtc, axis = (m.pr_ms, m.qtc_bazett_ms, m.qrs_axis) if m else (None, None, None)
        qrs = m.qrs_ms if m else None
        voltage = m.limb_qrs_max_ptp if m else None
        sokolow = m.sokolow_lyon if m else None
        irregular = self.findings.is_active(kinds.IRREGULAR_RHYTHM)
        report(kinds.NO_P_WAVE, m is not None and not m.p_wave and not irregular)
        report(kinds.LONG_PR, above(pr, lim.pr_long_ms), pr)
        report(kinds.SHORT_PR, below(pr, lim.pr_short_ms), pr)
        report(kinds.WIDE_QRS, qrs is not None and qrs >= lim.qrs_wide_ms, qrs, severity=review)
        report(kinds.LONG_QTC, above(qtc, lim.qtc_long_ms), qtc, severity=review)
        report(kinds.SHORT_QTC, below(qtc, lim.qtc_short_ms), qtc)
        report(kinds.EXTREME_AXIS, below(axis, -90), axis, severity=review)
        report(kinds.LEFT_AXIS, axis is not None and -90 <= axis < lim.axis_left_deg, axis)
        report(kinds.RIGHT_AXIS, above(axis, lim.axis_right_deg), axis)
        report(kinds.LOW_VOLTAGE, below(voltage, lim.low_voltage_uv), voltage)
        high = sokolow is not None and sokolow >= lim.sokolow_lyon_uv
        report(kinds.HIGH_VOLTAGE, high, sokolow)

        # Arm electrodes swapped (or a rare anatomy): lead I upside down, negative P and QRS.
        std = self._standard
        lead_i = m.leads[std.index(Lead.I)] if m and std else None
        swapped = (
            m is not None
            and m.p_wave
            and lead_i is not None
            and lead_i.qrs_net < 0
            and lead_i.p_amp < 0
        )
        report(kinds.ARM_ELECTRODES_SWAPPED, swapped, severity=review)

        up: list[int] = []
        down: list[int] = []
        if m is not None and m.regular:
            quality = self.lead_quality
            for i, lead in enumerate(m.leads):
                standard = std[i] if std else None
                if quality[i] is not EcgQuality.OK or standard is Lead.AVR:
                    continue
                v2v3 = standard in (Lead.V2, Lead.V3)
                if lead.st_j >= (lim.st_elevation_v2v3_uv if v2v3 else lim.st_elevation_uv):
                    up.append(i)
                if lead.st_j <= -lim.st_depression_uv:
                    down.append(i)
        for kind, found, worst in ((kinds.ST_ELEVATION, up, max), (kinds.ST_DEPRESSION, down, min)):
            st = [m.leads[i].st_j for i in found] if m else []
            report(
                kind,
                bool(st),
                worst(st) if st else None,
                leads=[self.lead_names[i] for i in found],
                severity=self._st_severity(found),
            )

    def _st_severity(self, leads: Sequence[int]) -> Severity:
        """Two leads of one region -> review, one lead -> note."""
        if self._standard is None:
            return Severity.NOTE
        names = {self._standard[i] for i in leads}
        two = any(len(names & region) >= 2 for region in _REGIONS)
        return Severity.REVIEW if two else Severity.NOTE
