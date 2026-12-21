"""BrainAccess headsets over Bluetooth, through the BrainAccess Python SDK.

A headset accepts one connection, so everything that reads it (live view, analysis, recording)
shares one session. The session runs in a thread of its own: connecting takes many seconds.
"""

import math
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

import numpy as np

from cardiorecorder.domain.battery import Battery, BatteryForecast, Curve
from cardiorecorder.domain.streams import DiscoveredStream, SampleChunk
from cardiorecorder.infrastructure.brainaccess.sample_clock import SampleClock
from cardiorecorder.infrastructure.brainaccess.sdk import Sdk, load_sdk

LINGER_S = 5.0
"""An unused headset stays connected this long, so that changing screens doesn't reconnect."""
RETRY_S = 2.0
BREAK_S = 120.0
"""After a longer break the battery's drain is measured anew."""
CLOSE_S = 5.0
_OFFSET_EVERY_S = 5.0
_BASIC_RATES = (250, 500)
_CHANNELS = {"HALO": 4, "MINI": 8, "MIDI": 16, "MAXI": 32, "EXG8": 8}
_RATES = {"EXG8": (250, 500, 1000, 2000), "HALO_V3": (250, 500, 1000)}

Clock = Callable[[], float]


class UnusableHeadsetError(Exception):
    """Trying again won't help."""


@dataclass(frozen=True, slots=True)
class _Mode:
    rate: int
    channels: int
    impedance: bool = False


@dataclass(frozen=True, slots=True)
class _Properties:
    channels: int
    rates: tuple[int, ...]


def _expected(name: str) -> _Properties:
    """What the advertised name ("BA EXG8 003") says about a headset."""
    model = [*name.split(), "", ""][1].upper()
    return _Properties(_CHANNELS.get(model, 8), _RATES.get(model, _BASIC_RATES))


class BatteryCurves(Protocol):
    """Where the battery curves are kept between the sessions."""

    def load(self, headset: str) -> Curve: ...

    def save(self, headset: str, curve: Curve) -> None: ...


class BleInlet:
    """One reader of a headset."""

    def __init__(self, headset: "_Headset", mode: _Mode, raw: bool, clock: Clock) -> None:
        self.mode, self.raw = mode, raw
        self.error = ""
        self.had_data = False
        self._headset, self._clock = headset, clock
        self._chunks: deque[SampleChunk] = deque()
        self._next_offset = 0.0
        headset.attach(self)

    def push(self, chunk: SampleChunk) -> None:
        self.had_data = True
        self._chunks.append(chunk)

    def read(self) -> list[SampleChunk]:
        return [self._chunks.popleft() for _ in range(len(self._chunks))]

    def clock_offsets(self) -> list[tuple[float, float]]:
        """The time stamps are made here, on our clock: the offset is always 0."""
        now = self._clock()
        if not self.raw or now < self._next_offset:
            return []
        self._next_offset = now + _OFFSET_EVERY_S
        return [(now, 0.0)]

    def close(self) -> None:
        self._headset.detach(self)


class _Headset:
    """The session with one headset; connected while somebody reads it."""

    def __init__(
        self,
        name: str,
        sdk: Sdk,
        radio: threading.Lock,
        clock: Clock,
        learned: Callable[[str, _Properties], None],
        *,
        curves: BatteryCurves | None,
    ) -> None:
        self.name = name
        self._curves = curves
        self._battery = BatteryForecast(curves.load(name) if curves is not None else None)
        self._battery_lock = threading.Lock()  # the SDK reports in a thread of its own
        self._connected = False
        self._left_at = -math.inf
        self._sdk, self._radio, self._clock, self._learned = sdk, radio, clock, learned
        self._changed = threading.Condition()
        self._inlets: tuple[BleInlet, ...] = ()
        self._thread: threading.Thread | None = None
        self._lost = False
        self._closing = False
        self._last_time = -math.inf

    # ------------------------------------------------- called by the engine
    @property
    def in_use(self) -> bool:
        return self._thread is not None

    @property
    def battery(self) -> Battery | None:
        with self._battery_lock:
            return self._battery.state(self._clock()) if self._connected else None

    def attach(self, inlet: BleInlet) -> None:
        with self._changed:
            if self._inlets and self._inlets[0].mode != inlet.mode:
                inlet.error = f"{self.name} is in use with other settings"
                return
            self._inlets += (inlet,)
            if self._thread is None and not self._closing:
                self._thread = threading.Thread(
                    target=self._run, name=f"ble-{self.name}", daemon=True
                )
                self._thread.start()
            self._changed.notify_all()

    def detach(self, inlet: BleInlet) -> None:
        with self._changed:
            self._inlets = tuple(i for i in self._inlets if i is not inlet)
            self._changed.notify_all()

    def close(self) -> threading.Thread | None:
        with self._changed:
            self._closing = True
            self._inlets = ()
            self._changed.notify_all()
            return self._thread

    # ---------------------------------------------------- session's thread
    def _mode(self) -> _Mode | None:
        return self._inlets[0].mode if self._inlets else None

    def _run(self) -> None:
        manager: Any = None
        while True:
            with self._changed:
                self._changed.wait_for(lambda: self._inlets or self._closing, LINGER_S)
                mode = self._mode()
            if mode is None:
                self._release(manager)
                manager = None
                with self._changed:
                    # Somebody may have come while the headset was being released.
                    if not self._inlets:
                        self._thread = None
                        return
                continue
            try:
                if manager is None:
                    manager = self._sdk.manager()
                    self._connect(manager)
                self._stream(manager, mode)
            except Exception as e:  # noqa: BLE001 - whatever went wrong is shown to the user
                self._release(manager)
                manager = None
                self._fail(str(e) or type(e).__name__, final=isinstance(e, UnusableHeadsetError))
                with self._changed:
                    self._changed.wait_for(lambda: self._closing, RETRY_S)

    def _release(self, manager: Any) -> None:
        with self._battery_lock:
            if self._connected:
                self._connected, self._left_at = False, self._clock()
        if manager is not None:
            manager.destroy()

    def _fail(self, message: str, final: bool) -> None:
        """Recordings, and readers that already had data, wait for the headset to come back."""
        with self._changed:
            waiting = () if final else tuple(i for i in self._inlets if i.raw or i.had_data)
            for inlet in self._inlets:
                if inlet not in waiting:
                    inlet.error = message
            self._inlets = waiting

    def _connect(self, manager: Any) -> None:
        self._lost = False
        manager.set_callback_disconnect(self._on_disconnect)
        manager.set_callback_battery(self._on_battery)
        with self._radio:
            manager.connect(self.name)
        with self._battery_lock:
            if self._clock() - self._left_at > BREAK_S:
                self._battery.interrupt()
            self._connected = True
        self._on_battery(manager.get_battery_info())
        model = manager.get_device_info().device_model.name
        channels = manager.get_device_features().electrode_count()
        self._learned(self.name, _Properties(channels, _RATES.get(model, _BASIC_RATES)))

    def _on_battery(self, info: Any) -> None:
        if info.level:  # 0 also means "not reported yet"
            charging = bool(info.is_charging or info.is_charger_connected)
            with self._battery_lock:
                before = self._battery.curve
                self._battery.add(self._clock(), int(info.level), charging)
                curve = self._battery.curve
            if self._curves is not None and curve != before:
                self._curves.save(self.name, curve)

    def _on_disconnect(self) -> None:
        with self._changed:
            self._lost = True
            self._changed.notify_all()

    def _stream(self, manager: Any, mode: _Mode) -> None:
        """Streams until the headset is lost, nobody listens, or other settings are wanted."""
        self._configure(manager, mode)
        manager.start_stream()
        with self._changed:
            self._changed.wait_for(lambda: self._lost or self._mode() != mode)
            lost = self._lost
        if lost:
            raise ConnectionError(f"the connection to {self.name} was lost")
        manager.stop_stream()

    def _configure(self, manager: Any, mode: _Mode) -> None:
        # The SDK forgets all of this at every stop.
        from brainaccess.core import eeg_channel as ch
        from brainaccess.core.impedance_measurement_mode import ImpedanceMeasurementMode

        count = manager.get_device_features().electrode_count()
        if count != mode.channels:
            raise UnusableHeadsetError(
                f"{self.name} has {count} channels, not {mode.channels}: search again"
            )
        electrodes = [ch.ELECTRODE_MEASUREMENT + i for i in range(count)]
        # Impedance values are not consecutive samples, so nothing can be missing among them.
        extra = [ch.SAMPLE_NUMBER] if mode.impedance else [ch.SAMPLE_NUMBER, ch.STREAMING]
        for channel in electrodes + extra:
            manager.set_channel_enabled(channel, True)
        manager.set_sample_rate(mode.rate)
        if mode.impedance:
            # 7.8 Hz is the usual test wave for electrode contact, as in the Android app.
            manager.set_impedance_mode(ImpedanceMeasurementMode.HZ_7_8)
        rows = [manager.get_channel_index(c) for c in electrodes]
        numbers = manager.get_channel_index(ch.SAMPLE_NUMBER)
        received = None if mode.impedance else manager.get_channel_index(ch.STREAMING)
        clock = SampleClock(mode.rate, self._last_time)

        def on_chunk(data: list[Any], size: int) -> None:
            now = self._clock()
            if not size:
                return
            values = np.stack([data[r] for r in rows], axis=1).astype(np.float32)
            if received is None:
                times = np.full(size, now)
            else:
                times = clock.times(data[numbers], now)
                self._last_time = float(times[-1])
                # The SDK fills in lost samples; a gap in the time stamps is the truth.
                real = data[received] > 0
                times, values = times[real], values[real]
            if len(times):
                chunk = SampleChunk(times, values)
                for inlet in self._inlets:
                    inlet.push(chunk)

        manager.set_callback_chunk(on_chunk)


class BrainAccessSource:
    """Finds headsets and opens them. `clock` is the clock of the time stamps."""

    def __init__(
        self,
        clock: Clock,
        load: Callable[[], Sdk] = load_sdk,
        curves: BatteryCurves | None = None,
    ) -> None:
        self.problem = ""
        self.clock, self._load, self._curves = clock, load, curves
        self._sdk: Sdk | None = None
        self._lock = threading.Lock()
        self._radio = threading.Lock()
        """One search or connection attempt at a time."""
        self._headsets: dict[str, _Headset] = {}
        self._properties: dict[str, _Properties] = {}

    # ------------------------------------------------------------- finding
    def discover(self, timeout_s: float) -> list[DiscoveredStream]:
        """Doesn't raise: why Bluetooth can't be used is left in `problem`."""
        names: set[str] = set()
        self.problem = ""
        try:
            sdk = self._loaded()
            if self._radio.acquire(timeout=timeout_s):
                try:
                    names = {d.name for d in sdk.scan()}
                finally:
                    self._radio.release()
            else:
                self.problem = "still connecting to a headset, search again in a moment"
        except Exception as e:  # noqa: BLE001 - no adapter, SDK missing, …
            self.problem = str(e) or type(e).__name__
        with self._lock:
            # A connected headset doesn't advertise.
            names |= {h.name for h in self._headsets.values() if h.in_use}
        return [self._describe(name) for name in sorted(names)]

    def _loaded(self) -> Sdk:
        with self._lock:
            if self._sdk is None:
                self._sdk = self._load()
            return self._sdk

    def _describe(self, name: str) -> DiscoveredStream:
        p = self._properties.get(name) or _expected(name)
        return DiscoveredStream(
            name=name,
            type="ECG",
            # The tablet app and BrainAccess Board use the same ID.
            source_id=name,
            hostname="Bluetooth",
            channel_count=p.channels,
            nominal_srate=float(_BASIC_RATES[0]),
            channel_format="float32",
            channel_labels=tuple(f"Ch{i + 1}" for i in range(p.channels)),
            unit="uV",
            sample_rates=p.rates,
        )

    # ------------------------------------------------------------- reading
    def open(self, stream: DiscoveredStream, raw: bool = False) -> BleInlet:
        return self._open(stream, raw, impedance=False)

    def impedance(self, stream: DiscoveredStream) -> BleInlet:
        """The samples are the electrodes' impedance in kΩ."""
        return self._open(stream, raw=False, impedance=True)

    def _open(self, stream: DiscoveredStream, raw: bool, impedance: bool) -> BleInlet:
        sdk = self._loaded()
        with self._lock:
            headset = self._headsets.get(stream.source_id)
            if headset is None:
                headset = _Headset(
                    stream.source_id, sdk, self._radio, self.clock, self._learn, curves=self._curves
                )
                self._headsets[stream.source_id] = headset
        mode = _Mode(int(stream.nominal_srate), stream.channel_count, impedance)
        return BleInlet(headset, mode, raw, self.clock)

    def _learn(self, name: str, properties: _Properties) -> None:
        self._properties[name] = properties

    def battery(self, stream: DiscoveredStream) -> Battery | None:
        headset = self._headsets.get(stream.source_id)
        return headset.battery if headset is not None else None

    def batteries(self) -> dict[str, Battery]:
        with self._lock:
            headsets = sorted(self._headsets.items())
        return {name: b for name, h in headsets if (b := h.battery) is not None}

    def close(self) -> None:
        """Lets go of all headsets, so that they stop sending and can be found again."""
        with self._lock:
            threads = [h.close() for h in self._headsets.values()]
        end = time.monotonic() + CLOSE_S
        for thread in threads:
            if thread is not None:
                thread.join(max(0.0, end - time.monotonic()))
