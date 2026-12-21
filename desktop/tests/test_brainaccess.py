"""Bluetooth headsets, with a stand-in for the vendor's SDK that follows its documentation."""

import inspect
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
from brainaccess.core import eeg_channel as ch
from brainaccess.core.eeg_manager import EEGManager
from brainaccess.core.impedance_measurement_mode import ImpedanceMeasurementMode

from cardiorecorder.application import messages as m
from cardiorecorder.application.engine import EngineService
from cardiorecorder.application.settings import Settings
from cardiorecorder.domain.battery import Battery
from cardiorecorder.domain.streams import SampleChunk
from cardiorecorder.infrastructure.brainaccess import source as ble
from cardiorecorder.infrastructure.brainaccess.sample_clock import SampleClock
from cardiorecorder.infrastructure.brainaccess.sdk import Sdk
from cardiorecorder.infrastructure.brainaccess.source import BrainAccessSource
from cardiorecorder.infrastructure.storage.battery_json import JsonBatteryCurves
from cardiorecorder.infrastructure.storage.library import FileLibrary
from cardiorecorder.infrastructure.storage.recorder import XdfRecorder

NAME = "BA EXG8 003"


class FakeManager:
    """One connection. Settings are forgotten at every stop, as in the SDK."""

    def __init__(self, world: "World") -> None:
        self._world = world
        self.connected = self.streaming = self.destroyed = False
        self._on_chunk: Callable[[list[Any], int], None] | None = None
        self._on_disconnect: Callable[[], None] = lambda: None
        self._sent = 0
        self._forget()

    def _forget(self) -> None:
        self.enabled = {ch.ELECTRODE_MEASUREMENT + i for i in range(self._world.channels)}
        self.rate = 250
        self.impedance = ImpedanceMeasurementMode.OFF

    # ------------------------------------------------------------ SDK's API
    def connect(self, name: str) -> int:
        self._world.attempts += 1
        if not self._world.on or self._world.connected is not None:
            raise RuntimeError("No devices found")
        self._world.connected = self
        self.connected = True
        return 0

    def destroy(self) -> None:
        self.drop()
        self.destroyed = True

    def start_stream(self) -> bool:
        assert self.connected
        self.streaming, self._sent = True, 0
        self._world.starts.append((self.rate, self.impedance))
        return True

    def stop_stream(self) -> bool:
        self.streaming = False
        self._forget()
        return True

    def set_channel_enabled(self, channel: int, state: bool) -> None:
        assert not self.streaming
        (self.enabled.add if state else self.enabled.discard)(channel)

    def set_sample_rate(self, sample_rate: int) -> bool:
        assert not self.streaming
        self.rate = sample_rate
        return True

    def set_impedance_mode(self, mode: ImpedanceMeasurementMode) -> None:
        assert not self.streaming
        self.impedance = mode

    def get_channel_index(self, channel: int) -> int:
        return sorted(self.enabled).index(channel)

    def get_battery_info(self) -> Any:
        return self._world.battery()

    def get_device_info(self) -> Any:
        return SimpleNamespace(device_model=SimpleNamespace(name="EXG8"))

    def get_device_features(self) -> Any:
        return SimpleNamespace(electrode_count=lambda: self._world.channels)

    def set_callback_chunk(self, callback: Callable[[list[Any], int], None]) -> None:
        self._on_chunk = callback

    def set_callback_battery(self, callback: Callable[[Any], None]) -> None:
        self.on_battery = callback

    def set_callback_disconnect(self, callback: Callable[[], None]) -> None:
        self._on_disconnect = callback

    # -------------------------------------------------------- what tests do
    def drop(self) -> None:
        """The connection ends."""
        self.streaming = False
        if self.connected:
            self.connected = False
            self._world.connected = None
            self._on_disconnect()

    def send(self, samples: int, lost: tuple[int, ...] = ()) -> None:
        numbers = np.arange(self._sent, self._sent + samples, dtype=np.uint64)
        self._sent += samples
        received = np.ones(samples, np.uint8)
        received[list(lost)] = 0
        data: list[Any] = []
        for channel in sorted(self.enabled):
            if channel == ch.SAMPLE_NUMBER:
                data.append(numbers)
            elif channel == ch.STREAMING:
                data.append(received)
            else:
                data.append(numbers * 10.0 + channel - ch.ELECTRODE_MEASUREMENT)
        assert self._on_chunk is not None
        self._on_chunk(data, samples)


class World:
    def __init__(self) -> None:
        self.on = True
        self.channels = 8
        self.connected: FakeManager | None = None
        self.attempts = 0
        self.starts: list[tuple[int, ImpedanceMeasurementMode]] = []

    def battery(self, level: int = 80, charging: bool = False) -> Any:
        return SimpleNamespace(level=level, is_charging=charging, is_charger_connected=charging)

    def scan(self) -> list[Any]:
        return [SimpleNamespace(name=NAME)] if self.on and self.connected is None else []

    def streaming(self) -> FakeManager:
        until(lambda: self.connected is not None and self.connected.streaming)
        assert self.connected is not None
        return self.connected


def until(condition: Callable[[], bool], seconds: float = 5.0) -> None:
    end = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < end, "did not happen in time"
        time.sleep(0.002)


@pytest.fixture
def world() -> World:
    return World()


@pytest.fixture
def source(world: World, monkeypatch: pytest.MonkeyPatch) -> Iterator[BrainAccessSource]:
    monkeypatch.setattr(ble, "LINGER_S", 0.05)
    monkeypatch.setattr(ble, "RETRY_S", 0.02)
    s = BrainAccessSource(time.monotonic, lambda: Sdk(world.scan, lambda: FakeManager(world)))
    yield s
    s.close()
    assert not [t for t in threading.enumerate() if t.name == f"ble-{NAME}"]


def samples(chunks: list[SampleChunk]) -> int:
    return sum(c.sample_count for c in chunks)


def test_the_stand_in_offers_only_what_the_sdk_has() -> None:
    ours = {
        name: f
        for name, f in vars(FakeManager).items()
        if inspect.isfunction(f) and not name.startswith("_") and name not in {"drop", "send"}
    }
    for name, f in ours.items():
        real = list(inspect.signature(getattr(EEGManager, name)).parameters)
        assert len(inspect.signature(f).parameters) <= len(real), name


def test_finds_headsets_by_their_bluetooth_name(source: BrainAccessSource) -> None:
    (s,) = source.discover(1.0)
    assert (s.key, s.channel_count, s.nominal_srate) == (NAME, 8, 250.0)
    assert s.sample_rates == (250, 500, 1000, 2000)
    assert source.problem == ""


def test_bluetooth_that_does_not_work_is_a_message_not_a_failure() -> None:
    def load() -> Sdk:
        raise ImportError("no SDK here")

    s = BrainAccessSource(time.monotonic, load)
    assert s.discover(1.0) == []
    assert s.problem == "no SDK here"


def test_live_view_and_recording_share_one_connection(
    source: BrainAccessSource, world: World
) -> None:
    (s,) = source.discover(1.0)
    live = source.open(s)
    headset = world.streaming()
    headset.send(25)
    raw = source.open(s, raw=True)
    headset.send(25)
    shown, recorded = live.read(), raw.read()
    assert (samples(shown), samples(recorded)) == (50, 25)
    assert world.attempts == 1
    assert list(recorded[0].data[0]) == [250.0 + i for i in range(8)]  # sample 25, 8 channels
    assert raw.clock_offsets()[0][1] == 0.0
    assert live.clock_offsets() == []
    assert source.battery(s) == Battery(80)
    # A connected headset does not advertise, but must stay listed.
    assert [x.name for x in source.discover(1.0)] == [NAME]
    live.close()
    headset.send(25)
    assert samples(raw.read()) == 25
    raw.close()
    until(lambda: headset.destroyed)
    assert world.connected is None


def test_battery_is_measured_across_a_short_break(
    world: World, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(ble, "LINGER_S", 0.05)
    now = [0.0]
    curves = JsonBatteryCurves(tmp_path / "battery.json")
    source = BrainAccessSource(
        lambda: now[0], lambda: Sdk(world.scan, lambda: FakeManager(world)), curves
    )
    (s,) = source.discover(1.0)

    def connect() -> tuple[Any, FakeManager]:
        inlet = source.open(s)
        return inlet, world.streaming()

    inlet, headset = connect()
    for level in range(79, 69, -1):
        now[0] += 300.0
        headset.on_battery(world.battery(level))
    assert source.battery(s) == Battery(70, False, 330)
    inlet.close()
    until(lambda: headset.destroyed)
    assert source.battery(s) is None
    now[0] += 10.0
    monkeypatch.setattr(
        world,
        "battery",
        lambda: SimpleNamespace(level=70, is_charging=False, is_charger_connected=False),
    )
    inlet, headset = connect()
    assert source.battery(s) == Battery(70, False, 330)
    headset.on_battery(SimpleNamespace(level=70, is_charging=True, is_charger_connected=True))
    assert source.batteries() == {NAME: Battery(70, True)}
    assert JsonBatteryCurves(tmp_path / "battery.json").load(NAME)[75] == 300.0
    inlet.close()
    source.close()


def test_lost_samples_leave_a_gap_in_the_time_stamps(
    source: BrainAccessSource, world: World
) -> None:
    (s,) = source.discover(1.0)
    inlet = source.open(s)
    world.streaming().send(25, lost=(10, 11, 12))
    (chunk,) = inlet.read()
    assert chunk.sample_count == 22
    assert np.diff(chunk.timestamps).max() == pytest.approx(4 / 250, rel=0.01)
    assert 100.0 not in chunk.data[:, 0]


def test_a_recording_goes_on_after_the_connection_was_lost(
    source: BrainAccessSource, world: World
) -> None:
    (s,) = source.discover(1.0)
    raw = source.open(s, raw=True)
    first = world.streaming()
    first.send(25)
    world.on = False
    first.drop()
    until(lambda: world.attempts >= 3)
    assert raw.error == ""
    world.on = True
    second = world.streaming()
    assert second is not first
    second.send(25)
    before, after = raw.read()
    assert after.timestamps[-1] > before.timestamps[-1]
    assert np.all(np.diff(np.concatenate((before.timestamps, after.timestamps))) > 0)


def test_a_live_view_of_a_missing_headset_says_so(source: BrainAccessSource, world: World) -> None:
    (s,) = source.discover(1.0)
    world.on = False
    live, raw = source.open(s), source.open(s, raw=True)
    until(lambda: bool(live.error))
    assert live.error == "No devices found"
    assert raw.error == ""


def test_a_wrong_channel_count_ends_with_an_error_and_is_learned(
    source: BrainAccessSource, world: World
) -> None:
    (s,) = source.discover(1.0)
    world.channels = 16
    raw = source.open(s, raw=True)
    until(lambda: bool(raw.error))
    assert "16 channels, not 8" in raw.error
    until(lambda: world.connected is None)
    assert source.discover(1.0)[0].channel_count == 16


def test_a_new_sample_rate_needs_no_new_connection(source: BrainAccessSource, world: World) -> None:
    (s,) = source.discover(1.0)
    slow = source.open(s)
    world.streaming()
    other = source.open(replace(s, nominal_srate=500.0))
    assert "in use" in other.error  # never two rates at once
    slow.close()
    fast = source.open(replace(s, nominal_srate=500.0))
    until(lambda: len(world.starts) == 2 and world.connected is not None)
    world.streaming().send(25)
    (chunk,) = fast.read()
    assert np.diff(chunk.timestamps).mean() == pytest.approx(1 / 500)
    assert [rate for rate, _ in world.starts] == [250, 500]
    assert world.attempts == 1


def test_impedance_and_signal_take_turns(source: BrainAccessSource, world: World) -> None:
    (s,) = source.discover(1.0)
    contacts = source.impedance(s)
    world.streaming().send(2)
    assert contacts.read()[0].data.shape == (2, 8)
    recording = source.open(s, raw=True)
    assert "in use" in recording.error
    contacts.close()
    signal = source.open(s)
    until(lambda: len(world.starts) == 2)
    assert signal.error == ""
    modes = [mode for _, mode in world.starts]
    assert modes == [ImpedanceMeasurementMode.HZ_7_8, ImpedanceMeasurementMode.OFF]


def test_time_stamps_are_even_and_follow_the_real_rate() -> None:
    fs, true_fs, size = 250.0, 250.0 * (1 + 80e-6), 25  # the headset's clock runs 80 ppm fast
    rng = np.random.default_rng(1)
    clock = SampleClock(fs)
    stamps, true = [], []
    for k in range(int(300 * fs / size)):
        numbers = np.arange(k * size, (k + 1) * size, dtype=np.uint64)
        sent = 1000.0 + numbers / true_fs
        arrival = float(sent[-1]) + 0.01 + rng.exponential(0.03)
        stamps.append(clock.times(numbers, arrival))
        true.append(sent)
    t, reference = np.concatenate(stamps), np.concatenate(true)
    steps = np.diff(t)
    assert steps.min() > 0
    settled = slice(int(20 * fs), None)
    assert np.abs(steps[settled] - 1 / fs).max() < 2e-4
    error = (t - reference)[settled]
    assert error.min() > 0.0
    assert error.max() < 0.02  # 10 ms constant delay plus a few ms, despite 30 ms of jitter


def test_a_headset_is_recorded_like_any_stream(
    source: BrainAccessSource, world: World, tmp_path: Path
) -> None:
    events: list[Any] = []
    recorder = XdfRecorder(tmp_path, time.monotonic)
    engine = EngineService(source, recorder, events.append, headsets=source)
    settings = Settings().with_channel_names(
        source.discover(1.0)[0], ("LA", "LL", "V1", "V2", "V3", "V4", "V5", "V6")
    )

    def status(kind: type) -> Any:
        engine.tick()
        return next((e for e in reversed(events) if isinstance(e, kind)), None)

    engine.handle(m.Search())
    until(lambda: status(m.SearchResult) is not None)
    s = settings.configured(status(m.SearchResult).streams[0])
    engine.handle(m.ShowSignal(settings.use(s)))
    world.streaming().send(25)
    until(lambda: status(m.SignalData) is not None)
    assert status(m.SignalStatus).battery == Battery(80)

    engine.handle(m.ShowImpedance(s))
    until(lambda: bool(world.starts) and world.starts[-1][1] is ImpedanceMeasurementMode.HZ_7_8)
    world.streaming().send(1)
    until(lambda: bool(status(m.ImpedanceStatus).kohm))
    assert status(m.ImpedanceStatus).kohm == tuple(float(i) for i in range(8))

    # Recording needs the signal: the measurement gives way.
    engine.handle(m.StartRecording("ble", "", (settings.use(s),)))
    assert status(m.ImpedanceStatus).stream is None
    until(lambda: len(world.starts) == 3)
    engine.handle(m.AddMarker("here"))
    for _ in range(4):
        world.streaming().send(25)
        engine.tick()
    engine.handle(m.StopRecording())
    engine.close()

    info = status(m.RecordingFinished).session
    recorded = FileLibrary(tmp_path, tmp_path / "none").load(info.id)
    signal = next(x for x in recorded.streams if x.info.name == NAME)
    assert signal.info.labels == ("LA", "LL", "V1", "V2", "V3", "V4", "V5", "V6")
    assert signal.info.nominal_srate == 250.0
    assert signal.data.shape == (100, 8)
    assert list(signal.data[:, 0]) == [10.0 * i for i in range(100)]
    assert np.all(np.diff(signal.timestamps) > 0)
