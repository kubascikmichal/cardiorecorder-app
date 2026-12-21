"""Ports: recordings and settings on disk."""

from pathlib import Path
from typing import Protocol

from cardiorecorder.application.settings import Settings
from cardiorecorder.domain.recording import Recording, SessionInfo, StreamInfo
from cardiorecorder.domain.streams import SampleChunk


class Recorder(Protocol):
    """Writes one recording at a time. Only `start` and `stop` may block (briefly)."""

    @property
    def id(self) -> str:
        """Current recording, or empty."""
        ...

    @property
    def bytes_written(self) -> int: ...

    @property
    def error(self) -> str:
        """Why writing failed (disk full, …); empty while it is fine."""
        ...

    def start(self, label: str, note: str) -> str: ...

    def add_stream(self, info: StreamInfo) -> int:
        """Announces a stream of the current recording; returns its handle."""
        ...

    def samples(self, handle: int, chunk: SampleChunk) -> None: ...

    def clock_offset(self, handle: int, time: float, offset: float) -> None: ...

    def marker(self, time: float, text: str) -> None: ...

    def stop(self) -> SessionInfo:
        """Finishes the file and returns its summary."""
        ...


class RecordingsLibrary(Protocol):
    """Finished recordings and the read-only examples."""

    def recordings(self) -> list[SessionInfo]:
        """Newest first."""
        ...

    def examples(self) -> list[SessionInfo]: ...

    def load(self, session_id: str) -> Recording: ...

    def delete(self, session_id: str) -> None: ...

    def export(self, session_id: str, folder: Path) -> Path:
        """Copies the recording into a new subfolder of `folder`; returns that subfolder."""
        ...


class SettingsStore(Protocol):
    def load(self) -> Settings: ...

    def save(self, settings: Settings) -> None: ...
