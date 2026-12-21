"""XDF 1.0 (https://github.com/sccn/xdf/wiki/Specifications).

The same kind of file LabRecorder writes, readable by pyxdf, MNE and EEGLAB, and by the Android app.
Chunks: `[NumLengthBytes 1|4|8][Length][Tag u16][content]`, little-endian.
"""

import struct
import xml.etree.ElementTree as ET
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, BinaryIO
from xml.sax.saxutils import escape

import numpy as np
from numpy.typing import NDArray

from cardiorecorder.domain.recording import (
    MARKER_TYPE,
    ChannelInfo,
    Marker,
    RecordedStream,
    Recording,
    StreamInfo,
)

_FILE_HEADER, _STREAM_HEADER, _SAMPLES, _CLOCK_OFFSET, _STREAM_FOOTER = 1, 2, 3, 4, 6
_NUMERIC = {
    "float32": "<f4",
    "double64": "<f8",
    "int8": "<i1",
    "int16": "<i2",
    "int32": "<i4",
    "int64": "<i8",
}
RAW_TIMESTAMPS = "raw"
"""`<timestamps>` in the file header: stamps as sent; the reader synchronises and dejitters."""


def _var_len(n: int) -> bytes:
    if n < 0x100:
        return struct.pack("<BB", 1, n)
    if n <= 0xFFFFFFFF:
        return struct.pack("<BI", 4, n)
    return struct.pack("<BQ", 8, n)


def _header_xml(info: StreamInfo) -> str:
    fields = {
        "name": info.name,
        "type": info.type,
        "channel_count": str(info.channel_count),
        "nominal_srate": repr(info.nominal_srate),
        "channel_format": info.channel_format,
        "source_id": info.source_id,
        "version": "1.1",
        "created_at": repr(info.created_at),
        "hostname": info.hostname,
    }
    head = "".join(f"<{k}>{escape(v)}</{k}>" for k, v in fields.items())
    channels = "".join(
        f"<channel><label>{escape(c.label)}</label><unit>{escape(c.unit)}</unit>"
        f"<type>{escape(c.type)}</type></channel>"
        for c in info.channels
    )
    channels = f"<channels>{channels}</channels>" if channels else ""
    return f'<?xml version="1.0"?><info>{head}<desc>{channels}{info.desc_xml}</desc></info>'


@dataclass(slots=True)
class _Written:
    info: StreamInfo
    count: int = 0
    first: float = 0.0
    last: float = 0.0
    offsets: list[tuple[float, float]] = field(default_factory=list)


class XdfWriter:
    """Streaming writer; use from one thread. Every sample gets its own timestamp."""

    def __init__(self, out: BinaryIO, file_header_xml: str) -> None:
        self._out = out
        self._streams: dict[int, _Written] = {}
        self.bytes_written = out.write(b"XDF:")
        self._chunk(_FILE_HEADER, file_header_xml.encode())

    def add_stream(self, info: StreamInfo) -> int:
        """Writes the stream header; returns the stream id."""
        sid = len(self._streams) + 1
        self._streams[sid] = _Written(info)
        self._chunk(_STREAM_HEADER, struct.pack("<I", sid) + _header_xml(info).encode())
        return sid

    def samples(self, sid: int, timestamps: NDArray[np.float64], data: NDArray[Any]) -> None:
        """`data[sample, channel]`, written as float32."""
        n = len(timestamps)
        if n == 0:
            return
        channels = self._streams[sid].info.channel_count
        rows = np.empty(n, dtype=[("k", "u1"), ("t", "<f8"), ("x", "<f4", (channels,))])
        rows["k"], rows["t"], rows["x"] = 8, timestamps, data
        self._chunk(_SAMPLES, struct.pack("<I", sid) + _var_len(n) + rows.tobytes())
        self._track(sid, float(timestamps[0]), float(timestamps[-1]), n)

    def markers(self, sid: int, markers: Sequence[Marker]) -> None:
        if not markers:
            return
        body = struct.pack("<I", sid) + _var_len(len(markers))
        for m in markers:
            text = m.text.encode()
            body += struct.pack("<Bd", 8, m.time) + _var_len(len(text)) + text
        self._chunk(_SAMPLES, body)
        self._track(sid, markers[0].time, markers[-1].time, len(markers))

    def clock_offset(self, sid: int, time: float, offset: float = 0.0) -> None:
        """Measured at `time` (stream clock): add `offset` to get to the recorder's clock."""
        self._streams[sid].offsets.append((time, offset))
        self._chunk(_CLOCK_OFFSET, struct.pack("<Idd", sid, time, offset))

    def finish(self) -> None:
        """Writes the footers. Call once, last."""
        for sid, s in self._streams.items():
            offsets = "".join(
                f"<offset><time>{t!r}</time><value>{v!r}</value></offset>" for t, v in s.offsets
            )
            xml = (
                f'<?xml version="1.0"?><info><first_timestamp>{s.first!r}</first_timestamp>'
                f"<last_timestamp>{s.last!r}</last_timestamp>"
                f"<sample_count>{s.count}</sample_count>"
                f"<clock_offsets>{offsets}</clock_offsets></info>"
            )
            self._chunk(_STREAM_FOOTER, struct.pack("<I", sid) + xml.encode())
        self._out.flush()

    def flush(self) -> None:
        self._out.flush()

    def _track(self, sid: int, first: float, last: float, n: int) -> None:
        s = self._streams[sid]
        if s.count == 0:
            s.first = first
        s.last = last
        s.count += n

    def _chunk(self, tag: int, content: bytes) -> None:
        self.bytes_written += self._out.write(
            _var_len(len(content) + 2) + struct.pack("<H", tag) + content
        )


# -------------------------------------------------------------------- reading


class _TruncatedError(Exception):
    """The file ends inside a chunk."""


class _Cursor:
    def __init__(self, data: memoryview) -> None:
        self.data = data
        self.pos = 0

    def take(self, n: int) -> memoryview:
        end = self.pos + n
        if n < 0 or end > len(self.data):
            raise _TruncatedError
        out = self.data[self.pos : end]
        self.pos = end
        return out

    def unpack(self, fmt: str) -> Any:
        return struct.unpack(fmt, self.take(struct.calcsize(fmt)))[0]

    def var_len(self) -> int:
        fmt = {1: "<B", 4: "<I", 8: "<Q"}.get(self.unpack("<B"))
        if fmt is None:
            raise _TruncatedError
        return int(self.unpack(fmt))


@dataclass(slots=True)
class _Reading:
    info: StreamInfo
    metadata: ET.Element | None
    times: list[NDArray[np.float64]] = field(default_factory=list)
    data: list[NDArray[np.float32]] = field(default_factory=list)
    strings: list[str] = field(default_factory=list)
    offsets: list[tuple[float, float]] = field(default_factory=list)
    last: float | None = None


def _parse_header(xml: bytes) -> _Reading:
    root = ET.fromstring(xml)

    def text(tag: str) -> str:
        return (root.findtext(tag) or "").strip()

    info = StreamInfo(
        name=text("name"),
        type=text("type"),
        channel_count=int(text("channel_count") or 0),
        nominal_srate=float(text("nominal_srate") or 0),
        channel_format=text("channel_format") or "float32",
        source_id=text("source_id"),
        channels=tuple(
            ChannelInfo(
                c.findtext("label") or "", c.findtext("unit") or "", c.findtext("type") or ""
            )
            for c in root.findall("desc/channels/channel")
        ),
        created_at=float(text("created_at") or 0),
        hostname=text("hostname"),
    )
    return _Reading(info, root.find("desc/neurorehab"))


def _read_samples(c: _Cursor, s: _Reading) -> None:
    n, channels = c.var_len(), s.info.channel_count
    if s.info.channel_format == "string":
        for _ in range(n):
            s.times.append(np.array([_read_time(c, s)]))
            texts = [bytes(c.take(c.var_len())).decode(errors="replace") for _ in range(channels)]
            s.strings.append(" ".join(texts))
        return
    dtype = _NUMERIC[s.info.channel_format]
    row = np.dtype([("k", "u1"), ("t", "<f8"), ("x", dtype, (channels,))])
    rest = c.data[c.pos :]
    if n and len(rest) == n * row.itemsize:
        rows = np.frombuffer(rest, dtype=row)
        if np.all(rows["k"] == 8):  # every sample stamped (our own files): no loop needed
            s.times.append(rows["t"].copy())
            s.data.append(rows["x"].astype(np.float32))
            s.last = float(rows["t"][-1])
            return
    size = np.dtype(dtype).itemsize * channels
    times, values = [], []
    for _ in range(n):
        times.append(_read_time(c, s))
        values.append(np.frombuffer(c.take(size), dtype=dtype).astype(np.float32))
    if n:
        s.times.append(np.array(times))
        s.data.append(np.stack(values))


def _read_time(c: _Cursor, s: _Reading) -> float:
    """The sample's stamp, or the previous one plus a sample period."""
    if c.unpack("<B") == 8:
        s.last = float(c.unpack("<d"))
    else:
        period = 1 / s.info.nominal_srate if s.info.nominal_srate > 0 else 0.0
        s.last = 0.0 if s.last is None else s.last + period
    return s.last


def _read_chunk(c: _Cursor, streams: dict[int, _Reading]) -> bytes | None:
    """Reads one chunk into `streams`; returns the content of a file header chunk."""
    length = c.var_len()
    tag = c.unpack("<H")
    content = _Cursor(c.take(length - 2))
    if tag == _FILE_HEADER:
        return bytes(content.data)
    if tag == _STREAM_HEADER:
        sid = content.unpack("<I")
        streams[sid] = _parse_header(bytes(content.data[4:]))
    elif tag in (_SAMPLES, _CLOCK_OFFSET):
        stream = streams.get(content.unpack("<I"))
        if stream is not None and tag == _SAMPLES:
            _read_samples(content, stream)
        elif stream is not None:
            stream.offsets.append((content.unpack("<d"), content.unpack("<d")))
    return None


def _synchronise(t: NDArray[np.float64], s: _Reading) -> NDArray[np.float64]:
    """Raw stamps -> regular stamps on the recorder's clock (same idea as pyxdf).

    Clock offsets are fitted with a line (offset + drift). Then the jitter of a regular stream is
    removed by a straight-line fit per uninterrupted segment.
    """
    if s.offsets and any(v for _, v in s.offsets):
        when, offset = np.array(s.offsets).T
        ref = float(when[0])
        degree = 1 if len(when) > 1 else 0
        t = t + np.polyval(np.polyfit(when - ref, offset, degree), t - ref)
    if s.info.nominal_srate <= 0 or len(t) < 2:
        return t
    gaps = np.flatnonzero(np.abs(np.diff(t)) > max(1.0, 2 / s.info.nominal_srate)) + 1
    out = t.copy()
    for segment in np.split(np.arange(len(t)), gaps):
        if len(segment) > 1:
            i = segment - segment.mean()
            mean = t[segment].mean()
            slope = float(np.sum(i * (t[segment] - mean)) / np.sum(i * i))
            out[segment] = mean + slope * i
    return out


def read_xdf(path: Path) -> tuple[Recording, ET.Element | None]:
    """Reads a whole file; also returns our `<neurorehab>` file-header element, if present.

    Tolerant: a file cut short is read up to its last complete chunk and marked truncated.
    """
    data = path.read_bytes()
    if data[:4] != b"XDF:":
        raise ValueError("not an XDF file")
    cursor = _Cursor(memoryview(data))
    cursor.pos = 4
    streams: dict[int, _Reading] = {}
    header: ET.Element | None = None
    truncated = False
    while cursor.pos < len(data):
        try:
            xml = _read_chunk(cursor, streams)
        except _TruncatedError:
            truncated = True
            break
        if xml is not None:
            header = ET.fromstring(xml).find("neurorehab")
    # The tablet stamps with one clock and regular times; everything else needs synchronising.
    raw = header is None or header.findtext("timestamps") == RAW_TIMESTAMPS
    signals, markers = [], []
    for s in streams.values():
        if not s.times:
            continue
        t = np.concatenate(s.times)
        t = _synchronise(t, s) if raw else t
        if s.info.channel_format == "string":
            if s.info.type == MARKER_TYPE:
                markers += [Marker(float(a), b) for a, b in zip(t, s.strings, strict=True)]
        else:
            signals.append(RecordedStream(s.info, t, np.concatenate(s.data), (), s.metadata))
    markers.sort(key=lambda m: m.time)
    clock = header.findtext("clock_at_start") if header is not None else None
    start = float(clock) if clock else min((float(s.timestamps[0]) for s in signals), default=0.0)
    return Recording(tuple(signals), tuple(markers), start, truncated), header
