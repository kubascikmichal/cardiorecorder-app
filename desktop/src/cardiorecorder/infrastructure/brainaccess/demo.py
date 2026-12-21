"""A simulated headset in place of the SDK, to try the app without hardware (`--demo`)."""

import threading
import time
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import numpy as np

from cardiorecorder.infrastructure.brainaccess.sdk import Sdk
from cardiorecorder.processing.simulation.ecg import SHOWCASE, EcgSimulator

NAME = "DEMO EXG8 001"
CHANNELS = 8
CHUNK = 25
BATTERY_START = 85
BATTERY_DROP_S = 120.0
"""1 % every two minutes, so that the time left shows after ten minutes."""
_KOHM = (6.0, 9.0, 12.0, 28.0, 8.0, 65.0, 11.0, 7.0)


class DemoManager:
    """The part of the SDK's `EEGManager` this app uses: LA, LL and V1 to V6."""

    def __init__(self) -> None:
        self._on_chunk: Callable[[list[Any], int], None] = lambda data, size: None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._on_battery: Callable[[Any], None] = lambda info: None
        self._connected_at = time.monotonic()
        self._forget()

    def _forget(self) -> None:
        # Channel numbers as in `brainaccess.core.eeg_channel`: 1 is the first electrode.
        self._enabled = set(range(1, 1 + CHANNELS))
        self._rate, self._impedance = 250, False

    def connect(self, name: str) -> None:
        time.sleep(0.5)
        self._connected_at = time.monotonic()

    def destroy(self) -> None:
        self.stop_stream()

    def start_stream(self) -> None:
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="demo-headset", daemon=True)
        self._thread.start()

    def stop_stream(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join()
            self._thread = None
        self._forget()

    def set_channel_enabled(self, channel: int, state: bool) -> None:
        (self._enabled.add if state else self._enabled.discard)(channel)

    def set_sample_rate(self, sample_rate: int) -> None:
        self._rate = sample_rate

    def set_impedance_mode(self, mode: Any) -> None:
        self._impedance = bool(mode.value)

    def get_channel_index(self, channel: int) -> int:
        return sorted(self._enabled).index(channel)

    def get_battery_info(self) -> Any:
        used = int((time.monotonic() - self._connected_at) / BATTERY_DROP_S)
        level = max(1, BATTERY_START - used)
        return SimpleNamespace(level=level, is_charging=False, is_charger_connected=False)

    def get_device_info(self) -> Any:
        return SimpleNamespace(device_model=SimpleNamespace(name="EXG8"))

    def get_device_features(self) -> Any:
        return SimpleNamespace(electrode_count=lambda: CHANNELS)

    def set_callback_chunk(self, callback: Callable[[list[Any], int], None]) -> None:
        self._on_chunk = callback

    def set_callback_battery(self, callback: Callable[[Any], None]) -> None:
        self._on_battery = callback

    def set_callback_disconnect(self, callback: Callable[[], None]) -> None: ...

    def _run(self) -> None:
        simulator, start, sent = EcgSimulator(SHOWCASE, seed=3), time.monotonic(), 0
        channels = sorted(self._enabled)
        battery = self.get_battery_info().level
        while not self._stop.wait(max(0.0, start + (sent + CHUNK) / self._rate - time.monotonic())):
            numbers = np.arange(sent, sent + CHUNK, dtype=np.uint64)
            sent += CHUNK
            x = (
                np.tile(_KOHM, (CHUNK, 1))
                if self._impedance
                else simulator.samples(numbers.astype(np.float64) / self._rate)
            )
            data = [
                numbers if c == 0 else x[:, c - 1] if c <= CHANNELS else np.ones(CHUNK, np.uint8)
                for c in channels
            ]
            self._on_chunk(data, CHUNK)
            if (now := self.get_battery_info()).level != battery:
                battery = now.level
                self._on_battery(now)


def load_demo() -> Sdk:
    return Sdk(lambda: [SimpleNamespace(name=NAME)], DemoManager)
