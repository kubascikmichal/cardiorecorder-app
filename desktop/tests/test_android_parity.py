"""Desktop and Android must give the same numbers.

`golden/android_offline_analysis.json` holds what the Kotlin core computed for the two example
recordings. The same recordings are generated and analysed here. To refresh it after a deliberate
change of the methods, change both apps and export again from the Kotlin core.
"""

import json
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from cardiorecorder.domain.recording import Recording
from cardiorecorder.infrastructure.storage.examples import EXAMPLE_IDS, ensure_examples
from cardiorecorder.infrastructure.storage.session_json import XDF_NAME
from cardiorecorder.infrastructure.storage.xdf import read_xdf
from cardiorecorder.processing.offline import analyze_ecg

GOLDEN = json.loads(
    (Path(__file__).parent / "golden" / "android_offline_analysis.json").read_text("utf-8")
)
TIME = 1e-6  # s
VALUE = 1e-3  # %, ms, µV, degrees


@pytest.fixture(scope="module")
def recordings(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Recording]:
    root = tmp_path_factory.mktemp("examples")
    ensure_examples(root)
    return {i: read_xdf(root / i / XDF_NAME)[0] for i in EXAMPLE_IDS}


def close(actual: Any, expected: Any, tolerance: float) -> None:
    a = np.array(actual, dtype=np.float64)  # None becomes NaN
    b = np.array(expected, dtype=np.float64)
    np.testing.assert_allclose(a, b, rtol=0, atol=tolerance, equal_nan=True)


@pytest.mark.parametrize("example", EXAMPLE_IDS)
def test_same_recordings(recordings: dict[str, Recording], example: str) -> None:
    golden, rec = GOLDEN[example], recordings[example]
    assert rec.streams[0].sample_count == golden["samples"]
    assert len(rec.markers) == golden["markers"]
    for probe in golden["probe"]:
        close(rec.streams[0].data[probe["i"]], probe["x"], VALUE)


@pytest.mark.parametrize("example", ["example-ecg12", "example-ecg1"])
def test_ecg(recordings: dict[str, Recording], example: str) -> None:
    golden = GOLDEN[example]
    a = analyze_ecg(recordings[example].streams[0])
    assert a.lead_label == golden["lead"]
    assert list(a.lead_names) == golden["leads"]
    close([(b.time, b.rr) for b in a.beats], [b[:2] for b in golden["beats"]], TIME)
    close([b.amplitude for b in a.beats], [b[2] for b in golden["beats"]], VALUE)
    assert [c.kind.name for c in a.classified] == [c[0] for c in golden["classified"]]
    close([c.qrs_ms for c in a.classified], [c[1] for c in golden["classified"]], VALUE)
    close([c.correlation for c in a.classified], [c[2] for c in golden["classified"]], 1e-6)
    assert {k.name: v for k, v in a.class_counts.items()} == golden["counts"]

    assert len(a.measurements) == len(golden["measurements"])
    for m, g in zip(a.measurements, golden["measurements"], strict=True):
        assert (m.beats_used, m.regular, m.p_wave) == (g["beats"], g["regular"], g["p"])
        intervals = [m.time * 1000, m.rr_ms, m.pr_ms, m.p_duration_ms, m.qrs_ms, m.qt_ms]
        close(
            intervals, [g["time"] * 1000, *(g[k] for k in ("rr", "pr", "pd", "qrs", "qt"))], VALUE
        )
        close(
            [m.qtc_bazett_ms, m.qtc_fridericia_ms, m.p_axis, m.qrs_axis, m.t_axis],
            [g[k] for k in ("qtcb", "qtcf", "pa", "qa", "ta")],
            VALUE,
        )
        close([m.sokolow_lyon, m.limb_qrs_max_ptp], [g["sok"], g["limb"]], VALUE)
        close([x.st_j for x in m.leads], g["stj"], VALUE)
        close([x.st_60 for x in m.leads], g["st60"], VALUE)
        close([x.r_amp for x in m.leads], g["r"], VALUE)

    assert [(f.kind.name, f.severity.name, list(f.leads), f.count) for f in a.findings] == [
        (f[0], f[1], f[5], f[6]) for f in golden["findings"]
    ]
    close([(f.start, f.end) for f in a.findings], [f[2:4] for f in golden["findings"]], TIME)
    close([f.value for f in a.findings], [f[4] for f in golden["findings"]], VALUE)
    h = a.hrv
    assert h is not None
    close(
        [h.intervals, h.nn_count, h.mean_hr, h.sdnn, h.rmssd, h.pnn50, h.sd1, h.sd2],
        golden["hrv"],
        VALUE,
    )
    close(a.quality_ok_pct, golden["ok"], VALUE)
