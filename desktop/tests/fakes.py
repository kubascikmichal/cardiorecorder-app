"""Simulated streams on a clock the test moves, so minutes of data take milliseconds."""

from collections.abc import Callable

import numpy as np

from cardiorecorder.domain.streams import DiscoveredStream, SampleChunk

Generate = Callable[[np.ndarray], np.ndarray]
START = 5000.0


def stream(name: str, labels: tuple[str, ...], fs: float) -> DiscoveredStream:
    return DiscoveredStream(
        name, "ECG", f"id-{name}", "pc", len(labels), fs, "float32", labels, "uV"
    )


class FakeInlet:
    def __init__(self, source: "FakeSource", s: DiscoveredStream, raw: bool) -> None:
        self._source, self._stream, self._raw = source, s, raw
        self._sent = int((source.now - START) * s.nominal_srate)
        self._offset_sent = False
        self.closed = False
        self.error = ""

    def read(self) -> list[SampleChunk]:
        s = self._stream
        if s.name in self._source.silent:
            return []
        t = np.arange(self._sent, int((self._source.now - START) * s.nominal_srate))
        self._sent += len(t)
        t = t / s.nominal_srate
        shift = self._source.remote_offset if self._raw else 0.0
        return [SampleChunk(START + t - shift, self._source.generate[s.name](t))] if len(t) else []

    def clock_offsets(self) -> list[tuple[float, float]]:
        if self._offset_sent or not self._raw:
            return []
        self._offset_sent = True
        offset = self._source.remote_offset
        return [(self._source.now - offset, offset)]

    def close(self) -> None:
        self.closed = True


class FakeSource:
    def __init__(self, generate: dict[str, Generate], streams: list[DiscoveredStream]) -> None:
        self.generate, self.streams = generate, streams
        self.now = START
        self.remote_offset = 0.0
        """Our clock minus the sender's clock."""
        self.silent: set[str] = set()
        self.inlets: list[FakeInlet] = []

    def clock(self) -> float:
        return self.now

    def discover(self, timeout_s: float) -> list[DiscoveredStream]:
        return self.streams

    def open(self, s: DiscoveredStream, raw: bool = False) -> FakeInlet:
        self.inlets.append(FakeInlet(self, s, raw))
        return self.inlets[-1]
