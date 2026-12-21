"""`settings.json` in the data folder. Unreadable entries fall back to the defaults."""

import json
from pathlib import Path
from typing import Any

from pydantic import TypeAdapter, ValidationError

from cardiorecorder.application.settings import SavedEcg, Settings, Theme

_FIELDS: dict[str, TypeAdapter[Any]] = {
    "language": TypeAdapter(str),
    "theme": TypeAdapter(Theme),
}
_MAPS: dict[str, TypeAdapter[Any]] = {
    "ecg": TypeAdapter(SavedEcg),
    "rates": TypeAdapter(int),
    "channel_names": TypeAdapter(tuple[str, ...]),
}


class JsonSettingsStore:
    def __init__(self, path: Path) -> None:
        self._path = path

    def load(self) -> Settings:
        try:
            content = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return Settings()
        if not isinstance(content, dict):
            return Settings()
        values: dict[str, Any] = {}
        for name, adapter in _FIELDS.items():
            try:
                values[name] = adapter.validate_python(content[name])
            except (KeyError, ValidationError):
                continue
        for name, adapter in _MAPS.items():
            entries = content.get(name)
            values[name] = {}
            for key, entry in entries.items() if isinstance(entries, dict) else ():
                try:
                    values[name][key] = adapter.validate_json(json.dumps(entry))
                except ValidationError:
                    continue
        return Settings(**values)

    def save(self, settings: Settings) -> None:
        content: dict[str, Any] = {
            name: adapter.dump_python(getattr(settings, name), mode="json")
            for name, adapter in _FIELDS.items()
        }
        for name, adapter in _MAPS.items():
            content[name] = {
                key: adapter.dump_python(entry, mode="json")
                for key, entry in getattr(settings, name).items()
            }
        self._path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self._path.with_suffix(".tmp")
        temporary.write_text(json.dumps(content, indent=2, ensure_ascii=False), encoding="utf-8")
        temporary.replace(self._path)
