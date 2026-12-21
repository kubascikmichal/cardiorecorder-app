"""Time-domain heart-rate variability (Task Force of the ESC/NASPE, Circulation 1996).

Values in ms and beats per minute. Windows under 2 minutes give rough numbers.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

MIN_RR = 0.3
MAX_RR = 2.0
"""Physiological range of an RR interval (200-30 bpm)."""
MAX_DEVIATION = 0.2
"""An RR interval further than this fraction from its neighbours' median is an artefact."""


@dataclass(frozen=True, slots=True)
class HrvSummary:
    intervals: int
    nn_count: int
    """Intervals kept as normal-to-normal (NN)."""
    mean_hr: float
    mean_nn: float
    sdnn: float
    rmssd: float
    pnn50: float
    """% of successive NN differences > 50 ms."""
    sd1: float
    sd2: float

    @property
    def artefact_pct(self) -> float:
        return 100.0 * (self.intervals - self.nn_count) / self.intervals if self.intervals else 0.0


def normal_intervals(rr: Sequence[float]) -> list[bool]:
    """Which intervals are normal: in range and near the median of up to 5 around them."""
    out = []
    for i, x in enumerate(rr):
        if not MIN_RR <= x <= MAX_RR:
            out.append(False)
            continue
        around = sorted(v for v in rr[max(0, i - 2) : i + 3] if MIN_RR <= v <= MAX_RR)
        median = around[len(around) // 2]
        out.append(abs(x - median) <= MAX_DEVIATION * median)
    return out


def hrv_summary(rr: Sequence[float]) -> HrvSummary | None:
    """None with fewer than 3 normal intervals."""
    ok = normal_intervals(rr)
    nn = np.array([x * 1000 for x, good in zip(rr, ok, strict=True) if good])
    if len(nn) < 3:
        return None
    # Successive differences only between neighbouring intervals that are both normal.
    d = np.array([(rr[i] - rr[i - 1]) * 1000 for i in range(1, len(rr)) if ok[i] and ok[i - 1]])
    mean, sdnn = float(nn.mean()), float(nn.std(ddof=1))
    sd1 = float(d.std(ddof=1)) / math.sqrt(2) if len(d) >= 2 else math.nan
    sd2 = math.nan if math.isnan(sd1) else math.sqrt(max(0.0, 2 * sdnn * sdnn - sd1 * sd1))
    return HrvSummary(
        intervals=len(rr),
        nn_count=len(nn),
        mean_hr=60_000 / mean,
        mean_nn=mean,
        sdnn=sdnn,
        rmssd=float(np.sqrt(np.mean(d**2))) if len(d) else math.nan,
        pnn50=100.0 * float(np.mean(np.abs(d) > 50)) if len(d) else math.nan,
        sd1=sd1,
        sd2=sd2,
    )
