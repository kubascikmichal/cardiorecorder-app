"""RR irregularity after Dash et al., Ann Biomed Eng 2009.

Normalised RMSSD, Shannon entropy of the RR histogram, and the number of turning points (a test of
randomness). All three must point to a random sequence: breathing variation is smooth (few turning
points) and alternating ectopy has too many.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from cardiorecorder.processing.ecg.hrv import MAX_RR, MIN_RR

N_RMSSD = 0.10
ENTROPY = 0.70
MIN_INTERVALS = 32
WINDOW = 64


@dataclass(frozen=True, slots=True)
class RhythmIrregularity:
    intervals: int
    n_rmssd: float
    """RMSSD / mean RR."""
    entropy: float
    """Shannon entropy of a 16-bin RR histogram, 0..1."""
    turning_points: int
    tp_low: float
    tp_high: float
    """Turning points expected from a random sequence of this length (mean ± 2 SD)."""

    @property
    def irregular(self) -> bool:
        return (
            self.n_rmssd > N_RMSSD
            and self.entropy > ENTROPY
            and self.tp_low <= self.turning_points <= self.tp_high
        )


def irregularity(rr_all: Sequence[float]) -> RhythmIrregularity | None:
    """Uses the last `WINDOW` intervals; None with fewer than `MIN_INTERVALS`."""
    rr = np.array([x for x in rr_all[-WINDOW:] if MIN_RR <= x <= MAX_RR * 1.5])
    n = len(rr)
    if n < MIN_INTERVALS:
        return None
    left, mid, right = rr[:-2], rr[1:-1], rr[2:]
    turning = int(np.sum(((mid > left) & (mid > right)) | ((mid < left) & (mid < right))))
    mu, sd = (2.0 * n - 4) / 3, math.sqrt((16.0 * n - 29) / 90)
    # The 1/16 shortest and longest (single missed or extra beats) are left out below.
    cut = n // 16
    ordered = np.sort(rr)
    lo, hi = float(ordered[cut]), float(ordered[n - 1 - cut])
    kept = rr[(rr >= lo) & (rr <= hi)]
    rmssd = math.sqrt(float(np.sum(np.diff(kept) ** 2)) / max(1, len(kept) - 1))
    span = hi - lo if hi > lo else 1.0
    bins = np.bincount(np.clip(((kept - lo) / span * 16).astype(int), 0, 15), minlength=16)
    p = bins[bins > 0] / len(kept)
    entropy = -float(np.sum(p * np.log(p))) / math.log(16.0)
    return RhythmIrregularity(
        n, rmssd / float(kept.mean()), entropy, turning, mu - 2 * sd, mu + 2 * sd
    )
