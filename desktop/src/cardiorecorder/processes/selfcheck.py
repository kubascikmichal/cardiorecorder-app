"""Headless self-check of the runtime (dev and frozen builds).

Exercises every heavy dependency once so that packaging problems (missing DLLs,
plugins, data files) show up in CI instead of on a lab PC.
"""

import json
import platform
import sys
import traceback
from collections.abc import Callable
from pathlib import Path
from typing import Any

from cardiorecorder import __version__

Check = Callable[[], str]


def _numpy_scipy() -> str:
    import numpy as np
    import scipy
    from scipy import signal

    rng = np.random.default_rng(0)
    x = rng.standard_normal((5000, 4))
    sos = signal.butter(4, [8, 30], btype="bandpass", fs=500, output="sos")
    whole = signal.sosfilt(sos, x, axis=0)
    zi = np.zeros((sos.shape[0], 2, x.shape[1]))
    parts = []
    for chunk in np.array_split(x, 37):  # irregular chunking must not change the result
        y, zi = signal.sosfilt(sos, chunk, axis=0, zi=zi)
        parts.append(y)
    assert np.allclose(whole, np.concatenate(parts), atol=1e-12)
    return f"numpy {np.__version__}, scipy {scipy.__version__}, chunk-invariant filtering ok"


def _brainaccess() -> str:
    """Loads the native library; no Bluetooth needed."""
    from brainaccess import core
    from brainaccess.core.eeg_manager import EEGManager

    core.init()
    core.set_config_fields(enable_logs=False)
    with EEGManager() as manager:
        assert not manager.is_connected()
    core.close()
    v = core.get_version()
    return f"BrainAccess core {v.major}.{v.minor}.{v.patch}"


def _zmq_msgpack() -> str:
    import msgpack
    import zmq

    a: zmq.Socket[bytes] = zmq.Context.instance().socket(zmq.PAIR)
    b: zmq.Socket[bytes] = zmq.Context.instance().socket(zmq.PAIR)
    a.bind("inproc://selfcheck")
    b.connect("inproc://selfcheck")
    a.send(msgpack.packb({"x": 1}))
    assert msgpack.unpackb(b.recv()) == {"x": 1}
    a.close()
    b.close()
    return f"pyzmq {zmq.__version__} (libzmq {zmq.zmq_version()}), msgpack ok"


def _pydantic() -> str:
    import pydantic

    class M(pydantic.BaseModel):
        x: int

    assert M.model_validate({"x": "3"}).x == 3
    return f"pydantic {pydantic.__version__}"


def _qt_and_translations() -> str:
    from PySide6 import __version__ as pyside_version
    from PySide6.QtCore import QCoreApplication

    from cardiorecorder.presentation.i18n import LANGUAGES, load_translator

    app = QCoreApplication.instance() or QCoreApplication(sys.argv[:1])
    loaded = [code for code in LANGUAGES if code != "en" and load_translator(app, code)]
    missing = sorted(set(LANGUAGES) - {"en"} - set(loaded))
    assert not missing, f"translations missing: {missing}"
    return f"PySide6 {pyside_version}, translations {sorted(loaded)}"


def _pyqtgraph() -> str:
    import pyqtgraph

    return f"pyqtgraph {pyqtgraph.__version__}"


CHECKS: dict[str, Check] = {
    "numpy_scipy": _numpy_scipy,
    "brainaccess": _brainaccess,
    "zmq_msgpack": _zmq_msgpack,
    "pydantic": _pydantic,
    "qt_translations": _qt_and_translations,
    "pyqtgraph": _pyqtgraph,
}


def run_checks() -> dict[str, Any]:
    results: dict[str, Any] = {}
    for name, check in CHECKS.items():
        try:
            results[name] = {"ok": True, "detail": check()}
        except Exception as exc:  # noqa: BLE001 - report every failure, never abort
            results[name] = {
                "ok": False,
                "detail": f"{type(exc).__name__}: {exc}",
                "trace": traceback.format_exc(),
            }
    return {
        "app_version": __version__,
        "python": sys.version,
        "platform": platform.platform(),
        "frozen": bool(getattr(sys, "frozen", False)),
        "ok": all(r["ok"] for r in results.values()),
        "checks": results,
    }


def run(out: Path | None) -> int:
    report = run_checks()
    text = json.dumps(report, indent=2)
    if out is not None:
        out.write_text(text, encoding="utf-8")
    if sys.stdout is not None:
        print(text)
    return 0 if report["ok"] else 1
