"""Automatic findings: measurements outside limits and rhythm patterns, collected into episodes.

Something worth a look by a qualified person, **not a diagnosis**.
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from enum import Enum


@dataclass(frozen=True, slots=True)
class EcgLimits:
    """Common adult reference values, placeholders to be agreed with the clinicians.

    Units: µV, ms, bpm, degrees.
    """

    tachycardia_bpm: float = 100.0
    bradycardia_bpm: float = 50.0
    rate_seconds: float = 10.0
    """A rate must stay outside its limits this long to be reported."""
    pause_seconds: float = 2.0
    pr_long_ms: float = 200.0
    pr_short_ms: float = 120.0
    qrs_wide_ms: float = 120.0
    qtc_long_ms: float = 470.0
    qtc_short_ms: float = 340.0
    axis_left_deg: float = -30.0
    axis_right_deg: float = 90.0
    st_elevation_uv: float = 100.0
    st_elevation_v2v3_uv: float = 200.0
    """V2 and V3 have higher ST in healthy people."""
    st_depression_uv: float = 50.0
    low_voltage_uv: float = 500.0
    sokolow_lyon_uv: float = 3500.0
    frequent_ectopy_pct: float = 10.0
    """Premature or wide beats above this % of all beats in the last minute."""


class Severity(Enum):
    NOTE = 0
    REVIEW = 1


class FindingKind(Enum):
    LEAD_SIGNAL = "lead_signal"
    ARM_ELECTRODES_SWAPPED = "arm_electrodes_swapped"
    FAST_RATE = "fast_rate"
    SLOW_RATE = "slow_rate"
    PAUSE = "pause"
    IRREGULAR_RHYTHM = "irregular_rhythm"
    NO_P_WAVE = "no_p_wave"
    PREMATURE_BEATS = "premature_beats"
    WIDE_BEATS = "wide_beats"
    WIDE_BEAT_RUN = "wide_beat_run"
    FREQUENT_ECTOPY = "frequent_ectopy"
    LONG_PR = "long_pr"
    SHORT_PR = "short_pr"
    WIDE_QRS = "wide_qrs"
    LONG_QTC = "long_qtc"
    SHORT_QTC = "short_qtc"
    LEFT_AXIS = "left_axis"
    RIGHT_AXIS = "right_axis"
    EXTREME_AXIS = "extreme_axis"
    ST_ELEVATION = "st_elevation"
    ST_DEPRESSION = "st_depression"
    LOW_VOLTAGE = "low_voltage"
    HIGH_VOLTAGE = "high_voltage"

    @property
    def is_event(self) -> bool:
        """Counted occurrences (beats, pauses) rather than a condition that lasts."""
        return self in _EVENTS


_EVENTS = {
    FindingKind.PAUSE,
    FindingKind.PREMATURE_BEATS,
    FindingKind.WIDE_BEATS,
    FindingKind.WIDE_BEAT_RUN,
}
_LOWER_IS_WORSE = {
    FindingKind.SLOW_RATE,
    FindingKind.SHORT_PR,
    FindingKind.SHORT_QTC,
    FindingKind.LEFT_AXIS,
    FindingKind.ST_DEPRESSION,
    FindingKind.LOW_VOLTAGE,
}
_ORDER = {kind: i for i, kind in enumerate(FindingKind)}


@dataclass(frozen=True, slots=True)
class Finding:
    kind: FindingKind
    severity: Severity
    start: float
    end: float
    """Last time it was seen."""
    value: float | None
    """Worst value seen (unit depends on `kind`)."""
    leads: tuple[str, ...] = ()
    count: int = 1
    active: bool = True


def _worse(kind: FindingKind, a: float | None, b: float | None) -> float | None:
    if a is None or b is None:
        return b if a is None else a
    return min(a, b) if kind in _LOWER_IS_WORSE else max(a, b)


def _extend(
    f: Finding, t: float, value: float | None, leads: Sequence[str], severity: Severity
) -> Finding:
    return replace(
        f,
        end=t,
        value=_worse(f.kind, f.value, value),
        leads=tuple(dict.fromkeys((*f.leads, *leads))),
        severity=max(f.severity, severity, key=lambda s: s.value),
    )


class FindingTracker:
    """Conditions (`state`) open an episode that closes after `hold_seconds` without them, and are
    reported only after `min_seconds`. Events within `merge_seconds` are counted in one episode."""

    def __init__(self, hold_seconds: float = 12.0, merge_seconds: float = 60.0) -> None:
        self._hold = hold_seconds
        self._merge = merge_seconds
        self._open: dict[FindingKind, tuple[Finding, float]] = {}
        self._closed: list[Finding] = []

    def state(
        self,
        kind: FindingKind,
        t: float,
        present: bool,
        value: float | None = None,
        *,
        leads: Sequence[str] = (),
        severity: Severity = Severity.REVIEW,
        min_seconds: float = 0.0,
    ) -> None:
        """Reports whether `kind` holds at time `t`."""
        entry = self._open.get(kind)
        if present:
            if entry is None:
                new = Finding(kind, severity, t, t, value, tuple(leads))
                self._open[kind] = (new, min_seconds)
            else:
                self._open[kind] = (_extend(entry[0], t, value, leads, severity), entry[1])
        elif entry is not None and t - entry[0].end > self._hold:
            self._close(kind)

    def event(
        self,
        kind: FindingKind,
        t: float,
        value: float | None = None,
        severity: Severity = Severity.NOTE,
    ) -> None:
        """Something happened at `t` (a pause, a premature beat)."""
        entry = self._open.get(kind)
        if entry is not None and t - entry[0].end <= self._merge:
            f = _extend(entry[0], t, value, (), severity)
            self._open[kind] = (replace(f, count=f.count + 1), entry[1])
            return
        self._close(kind)
        self._open[kind] = (Finding(kind, severity, t, t, value), 0.0)

    def tick(self, t: float) -> None:
        """Closes old event episodes; call regularly."""
        for kind, (f, _) in list(self._open.items()):
            if kind.is_event and t - f.end > self._merge:
                self._close(kind)

    def finish(self) -> None:
        for kind in list(self._open):
            self._close(kind)

    def _close(self, kind: FindingKind) -> None:
        entry = self._open.pop(kind, None)
        if entry is not None and entry[0].end - entry[0].start >= entry[1]:
            self._closed.append(replace(entry[0], active=False))

    @property
    def active(self) -> list[Finding]:
        """Ongoing findings that lasted long enough, most severe first."""
        current = [f for f, least in self._open.values() if f.end - f.start >= least]
        return sorted(current, key=lambda f: (-f.severity.value, _ORDER[f.kind]))

    def is_active(self, kind: FindingKind) -> bool:
        return any(f.kind is kind for f in self.active)

    @property
    def all(self) -> list[Finding]:
        """Everything, oldest first."""
        return sorted(self._closed + self.active, key=lambda f: f.start)
