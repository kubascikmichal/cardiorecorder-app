"""Charge of a headset, its battery curve learned from use, and how long it will last."""

import math
from collections.abc import Mapping
from dataclasses import dataclass

Curve = Mapping[int, float]
"""For each percent, the seconds from reaching it to the next drop."""

MIN_DROPS = 3
"""So many percent, and seconds, must be measured before they are trusted."""
MIN_SPAN_S = 600.0
WINDOW = 20
"""The present drain is that of the last so many percent."""
RISE = 2
"""A level this much higher means charging or another battery; less is only noise."""
NEW_SHARE = 0.3
"""Weight of this discharge against the earlier ones: batteries age slowly."""
PACE = (0.5, 2.0)
"""Limits for how much faster or slower than usual a headset can drain (rate, channels)."""
ALERTS = ((20, 30), (10, 15), (5, 5))
"""An alert at so many percent, or so many minutes before the end, whichever is first."""


@dataclass(frozen=True, slots=True)
class Battery:
    percent: int
    charging: bool = False
    minutes_left: int | None = None
    """Estimate, rounded down; None until the drain is known."""
    alert: int = 0
    """How many of the `ALERTS` were reached; doesn't go back until the headset is charged."""


def _rounded(minutes: float) -> int:
    """No more exact than the estimate can be."""
    step = 5 if minutes < 60 else 15 if minutes < 180 else 30
    return max(0, int(minutes // step * step))


class BatteryForecast:
    """Measures as long as levels come in, and learns the curve from every discharge.

    Levels are whole percent, so only the moments when they drop are exact: a percent counts
    when both its start and its end were seen. Percent never seen yet are taken as average."""

    def __init__(self, learned: Curve | None = None) -> None:
        self._learned = dict(learned or {})  # from earlier discharges
        self._now: dict[int, float] = {}  # this discharge, in the order measured
        self._level: int | None = None
        self._since = 0.0
        self._exact = False  # `_since` is the moment of a drop
        self._charging = False
        self._alert, self._alert_level = 0, 0

    @property
    def curve(self) -> dict[int, float]:
        """Everything learned so far, to be kept for the next time."""
        merged = dict(self._learned)
        for level, seconds in self._now.items():
            old = merged.get(level, seconds)
            merged[level] = old + NEW_SHARE * (seconds - old)
        return merged

    def interrupt(self) -> None:
        """The headset was away: what it used meanwhile says nothing about its drain."""
        self._start_again()
        self._level = None

    def _start_again(self) -> None:
        self._learned, self._now = self.curve, {}

    def add(self, now: float, percent: int, charging: bool) -> None:
        if charging or percent >= self._alert_level + RISE:
            self._alert = 0
        if not self._alert:
            self._alert_level = percent
        level = self._level
        if charging or self._charging or level is None or percent >= level + RISE:
            self._start_again()
            self._level, self._since, self._exact = percent, now, False
        elif percent < level:
            if self._exact:
                each = (now - self._since) / (level - percent)
                self._now |= dict.fromkeys(range(level, percent, -1), each)
            self._level, self._since, self._exact = percent, now, True
        self._charging = charging

    def state(self, now: float) -> Battery | None:
        """None before the first level."""
        if self._level is None:
            return None
        if self._charging:
            return Battery(self._level, True)
        minutes = self._seconds_left(self._level, now) / 60
        reached = sum(self._level <= p or minutes <= m for p, m in ALERTS)
        if reached > self._alert:
            self._alert, self._alert_level = reached, self._level
        left = None if math.isinf(minutes) else _rounded(minutes)
        return Battery(self._level, False, left, self._alert)

    def _seconds_left(self, level: int, now: float) -> float:
        elapsed = now - self._since
        recent = dict(list(self._now.items())[-WINDOW:])
        pace = 1.0
        if _enough(recent):
            mean = _mean(recent)
            # The next drop is still to come: when it is overdue, the drain has become slower.
            present = max(mean, (sum(recent.values()) + elapsed) / (len(recent) + 1))
            known = {i: s for i, s in recent.items() if i in self._learned}
            if _enough(known):
                usual = sum(self._learned[i] for i in known)
                pace = sum(known.values()) / usual * present / mean
                pace = min(max(pace, PACE[0]), PACE[1])
            unknown = present / pace
        elif _enough(self._learned):
            unknown = _mean(self._learned)
        else:
            return math.inf
        steps = [self._learned.get(i, unknown) * pace for i in range(1, level + 1)]
        return sum(steps) - min(elapsed, steps[-1])


def _enough(measured: Curve) -> bool:
    return len(measured) >= MIN_DROPS and sum(measured.values()) >= MIN_SPAN_S


def _mean(measured: Curve) -> float:
    return sum(measured.values()) / len(measured)
