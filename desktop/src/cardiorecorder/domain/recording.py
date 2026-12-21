"""Recordings: what an XDF file contains, independent of how it is read or written."""

import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from enum import Enum

import numpy as np
from numpy.typing import NDArray

MARKER_TYPE = "Markers"


@dataclass(frozen=True, slots=True)
class Marker:
    time: float
    """Seconds on the recording clock."""
    text: str


@dataclass(frozen=True, slots=True)
class ChannelInfo:
    label: str
    unit: str = ""
    type: str = ""


@dataclass(frozen=True, slots=True)
class StreamInfo:
    """What an XDF stream header says. `desc_xml`: extra elements inside `<desc>`."""

    name: str
    type: str
    channel_count: int
    nominal_srate: float
    channel_format: str
    source_id: str
    channels: tuple[ChannelInfo, ...] = ()
    desc_xml: str = ""
    created_at: float = 0.0
    hostname: str = ""

    @property
    def labels(self) -> tuple[str, ...]:
        if len(self.channels) == self.channel_count:
            return tuple(c.label for c in self.channels)
        return tuple(str(i + 1) for i in range(self.channel_count))


@dataclass(frozen=True, slots=True, eq=False)
class RecordedStream:
    """Numeric data as `data[sample, channel]`, or one string per sample (markers)."""

    info: StreamInfo
    timestamps: NDArray[np.float64]
    data: NDArray[np.float32]
    strings: tuple[str, ...] = ()
    metadata: ET.Element | None = None
    """The `<neurorehab>` element of the header (ECG wiring), if any."""

    @property
    def sample_count(self) -> int:
        return len(self.timestamps)


@dataclass(frozen=True, slots=True, eq=False)
class Recording:
    streams: tuple[RecordedStream, ...]
    """Signal streams with data (no markers)."""
    markers: tuple[Marker, ...]
    start: float
    """Recording clock at the start (s)."""
    truncated: bool = False
    """The file ends early (crash, power loss); data up to there is kept."""

    @property
    def duration(self) -> float:
        ends = [float(s.timestamps[-1]) for s in self.streams]
        return max(ends, default=self.start) - self.start


class SessionStatus(Enum):
    RECORDING = "recording"
    FINISHED = "finished"
    INTERRUPTED = "interrupted"


@dataclass(frozen=True, slots=True)
class StreamSummary:
    name: str
    type: str
    source_id: str
    channels: int
    srate: float
    samples: int


@dataclass(frozen=True, slots=True)
class SessionInfo:
    """Summary of a recording (`session.json`). The XDF file is the source of truth."""

    id: str
    label: str = ""
    note: str = ""
    created: str = ""
    """ISO-8601 with offset, wall clock at the start."""
    status: SessionStatus = SessionStatus.FINISHED
    software: str = ""
    device: str = ""
    duration_s: float = 0.0
    streams: tuple[StreamSummary, ...] = field(default=())
    bytes: int = 0
    sha256: str = ""
    markers: int = 0
    is_example: bool = False
