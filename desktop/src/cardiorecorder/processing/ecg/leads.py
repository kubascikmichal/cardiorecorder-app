"""ECG leads derived from the channels of a stream; same for live data and recordings."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import Enum
from typing import Any

import numpy as np
from numpy.typing import NDArray

from cardiorecorder.processing.filters import Floats


class Lead(Enum):
    """The 12 standard ECG leads."""

    I = "I"  # noqa: E741 - standard lead name
    II = "II"
    III = "III"
    AVR = "aVR"
    AVL = "aVL"
    AVF = "aVF"
    V1 = "V1"
    V2 = "V2"
    V3 = "V3"
    V4 = "V4"
    V5 = "V5"
    V6 = "V6"

    @property
    def is_limb(self) -> bool:
        return not self.value.startswith("V")


class Electrode(Enum):
    """Electrodes of a 12-lead ECG measured against the headset's reference on the right arm (RA).

    The bias electrode goes on the right leg (RL). Eight channels are enough.
    """

    LA = "LA"
    LL = "LL"
    V1 = "V1"
    V2 = "V2"
    V3 = "V3"
    V4 = "V4"
    V5 = "V5"
    V6 = "V6"


@dataclass(frozen=True, slots=True)
class SingleLead:
    """`plus - minus`, or `plus` against the headset's reference electrode when `minus` is None."""

    plus: int
    minus: int | None = None

    def label(self, channels: Sequence[str]) -> str:
        return channels[self.plus] + ("" if self.minus is None else f" − {channels[self.minus]}")

    def lead_names(self, channels: Sequence[str]) -> tuple[str, ...]:
        return (self.label(channels),)

    @property
    def lead_count(self) -> int:
        return 1

    @property
    def detection_lead(self) -> int:
        return 0

    @property
    def standard_leads(self) -> tuple[Lead, ...] | None:
        return None

    def derive(self, data: NDArray[Any]) -> Floats:
        x = data.astype(np.float64)
        lead: Floats = x[:, [self.plus]]
        return lead if self.minus is None else lead - x[:, [self.minus]]

    def check(self, channel_count: int) -> None:
        for c in (self.plus, self.minus):
            if c is not None and not 0 <= c < channel_count:
                raise ValueError(f"lead {self} outside {channel_count} channels")

    @staticmethod
    def default(channel_count: int) -> "SingleLead":
        """First two channels as a bipolar pair, or the only channel."""
        return SingleLead(0, 1) if channel_count >= 2 else SingleLead(0)


@dataclass(frozen=True, slots=True)
class TwelveLeadSetup:
    """12-lead ECG from electrodes measured against RA (the headset reference):

        I = LA          II = LL          III = LL - LA
        aVR = -(LA + LL)/2     aVL = LA - LL/2     aVF = LL - LA/2
        Vn = Vn - (LA + LL)/3  (Wilson central terminal)

    `channel` maps electrodes to stream channels. LA and LL are required; missing chest
    electrodes leave their V lead out.
    """

    channel: dict[Electrode, int]
    detection: Lead = Lead.II

    def __post_init__(self) -> None:
        if Electrode.LA not in self.channel or Electrode.LL not in self.channel:
            raise ValueError("12-lead ECG needs LA and LL")

    @property
    def standard_leads(self) -> tuple[Lead, ...]:
        return tuple(x for x in Lead if x.is_limb or Electrode(x.value) in self.channel)

    @property
    def lead_count(self) -> int:
        return len(self.standard_leads)

    @property
    def detection_lead(self) -> int:
        leads = self.standard_leads
        return leads.index(self.detection) if self.detection in leads else 0

    def lead_names(self, channels: Sequence[str]) -> tuple[str, ...]:
        return tuple(x.value for x in self.standard_leads)

    def derive(self, data: NDArray[Any]) -> Floats:
        x = data.astype(np.float64)
        la, ll = x[:, self.channel[Electrode.LA]], x[:, self.channel[Electrode.LL]]
        chest = [self.channel[Electrode(v.value)] for v in self.standard_leads if not v.is_limb]
        limb = np.column_stack((la, ll, ll - la, -(la + ll) / 2, la - ll / 2, ll - la / 2))
        return np.hstack((limb, x[:, chest] - ((la + ll) / 3)[:, None]))

    def check(self, channel_count: int) -> None:
        used = list(self.channel.values())
        if any(not 0 <= c < channel_count for c in used):
            raise ValueError(f"electrode outside {channel_count} channels")
        if len(set(used)) != len(used):
            raise ValueError("two electrodes on one channel")

    def labels(self, channels: Sequence[str]) -> dict[Electrode, str]:
        """Electrode -> channel label, for saving and for the recording header."""
        return {e: channels[c] for e, c in self.channel.items()}

    @staticmethod
    def default(channels: Sequence[str]) -> "TwelveLeadSetup | None":
        """By labels that name the electrodes, else in the order LA, LL, V1…V6."""
        lower = [c.lower() for c in channels]
        named = {e: lower.index(e.value.lower()) for e in Electrode if e.value.lower() in lower}
        if Electrode.LA in named and Electrode.LL in named:
            return TwelveLeadSetup(named)
        if len(channels) < 2:
            return None
        return TwelveLeadSetup({e: i for i, e in enumerate(Electrode) if i < len(channels)})

    @staticmethod
    def from_labels(
        labels: Mapping[Electrode, str], channels: Sequence[str], detection: Lead = Lead.II
    ) -> "TwelveLeadSetup | None":
        """From saved electrode -> channel labels; None if LA or LL can't be found."""
        found = {e: channels.index(name) for e, name in labels.items() if name in channels}
        if Electrode.LA not in found or Electrode.LL not in found:
            return None
        return TwelveLeadSetup(found, detection)


EcgSetup = SingleLead | TwelveLeadSetup
