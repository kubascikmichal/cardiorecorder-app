"""Kotlin's seeded `Random` (Marsaglia xorwow), so synthetic signals equal the Android app's."""

import math

import numpy as np

from cardiorecorder.processing.filters import Floats

_MASK = 0xFFFFFFFF


class KotlinRandom:
    def __init__(self, seed: int) -> None:
        s1, s2 = seed & _MASK, (seed >> 31) & _MASK
        self._x, self._y, self._z, self._w = s1, s2, 0, 0
        self._v = ~s1 & _MASK
        self._addend = ((s1 << 10) ^ (s2 >> 4)) & _MASK
        self.doubles(32)  # the first 64 integers are discarded

    def doubles(self, n: int) -> Floats:
        """The next `n` values of `nextDouble()`, uniform in [0, 1)."""
        x, y, z, w, v, addend = self._x, self._y, self._z, self._w, self._v, self._addend
        out = []
        for _ in range(n):
            t = x ^ (x >> 2)
            t = (t ^ (t << 1) ^ v ^ (v << 4)) & _MASK
            addend = (addend + 362437) & _MASK
            high = ((t + addend) & _MASK) >> 6
            u = y ^ (y >> 2)
            u = (u ^ (u << 1) ^ t ^ (t << 4)) & _MASK
            addend = (addend + 362437) & _MASK
            low = ((u + addend) & _MASK) >> 5
            x, y, z, w, v = z, w, v, t, u
            out.append((high << 27) + low)
        self._x, self._y, self._z, self._w, self._v, self._addend = x, y, z, w, v, addend
        result: Floats = np.array(out, dtype=np.float64) / (1 << 53)
        return result

    def double(self) -> float:
        return float(self.doubles(1)[0])

    def gauss(self, n: int) -> Floats:
        """`n` standard normal values (Box-Muller, cosine branch)."""
        u = self.doubles(2 * n)
        out: Floats = np.sqrt(-2 * np.log(u[::2])) * np.cos(2 * math.pi * u[1::2])
        return out
