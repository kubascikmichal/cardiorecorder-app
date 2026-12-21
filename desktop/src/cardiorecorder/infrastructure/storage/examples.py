"""Showcase recordings from the synthetic generators, written exactly like real ones.

So the viewer and the analysis can be tried without a headset. Deterministic, and sample for
sample the same as in the Android app. Markers starting with `sim:` say what was simulated.
"""

import shutil
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

from cardiorecorder.domain.recording import (
    MARKER_TYPE,
    ChannelInfo,
    Marker,
    SessionStatus,
    StreamInfo,
)
from cardiorecorder.infrastructure.storage.session_json import (
    SESSION_NAME,
    XDF_NAME,
    summarise,
    write_session,
)
from cardiorecorder.infrastructure.storage.xdf import XdfWriter
from cardiorecorder.processing.ecg.leads import SingleLead, TwelveLeadSetup
from cardiorecorder.processing.filters import Floats
from cardiorecorder.processing.simulation.ecg import (
    SHOWCASE,
    SINGLE_LEAD_CHANNELS,
    TWELVE_LEAD_CHANNELS,
    EcgSimulator,
    SingleLeadEcgSimulator,
)
from cardiorecorder.processing.stream_metadata import metadata_xml

VERSION = 1
"""Bump when the content changes: the app rewrites the examples."""
_CLOCK0 = 1000.0
_DEVICE = "synthetic"


@dataclass(frozen=True, slots=True)
class _Example:
    id: str
    label: str
    type: str
    seconds: float
    fs: float
    channels: tuple[str, ...]
    generate: Callable[[], Callable[[Floats], NDArray[np.float32]]]
    metadata: str
    markers: list[tuple[float, str]] = field(default_factory=list)


def _examples() -> list[_Example]:
    twelve = TWELVE_LEAD_CHANNELS
    wiring = ",".join(f"{c}={c}" for c in twelve)
    return [
        _Example(
            "example-ecg12",
            "Example · ECG, 12 leads",
            "ECG",
            270.0,
            250.0,
            twelve,
            lambda: EcgSimulator(SHOWCASE, seed=13).samples,
            metadata_xml(twelve, ecg=TwelveLeadSetup.default(twelve)),
            [
                (0.5, f"ecg_start 12-lead {wiring}"),
                (0.1, "sim: normal rhythm 72/min"),
                (60.1, "sim: premature and wide beats"),
                (120.1, "sim: irregular rhythm, no P waves"),
                (180.1, "sim: fast rhythm 112/min"),
                (220.1, "sim: normal rhythm 68/min"),
                (240.1, "sim: pause 2.5 s"),
                (269.5, "ecg_stop"),
            ],
        ),
        _Example(
            "example-ecg1",
            "Example · ECG, one lead",
            "ECG",
            120.0,
            250.0,
            SINGLE_LEAD_CHANNELS,
            lambda: SingleLeadEcgSimulator(seed=14, premature_every=17).samples,
            metadata_xml(SINGLE_LEAD_CHANNELS, ecg=SingleLead(0, 1)),
            [
                (0.5, "ecg_start lead=LA − RA"),
                (40.0, "sim: movement artefact 3 s"),
                (85.0, "sim: movement artefact 3 s"),
                (119.5, "ecg_stop"),
            ],
        ),
    ]


EXAMPLE_IDS = ("example-ecg12", "example-ecg1")


def ensure_examples(root: Path) -> None:
    """Writes the examples into `root` unless this version is already there."""
    stamp = root / "version"
    complete = all((root / i / SESSION_NAME).exists() for i in EXAMPLE_IDS)
    if complete and stamp.exists() and stamp.read_text().strip() == str(VERSION):
        return
    for example in _examples():
        folder = root / example.id
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir(parents=True)
        _write(folder, example)
    stamp.write_text(str(VERSION))


def _write(folder: Path, e: _Example) -> None:
    header = (
        '<?xml version="1.0"?><info><version>1.0</version><neurorehab>'
        f"<id>{e.id}</id><label>{e.label}</label><note></note>"
        "<created>2026-11-13T10:00:00+01:00</created>"
        f"<software>CardioRecorder example generator</software><device>{_DEVICE}</device>"
        f"<clock_at_start>{_CLOCK0}</clock_at_start></neurorehab></info>"
    )
    info = StreamInfo(
        name=f"Example {e.type} (synthetic)",
        type=e.type,
        channel_count=len(e.channels),
        nominal_srate=e.fs,
        channel_format="float32",
        source_id=e.id,
        channels=tuple(ChannelInfo(c, "microvolts", e.type) for c in e.channels),
        desc_xml=e.metadata,
        created_at=_CLOCK0,
        hostname=_DEVICE,
    )
    marker_info = StreamInfo(
        "CardioRecorder markers",
        MARKER_TYPE,
        1,
        0.0,
        "string",
        "cardiorecorder-markers",
        hostname=_DEVICE,
    )
    marks = [(0.0, "recording_start"), *e.markers, (e.seconds, "recording_stop")]
    n, per = int(e.seconds * e.fs), int(e.fs / 2)
    generate = e.generate()
    with (folder / XDF_NAME).open("wb") as out:
        w = XdfWriter(out, header)
        marker_id = w.add_stream(marker_info)
        stream_id = w.add_stream(info)
        for sid in (marker_id, stream_id):
            w.clock_offset(sid, _CLOCK0)
        for start in range(0, n, per):
            t = np.arange(start, min(n, start + per)) / e.fs
            w.samples(stream_id, _CLOCK0 + t, generate(t))
        w.markers(marker_id, [Marker(_CLOCK0 + t, text) for t, text in sorted(marks)])
        for sid in (marker_id, stream_id):
            w.clock_offset(sid, _CLOCK0 + e.seconds)
        w.finish()
    write_session(folder, summarise(folder, SessionStatus.FINISHED))
