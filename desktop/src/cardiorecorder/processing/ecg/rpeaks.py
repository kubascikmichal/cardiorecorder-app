"""Streaming QRS detector after Pan & Tompkins (IEEE TBME 1985).

1. 5-15 Hz band-pass, 2. five-point derivative, squared, 150 ms moving-window integration (MWI),
3. local maxima of the MWI, merged within 200 ms, classified with adaptive thresholds,
4. refractory 200 ms; within 360 ms of a beat a peak with less than half the previous QRS slope is
   a T wave, 5. search-back after 1.66 x mean RR, 6. prominence |R - median| >= 6 x MAD of the last
   second, or pure noise and disconnected leads would show "beats".

The R peak is the largest |x| in the 250 ms before the MWI peak, so filter delays do not shift
beat times. Learns its thresholds from the first 2 s, and again after 3 s without a beat.
"""

import math
from collections import deque
from dataclasses import dataclass

import numpy as np

from cardiorecorder.processing.filters import FilterBank, Floats, band_pass, round_half_up

MIN_PROMINENCE = 6.0
"""|R - median| / MAD: >= 10 in a clean ECG, about 4-5 for the largest peaks of Gaussian noise."""

_NEVER = -(1 << 60)


@dataclass(frozen=True, slots=True)
class Beat:
    time: float
    """R peak on the stream clock (s)."""
    rr: float | None
    """Interval to the previous beat (s); None for the first beat after (re)learning."""
    amplitude: float
    """Filtered lead at the peak (µV)."""


@dataclass(frozen=True, slots=True)
class _Peak:
    index: int
    value: float
    slope: float
    r_time: float
    r_amplitude: float
    prominent: bool


class RPeakDetector:
    """Call `load` with a block of the lead, then `step` once per sample of the block."""

    def __init__(self, fs: float) -> None:
        self._fs = fs
        self._band = FilterBank(band_pass(5.0, 15.0, fs), 1)
        self._mwi: deque[float] = deque()
        self._mwi_len = max(1, round_half_up(0.150 * fs))
        self._mwi_sum = 0.0
        self._ring = max(self._mwi_len + 2, round_half_up(1.0 * fs))
        self._learn_samples = round_half_up(2.0 * fs)
        self._relearn_samples = round_half_up(3.0 * fs)
        self._merge = self._refractory = round_half_up(0.200 * fs)
        self._t_wave = round_half_up(0.360 * fs)
        self._r_search = min(self._ring - 1, round_half_up(0.250 * fs))

        self._n = 0
        self._first = 0  # sample number of the first history row
        self._band_tail = np.zeros(4)
        self._x: Floats = np.zeros(0)
        self._t: Floats = np.zeros(0)
        self._slope: Floats = np.zeros(0)
        self._prev1 = self._prev2 = 0.0

        self._learning_from = 0
        self._learn_max = self._learn_sum = 0.0
        self._learned = False
        self._learned_at = 0
        self._spki = self._npki = 0.0
        self._pending: _Peak | None = None
        self._search_back: _Peak | None = None
        self._last_index = _NEVER
        self._last_time = math.nan
        self._last_slope = 0.0
        self._recent_rr: deque[float] = deque(maxlen=8)

    def load(self, x: Floats, t: Floats) -> None:
        """Adds a block of the display-filtered lead with its times."""
        band = np.concatenate((self._band_tail, self._band.process(x[:, None])[:, 0]))
        self._band_tail = band[-4:]
        d = (2 * band[4:] + band[3:-1] - band[1:-3] - 2 * band[:-4]) * self._fs / 8
        drop = max(0, len(self._x) - self._ring)
        self._first += drop
        self._x = np.concatenate((self._x[drop:], x))
        self._t = np.concatenate((self._t[drop:], t))
        self._slope = np.concatenate((self._slope[drop:], np.abs(d)))

    @property
    def _threshold(self) -> float:
        return self._npki + 0.25 * (self._spki - self._npki)

    def step(self) -> Beat | None:
        """Processes the next loaded sample; returns the beat confirmed by it, if any."""
        d = float(self._slope[self._n - self._first])
        if len(self._mwi) == self._mwi_len:
            self._mwi_sum -= self._mwi.popleft()
        self._mwi.append(d * d)
        self._mwi_sum += d * d
        m = self._mwi_sum / len(self._mwi)

        beat = None
        if not self._learned:
            self._learn(m)
        else:
            if self._prev1 > self._prev2 and self._prev1 >= m:
                beat = self._on_local_max(self._local_peak(self._n - 1, self._prev1))
            if self._pending is not None and self._n - self._pending.index > self._merge:
                peak, self._pending = self._pending, None
                beat = self._classify(peak) or beat
            if self._search_back is not None:
                beat = self._check_search_back(self._search_back) or beat
            if self._n - max(self._last_index, self._learned_at) > self._relearn_samples:
                self._relearn()
        self._prev2, self._prev1 = self._prev1, m
        self._n += 1
        return beat

    def _learn(self, m: float) -> None:
        self._learn_max = max(self._learn_max, m)
        self._learn_sum += m
        if self._n - self._learning_from + 1 >= self._learn_samples:
            self._spki = self._learn_max / 3
            self._npki = self._learn_sum / self._learn_samples / 2
            self._learned = True
            self._learned_at = self._n

    def _relearn(self) -> None:
        self._learned = False
        self._learning_from = self._n
        self._learn_max = self._learn_sum = 0.0
        self._pending = self._search_back = None
        self._last_time = math.nan
        self._recent_rr.clear()

    def _local_peak(self, index: int, value: float) -> _Peak:
        """MWI peak with its QRS slope and the R peak located in the lead."""
        oldest = max(0, self._n - self._ring + 1)
        lo = max(oldest, index - self._r_search) - self._first
        slope_lo = max(oldest, index - self._mwi_len + 1) - self._first
        end = index - self._first + 1
        size = np.abs(self._x[lo:end])
        # Latest of equal maxima, as when searching backwards.
        r = end - 1 - int(np.argmax(size[::-1]))
        recent = np.sort(self._x[oldest - self._first : self._n - self._first + 1])
        median = recent[len(recent) // 2]
        mad = np.sort(np.abs(recent - median))[len(recent) // 2]
        amplitude = float(self._x[r])
        return _Peak(
            index,
            value,
            float(self._slope[slope_lo:end].max()),
            float(self._t[r]),
            amplitude,
            bool(abs(amplitude - median) >= MIN_PROMINENCE * mad),
        )

    def _on_local_max(self, p: _Peak) -> Beat | None:
        """Merges maxima closer than 200 ms, keeping the larger."""
        q = self._pending
        if q is not None and p.index - q.index <= self._merge:
            if p.value > q.value:
                self._pending = p
            return None
        self._pending = p
        return self._classify(q) if q is not None else None

    def _classify(self, p: _Peak) -> Beat | None:
        since = p.index - self._last_index
        if p.prominent and p.value > self._threshold and since > self._refractory:
            t_wave = since < self._t_wave and p.slope < 0.5 * self._last_slope
            if not t_wave:
                return self._accept(p, 0.125)
        self._npki = 0.125 * p.value + 0.875 * self._npki
        if (
            p.prominent
            and since > self._refractory
            and p.value > self._threshold / 2
            and (self._search_back is None or self._search_back.value < p.value)
        ):
            self._search_back = p
        return None

    def _check_search_back(self, candidate: _Peak) -> Beat | None:
        if not self._recent_rr:
            return None
        mean = sum(self._recent_rr) / len(self._recent_rr)
        if self._n - self._last_index <= 1.66 * mean * self._fs:
            return None
        return self._accept(candidate, 0.25) if candidate.value > self._threshold / 2 else None

    def _accept(self, p: _Peak, weight: float) -> Beat | None:
        self._search_back = None
        rr = None if math.isnan(self._last_time) else p.r_time - self._last_time
        if rr is not None and rr < self._refractory / self._fs:
            return None
        self._spki = weight * p.value + (1 - weight) * self._spki
        if rr is not None:
            self._recent_rr.append(rr)
        self._last_index, self._last_time, self._last_slope = p.index, p.r_time, p.slope
        return Beat(p.r_time, rr, p.r_amplitude)
