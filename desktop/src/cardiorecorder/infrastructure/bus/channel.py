"""Messages between the two processes over ZeroMQ, on this computer only.

The UI binds a random loopback port; the engine connects to it. Every message carries the secret
token the UI gave the engine at start, and the UI talks only to the peer that knows it.
"""

import hmac
import os
from collections import deque
from typing import Any

import zmq

from cardiorecorder.application.messages import DROPPABLE, Command, Event
from cardiorecorder.domain.engine import Heartbeat
from cardiorecorder.infrastructure.bus.codec import decode, encode

HEARTBEAT_INTERVAL_S = 0.5


def _authentic(token: bytes, frames: list[bytes]) -> bool:
    return len(frames) == 2 and hmac.compare_digest(frames[0], token)


class UiChannel:
    def __init__(self, token: str) -> None:
        self._token = token.encode()
        self._sock: zmq.Socket[bytes] = zmq.Context.instance().socket(zmq.ROUTER)
        self._sock.setsockopt(zmq.LINGER, 500)
        self._sock.setsockopt(zmq.RCVHWM, 0)
        port: int = self._sock.bind_to_random_port("tcp://127.0.0.1")
        self.endpoint = f"tcp://127.0.0.1:{port}"
        self._engine: bytes | None = None
        self._waiting: list[Command] = []

    def send(self, command: Command) -> None:
        if self._engine is None:
            self._waiting.append(command)
        else:
            self._sock.send_multipart([self._engine, self._token, encode(command)])

    def poll(self) -> list[Event]:
        events: list[Event] = []
        while True:
            try:
                sender, *frames = self._sock.recv_multipart(zmq.NOBLOCK)
            except zmq.Again:
                return events
            if not _authentic(self._token, frames):
                continue
            if self._engine is None:
                self._engine = sender
                waiting, self._waiting = self._waiting, []
                for command in waiting:
                    self.send(command)
            events.append(decode(frames[1]))

    def close(self) -> None:
        self._sock.close()


class EngineChannel:
    def __init__(self, endpoint: str, token: str, version: str) -> None:
        self._token, self._version = token.encode(), version
        self._sock: zmq.Socket[bytes] = zmq.Context.instance().socket(zmq.DEALER)
        self._sock.setsockopt(zmq.LINGER, 500)
        self._sock.setsockopt(zmq.SNDHWM, 500)
        self._sock.connect(endpoint)
        self._backlog: deque[bytes] = deque()
        self._beats = 0
        self._next_beat = 0.0

    def emit(self, event: Event) -> None:
        """Never blocks. When the UI doesn't keep up, live samples are dropped, states wait."""
        self._flush()
        if self._backlog and isinstance(event, DROPPABLE):
            return
        self._backlog.append(encode(event))
        if self._flush() or not isinstance(event, DROPPABLE):
            return
        self._backlog.pop()

    def _flush(self) -> bool:
        while self._backlog:
            try:
                self._sock.send_multipart([self._token, self._backlog[0]], zmq.NOBLOCK)
            except zmq.Again:
                return False
            self._backlog.popleft()
        return True

    def heartbeat(self, now: float) -> None:
        """Call often; sends one every `HEARTBEAT_INTERVAL_S`."""
        if now >= self._next_beat:
            self._next_beat = now + HEARTBEAT_INTERVAL_S
            self.emit(Heartbeat(os.getpid(), self._version, now, self._beats))
            self._beats += 1

    def receive(self, wait_s: float) -> list[Command]:
        """Commands that arrived; waits up to `wait_s` for the first."""
        commands: list[Command] = []
        self._sock.poll(int(wait_s * 1000), zmq.POLLIN)
        while True:
            try:
                frames: list[Any] = self._sock.recv_multipart(zmq.NOBLOCK)
            except zmq.Again:
                return commands
            if _authentic(self._token, frames):
                commands.append(decode(frames[1]))

    def close(self) -> None:
        self._flush()
        self._sock.close()
