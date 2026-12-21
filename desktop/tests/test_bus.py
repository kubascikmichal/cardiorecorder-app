import time

from cardiorecorder.application.messages import AddMarker, ExamplesReady, Search
from cardiorecorder.domain.engine import Heartbeat
from cardiorecorder.infrastructure.bus.channel import EngineChannel, UiChannel


def _collect(ui: UiChannel, at_least: int, timeout: float = 5.0) -> list:
    events: list = []
    deadline = time.monotonic() + timeout
    while len(events) < at_least and time.monotonic() < deadline:
        events += ui.poll()
        time.sleep(0.01)
    return events


def test_commands_wait_for_the_engine_and_events_come_back() -> None:
    ui = UiChannel("secret")
    ui.send(Search())
    ui.send(AddMarker("ž"))
    engine = EngineChannel(ui.endpoint, "secret", "test")
    engine.heartbeat(1.0)
    engine.heartbeat(1.1)  # too early for another
    engine.heartbeat(2.0)
    engine.emit(ExamplesReady())
    events = _collect(ui, 3)
    assert [e.seq for e in events if isinstance(e, Heartbeat)] == [0, 1]
    assert events[-1] == ExamplesReady()
    assert engine.receive(2.0) == [Search(), AddMarker("ž")]
    engine.close()
    ui.close()


def test_wrong_token_is_ignored_both_ways() -> None:
    ui = UiChannel("secret")
    ui.send(AddMarker("private"))
    intruder = EngineChannel(ui.endpoint, "guess", "test")
    intruder.heartbeat(1.0)
    assert _collect(ui, 1, timeout=0.5) == []
    assert intruder.receive(0.2) == []
    intruder.close()
    ui.close()
