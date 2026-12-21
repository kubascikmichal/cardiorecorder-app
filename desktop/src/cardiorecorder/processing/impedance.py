"""Traffic light for electrode impedance, with the same limits as in the tablet app."""

import math
from dataclasses import dataclass
from enum import Enum


class ImpedanceLevel(Enum):
    GOOD = "good"
    FAIR = "fair"
    POOR = "poor"
    NO_CONTACT = "no_contact"


@dataclass(frozen=True, slots=True)
class ImpedanceLimits:
    """In kΩ. Placeholders: compare them with BrainAccess Board on the real electrodes."""

    good_below: float
    fair_below: float
    no_contact_above: float

    def level(self, kohm: float) -> ImpedanceLevel:
        if math.isnan(kohm) or kohm >= self.no_contact_above:
            return ImpedanceLevel.NO_CONTACT
        if kohm < self.good_below:
            return ImpedanceLevel.GOOD
        return ImpedanceLevel.FAIR if kohm < self.fair_below else ImpedanceLevel.POOR


GEL = ImpedanceLimits(20.0, 50.0, 1000.0)
"""Gelled ECG electrodes."""
