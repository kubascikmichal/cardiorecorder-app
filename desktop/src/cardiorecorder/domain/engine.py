"""Engine process status as seen by the UI."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Heartbeat:
    """Periodic liveness message from the engine process (P1) to the UI (P0)."""

    pid: int
    version: str
    time: float
    seq: int
