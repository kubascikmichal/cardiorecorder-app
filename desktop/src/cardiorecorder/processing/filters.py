"""Stateful IIR filters (RBJ audio-EQ cookbook biquads).

Feeding a signal in chunks gives the same output as feeding it at once.
Coefficients match the Android app's `Biquad.kt`.
"""

import math
from typing import Any

import numpy as np
from numpy.typing import NDArray
from scipy.signal import sosfilt

Floats = NDArray[np.float64]
Section = tuple[float, float, float, float, float, float]

_BUTTERWORTH_Q = 0.7071067811865476


def round_half_up(x: float) -> int:
    """Rounds like Kotlin's `roundToInt` (Python's `round` goes to even)."""
    return math.floor(x + 0.5)


def _prepare(f: float, fs: float, q: float) -> tuple[float, float]:
    if not 0 < f < fs / 2:
        raise ValueError(f"cut-off {f} Hz must be between 0 and fs/2 = {fs / 2} Hz")
    w = 2 * math.pi * f / fs
    return math.cos(w), math.sin(w) / (2 * q)


def _section(b: tuple[float, float, float], a: tuple[float, float, float]) -> Section:
    return (b[0] / a[0], b[1] / a[0], b[2] / a[0], 1.0, a[1] / a[0], a[2] / a[0])


def low_pass(f: float, fs: float, q: float = _BUTTERWORTH_Q) -> Section:
    c, alpha = _prepare(f, fs, q)
    return _section(((1 - c) / 2, 1 - c, (1 - c) / 2), (1 + alpha, -2 * c, 1 - alpha))


def high_pass(f: float, fs: float, q: float = _BUTTERWORTH_Q) -> Section:
    c, alpha = _prepare(f, fs, q)
    return _section(((1 + c) / 2, -(1 + c), (1 + c) / 2), (1 + alpha, -2 * c, 1 - alpha))


def resonator(f: float, fs: float, q: float) -> Section:
    """Band-pass with 0 dB gain at `f`; bandwidth = f / q."""
    c, alpha = _prepare(f, fs, q)
    return _section((alpha, 0.0, -alpha), (1 + alpha, -2 * c, 1 - alpha))


def notch(f: float, fs: float, q: float = 30.0) -> Section:
    c, alpha = _prepare(f, fs, q)
    return _section((1.0, -2 * c, 1.0), (1 + alpha, -2 * c, 1 - alpha))


def band_pass(lo: float, hi: float, fs: float) -> list[Section]:
    """4th-order band-pass, about -3 dB at `lo` and `hi`.

    Wide bands (hi/lo >= 4): 2 x high-pass + 2 x low-pass Butterworth. Narrow bands (mu, beta):
    such pairs would overlap and lose half the passband, so two resonators at the geometric
    centre are used, each -1.5 dB at the edges.
    """
    if lo >= hi:
        raise ValueError(f"band {lo}..{hi} Hz")
    if hi / lo >= 4:
        return [high_pass(lo, fs)] * 2 + [low_pass(hi, fs)] * 2
    centre = math.sqrt(lo * hi)
    q = centre / (hi - lo) * math.sqrt(10.0**0.15 - 1)
    return [resonator(centre, fs, q)] * 2


def mains_notch(fs: float, mains_hz: float = 50.0) -> list[Section]:
    """Mains notch, only when it is below Nyquist."""
    return [notch(mains_hz, fs)] if fs > 2 * mains_hz else []


class FilterBank:
    """The same biquad chain applied to every column of `x[sample, channel]`, with state."""

    def __init__(self, sections: list[Section], channels: int) -> None:
        self._sos = np.array(sections, dtype=np.float64).reshape(-1, 6)
        self._zi = np.zeros((len(sections), 2, channels))

    def process(self, x: NDArray[Any]) -> Floats:
        x = np.asarray(x, dtype=np.float64)
        if len(self._sos) == 0 or len(x) == 0:
            return x
        y, self._zi = sosfilt(self._sos, x, axis=0, zi=self._zi)
        out: Floats = y
        return out
