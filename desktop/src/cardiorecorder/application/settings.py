"""What the user set up on this computer: preferences, headsets, electrode wiring.

Wiring is remembered by channel label, not by position, so a changed channel set can't silently
point at the wrong electrode.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from enum import Enum

from cardiorecorder.application.messages import StreamUse
from cardiorecorder.domain.streams import DiscoveredStream
from cardiorecorder.processing.ecg.leads import (
    EcgSetup,
    Electrode,
    Lead,
    SingleLead,
    TwelveLeadSetup,
)


class Theme(Enum):
    SYSTEM = "system"
    LIGHT = "light"
    DARK = "dark"


@dataclass(frozen=True, slots=True)
class SavedSingleLead:
    plus: str
    minus: str | None


@dataclass(frozen=True, slots=True)
class SavedTwelveLead:
    electrodes: dict[Electrode, str]
    detection: Lead


SavedEcg = SavedSingleLead | SavedTwelveLead


@dataclass(frozen=True, slots=True)
class Settings:
    language: str = ""
    """Language code; empty = same as the computer."""
    theme: Theme = Theme.SYSTEM
    ecg: Mapping[str, SavedEcg] = field(default_factory=dict)
    rates: Mapping[str, int] = field(default_factory=dict)
    """Sample rate (Hz) chosen for a Bluetooth headset."""
    channel_names: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    """Electrode names given to the channels of a Bluetooth headset."""

    # ------------------------------------------------------------ headsets
    def configured(self, stream: DiscoveredStream) -> DiscoveredStream:
        """The headset with the sample rate and channel names chosen here."""
        rate = self.rates.get(stream.key, stream.nominal_srate)
        names = self.channel_names.get(stream.key, ())
        return replace(
            stream,
            nominal_srate=float(rate if rate in stream.sample_rates else stream.nominal_srate),
            channel_labels=names if len(names) == stream.channel_count else stream.channel_labels,
        )

    def use(self, stream: DiscoveredStream) -> StreamUse:
        """The stream with its electrode wiring."""
        return StreamUse(stream, self.ecg_setup(stream))

    def with_rate(self, stream: DiscoveredStream, rate: int) -> "Settings":
        return replace(self, rates={**self.rates, stream.key: rate})

    def with_channel_names(self, stream: DiscoveredStream, names: tuple[str, ...]) -> "Settings":
        return replace(self, channel_names={**self.channel_names, stream.key: names})

    # ----------------------------------------------------------------- ECG
    def ecg_setup(self, stream: DiscoveredStream, twelve_lead: bool | None = None) -> EcgSetup:
        """Saved wiring in the wanted mode (None: whatever was saved), or a sensible default."""
        labels = stream.labels
        saved = self._saved_ecg(stream)
        if twelve_lead is None:
            named = {c.lower() for c in labels} >= {"la", "ll"}
            twelve_lead = isinstance(saved, TwelveLeadSetup) or (saved is None and named)
        if saved is not None and isinstance(saved, TwelveLeadSetup) == twelve_lead:
            return saved
        default = TwelveLeadSetup.default(labels) if twelve_lead else None
        return default or SingleLead.default(stream.channel_count)

    def _saved_ecg(self, stream: DiscoveredStream) -> EcgSetup | None:
        saved, labels = self.ecg.get(stream.key), stream.labels
        if isinstance(saved, SavedTwelveLead):
            return TwelveLeadSetup.from_labels(saved.electrodes, labels, saved.detection)
        if saved is None or saved.plus not in labels:
            return None
        if saved.minus is None:
            return SingleLead(labels.index(saved.plus))
        # A missing − electrode must not silently become "against the reference".
        if saved.minus not in labels or saved.minus == saved.plus:
            return None
        return SingleLead(labels.index(saved.plus), labels.index(saved.minus))

    def with_ecg(self, stream: DiscoveredStream, setup: EcgSetup) -> "Settings":
        labels = stream.labels
        saved: SavedEcg
        if isinstance(setup, TwelveLeadSetup):
            saved = SavedTwelveLead(setup.labels(labels), setup.detection)
        else:
            minus = None if setup.minus is None else labels[setup.minus]
            saved = SavedSingleLead(labels[setup.plus], minus)
        return replace(self, ecg={**self.ecg, stream.key: saved})
