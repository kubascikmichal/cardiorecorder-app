"""What the UI process and the engine process tell each other.

Commands go UI -> engine, events engine -> UI. Everything is immutable and carries all it needs,
so the engine keeps no settings of its own.
"""

from dataclasses import dataclass, field
from enum import Enum

import numpy as np
from numpy.typing import NDArray

from cardiorecorder.domain.battery import Battery
from cardiorecorder.domain.engine import Heartbeat
from cardiorecorder.domain.recording import SessionInfo
from cardiorecorder.domain.streams import DiscoveredStream
from cardiorecorder.processing.ecg.findings import EcgLimits, Finding
from cardiorecorder.processing.ecg.hrv import HrvSummary
from cardiorecorder.processing.ecg.leads import EcgSetup, Lead
from cardiorecorder.processing.ecg.measurements import EcgMeasurements
from cardiorecorder.processing.ecg.processor import BeatClass, EcgQuality
from cardiorecorder.processing.ecg.rhythm import RhythmIrregularity


def _no_values() -> NDArray[np.float64]:
    return np.zeros(0)


@dataclass(frozen=True, slots=True)
class StreamUse:
    """A stream together with its electrode wiring."""

    stream: DiscoveredStream
    ecg_setup: EcgSetup | None = None


# ------------------------------------------------------------------ commands


@dataclass(frozen=True, slots=True)
class Search:
    pass


@dataclass(frozen=True, slots=True)
class ShowSignal:
    """Live signal of one stream; None stops it."""

    use: StreamUse | None


@dataclass(frozen=True, slots=True)
class ShowImpedance:
    """Electrode impedance of one headset instead of its live signal; None stops it."""

    stream: DiscoveredStream | None


@dataclass(frozen=True, slots=True)
class StartRecording:
    label: str
    note: str
    streams: tuple[StreamUse, ...]


@dataclass(frozen=True, slots=True)
class StopRecording:
    pass


@dataclass(frozen=True, slots=True)
class AddMarker:
    text: str


@dataclass(frozen=True, slots=True)
class StartEcg:
    use: StreamUse


@dataclass(frozen=True, slots=True)
class StopEcg:
    pass


Command = (
    Search
    | ShowSignal
    | ShowImpedance
    | StartRecording
    | StopRecording
    | AddMarker
    | StartEcg
    | StopEcg
)

# -------------------------------------------------------------------- events


@dataclass(frozen=True, slots=True)
class SearchResult:
    streams: tuple[DiscoveredStream, ...]
    error: str = ""
    bluetooth_error: str = ""
    """Bluetooth could not be used."""


@dataclass(frozen=True, slots=True, eq=False)
class SignalData:
    """New samples of the stream shown live. May be dropped when the UI is busy."""

    stream: DiscoveredStream
    timestamps: NDArray[np.float64]
    data: NDArray[np.float32]


class LinkState(Enum):
    """Whether a stream delivers data."""

    CONNECTING = "connecting"
    OK = "ok"
    NO_DATA = "no_data"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class SignalStatus:
    stream: DiscoveredStream | None = None
    link: LinkState = LinkState.CONNECTING
    error: str = ""
    battery: Battery | None = None
    """Of a Bluetooth headset."""


@dataclass(frozen=True, slots=True)
class BatteryStatus:
    """All connected Bluetooth headsets by name, whatever they are used for."""

    headsets: tuple[tuple[str, Battery], ...] = ()


@dataclass(frozen=True, slots=True)
class ImpedanceStatus:
    stream: DiscoveredStream | None = None
    kohm: tuple[float, ...] = ()
    """One value per channel; empty until the first measurement."""
    link: LinkState = LinkState.CONNECTING
    error: str = ""


@dataclass(frozen=True, slots=True)
class RecordedStreamStatus:
    name: str
    samples: int
    link: LinkState


@dataclass(frozen=True, slots=True)
class RecordingStatus:
    """State of the recording; `id` is empty when nothing is recorded."""

    id: str = ""
    label: str = ""
    elapsed_s: float = 0.0
    bytes: int = 0
    markers: int = 0
    streams: tuple[RecordedStreamStatus, ...] = ()
    error: str = ""


@dataclass(frozen=True, slots=True)
class RecordingFinished:
    session: SessionInfo


@dataclass(frozen=True, slots=True, eq=False)
class EcgTrace:
    """New samples of the filtered leads. May be dropped when the UI is busy."""

    times: NDArray[np.float64]
    leads: NDArray[np.float32]


@dataclass(frozen=True, slots=True, eq=False)
class EcgStatus:
    running: bool = False
    stream: DiscoveredStream | None = None
    lead_names: tuple[str, ...] = ()
    standard_leads: tuple[Lead, ...] | None = None
    detection_lead: int = 0
    link: LinkState = LinkState.CONNECTING
    error: str = ""
    quality: EcgQuality = EcgQuality.STARTING
    lead_quality: tuple[EcgQuality, ...] = ()
    heart_rate: float | None = None
    beat_times: NDArray[np.float64] = field(default_factory=_no_values)
    beat_rr: NDArray[np.float64] = field(default_factory=_no_values)
    """RR interval before each beat (s); NaN when unknown."""
    class_counts: dict[BeatClass, int] = field(default_factory=dict)
    hrv_recent: HrvSummary | None = None
    hrv_all: HrvSummary | None = None
    irregularity: RhythmIrregularity | None = None
    measurements: EcgMeasurements | None = None
    active_findings: tuple[Finding, ...] = ()
    findings: tuple[Finding, ...] = ()
    limits: EcgLimits = field(default_factory=EcgLimits)
    start_time: float = 0.0


@dataclass(frozen=True, slots=True)
class ExamplesReady:
    error: str = ""


Event = (
    Heartbeat
    | SearchResult
    | SignalData
    | SignalStatus
    | BatteryStatus
    | ImpedanceStatus
    | RecordingStatus
    | RecordingFinished
    | EcgTrace
    | EcgStatus
    | ExamplesReady
)

DROPPABLE = (SignalData, EcgTrace, Heartbeat)
