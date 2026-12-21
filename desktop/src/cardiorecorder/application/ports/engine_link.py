"""Port: the UI's connection to the engine process."""

from typing import Protocol

from cardiorecorder.application.messages import Command, Event


class EngineLink(Protocol):
    def send(self, command: Command) -> None:
        """Never blocks; commands wait until the engine is up."""
        ...

    def poll(self) -> list[Event]:
        """Return events received since the last call; never blocks."""
        ...

    def is_running(self) -> bool: ...

    def stop(self) -> None: ...
