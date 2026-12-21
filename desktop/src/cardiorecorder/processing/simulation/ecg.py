"""Synthetic ECG with known beats, for demo streams, example recordings and tests.

12 leads: the heart as one moving dipole (P, QRS and T waves as Gaussian bursts in fixed
directions) seen by the electrodes RA, LA, LL and V1-V6. Not physiology-grade.
Coordinates: x to the patient's left, y down, z forward.
"""

import bisect
import math
from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum

import numpy as np
from numpy.typing import NDArray

from cardiorecorder.processing.filters import Floats
from cardiorecorder.processing.simulation.random import KotlinRandom

TWELVE_LEAD_CHANNELS = ("LA", "LL", "V1", "V2", "V3", "V4", "V5", "V6")
SINGLE_LEAD_CHANNELS = ("LA", "RA")


class BeatKind(Enum):
    NORMAL = "normal"
    PREMATURE = "premature"
    WIDE = "wide"
    NO_P = "no_p"


@dataclass(frozen=True, slots=True)
class SimulatedBeat:
    time: float
    kind: BeatKind
    rr: float


@dataclass(frozen=True, slots=True)
class Segment:
    """Until `until` s: rhythm at `bpm`; every n-th beat ectopic; a pause at `pause_at`."""

    until: float
    bpm: float = 70.0
    irregular: bool = False
    wide_every: int = 0
    premature_every: int = 0
    pause_at: float | None = None
    pause_seconds: float = 2.5


SHOWCASE = (
    Segment(60.0, bpm=72.0),
    Segment(120.0, bpm=72.0, wide_every=9, premature_every=13),
    Segment(180.0, bpm=95.0, irregular=True),
    Segment(220.0, bpm=112.0),
    Segment(270.0, bpm=68.0, pause_at=240.0),
)
"""4.5 minutes: normal, ectopic beats, irregular rhythm, fast rate, a pause."""


def _unit(x: float, y: float, z: float) -> Floats:
    v = np.array((x, y, z))
    out: Floats = v / math.sqrt(x * x + y * y + z * z)
    return out


def _frontal(deg: float) -> tuple[float, float, float]:
    return math.cos(math.radians(deg)), math.sin(math.radians(deg)), 0.0


def _chest(deg: float) -> tuple[float, float, float]:
    return 1.5 * math.cos(math.radians(deg)), 0.15, 1.5 * math.sin(math.radians(deg))


_RA, _LA, _LL = (np.array(_frontal(d)) for d in (-150.0, -30.0, 90.0))
_CHEST = np.array([_chest(d) for d in (120.0, 95.0, 75.0, 55.0, 30.0, 5.0)])
_P = _unit(0.5, 0.85, 0.15)
_P_ECTOPIC = _unit(0.3, -0.8, 0.2)
_SEPTAL = _unit(-0.6, 0.2, 0.75)
_MAIN = _unit(0.55, 0.75, -0.35)
_TERMINAL = _unit(-0.4, -0.5, -0.75)
_T = _unit(0.6, 0.65, 0.35)
_WIDE_QRS = _unit(-0.5, -0.55, 0.65)
_WIDE_T = _unit(0.5, 0.5, -0.6)


def _bump(x: Floats, width: float) -> Floats:
    out: Floats = np.exp(-x * x / (2 * width * width))
    return out


def _smooth_step(x: Floats) -> Floats:
    c = np.clip(x, 0.0, 1.0)
    out: Floats = c * c * (3 - 2 * c)
    return out


class EcgSimulator:
    """The 8 channels `TWELVE_LEAD_CHANNELS` measured against RA, in µV, with noise, mains hum,
    breathing wander and DC offsets."""

    def __init__(
        self,
        segments: Sequence[Segment],
        seed: int = 1,
        *,
        loop: bool = False,
        pr_seconds: float = 0.16,
        qt_extra_seconds: float = 0.0,
        st_vector: tuple[float, float, float] | None = None,
        noise_uv: float = 8.0,
        arms_swapped: bool = False,
    ) -> None:
        self._segments = tuple(segments)
        self._rng = KotlinRandom(seed)
        self._noise = KotlinRandom(seed + 1)
        self._loop = loop
        self._pr = pr_seconds
        self._qt_extra = qt_extra_seconds
        self._st = None if st_vector is None else np.array(st_vector)
        self._noise_uv = noise_uv
        self._swapped = arms_swapped
        self._period = self._segments[-1].until
        self._count = 0
        self._pauses: set[tuple[int, float]] = set()
        self.truth = [SimulatedBeat(0.5, BeatKind.NORMAL, 60 / self._segments[0].bpm)]
        """All beats generated so far."""

    def _segment(self, t: float) -> tuple[Segment, int]:
        cycle = int(t / self._period) if self._loop else 0
        tt = t % self._period if self._loop else t
        return next((s for s in self._segments if tt < s.until), self._segments[-1]), cycle

    def _next_beat(self, last: SimulatedBeat) -> SimulatedBeat:
        seg, cycle = self._segment(last.time)
        base = 60 / seg.bpm
        self._count += 1
        if seg.irregular:
            step = base * (0.55 + 0.9 * self._rng.double())
            return SimulatedBeat(last.time + step, BeatKind.NO_P, base)
        breathing = 0.05 * math.sin(2 * math.pi * 0.25 * last.time) * base
        pause, begin = seg.pause_at, cycle * self._period
        if pause is not None and last.time >= begin + pause and (cycle, pause) not in self._pauses:
            self._pauses.add((cycle, pause))
            return SimulatedBeat(last.time + seg.pause_seconds, BeatKind.NORMAL, base)
        if last.kind is BeatKind.WIDE:  # full compensatory pause
            return SimulatedBeat(last.time + 1.4 * base + breathing, BeatKind.NORMAL, base)
        if seg.wide_every and self._count % seg.wide_every == 0:
            return SimulatedBeat(last.time + 0.6 * base, BeatKind.WIDE, base)
        if seg.premature_every and self._count % seg.premature_every == 0:
            return SimulatedBeat(last.time + 0.65 * base, BeatKind.PREMATURE, base)
        return SimulatedBeat(last.time + base + breathing, BeatKind.NORMAL, base)

    def _dipole(self, t: Floats) -> Floats:
        while self.truth[-1].time < t[-1] + 1.5:
            self.truth.append(self._next_beat(self.truth[-1]))
        out = np.zeros((len(t), 3))
        first = bisect.bisect_left(self.truth, t[0] - 1.0, key=lambda b: b.time)
        for b in self.truth[first:]:
            if b.time >= t[-1] + 0.5:
                break
            sel = np.flatnonzero((b.time >= t - 1.0) & (b.time < t + 0.5))
            if len(sel):
                out[sel] += self._beat(b, t[sel] - b.time)
        irregular = np.array([self._segment(v)[0].irregular for v in t.tolist()])
        # Fibrillatory waves while the rhythm is irregular.
        wave = 2 * math.pi * t
        out[:, 0] += irregular * 25 * np.sin(wave * 6.1 + 0.7 * np.sin(0.9 * t))
        out[:, 1] += irregular * 20 * np.sin(wave * 5.3 + 1.3)
        return out

    def _beat(self, b: SimulatedBeat, x: Floats) -> Floats:
        qt = math.cbrt(b.rr / 0.86)
        if b.kind is BeatKind.WIDE:
            return np.outer(950 * _bump(x, 0.026), _WIDE_QRS) + np.outer(
                320 * _bump(x - 0.32 * qt, 0.06), _WIDE_T
            )
        t_centre = (0.235 + self._qt_extra) * qt
        out: Floats = (
            np.outer(160 * _bump(x + 0.028, 0.007), _SEPTAL)
            + np.outer(760 * _bump(x, 0.0095), _MAIN)
            + np.outer(260 * _bump(x - 0.032, 0.008), _TERMINAL)
            + np.outer(230 * _bump(x - t_centre, 0.042), _T)
        )
        if b.kind is BeatKind.NORMAL:
            out += np.outer(110 * _bump(x + self._pr - 0.01, 0.022), _P)
        if b.kind is BeatKind.PREMATURE:
            out += np.outer(90 * _bump(x + self._pr - 0.01, 0.02), _P_ECTOPIC)
        if self._st is not None:
            level = _smooth_step((x - 0.05) / 0.02) * (1 - _smooth_step((x - t_centre) / 0.06))
            out += np.outer(level, self._st)
        return out

    def samples(self, t: Floats) -> NDArray[np.float32]:
        """Channels `[sample, channel]` at consecutive times `t`."""
        d = self._dipole(t)
        ra, la, ll = d @ _RA, d @ _LA, d @ _LL
        if self._swapped:
            ra, la = la, ra
        wct = (ra + la + ll) / 3
        x = np.column_stack((la - ra, ll - ra, d @ _CHEST.T + (wct - ra)[:, None]))
        c = np.arange(8)
        x += (c - 3.5) * 1800.0 + (300 * np.sin(2 * math.pi * 50 * t))[:, None]
        x += 60 * np.sin(2 * math.pi * 0.25 * t[:, None] + c)
        x += self._noise_uv * self._noise.gauss(8 * len(t)).reshape(-1, 8)
        return x.astype(np.float32)


class SingleLeadEcgSimulator:
    """`SINGLE_LEAD_CHANNELS` (lead = LA - RA): ~70 bpm with breathing variation, mains hum common
    to both electrodes, a 3 s movement artefact every `artefact_every` s, and every
    `premature_every`-th beat early (0 = never)."""

    def __init__(
        self, seed: int = 1, artefact_every: float = 45.0, premature_every: int = 0
    ) -> None:
        self._rng = KotlinRandom(seed)
        self._every = artefact_every
        self._premature = premature_every
        self._beats = [0.4]

    def samples(self, t: Floats) -> NDArray[np.float32]:
        while self._beats[-1] < t[-1] + 1.0:
            b = self._beats[-1]
            rr = 0.86 + 0.06 * math.sin(2 * math.pi * 0.25 * b)
            rr += 0.05 * math.sin(2 * math.pi * b / 90.0)
            early = self._premature > 0 and len(self._beats) % self._premature == 0
            self._beats.append(b + (0.6 * rr if early else rr))
        v = np.zeros(len(t))
        for r in self._beats[bisect.bisect_left(self._beats, t[0] - 0.7) :]:
            sel = np.flatnonzero((r >= t - 0.7) & (r < t + 0.7))
            x = t[sel] - r
            v[sel] += 150 * _bump(x + 0.20, 0.025) - 100 * _bump(x + 0.03, 0.008)
            v[sel] += 1200 * _bump(x, 0.010) - 250 * _bump(x - 0.03, 0.008)
            v[sel] += 300 * _bump(x - 0.25, 0.04)
        phase = t % self._every
        moving = (phase >= self._every - 5.0) & (phase <= self._every - 2.0)
        # One noise value per sample, a second one while moving, drawn in sample order.
        draws = 1 + moving.astype(int)
        first = np.cumsum(draws) - draws
        g = self._rng.gauss(int(draws.sum()))
        noise = 15 * g[first]
        noise[moving] += 900 * g[first[moving] + 1]
        noise[moving] += 1500 * np.sin(2 * math.pi * 1.3 * t[moving])
        common = 300 * np.sin(2 * math.pi * 50.0 * t) + 200 * np.sin(2 * math.pi * 0.2 * t)
        return np.column_stack((common + v / 2 + noise, common - v / 2)).astype(np.float32)
