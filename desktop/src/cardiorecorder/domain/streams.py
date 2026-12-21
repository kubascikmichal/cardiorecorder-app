"""Stream descriptors and sample chunks shared by all layers."""

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray


@dataclass(frozen=True, slots=True)
class DiscoveredStream:
    """A headset seen over Bluetooth, before it is connected."""

    name: str
    type: str
    source_id: str
    hostname: str
    channel_count: int
    nominal_srate: float
    channel_format: str
    channel_labels: tuple[str, ...] = ()
    unit: str = ""
    sample_rates: tuple[int, ...] = ()
    """Rates (Hz) to choose from; `nominal_srate` is the chosen one."""

    @property
    def labels(self) -> tuple[str, ...]:
        """Channel labels; numbers from 1 when there are none (or a wrong count)."""
        if len(self.channel_labels) == self.channel_count:
            return self.channel_labels
        return tuple(str(i + 1) for i in range(self.channel_count))

    @property
    def key(self) -> str:
        """Stable ID for remembered settings (streams without a source_id fall back to the name)."""
        return self.source_id or f"{self.hostname}/{self.name}"


@dataclass(frozen=True, slots=True, eq=False)
class SampleChunk:
    """Consecutive samples: `data[sample, channel]`, one timestamp (s) per sample."""

    timestamps: NDArray[np.float64]
    data: NDArray[np.float32]

    def __post_init__(self) -> None:
        if self.data.ndim != 2 or len(self.data) != len(self.timestamps):
            raise ValueError(f"data {self.data.shape} does not fit {len(self.timestamps)} samples")

    @property
    def sample_count(self) -> int:
        return len(self.timestamps)

    @property
    def channel_count(self) -> int:
        return int(self.data.shape[1])
