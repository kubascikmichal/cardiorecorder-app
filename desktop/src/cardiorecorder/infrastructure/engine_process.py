"""Starts the engine (P1) as a hidden child process of the same executable.

The child's stdin is a pipe held by the UI: when the UI exits or crashes the pipe
closes and the engine finishes its recording and shuts itself down (works the same on
Windows and Linux).
"""

import os
import secrets
import subprocess
import sys

from cardiorecorder.application.messages import Command, Event
from cardiorecorder.infrastructure.bus.channel import UiChannel

TOKEN_ENV = "CARDIORECORDER_ENGINE_TOKEN"
STOP_TIMEOUT_S = 30.0
"""A long recording needs some seconds for its checksum."""


def self_command(*args: str) -> list[str]:
    """Command line that re-launches this application with extra arguments."""
    if getattr(sys, "frozen", False):
        return [sys.executable, *args]
    return [sys.executable, "-m", "cardiorecorder", *args]


class EngineProcess:
    """EngineLink implementation backed by a child process and a ZeroMQ channel."""

    def __init__(self, demo: bool = False) -> None:
        token = secrets.token_hex(16)
        self._channel = UiChannel(token)
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self._proc = subprocess.Popen(
            self_command(
                "--role=engine",
                f"--engine-endpoint={self._channel.endpoint}",
                *(["--demo"] if demo else []),
            ),
            stdin=subprocess.PIPE,
            env={**os.environ, TOKEN_ENV: token},
            creationflags=creationflags,
        )

    def send(self, command: Command) -> None:
        self._channel.send(command)

    def poll(self) -> list[Event]:
        return self._channel.poll()

    def is_running(self) -> bool:
        return self._proc.poll() is None

    def stop(self) -> None:
        if self._proc.stdin is not None:
            self._proc.stdin.close()
        try:
            self._proc.wait(timeout=STOP_TIMEOUT_S)
        except subprocess.TimeoutExpired:
            self._proc.kill()
        self._channel.close()
