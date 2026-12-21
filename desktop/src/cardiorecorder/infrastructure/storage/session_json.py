"""`session.json`: summary next to each recording, same fields as the Android app writes."""

import hashlib
import json
import xml.etree.ElementTree as ET
from pathlib import Path

from cardiorecorder.domain.recording import Recording, SessionInfo, SessionStatus, StreamSummary
from cardiorecorder.infrastructure.storage.xdf import read_xdf

XDF_NAME = "recording.xdf"
SESSION_NAME = "session.json"


def file_sha256(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def write_session(folder: Path, info: SessionInfo) -> None:
    """Replaces the summary in one step, so a crash never leaves half a file."""
    content = {
        "id": info.id,
        "label": info.label,
        "note": info.note,
        "created": info.created,
        "status": info.status.value,
        "software": info.software,
        "device": info.device,
        "duration_s": round(info.duration_s, 3),
        "file": XDF_NAME,
        "bytes": info.bytes,
        "sha256": info.sha256,
        "markers": info.markers,
        "streams": [
            {
                "name": s.name,
                "type": s.type,
                "source_id": s.source_id,
                "channels": s.channels,
                "srate": s.srate,
                "samples": s.samples,
            }
            for s in info.streams
        ],
    }
    temporary = folder / f"{SESSION_NAME}.tmp"
    temporary.write_text(json.dumps(content, indent=2, ensure_ascii=False), encoding="utf-8")
    temporary.replace(folder / SESSION_NAME)


def read_session(folder: Path) -> SessionInfo:
    c = json.loads((folder / SESSION_NAME).read_text(encoding="utf-8"))
    return SessionInfo(
        id=folder.name,
        label=c.get("label", ""),
        note=c.get("note", ""),
        created=c.get("created", ""),
        status=SessionStatus(c.get("status", "finished")),
        software=c.get("software", ""),
        device=c.get("device", ""),
        duration_s=float(c.get("duration_s", 0)),
        streams=tuple(StreamSummary(**s) for s in c.get("streams", [])),
        bytes=int(c.get("bytes", 0)),
        sha256=c.get("sha256", ""),
        markers=int(c.get("markers", 0)),
    )


def summarise(folder: Path, status: SessionStatus) -> SessionInfo:
    """Rebuilds the summary from the XDF file alone (after a crash, for examples)."""
    path = folder / XDF_NAME
    recording, header = read_xdf(path)
    return session_info(folder.name, path, recording, header, status)


def session_info(
    session_id: str,
    path: Path,
    recording: Recording,
    header: ET.Element | None,
    status: SessionStatus,
) -> SessionInfo:
    def text(tag: str) -> str:
        return (header.findtext(tag) or "") if header is not None else ""

    ends = [recording.start + recording.duration, *(m.time for m in recording.markers[-1:])]
    return SessionInfo(
        id=session_id,
        label=text("label"),
        note=text("note"),
        created=text("created"),
        status=SessionStatus.INTERRUPTED if recording.truncated else status,
        software=text("software"),
        device=text("device"),
        duration_s=max(0.0, max(ends) - recording.start),
        streams=tuple(
            StreamSummary(
                s.info.name,
                s.info.type,
                s.info.source_id,
                s.info.channel_count,
                s.info.nominal_srate,
                s.sample_count,
            )
            for s in recording.streams
        ),
        bytes=path.stat().st_size,
        sha256=file_sha256(path),
        markers=len(recording.markers),
    )
