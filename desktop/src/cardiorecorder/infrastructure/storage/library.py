"""Recordings and examples on this computer: list, load, delete, export."""

import shutil
from dataclasses import replace
from pathlib import Path

from cardiorecorder.domain.recording import Recording, SessionInfo
from cardiorecorder.infrastructure.storage.examples import EXAMPLE_IDS
from cardiorecorder.infrastructure.storage.session_json import SESSION_NAME, XDF_NAME, read_session
from cardiorecorder.infrastructure.storage.xdf import read_xdf


class FileLibrary:
    def __init__(self, recordings: Path, examples: Path) -> None:
        self._recordings, self._examples = recordings, examples

    def recordings(self) -> list[SessionInfo]:
        if not self._recordings.is_dir():
            return []
        found = [_read(p) for p in self._recordings.iterdir() if p.is_dir()]
        return sorted((s for s in found if s is not None), key=lambda s: s.id, reverse=True)

    def examples(self) -> list[SessionInfo]:
        found = [_read(self._examples / i) for i in EXAMPLE_IDS]
        return [replace(s, is_example=True) for s in found if s is not None]

    def load(self, session_id: str) -> Recording:
        return read_xdf(self._folder(session_id) / XDF_NAME)[0]

    def delete(self, session_id: str) -> None:
        if session_id in EXAMPLE_IDS:
            raise ValueError("examples can't be deleted")
        shutil.rmtree(self._folder(session_id))

    def export(self, session_id: str, folder: Path) -> Path:
        source = self._folder(session_id)
        target = folder / session_id
        target.mkdir()  # never overwrites an earlier export
        for name in (XDF_NAME, SESSION_NAME):
            shutil.copy2(source / name, target / name)
        return target

    def _folder(self, session_id: str) -> Path:
        base = self._examples if session_id in EXAMPLE_IDS else self._recordings
        folder = base / session_id
        if folder.resolve().parent != base.resolve() or not folder.is_dir():
            raise ValueError(f"no recording {session_id!r}")
        return folder


def _read(folder: Path) -> SessionInfo | None:
    """None for folders without a readable summary."""
    try:
        return read_session(folder)
    except (OSError, ValueError, KeyError, TypeError):
        return None
