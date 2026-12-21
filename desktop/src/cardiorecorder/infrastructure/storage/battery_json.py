"""`battery.json` in the data folder: the battery curve learned for each headset."""

import json
import math
import threading
from pathlib import Path
from typing import Any

from cardiorecorder.domain.battery import Curve


def _valid(entries: Any) -> dict[int, float]:
    curve = {}
    for key, seconds in entries.items() if isinstance(entries, dict) else ():
        number = isinstance(seconds, int | float) and math.isfinite(seconds) and seconds > 0
        if number and key.isdecimal() and 1 <= int(key) <= 100:
            curve[int(key)] = float(seconds)
    return curve


class JsonBatteryCurves:
    """Nothing depends on this file: when it can't be read or written, the app measures anew."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = threading.Lock()  # each headset reports in a thread of its own
        try:
            content = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            content = {}
        self._curves = (
            {name: _valid(entries) for name, entries in content.items()}
            if isinstance(content, dict)
            else {}
        )

    def load(self, headset: str) -> Curve:
        return self._curves.get(headset, {})

    def save(self, headset: str, curve: Curve) -> None:
        with self._lock:
            self._curves[headset] = {i: round(s, 1) for i, s in sorted(curve.items())}
            temporary = self._path.with_suffix(".tmp")
            try:
                self._path.parent.mkdir(parents=True, exist_ok=True)
                temporary.write_text(json.dumps(self._curves, indent=1), encoding="utf-8")
                temporary.replace(self._path)
            except OSError:
                return
