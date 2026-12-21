"""Composition root of the engine process (P1): acquisition, recording and live analysis."""

import os
import sys
import threading
import time

from cardiorecorder import __version__
from cardiorecorder.application.engine import EngineService
from cardiorecorder.application.messages import ExamplesReady
from cardiorecorder.infrastructure.brainaccess.demo import load_demo
from cardiorecorder.infrastructure.brainaccess.sdk import load_sdk
from cardiorecorder.infrastructure.brainaccess.source import BrainAccessSource
from cardiorecorder.infrastructure.bus.channel import EngineChannel
from cardiorecorder.infrastructure.engine_process import TOKEN_ENV
from cardiorecorder.infrastructure.storage.battery_json import JsonBatteryCurves
from cardiorecorder.infrastructure.storage.examples import ensure_examples
from cardiorecorder.infrastructure.storage.paths import data_dir, examples_dir, recordings_dir
from cardiorecorder.infrastructure.storage.recorder import XdfRecorder, recover_interrupted

TICK_S = 0.02


def _wait_for_parent_exit(stop: threading.Event) -> None:
    # stdin is a pipe owned by the UI; EOF means the UI is gone.
    if sys.stdin is not None:
        sys.stdin.read()
    stop.set()


class _Examples:
    """Writes the example recordings in the background (a few seconds, first start only)."""

    def __init__(self) -> None:
        self.result: ExamplesReady | None = None
        threading.Thread(target=self._run, name="examples", daemon=True).start()

    def _run(self) -> None:
        try:
            ensure_examples(examples_dir())
            self.result = ExamplesReady()
        except OSError as e:
            self.result = ExamplesReady(str(e))


def run(endpoint: str, demo: bool) -> int:
    stop = threading.Event()
    threading.Thread(target=_wait_for_parent_exit, args=(stop,), daemon=True).start()
    channel = EngineChannel(endpoint, os.environ.get(TOKEN_ENV, ""), __version__)
    source = BrainAccessSource(
        time.monotonic,
        load_demo if demo else load_sdk,
        JsonBatteryCurves(data_dir() / "battery.json"),
    )
    channel.heartbeat(source.clock())
    recover_interrupted(recordings_dir())
    examples: _Examples | None = _Examples()
    recorder = XdfRecorder(recordings_dir(), source.clock)
    engine = EngineService(source, recorder, channel.emit, source)
    try:
        while not stop.is_set():
            for command in channel.receive(TICK_S):
                engine.handle(command)
            engine.tick()
            channel.heartbeat(source.clock())
            if examples is not None and examples.result is not None:
                channel.emit(examples.result)
                examples = None
    finally:
        engine.close()
        source.close()
        channel.close()
    return 0
