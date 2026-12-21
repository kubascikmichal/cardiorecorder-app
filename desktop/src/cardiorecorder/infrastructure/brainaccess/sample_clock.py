"""Time stamps for samples that arrive in Bluetooth packets."""

import math
from collections import deque

import numpy as np
from numpy.typing import NDArray

WINDOW_S = 10.0
SETTLE_S = 2.0
MAX_SLEW = 0.05
JUMP_S = 0.25


class SampleClock:
    """Turns the headset's sample numbers into times on our clock.

    Packets arrive late by a varying delay but never early, so the least delayed packet of the
    last seconds shows where the sample numbers lie on our clock. Corrections are made gradually:
    the time stamps are even and always increase.
    """

    def __init__(self, fs: float, after: float = -math.inf) -> None:
        """`after`: the last time stamp before a reconnect; the new ones are later."""
        self._fs, self._after = fs, after
        self._recent: deque[tuple[float, float]] = deque()
        self._offset: float | None = None

    def times(self, numbers: NDArray[np.uint64], arrival: float) -> NDArray[np.float64]:
        seconds = numbers.astype(np.float64) / self._fs
        duration = len(numbers) / self._fs
        self._recent.append((arrival, arrival - float(seconds[-1])))
        while arrival - self._recent[0][0] > WINDOW_S:
            self._recent.popleft()
        target = min(offset for _, offset in self._recent)
        if self._offset is None or target - self._offset > JUMP_S:
            # Start, or samples went missing without being counted.
            self._offset = max(target, self._after + 1 / self._fs - float(seconds[0]))
            return seconds + self._offset
        limit = MAX_SLEW * duration
        change = float(np.clip((target - self._offset) * duration / SETTLE_S, -limit, limit))
        ramp = self._offset + change * np.arange(1, len(numbers) + 1) / len(numbers)
        self._offset += change
        return seconds + ramp
