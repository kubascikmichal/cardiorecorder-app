"""Offline analysis of recorded raw data with the same code as the live screens.

Deterministic: the same file always gives the same numbers.
"""

import math
from collections.abc import Iterator
from dataclasses import dataclass, replace

import numpy as np
from numpy.typing import NDArray

from cardiorecorder.domain.recording import ChannelInfo, RecordedStream
from cardiorecorder.domain.streams import SampleChunk
from cardiorecorder.processing.ecg.findings import Finding
from cardiorecorder.processing.ecg.hrv import HrvSummary, hrv_summary, normal_intervals
from cardiorecorder.processing.ecg.leads import EcgSetup, SingleLead, TwelveLeadSetup
from cardiorecorder.processing.ecg.measurements import EcgMeasurements
from cardiorecorder.processing.ecg.processor import (
    BeatClass,
    ClassifiedBeat,
    EcgProcessor,
    EcgQuality,
)
from cardiorecorder.processing.ecg.rpeaks import Beat
from cardiorecorder.processing.filters import FilterBank, Floats, band_pass, mains_notch
from cardiorecorder.processing.stream_metadata import read_ecg_setup

SEGMENT_SECONDS = 300.0


@dataclass(frozen=True, slots=True, eq=False)
class EcgAnalysis:
    lead_label: str
    lead_names: tuple[str, ...]
    setup: EcgSetup
    beats: tuple[Beat, ...]
    classified: tuple[ClassifiedBeat, ...]
    class_counts: dict[BeatClass, int]
    measurements: tuple[EcgMeasurements, ...]
    findings: tuple[Finding, ...]
    hrv: HrvSummary | None
    segments: tuple[tuple[float, HrvSummary | None], ...]
    """HRV per 5-minute segment: (segment start, summary)."""
    hr_times: Floats
    hr: Floats
    """Heart rate from normal intervals; NaN at artefacts."""
    quality_ok_pct: float


def chunks(stream: RecordedStream, seconds: float) -> Iterator[SampleChunk]:
    """The stream as consecutive chunks (what the live pipelines expect)."""
    per = max(1, int(seconds * stream.info.nominal_srate))
    for i in range(0, stream.sample_count, per):
        yield SampleChunk(stream.timestamps[i : i + per], stream.data[i : i + per])


def analyze(stream: RecordedStream) -> EcgAnalysis:
    if stream.info.type != "ECG":
        raise ValueError(f"this is a recording of {stream.info.type}, not of an ECG")
    return analyze_ecg(stream)


def ecg_setup(stream: RecordedStream) -> EcgSetup:
    """Wiring stored in the stream header, else the first two channels as one lead."""
    stored = read_ecg_setup(stream.metadata, stream.info.labels)
    return stored or SingleLead.default(stream.info.channel_count)


def analyze_ecg(stream: RecordedStream) -> EcgAnalysis:
    labels = stream.info.labels
    setup = ecg_setup(stream)
    p = EcgProcessor(labels, stream.info.nominal_srate, setup, keep_median_beats=True)
    qualities = []
    for chunk in chunks(stream, 1.0):
        p.process(chunk)
        qualities.append(p.quality)
    p.finish()
    timed = [(b.time, b.rr) for b in p.beats if b.rr is not None]
    rr = [x for _, x in timed]
    segments = []
    start, last = float(stream.timestamps[0]), float(stream.timestamps[-1])
    while start < last:
        part = [x for t, x in timed if start <= t < start + SEGMENT_SECONDS]
        segments.append((start, hrv_summary(part)))
        start += SEGMENT_SECONDS
    return EcgAnalysis(
        lead_label=setup.label(labels) if isinstance(setup, SingleLead) else "12-lead",
        lead_names=p.lead_names,
        setup=setup,
        beats=tuple(p.beats),
        classified=tuple(p.classified),
        class_counts=p.class_counts(),
        measurements=tuple(p.measurement_history),
        findings=tuple(p.findings.all),
        hrv=hrv_summary(rr),
        segments=tuple(segments),
        hr_times=np.array([t for t, _ in timed]),
        hr=np.array(
            [60 / x if ok else math.nan for x, ok in zip(rr, normal_intervals(rr), strict=True)]
        ),
        quality_ok_pct=100.0 * qualities.count(EcgQuality.OK) / max(1, len(qualities)),
    )


def display_stream(stream: RecordedStream) -> RecordedStream:
    """What the viewer shows: the 12 derived leads of a 12-lead ECG, else the stream itself."""
    if stream.info.type != "ECG":
        return stream
    setup = read_ecg_setup(stream.metadata, stream.info.labels)
    if not isinstance(setup, TwelveLeadSetup):
        return stream
    names = setup.lead_names(stream.info.labels)
    info = replace(
        stream.info,
        channel_count=len(names),
        channels=tuple(ChannelInfo(n, "microvolts", "ECG") for n in names),
    )
    return replace(stream, info=info, data=setup.derive(stream.data).astype(np.float32))


def display_filter(stream: RecordedStream) -> NDArray[np.float32]:
    """Viewing filters as on the live screens (0.5-40 Hz, 50 Hz notch).

    The mean over the first second is subtracted and the filters are warmed up on that second
    mirrored about the first sample, so electrode offsets don't ring at the start.
    """
    fs = stream.info.nominal_srate
    if fs <= 0 or stream.sample_count == 0:
        return stream.data
    lo, hi = 0.5, 40.0
    if hi >= fs / 2:  # too slow for this band: show as recorded
        return stream.data
    x = stream.data.astype(np.float64)
    first = x[: max(1, int(fs))]
    offset = first.mean(axis=0)
    bank = FilterBank(mains_notch(fs) + band_pass(lo, hi, fs), x.shape[1])
    bank.process(2.0 * x[0] - first[:0:-1] - offset)
    return bank.process(x - offset).astype(np.float32)
