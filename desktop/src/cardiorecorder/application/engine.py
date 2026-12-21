"""The engine: live signal, ECG analysis and recording.

One thread owns everything: `handle` takes a command, `tick` moves data and time forward.
Streams and the recorder do their waiting in threads of their own, so a slow network or disk
doesn't stop the analysis.
"""

import math
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field, replace

import numpy as np

from cardiorecorder.application.messages import (
    AddMarker,
    BatteryStatus,
    Command,
    EcgStatus,
    EcgTrace,
    Event,
    ImpedanceStatus,
    LinkState,
    RecordedStreamStatus,
    RecordingFinished,
    RecordingStatus,
    Search,
    SearchResult,
    ShowImpedance,
    ShowSignal,
    SignalData,
    SignalStatus,
    StartEcg,
    StartRecording,
    StopEcg,
    StopRecording,
    StreamUse,
)
from cardiorecorder.application.ports.storage import Recorder
from cardiorecorder.application.ports.streams import Headsets, OpenStream, StreamSource
from cardiorecorder.domain.battery import Battery
from cardiorecorder.domain.recording import ChannelInfo, StreamInfo
from cardiorecorder.domain.streams import DiscoveredStream, SampleChunk
from cardiorecorder.processing.ecg.leads import SingleLead
from cardiorecorder.processing.ecg.processor import EcgProcessor
from cardiorecorder.processing.stream_metadata import metadata_xml

DISCOVERY_SECONDS = 2.0
CONNECT_SECONDS = 30.0
"""Finding and connecting a headset can take this long."""
NO_DATA_SECONDS = 2.0
RECORDING_STATUS_SECONDS = 0.5
HRV_RECENT_SECONDS = 60.0
MAX_BEATS = 5000
"""Beats sent for the tachogram and Poincaré plot (about 1 h at 80/min)."""

Emit = Callable[[Event], None]
OnChunk = Callable[[SampleChunk], None]


def describe(use: StreamUse, created_at: float) -> StreamInfo:
    """XDF header of a recorded stream, with the electrode wiring offline analysis needs."""
    s = use.stream
    unit = "microvolts" if s.unit.lower() in {"uv", "µv", "μv", "microvolt"} else s.unit
    return StreamInfo(
        name=s.name,
        type="ECG",
        channel_count=s.channel_count,
        nominal_srate=s.nominal_srate,
        channel_format="float32",
        source_id=s.source_id,
        channels=tuple(ChannelInfo(c, unit, "ECG") for c in s.labels),
        desc_xml=metadata_xml(s.labels, use.ecg_setup),
        created_at=created_at,
        hostname=s.hostname,
    )


class _Link:
    """One open stream and how it is doing."""

    def __init__(
        self, stream: DiscoveredStream, inlet: OpenStream, clock: Callable[[], float]
    ) -> None:
        self.stream = stream
        self._inlet, self._clock = inlet, clock
        self._last = clock()
        self._had_data = False

    def read(self) -> list[SampleChunk]:
        chunks = [c for c in self._inlet.read() if c.sample_count > 0]
        if chunks:
            self._last = self._clock()
            self._had_data = True
        return chunks

    def clock_offsets(self) -> list[tuple[float, float]]:
        return self._inlet.clock_offsets()

    @property
    def error(self) -> str:
        return self._inlet.error

    @property
    def state(self) -> LinkState:
        if self._inlet.error:
            return LinkState.FAILED
        # Streams without a fixed rate (events) may be silent for a long time.
        patience = NO_DATA_SECONDS if self._had_data else CONNECT_SECONDS
        if self._clock() - self._last < patience or (
            self._had_data and self.stream.nominal_srate <= 0
        ):
            return LinkState.OK if self._had_data else LinkState.CONNECTING
        return LinkState.NO_DATA

    def close(self) -> None:
        self._inlet.close()


class _LiveStreams:
    """Live streams shared by all screens: each is read once, however many show it."""

    def __init__(self, source: StreamSource) -> None:
        self._source = source
        self._links: dict[DiscoveredStream, _Link] = {}
        self._users: dict[DiscoveredStream, dict[object, OnChunk]] = {}

    def subscribe(self, user: object, stream: DiscoveredStream, on_chunk: OnChunk) -> _Link:
        if stream not in self._links:
            self._links[stream] = _Link(stream, self._source.open(stream), self._source.clock)
            self._users[stream] = {}
        self._users[stream][user] = on_chunk
        return self._links[stream]

    def unsubscribe(self, user: object) -> None:
        for stream, users in list(self._users.items()):
            users.pop(user, None)
            if not users:
                self._links.pop(stream).close()
                del self._users[stream]

    def pump(self) -> None:
        for stream, link in list(self._links.items()):
            for chunk in link.read():
                for on_chunk in list(self._users.get(stream, {}).values()):
                    on_chunk(chunk)


class _Signal:
    """Live signal of the stream picked in Devices."""

    def __init__(self, live: _LiveStreams, emit: Emit, headsets: Headsets | None) -> None:
        self._live, self._emit, self._headsets = live, emit, headsets
        self._link: _Link | None = None
        self._status = SignalStatus()

    def show(self, use: StreamUse | None) -> None:
        self._live.unsubscribe(self)
        self._link = None
        if use is not None:
            stream = use.stream
            self._link = self._live.subscribe(
                self, stream, lambda c: self._emit(SignalData(stream, c.timestamps, c.data))
            )
        self._status = SignalStatus(use.stream if use is not None else None)
        self._emit(self._status)

    def tick(self) -> None:
        if self._link is None:
            return
        battery = self._headsets.battery(self._link.stream) if self._headsets is not None else None
        status = replace(
            self._status, link=self._link.state, error=self._link.error, battery=battery
        )
        if status != self._status:
            self._status = status
            self._emit(status)


class _Impedance:
    """Contact of each electrode, measured by a headset instead of the signal."""

    def __init__(self, headsets: Headsets | None, clock: Callable[[], float], emit: Emit) -> None:
        self._headsets, self._clock, self._emit = headsets, clock, emit
        self._link: _Link | None = None
        self._status = ImpedanceStatus()

    def show(self, stream: DiscoveredStream | None) -> None:
        if self._link is not None:
            self._link.close()
            self._link = None
        if stream is not None and self._headsets is not None:
            self._link = _Link(stream, self._headsets.impedance(stream), self._clock)
        self._publish(ImpedanceStatus(stream if self._link is not None else None))

    def tick(self) -> None:
        if self._link is None:
            return
        kohm = self._status.kohm
        for chunk in self._link.read():
            kohm = tuple(float(v) for v in chunk.data[-1])
        self._publish(ImpedanceStatus(self._link.stream, kohm, self._link.state, self._link.error))

    def _publish(self, status: ImpedanceStatus) -> None:
        if status != self._status:
            self._status = status
            self._emit(status)


class _Ecg:
    def __init__(self, live: _LiveStreams, emit: Emit, marker: Callable[[str], None]) -> None:
        self._live, self._emit, self._marker = live, emit, marker
        self._status = EcgStatus()
        self._processor: EcgProcessor | None = None
        self._link: _Link | None = None
        self._start: float | None = None
        self._new_beats = False
        self._next_status = 0.0

    def start(self, use: StreamUse) -> None:
        self.stop()
        labels, stream = use.stream.labels, use.stream
        setup = use.ecg_setup or SingleLead.default(stream.channel_count)
        self._status = EcgStatus(running=False, stream=stream)
        try:
            processor = EcgProcessor(labels, stream.nominal_srate, setup)
        except ValueError as e:
            self._emit(replace(self._status, link=LinkState.FAILED, error=str(e)))
            return
        self._processor = processor
        self._start = None
        self._new_beats = False
        self._status = replace(
            self._status,
            running=True,
            lead_names=tuple(processor.lead_names),
            standard_leads=setup.standard_leads,
            detection_lead=setup.detection_lead,
            limits=processor.limits,
        )
        if isinstance(setup, SingleLead):
            what = f"lead={setup.label(labels)}"
        else:
            wiring = setup.labels(labels).items()
            what = "12-lead " + ",".join(f"{e.value}={c}" for e, c in wiring)
        self._marker(f"ecg_start {stream.key} {what}")
        self._link = self._live.subscribe(self, stream, self._on_chunk)
        self._emit(self._status)

    def _on_chunk(self, chunk: SampleChunk) -> None:
        assert self._processor is not None
        if self._start is None:
            self._start = float(chunk.timestamps[0])
        update = self._processor.process(chunk)
        self._new_beats = self._new_beats or bool(update.beats)
        if len(update.times):
            self._emit(EcgTrace(update.times, update.leads))

    def tick(self, now: float) -> None:
        p, link = self._processor, self._link
        if not self._status.running or p is None or link is None:
            return
        # Lists and summaries: when beats arrive, at most once a second otherwise.
        if not self._new_beats and now < self._next_status:
            return
        self._new_beats = False
        self._next_status = now + 1.0
        beats = p.beats[-MAX_BEATS:]
        self._status = replace(
            self._status,
            link=link.state,
            error=link.error,
            quality=p.quality,
            lead_quality=tuple(p.lead_quality),
            heart_rate=p.heart_rate,
            beat_times=np.array([b.time for b in beats], np.float64),
            beat_rr=np.array([math.nan if b.rr is None else b.rr for b in beats], np.float64),
            class_counts=p.class_counts(),
            hrv_recent=p.hrv(HRV_RECENT_SECONDS),
            hrv_all=p.hrv(),
            irregularity=p.irregularity,
            measurements=p.measurements,
            active_findings=tuple(p.findings.active),
            findings=tuple(p.findings.all),
            start_time=self._start or 0.0,
        )
        self._emit(self._status)

    def stop(self) -> None:
        if not self._status.running:
            return
        self._live.unsubscribe(self)
        self._link = None
        self._marker("ecg_stop")
        self._status = replace(self._status, running=False)
        self._emit(self._status)


@dataclass(slots=True)
class _Recorded:
    use: StreamUse
    link: _Link
    handle: int
    samples: int = 0


@dataclass(slots=True)
class _RecordingState:
    label: str
    start: float
    streams: list[_Recorded] = field(default_factory=list)
    markers: int = 0


class _Recording:
    """Raw samples of the chosen streams into one file, independent of what is shown live."""

    def __init__(self, source: StreamSource, recorder: Recorder, emit: Emit) -> None:
        self._source, self._recorder, self._emit = source, recorder, emit
        self._now: _RecordingState | None = None
        self._next_status = 0.0

    def start(self, command: StartRecording) -> None:
        if self._now is not None:
            return
        try:
            self._recorder.start(command.label, command.note)
        except OSError as e:
            self._emit(RecordingStatus(error=str(e)))
            return
        self._now = _RecordingState(command.label, self._source.clock())
        self.marker("recording_start")
        for use in command.streams:
            self.ensure(use)
        self._publish()

    def ensure(self, use: StreamUse) -> None:
        """Records `use` too. A changed wiring starts a new stream in the file, with a header
        that says how the data after the change is to be read."""
        if self._now is None or use.stream.channel_format == "string":
            return
        old = next((r for r in self._now.streams if r.use.stream == use.stream), None)
        if old is not None and old.use == use:
            return
        handle = self._recorder.add_stream(describe(use, self._source.clock()))
        if old is not None:
            self._pump(old)
            old.use, old.handle, old.samples = use, handle, 0
        else:
            link = _Link(use.stream, self._source.open(use.stream, raw=True), self._source.clock)
            self._now.streams.append(_Recorded(use, link, handle))

    def marker(self, text: str) -> None:
        if self._now is not None:
            self._recorder.marker(self._source.clock(), text)
            self._now.markers += 1

    def _pump(self, r: _Recorded) -> None:
        for time, offset in r.link.clock_offsets():
            self._recorder.clock_offset(r.handle, time, offset)
        for chunk in r.link.read():
            self._recorder.samples(r.handle, chunk)
            r.samples += chunk.sample_count

    def tick(self, now: float) -> None:
        if self._now is None:
            return
        for r in self._now.streams:
            self._pump(r)
        if self._recorder.error:
            self.stop()
        elif now >= self._next_status:
            self._next_status = now + RECORDING_STATUS_SECONDS
            self._publish()

    def _publish(self) -> None:
        state = self._now
        if state is None:
            self._emit(RecordingStatus(error=self._recorder.error))
            return
        self._emit(
            RecordingStatus(
                id=self._recorder.id,
                label=state.label,
                elapsed_s=self._source.clock() - state.start,
                bytes=self._recorder.bytes_written,
                markers=state.markers,
                streams=tuple(
                    RecordedStreamStatus(
                        r.use.stream.name,
                        r.samples,
                        r.link.state,
                    )
                    for r in state.streams
                ),
            )
        )

    def stop(self) -> None:
        state = self._now
        if state is None:
            return
        self.marker("recording_stop")
        for r in state.streams:
            self._pump(r)
            r.link.close()
        self._now = None
        session = self._recorder.stop()
        self._publish()
        self._emit(RecordingFinished(session))


_READS_SIGNAL = (ShowSignal, StartRecording, StartEcg)


class EngineService:
    def __init__(
        self,
        source: StreamSource,
        recorder: Recorder,
        emit: Emit,
        headsets: Headsets | None = None,
    ) -> None:
        self._source, self._emit, self._headsets = source, emit, headsets
        self._live = _LiveStreams(source)
        self._recording = _Recording(source, recorder, emit)
        marker = self._recording.marker
        self._signal = _Signal(self._live, emit, headsets)
        self._impedance = _Impedance(headsets, source.clock, emit)
        self._ecg = _Ecg(self._live, emit, marker)
        self._batteries: dict[str, Battery] = {}
        self._searcher = ThreadPoolExecutor(1, "discovery")
        self._search: Future[list[DiscoveredStream]] | None = None

    def handle(self, command: Command) -> None:
        if isinstance(command, _READS_SIGNAL):
            self._impedance.show(None)  # a headset sends either one or the other
        match command:
            case Search():
                if self._search is None:
                    self._search = self._searcher.submit(self._source.discover, DISCOVERY_SECONDS)
            case ShowSignal(use):
                self._signal.show(use)
            case ShowImpedance(stream):
                self._signal.show(None)
                self._impedance.show(stream)
            case StartRecording():
                self._recording.start(command)
            case StopRecording():
                self._recording.stop()
            case AddMarker(text):
                self._recording.marker(text)
            case StartEcg(use):
                self._recording.ensure(use)
                self._ecg.start(use)
            case StopEcg():
                self._ecg.stop()

    def tick(self) -> None:
        """Call about 50 times a second."""
        now = self._source.clock()
        self._recording.tick(now)
        self._live.pump()
        self._signal.tick()
        self._impedance.tick()
        self._ecg.tick(now)
        if (
            self._headsets is not None
            and (now_known := self._headsets.batteries()) != self._batteries
        ):
            self._batteries = now_known
            self._emit(BatteryStatus(tuple(now_known.items())))
        if self._search is not None and self._search.done():
            failure = self._search.exception()
            if failure is None:
                problem = self._headsets.problem if self._headsets is not None else ""
                self._emit(SearchResult(tuple(self._search.result()), "", problem))
            else:
                self._emit(SearchResult((), str(failure) or type(failure).__name__))
            self._search = None

    def _report_batteries(self) -> None:
        batteries = self._headsets.batteries() if self._headsets is not None else {}
        if batteries != self._batteries:
            self._batteries = batteries
            self._emit(BatteryStatus(tuple(batteries.items())))

    def close(self) -> None:
        """Finishes a running recording and lets go of all streams."""
        self._ecg.stop()
        self._recording.stop()
        self._signal.show(None)
        self._impedance.show(None)
        self._searcher.shutdown(wait=False, cancel_futures=True)
