"""Messages <-> msgpack. Only the classes listed here can be decoded, so a message can never
create anything else (unlike pickle)."""

import dataclasses
from enum import Enum
from types import ModuleType
from typing import Any

import msgpack
import numpy as np

from cardiorecorder.application import messages
from cardiorecorder.domain import battery, engine, recording, streams
from cardiorecorder.processing.ecg import (
    findings,
    hrv,
    leads,
    measurements,
    processor,
    rhythm,
)

_MODULES: tuple[ModuleType, ...] = (
    messages,
    battery,
    engine,
    recording,
    streams,
    findings,
    hrv,
    leads,
    measurements,
    processor,
    rhythm,
)
_CLASSES: dict[str, type] = {
    f"{module.__name__.removeprefix('cardiorecorder.')}.{name}": cls
    for module in _MODULES
    for name, cls in vars(module).items()
    if isinstance(cls, type)
    and cls.__module__ == module.__name__
    and (dataclasses.is_dataclass(cls) or issubclass(cls, Enum))
}
_NAMES = {cls: name for name, cls in _CLASSES.items()}
_ARRAY_KINDS = "fiub"
_OBJECT, _ENUM, _ARRAY = 1, 2, 3


def _pack_special(x: Any) -> Any:
    if isinstance(x, Enum):
        return msgpack.ExtType(_ENUM, encode((_NAMES[type(x)], x.name)))
    if isinstance(x, np.ndarray):
        x = np.ascontiguousarray(x)
        return msgpack.ExtType(_ARRAY, encode((x.dtype.str, x.shape, x.tobytes())))
    if isinstance(x, np.generic):
        return x.item()
    if type(x) in _NAMES:
        values = [getattr(x, f.name) for f in dataclasses.fields(x)]
        return msgpack.ExtType(_OBJECT, encode((_NAMES[type(x)], values)))
    raise TypeError(f"{type(x).__name__} can't be sent")


def _unpack_special(code: int, data: bytes) -> Any:
    content = decode(data)
    if code == _ENUM:
        return _CLASSES[content[0]].__members__[content[1]]  # type: ignore[attr-defined]
    if code == _OBJECT:
        return _CLASSES[content[0]](*content[1])
    if code == _ARRAY:
        dtype = np.dtype(content[0])
        if dtype.kind not in _ARRAY_KINDS:
            raise ValueError(f"array of {dtype}")
        return np.frombuffer(content[2], dtype).reshape(content[1])
    raise ValueError(f"unknown extension {code}")


def encode(message: Any) -> bytes:
    return bytes(msgpack.packb(message, default=_pack_special))


def decode(data: bytes) -> Any:
    """Sequences come back as tuples."""
    return msgpack.unpackb(data, ext_hook=_unpack_special, use_list=False, strict_map_key=False)
