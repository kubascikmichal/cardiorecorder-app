"""The real engine process with the simulated headset."""

import time
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pytest

from cardiorecorder.application import messages as m
from cardiorecorder.application.settings import Settings
from cardiorecorder.infrastructure.engine_process import EngineProcess
from cardiorecorder.infrastructure.storage.library import FileLibrary
from cardiorecorder.infrastructure.storage.paths import DATA_DIR_ENV


def test_engine_records_a_headset_and_finishes_when_the_ui_goes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(DATA_DIR_ENV, str(tmp_path))
    engine = EngineProcess(demo=True)
    events: list = []

    def wait(done: Callable[[], bool], limit: float = 20.0) -> None:
        deadline = time.monotonic() + limit
        while not done():
            assert time.monotonic() < deadline, f"timed out; got {events[-3:]}"
            events.extend(engine.poll())
            time.sleep(0.02)

    try:
        engine.send(m.Search())
        wait(lambda: any(isinstance(e, m.SearchResult) for e in events))
        (stream,) = next(e for e in events if isinstance(e, m.SearchResult)).streams
        use = Settings().with_rate(stream, 500)
        chosen = use.use(use.configured(stream))
        engine.send(m.StartRecording("demo", "", (chosen,)))
        engine.send(m.ShowSignal(chosen))

        def enough() -> bool:
            status = [e for e in events if isinstance(e, m.RecordingStatus) and e.streams]
            shown = any(isinstance(e, m.SignalData) for e in events)
            return shown and bool(status) and status[-1].streams[0].samples > 800

        wait(enough)
    finally:
        engine.stop()  # as when the window closes: no StopRecording was sent
    assert not engine.is_running()
    library = FileLibrary(tmp_path / "recordings", tmp_path / "examples")
    (session,) = library.recordings()
    assert session.status.value == "finished"
    recorded = library.load(session.id).streams[0]
    assert recorded.sample_count == session.streams[0].samples > 800
    assert recorded.info.nominal_srate == 500.0
    assert np.allclose(np.diff(recorded.timestamps), 1 / 500, atol=1e-4)
