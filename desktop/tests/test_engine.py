import json
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, TypeVar

import numpy as np
import pytest

from cardiorecorder.application import messages as m
from cardiorecorder.application.engine import EngineService
from cardiorecorder.application.settings import Settings
from cardiorecorder.domain.recording import SessionStatus
from cardiorecorder.infrastructure.bus.codec import decode, encode
from cardiorecorder.infrastructure.storage.library import FileLibrary
from cardiorecorder.infrastructure.storage.recorder import XdfRecorder, recover_interrupted
from cardiorecorder.infrastructure.storage.session_json import SESSION_NAME, XDF_NAME, file_sha256
from cardiorecorder.processing.ecg.leads import SingleLead, TwelveLeadSetup
from cardiorecorder.processing.offline import analyze
from cardiorecorder.processing.simulation.ecg import (
    SHOWCASE,
    SINGLE_LEAD_CHANNELS,
    TWELVE_LEAD_CHANNELS,
    EcgSimulator,
    SingleLeadEcgSimulator,
)
from tests.fakes import FakeSource, stream

E = TypeVar("E")
ECG = stream("ecg", TWELVE_LEAD_CHANNELS, 250.0)
ONE = stream("one", SINGLE_LEAD_CHANNELS, 500.0)
SETTINGS = Settings()


class Rig:
    def __init__(self, folder: Path) -> None:
        self.source = FakeSource(
            {
                "ecg": EcgSimulator(SHOWCASE, seed=3).samples,
                "one": SingleLeadEcgSimulator(seed=4).samples,
            },
            [ECG, ONE],
        )
        self.events: list[Any] = []
        self.folder = folder
        self.recorder = XdfRecorder(folder, self.source.clock)
        self.engine = EngineService(self.source, self.recorder, self._emit)

    def _emit(self, event: m.Event) -> None:
        self.events.append(decode(encode(event)))  # everything must survive the way to the UI

    def run(self, seconds: float, step: float = 0.05) -> None:
        for _ in range(round(seconds / step)):
            self.source.now += step
            self.engine.tick()

    def last(self, kind: type[E]) -> E:
        return next(e for e in reversed(self.events) if isinstance(e, kind))

    def until(self, done: Callable[[], bool], limit: float = 60.0) -> None:
        while not done():
            self.run(0.05)
            time.sleep(0.001)  # lets the writer thread and the search run
            limit -= 0.05
            assert limit > 0, "timed out"


@pytest.fixture
def rig(tmp_path: Path) -> Rig:
    return Rig(tmp_path / "recordings")


def test_search_reports_streams(rig: Rig) -> None:
    rig.engine.handle(m.Search())
    rig.until(lambda: any(isinstance(e, m.SearchResult) for e in rig.events))
    assert rig.last(m.SearchResult).streams == (ECG, ONE)


def test_live_signal_and_lost_stream(rig: Rig) -> None:
    rig.engine.handle(m.ShowSignal(SETTINGS.use(ECG)))
    assert rig.last(m.SignalStatus).link is m.LinkState.CONNECTING
    rig.run(2)
    samples = sum(len(e.timestamps) for e in rig.events if isinstance(e, m.SignalData))
    assert samples == 500
    assert rig.last(m.SignalStatus).link is m.LinkState.OK
    rig.source.silent.add("ecg")
    rig.run(3)
    assert rig.last(m.SignalStatus).link is m.LinkState.NO_DATA
    rig.source.silent.clear()
    rig.run(1)
    assert rig.last(m.SignalStatus).link is m.LinkState.OK
    rig.engine.handle(m.ShowSignal(None))
    assert all(i.closed for i in rig.source.inlets)


def test_one_stream_is_read_once_for_all_screens(rig: Rig) -> None:
    rig.engine.handle(m.ShowSignal(SETTINGS.use(ECG)))
    rig.engine.handle(m.StartEcg(SETTINGS.use(ECG)))
    rig.run(1)
    assert len(rig.source.inlets) == 1
    rig.engine.handle(m.ShowSignal(None))
    assert not rig.source.inlets[0].closed
    rig.engine.handle(m.StopEcg())
    assert rig.source.inlets[0].closed


def test_ecg_status(rig: Rig) -> None:
    rig.engine.handle(m.StartEcg(SETTINGS.use(ECG)))
    rig.run(40)
    status = rig.last(m.EcgStatus)
    assert status.standard_leads is not None
    assert len(status.standard_leads) == 12
    assert status.heart_rate == pytest.approx(72, abs=6)
    assert status.measurements is not None
    assert len(status.beat_times) == len(status.beat_rr) > 40
    trace = np.concatenate([e.times for e in rig.events if isinstance(e, m.EcgTrace)])
    assert np.allclose(np.diff(trace), 1 / 250)


def test_recording_is_raw_complete_and_synchronised(rig: Rig) -> None:
    rig.source.remote_offset = 123.456
    uses = (SETTINGS.use(ECG), SETTINGS.use(ONE))
    rig.engine.handle(m.StartRecording("Žilina <1>", "a & b", uses))
    session_id = rig.last(m.RecordingStatus).id
    rig.run(30)
    rig.engine.handle(m.AddMarker("Marker"))
    status = rig.last(m.RecordingStatus)
    assert [s.link for s in status.streams] == [m.LinkState.OK] * 2
    rig.engine.handle(m.StopRecording())
    session = rig.last(m.RecordingFinished).session
    assert rig.last(m.RecordingStatus).id == ""
    assert (session.id, session.status) == (session_id, SessionStatus.FINISHED)
    assert [s.samples for s in session.streams] == [30 * 250, 30 * 500]
    assert session.duration_s == pytest.approx(30)
    folder = rig.folder / session_id
    assert session.sha256 == file_sha256(folder / XDF_NAME)
    assert json.loads((folder / SESSION_NAME).read_text("utf-8"))["label"] == "Žilina <1>"

    library = FileLibrary(rig.folder, rig.folder.parent / "none")
    assert library.recordings() == [session]
    recording = library.load(session_id)
    assert [mk.text for mk in recording.markers] == [
        "recording_start",
        "Marker",
        "recording_stop",
    ]
    ecg, one = recording.streams
    # Back on our clock, though the sender's clock is two minutes off.
    assert ecg.timestamps[0] == pytest.approx(recording.start, abs=0.01)
    assert (ecg.info.type, one.info.type) == ("ECG", "ECG")
    assert isinstance(analyze(ecg).setup, TwelveLeadSetup)
    assert isinstance(analyze(one).setup, SingleLead)


def test_new_wiring_during_recording_gets_its_own_stream(rig: Rig) -> None:
    rig.engine.handle(m.StartRecording("", "", (SETTINGS.use(ECG),)))
    rig.run(5)
    single = SETTINGS.with_ecg(ECG, SingleLead(1, 0)).use(ECG)
    rig.engine.handle(m.StartEcg(single))
    rig.run(5)
    rig.engine.close()  # the UI is gone: the recording is finished properly
    session = rig.last(m.RecordingFinished).session
    assert session.status is SessionStatus.FINISHED
    recording = FileLibrary(rig.folder, rig.folder).load(session.id)
    assert [s.sample_count for s in recording.streams] == [1250, 1250]
    results = [analyze(s) for s in recording.streams]
    assert [len(r.lead_names) for r in results] == [12, 1]
    assert [mk.text.split()[0] for mk in recording.markers] == [
        "recording_start",
        "ecg_start",
        "ecg_stop",
        "recording_stop",
    ]


def test_live_view_joins_a_running_recording(rig: Rig) -> None:
    rig.engine.handle(m.StartRecording("", "", ()))
    rig.engine.handle(m.StartEcg(SETTINGS.use(ECG)))
    rig.run(2)
    assert [s.name for s in rig.last(m.RecordingStatus).streams] == ["ecg"]
    rig.engine.close()


def test_interrupted_recording_is_recovered(rig: Rig) -> None:
    rig.engine.handle(m.StartRecording("crash", "", (SETTINGS.use(ECG),)))
    rig.run(10)
    rig.engine.close()
    session = rig.last(m.RecordingFinished).session
    folder = rig.folder / session.id
    # What a power loss leaves behind: half a chunk at the end, the summary from the start.
    data = (folder / XDF_NAME).read_bytes()
    (folder / XDF_NAME).write_bytes(data[: int(len(data) * 0.7)])
    summary = json.loads((folder / SESSION_NAME).read_text("utf-8"))
    (folder / SESSION_NAME).write_text(json.dumps({**summary, "status": "recording"}), "utf-8")
    recover_interrupted(rig.folder)
    recovered = FileLibrary(rig.folder, rig.folder).recordings()[0]
    assert recovered.status is SessionStatus.INTERRUPTED
    assert recovered.label == "crash"
    assert 1000 < recovered.streams[0].samples < 2500


def test_full_disk_ends_the_recording_with_an_error(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    from cardiorecorder.infrastructure.storage.xdf import XdfWriter

    def fail(*_: object) -> None:
        raise OSError("No space left on device")

    monkeypatch.setattr(XdfWriter, "samples", fail)
    rig.engine.handle(m.StartRecording("", "", (SETTINGS.use(ECG),)))
    rig.until(lambda: any(isinstance(e, m.RecordingFinished) for e in rig.events))
    assert "No space left" in rig.last(m.RecordingStatus).error
    assert rig.last(m.RecordingFinished).session.status is SessionStatus.INTERRUPTED


def test_library_refuses_paths_outside(tmp_path: Path) -> None:
    (tmp_path / "recordings").mkdir()
    (tmp_path / "private").mkdir()
    library = FileLibrary(tmp_path / "recordings", tmp_path / "examples")
    for bad in ("../private", "", ".", "example-ecg12"):
        with pytest.raises(ValueError, match=r"recording|examples"):
            library.delete(bad)
    assert (tmp_path / "private").exists()
