"""Ports: finding data streams, reading them, and headsets this app connects to itself."""

from typing import Protocol

from cardiorecorder.domain.battery import Battery
from cardiorecorder.domain.streams import DiscoveredStream, SampleChunk


class OpenStream(Protocol):
    """A connected stream. Data is collected in the background; no method blocks for long."""

    def read(self) -> list[SampleChunk]:
        """Everything received since the last call."""
        ...

    def clock_offsets(self) -> list[tuple[float, float]]:
        """New clock measurements `(time on the sender's clock, offset to ours)`; raw mode only."""
        ...

    @property
    def error(self) -> str:
        """Why the stream ended for good; empty while it is fine."""
        ...

    def close(self) -> None: ...


class StreamSource(Protocol):
    def discover(self, timeout_s: float) -> list[DiscoveredStream]:
        """All streams visible within `timeout_s` seconds. Blocks; may run in any thread."""
        ...

    def open(self, stream: DiscoveredStream, raw: bool = False) -> OpenStream:
        """Starts reading. `raw`: time stamps as sent (for recording), else on our clock,
        without jitter."""
        ...

    def clock(self) -> float:
        """Now, in seconds on the clock of the time stamps."""
        ...


class Headsets(Protocol):
    """What only a headset connected by this app can tell."""

    @property
    def problem(self) -> str:
        """Why the last search could not use Bluetooth; empty when it could."""
        ...

    def impedance(self, stream: DiscoveredStream) -> OpenStream:
        """Measures the electrodes instead of the signal: the samples are in kΩ."""
        ...

    def battery(self, stream: DiscoveredStream) -> Battery | None:
        """None when unknown."""
        ...

    def batteries(self) -> dict[str, Battery]:
        """All connected headsets by name."""
        ...
