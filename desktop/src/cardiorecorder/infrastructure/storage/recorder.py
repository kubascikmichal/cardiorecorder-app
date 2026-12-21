"""Writes a recording: `recordings/<yyyyMMdd-HHmmss>/recording.xdf` and `session.json`.

Data goes through a queue to one writer thread, which flushes at least once a second, so a
crash loses about a second at most. The recorder keeps time stamps as the senders gave them
together with the clock offsets, so the file holds the truly raw data.
"""

import platform
import queue
import threading
import time
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import BinaryIO
from xml.sax.saxutils import escape

from cardiorecorder import __version__
from cardiorecorder.domain.recording import (
    MARKER_TYPE,
    Marker,
    SessionInfo,
    SessionStatus,
    StreamInfo,
    StreamSummary,
)
from cardiorecorder.domain.streams import SampleChunk
from cardiorecorder.infrastructure.storage.session_json import (
    XDF_NAME,
    file_sha256,
    read_session,
    summarise,
    write_session,
)
from cardiorecorder.infrastructure.storage.xdf import RAW_TIMESTAMPS, XdfWriter

FLUSH_SECONDS = 1.0
_MARKERS = 0
"""Handle of the marker stream."""

_Job = Callable[[XdfWriter], object]


class XdfRecorder:
    def __init__(self, folder: Path, clock: Callable[[], float]) -> None:
        self._folder, self._clock = folder, clock
        self._queue: queue.Queue[_Job | None] = queue.Queue()
        self._thread: threading.Thread | None = None
        self._session = SessionInfo("")
        self._start = 0.0
        self._streams: list[StreamInfo] = []
        self._counts: list[int] = []
        self.bytes_written = 0
        self.error = ""

    @property
    def id(self) -> str:
        return self._session.id

    def start(self, label: str, note: str) -> str:
        if self._thread is not None:
            return self.id
        now = datetime.now().astimezone()
        session_id = now.strftime("%Y%m%d-%H%M%S")
        while (self._folder / session_id).exists():
            session_id += "b"
        folder = self._folder / session_id
        folder.mkdir(parents=True)
        self._start = self._clock()
        self._session = SessionInfo(
            id=session_id,
            label=label,
            note=note,
            created=now.isoformat(timespec="milliseconds"),
            status=SessionStatus.RECORDING,
            software=f"CardioRecorder {__version__}",
            device=platform.system(),
        )
        write_session(folder, self._session)
        self._queue = queue.Queue()
        self._streams, self._counts = [], []
        self.bytes_written, self.error = 0, ""
        out = (folder / XDF_NAME).open("wb")
        self._thread = threading.Thread(target=self._write, args=(out,), name="recorder")
        self._thread.start()
        self.add_stream(
            StreamInfo(
                "CardioRecorder markers",
                MARKER_TYPE,
                1,
                0.0,
                "string",
                "cardiorecorder-markers",
                created_at=self._start,
            )
        )
        self.clock_offset(_MARKERS, self._start, 0.0)
        return session_id

    def add_stream(self, info: StreamInfo) -> int:
        self._streams.append(info)
        self._counts.append(0)
        self._queue.put(lambda w: w.add_stream(info))
        return len(self._streams) - 1

    def samples(self, handle: int, chunk: SampleChunk) -> None:
        self._counts[handle] += chunk.sample_count
        # XDF stream ids count from 1 in the order of the headers.
        self._queue.put(lambda w: w.samples(handle + 1, chunk.timestamps, chunk.data))

    def clock_offset(self, handle: int, time: float, offset: float) -> None:
        self._queue.put(lambda w: w.clock_offset(handle + 1, time, offset))

    def marker(self, time: float, text: str) -> None:
        self._counts[_MARKERS] += 1
        self._queue.put(lambda w: w.markers(_MARKERS + 1, [Marker(time, text)]))

    def stop(self) -> SessionInfo:
        assert self._thread is not None
        now = self._clock()
        self.clock_offset(_MARKERS, now, 0.0)
        self._queue.put(None)
        self._thread.join()
        self._thread = None
        folder = self._folder / self.id
        path = folder / XDF_NAME
        info = replace(
            self._session,
            status=SessionStatus.INTERRUPTED if self.error else SessionStatus.FINISHED,
            duration_s=round(now - self._start, 3),
            streams=tuple(
                StreamSummary(s.name, s.type, s.source_id, s.channel_count, s.nominal_srate, count)
                for s, count in zip(self._streams[1:], self._counts[1:], strict=True)
            ),
            markers=self._counts[_MARKERS],
        )
        self._session = SessionInfo("")
        try:
            info = replace(info, bytes=path.stat().st_size, sha256=file_sha256(path))
            write_session(folder, info)
        except OSError as e:  # the data file stays; the summary is rebuilt at the next start
            self.error = self.error or str(e)
        return info

    def _write(self, out: BinaryIO) -> None:
        with out:
            try:
                header = self._session
                writer = XdfWriter(
                    out,
                    '<?xml version="1.0"?><info><version>1.0</version><neurorehab>'
                    f"<id>{escape(header.id)}</id><label>{escape(header.label)}</label>"
                    f"<note>{escape(header.note)}</note><created>{header.created}</created>"
                    f"<software>{escape(header.software)}</software>"
                    f"<device>{escape(header.device)}</device>"
                    f"<clock_at_start>{self._start!r}</clock_at_start>"
                    f"<timestamps>{RAW_TIMESTAMPS}</timestamps></neurorehab></info>",
                )
                flushed = time.monotonic()
                while (job := self._queue.get()) is not None:
                    job(writer)
                    self.bytes_written = writer.bytes_written
                    if time.monotonic() - flushed >= FLUSH_SECONDS:
                        writer.flush()
                        flushed = time.monotonic()
                writer.finish()
                self.bytes_written = writer.bytes_written
            except OSError as e:
                self.error = str(e)


def recover_interrupted(folder: Path) -> None:
    """Rebuilds the summary of recordings cut off by a crash or power loss. Call at start."""
    if not folder.is_dir():
        return
    for path in folder.iterdir():
        try:
            if read_session(path).status is SessionStatus.RECORDING:
                write_session(path, summarise(path, SessionStatus.INTERRUPTED))
        except (OSError, ValueError, KeyError, TypeError):
            continue  # nothing readable in there; leave it alone
