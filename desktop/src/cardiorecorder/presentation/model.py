"""The UI's view of the engine, the settings and the recordings; the screens listen to it."""

import time
from collections.abc import Callable

from PySide6.QtCore import QObject, QTimer, Signal

from cardiorecorder.application import messages as m
from cardiorecorder.application.ports.engine_link import EngineLink
from cardiorecorder.application.ports.storage import RecordingsLibrary, SettingsStore
from cardiorecorder.application.settings import Settings
from cardiorecorder.domain.engine import Heartbeat
from cardiorecorder.domain.streams import DiscoveredStream
from cardiorecorder.presentation.widgets import Background

POLL_MS = 33
ENGINE_TIMEOUT_S = 3.0


class AppModel(QObject):
    streams_changed = Signal()
    """New search result, or a headset was set up differently."""
    signal_data = Signal(object)
    signal_status = Signal(object)
    battery_alert = Signal(str, object)
    """Name of the headset and its `Battery`."""
    battery_fine = Signal(str)
    impedance_status = Signal(object)
    recording_changed = Signal()
    recordings_changed = Signal()
    """The list on disk changed."""
    ecg_trace = Signal(object)
    ecg_changed = Signal()
    engine_changed = Signal()

    def __init__(
        self, engine: EngineLink, library: RecordingsLibrary, store: SettingsStore
    ) -> None:
        super().__init__()
        self._engine, self.library, self._store = engine, library, store
        self.settings = store.load()
        self._found: tuple[DiscoveredStream, ...] = ()
        self.streams: tuple[DiscoveredStream, ...] = ()
        """What the last search found, with the sample rates and channel names set here."""
        self.searching = False
        self.search_error = ""
        self.bluetooth_error = ""
        self.recording = m.RecordingStatus()
        self.ecg = m.EcgStatus()
        self.heartbeats_seen = 0
        self.last_beat: Heartbeat | None = None
        self.settings_error = ""
        self._last_beat_at = time.monotonic()
        self._engine_state = ""
        self.background = Background(self)
        self._alerted: dict[str, int] = {}
        self._timer = QTimer(self)
        self._timer.setInterval(POLL_MS)
        self._timer.timeout.connect(self.poll)
        self._timer.start()

    # ------------------------------------------------------------- engine
    def send(self, command: m.Command) -> None:
        self._engine.send(command)

    @property
    def engine_state(self) -> str:
        """starting | running | silent | stopped"""
        if not self._engine.is_running():
            return "stopped"
        if self.last_beat is None:
            return "starting"
        silent = time.monotonic() - self._last_beat_at > ENGINE_TIMEOUT_S
        return "silent" if silent else "running"

    def poll(self) -> None:
        for event in self._engine.poll():
            self._on_event(event)
        if (state := self.engine_state) != self._engine_state:
            self._engine_state = state
            self.engine_changed.emit()

    def _on_event(self, event: m.Event) -> None:
        match event:
            case Heartbeat():
                self.heartbeats_seen += 1
                self.last_beat, self._last_beat_at = event, time.monotonic()
            case m.SignalData():
                self.signal_data.emit(event)
            case m.EcgTrace():
                self.ecg_trace.emit(event)
            case m.SearchResult():
                self._found, self.search_error = event.streams, event.error
                self.bluetooth_error = event.bluetooth_error
                self.searching = False
                self._configure_streams()
                self.streams_changed.emit()
            case m.SignalStatus():
                self.signal_status.emit(event)
            case m.BatteryStatus():
                self._on_battery(event)
            case m.ImpedanceStatus():
                self.impedance_status.emit(event)
            case m.RecordingStatus():
                changed = event.id != self.recording.id
                self.recording = event
                self.recording_changed.emit()
                if changed:
                    self.recordings_changed.emit()
            case m.RecordingFinished():
                self.recordings_changed.emit()
            case m.EcgStatus():
                self.ecg = event
                self.ecg_changed.emit()
            case m.ExamplesReady():
                self.recordings_changed.emit()

    def _on_battery(self, event: m.BatteryStatus) -> None:
        """Quiet, except when a headset reaches another of the alert levels."""
        for name, battery in event.headsets:
            if battery.alert > self._alerted.get(name, 0):
                self.battery_alert.emit(name, battery)
            self._alerted[name] = battery.alert
            if not battery.alert:
                self.battery_fine.emit(name)

    # ------------------------------------------------------------ streams
    def search(self) -> None:
        if not self.searching:
            self.searching = True
            self.send(m.Search())
            self.streams_changed.emit()

    def _configure_streams(self) -> None:
        self.streams = tuple(self.settings.configured(s) for s in self._found)

    @property
    def in_use(self) -> bool:
        """A recording or an analysis runs: headsets must not be set up differently now."""
        return self.is_recording or self.ecg.running

    def updated(self, stream: DiscoveredStream | None) -> DiscoveredStream | None:
        """The same stream as it is set up now; unchanged if it is no longer listed."""
        if stream is None:
            return None
        return next((s for s in self.streams if s.key == stream.key), stream)

    # ----------------------------------------------------------- settings
    def change_settings(self, change: Callable[[Settings], Settings]) -> None:
        self.settings = change(self.settings)
        try:
            self._store.save(self.settings)
            self.settings_error = ""
        except OSError as e:
            self.settings_error = str(e)
            self.engine_changed.emit()

    def set_rate(self, stream: DiscoveredStream, rate: int) -> None:
        self._set_up(lambda s: s.with_rate(stream, rate))

    def set_channel_names(self, stream: DiscoveredStream, names: tuple[str, ...]) -> None:
        self._set_up(lambda s: s.with_channel_names(stream, names))

    def _set_up(self, change: Callable[[Settings], Settings]) -> None:
        self.change_settings(change)
        self._configure_streams()
        self.streams_changed.emit()

    @property
    def is_recording(self) -> bool:
        return bool(self.recording.id)

    def close(self) -> None:
        self._timer.stop()
        self.background.close()
