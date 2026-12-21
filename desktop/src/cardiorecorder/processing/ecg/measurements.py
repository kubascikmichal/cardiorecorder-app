"""Median beat of a stretch of normal beats and its measurements, as in a resting 12-lead ECG.

Times in ms, amplitudes in µV, axes in degrees. Computer measurements, to be checked by a
qualified reader.
"""

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

import numpy as np
from numpy.typing import NDArray

from cardiorecorder.processing.ecg.leads import Lead
from cardiorecorder.processing.filters import Floats, round_half_up

Curves = NDArray[np.float32]

PRE_S = 0.40
POST_S = 0.60
"""A beat is cut from PRE_S before to POST_S after its R peak."""
MIN_T_UV = 100.0
MIN_P_UV = 40.0
_QRS_THRESHOLD = 0.08
_GAP_S = 0.016


@dataclass(frozen=True, slots=True, eq=False)
class BeatWindow:
    """One beat cut out of the measurement-filtered leads: `leads[lead, sample]`, R peak at `r`."""

    time: float
    rr: float | None
    leads: Curves
    r: int


@dataclass(frozen=True, slots=True)
class LeadMeasurement:
    """Amplitudes against the PR-segment (isoelectric) level."""

    lead: str
    r_amp: float
    s_amp: float
    qrs_net: float
    """R - |S|, used for the axis."""
    st_j: float
    st_60: float
    """ST level at the J point (QRS end) and 60 ms after it."""
    t_amp: float
    p_amp: float


@dataclass(frozen=True, slots=True, eq=False)
class EcgMeasurements:
    """None where a wave wasn't found."""

    time: float
    beats_used: int
    rr_ms: float
    heart_rate: float
    regular: bool
    """False when RR varies too much for a median beat: PR, QT and ST are then not measured."""
    p_wave: bool
    pr_ms: float | None
    p_duration_ms: float | None
    qrs_ms: float
    qt_ms: float | None
    qtc_bazett_ms: float | None
    qtc_fridericia_ms: float | None
    p_axis: float | None
    qrs_axis: float | None
    t_axis: float | None
    leads: tuple[LeadMeasurement, ...]
    sokolow_lyon: float | None
    """S(V1) + max R(V5, V6), µV (12-lead only)."""
    limb_qrs_max_ptp: float | None
    fs: float
    r_index: int
    p_onset: int | None
    qrs_onset: int
    qrs_end: int
    t_end: int | None
    median: Curves = field(default_factory=lambda: np.zeros((0, 0), np.float32))
    """Median beats `[lead, sample]` with the isoelectric level subtracted, for plotting."""


def qrs_bounds(leads: Curves, r: int, fs: float) -> tuple[int, int] | None:
    """QRS onset and end around the R peak.

    The stretch where the spatial velocity over all leads is above 8 % of its maximum (or 4 x its
    20th percentile), allowing gaps of 16 ms where single leads pass through a peak.
    """
    n = leads.shape[1]
    velocity = np.zeros(n)
    d = (leads[:, 2:] - leads[:, :-2]).astype(np.float64)
    velocity[1:-1] = np.sqrt(np.sum(d * d, axis=0)) / 2 * fs
    near, reach = round_half_up(0.06 * fs), round_half_up(0.20 * fs)
    gap = max(2, round_half_up(_GAP_S * fs))
    a, b = max(1, r - near), min(n - 2, r + near)
    if a > b:
        return None
    peak = a + int(np.argmax(velocity[a : b + 1]))
    if velocity[peak] <= 0:
        return None
    inner = np.sort(velocity[1:-1])
    threshold = max(_QRS_THRESHOLD * velocity[peak], 4 * inner[len(inner) // 5])
    on = off = peak
    for k in range(peak, max(1, r - reach) - 1, -1):
        if velocity[k] >= threshold:
            on = k
        elif on - k > gap:
            break
    for k in range(peak, min(n - 2, r + reach) + 1):
        if velocity[k] >= threshold:
            off = k
        elif k - off > gap:
            break
    return on, off


def _mean(x: Curves, start: int, stop: int) -> Floats:
    """Mean of every lead over samples [start, stop), clamped."""
    n = x.shape[1]
    a = min(max(start, 0), n - 1)
    b = min(max(stop, a + 1), n)
    out: Floats = x[:, a:b].astype(np.float64).mean(axis=1)
    return out


def _t_end(x: Curves, start: int, stop: int) -> float | None:
    """T-wave end by the tangent method: steepest slope after the peak, extended to zero."""
    n = len(x)
    a = min(max(start, 0), n - 3)
    b = min(max(stop, a + 2), n - 3)
    peak = a + int(np.argmax(np.abs(x[a : b + 1])))
    amp = float(x[peak])
    if abs(amp) < MIN_T_UV:
        return None
    i = np.arange(max(peak, 2), b + 1)
    slope = (x[i + 2] - x[i - 2]).astype(np.float64) / 4.0
    falling = np.where(slope * amp < 0, np.abs(slope), 0.0)
    if len(falling) == 0 or falling.max() <= 0:
        return None
    best = int(np.argmax(falling))
    k = int(i[best])
    end = k - float(x[k]) / float(slope[best])
    return end if peak < end < n - 1 else None


@dataclass(frozen=True, slots=True)
class _PWave:
    onset: int
    peak: int
    samples: int


def _p_wave(raw: Curves, start: int, stop: int, qrs_onset: int, fs: float) -> _PWave | None:
    """Largest true local peak in [start, stop) of the 20 ms-smoothed lead, and its edges."""
    if stop <= start + 2:
        return None
    n = len(raw)
    h = max(1, round_half_up(0.010 * fs))
    x = np.array([raw[max(0, i - h) : i + h + 1].mean() for i in range(n)], dtype=np.float32)
    size = np.abs(x)
    peak = -1
    for i in range(start + 1, stop):
        # At fast rates the previous T wave's tail reaches in here but only falls: no peak.
        is_peak = size[i] >= size[i - 1] and size[i] >= size[i + 1]
        if is_peak and (peak < 0 or size[i] > size[peak]):
            peak = i
    if peak < 0 or size[peak] < MIN_P_UV:
        return None
    amp = float(size[peak])
    reach = round_half_up(0.12 * fs)

    def edge(i: int, step: int, limit: int) -> int:
        """Walks to below 10 % of the peak, or to the trough before the T wave / QRS."""
        while (limit - i) * step > 0 and size[i] > 0.1 * amp:
            if size[i + step] > size[i] and size[i] < 0.5 * amp:
                break
            i += step
        return i

    onset = edge(peak, -1, max(1, peak - reach))
    end = edge(peak, 1, min(qrs_onset - 1, peak + reach))
    return _PWave(onset, peak, end - onset)


def measure(
    beats: Sequence[BeatWindow],
    fs: float,
    lead_names: Sequence[str],
    standard: Sequence[Lead] | None,
    good: Sequence[bool],
    *,
    detection_lead: int = 0,
    regular: bool = True,
) -> EcgMeasurements | None:
    """Median beat of `beats`. `good` marks leads with usable signal; others don't vote."""
    use = [i for i, ok in enumerate(good) if ok]
    if not beats or not use:
        return None
    r, n = beats[0].r, beats[0].leads.shape[1]
    # Each beat relative to its own PR-segment level, then the median per sample.
    iso_a, iso_b = r - round_half_up(0.08 * fs), r - round_half_up(0.06 * fs)
    stack = np.stack([b.leads - _mean(b.leads, iso_a, iso_b + 1)[:, None] for b in beats])
    median = np.median(stack, axis=0).astype(np.float32)
    bounds = qrs_bounds(median[use], r, fs)
    if bounds is None:
        return None
    on, off = bounds
    ms = 1000.0 / fs
    # Isoelectric level per lead: the PR segment just before QRS onset.
    iso = _mean(median, on - round_half_up(0.030 * fs), on - round_half_up(0.010 * fs) + 1)
    rel = (median - iso[:, None]).astype(np.float32)

    rrs = sorted(b.rr for b in beats if b.rr is not None)
    rr = rrs[len(rrs) // 2] if rrs else math.nan

    # T wave: global peak (largest spatial magnitude), end from the leads with a clear T.
    t_from = off + round_half_up(0.06 * fs)
    t_to = min(n - 3, r + round_half_up((0.60 if math.isnan(rr) else min(0.60, rr - 0.12)) * fs))
    t_end, t_peak = None, off
    if t_to > t_from:
        ends = sorted(e for i in use if (e := _t_end(rel[i], t_from, t_to)) is not None)
        t_end = ends[len(ends) // 2] if ends else None
        power = np.sum(rel[use, t_from : t_to + 1].astype(np.float64) ** 2, axis=0)
        t_peak = t_from + int(np.argmax(power))

    # P wave in lead II (12-lead) or the detection lead, after the previous beat's T wave.
    index = {lead: i for i, lead in enumerate(standard or ()) if good[i]}
    p_from = max(1, on - round_half_up(0.30 * fs))
    if not math.isnan(rr):
        previous = (t_end if t_end is not None else r + 0.6 * rr * fs) - rr * fs + 0.02 * fs
        p_from = max(p_from, round_half_up(previous))
    p_to = on - round_half_up(0.05 * fs)
    p = _p_wave(rel[index.get(Lead.II, detection_lead)], p_from, p_to, on, fs)

    hi = np.maximum(rel[:, on : off + 1].max(axis=1), 0.0).astype(np.float64)
    lo = np.minimum(rel[:, on : off + 1].min(axis=1), 0.0).astype(np.float64)
    st60 = min(n - 1, off + round_half_up(0.06 * fs))
    leads = tuple(
        LeadMeasurement(
            lead=name,
            r_amp=float(hi[i]),
            s_amp=float(-lo[i]),
            qrs_net=float(hi[i] + lo[i]),
            st_j=float(rel[i, off]),
            st_60=float(rel[i, st60]),
            t_amp=float(rel[i, t_peak]),
            p_amp=float(rel[i, p.peak]) if p else 0.0,
        )
        for i, name in enumerate(lead_names)
    )

    def axis(value: Callable[[LeadMeasurement], float]) -> float | None:
        """Frontal-plane axis from leads I and aVF."""
        if Lead.I not in index or Lead.AVF not in index:
            return None
        x = value(leads[index[Lead.I]])
        y = 2 * value(leads[index[Lead.AVF]]) / math.sqrt(3.0)
        return None if x == 0 and y == 0 else math.degrees(math.atan2(y, x))

    qt = (t_end - on) * ms if regular and t_end is not None else None
    corrected = qt is not None and not math.isnan(rr)
    r56 = [leads[index[v]].r_amp for v in (Lead.V5, Lead.V6) if v in index]
    limb = [leads[i].r_amp + leads[i].s_amp for v, i in index.items() if v.is_limb]
    return EcgMeasurements(
        time=beats[-1].time,
        beats_used=len(beats),
        rr_ms=rr * 1000,
        heart_rate=60 / rr,
        regular=regular,
        p_wave=p is not None,
        pr_ms=(on - p.onset) * ms if regular and p else None,
        p_duration_ms=p.samples * ms if p else None,
        qrs_ms=(off - on) * ms,
        qt_ms=qt,
        qtc_bazett_ms=qt / math.sqrt(rr) if corrected and qt is not None else None,
        qtc_fridericia_ms=qt / math.cbrt(rr) if corrected and qt is not None else None,
        p_axis=axis(lambda m: m.p_amp) if p else None,
        qrs_axis=axis(lambda m: m.qrs_net),
        t_axis=axis(lambda m: m.t_amp) if t_end is not None else None,
        leads=leads,
        sokolow_lyon=leads[index[Lead.V1]].s_amp + max(r56) if Lead.V1 in index and r56 else None,
        limb_qrs_max_ptp=max(limb) if limb else None,
        fs=fs,
        r_index=r,
        p_onset=p.onset if p else None,
        qrs_onset=on,
        qrs_end=off,
        t_end=round_half_up(t_end) if regular and t_end is not None else None,
        median=rel,
    )
