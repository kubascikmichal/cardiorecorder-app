"""Plot widgets for biosignals. Painted directly: a live screen redraws a dozen of them."""

import math
from collections.abc import Sequence

import numpy as np
from numpy.typing import NDArray
from pyqtgraph.functions import arrayToQPath
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QMouseEvent, QPainter, QPaintEvent, QPen
from PySide6.QtWidgets import QSizePolicy, QToolTip, QWidget

from cardiorecorder.presentation.theme import colors, with_alpha
from cardiorecorder.presentation.widgets import clock, number

MAX_MARKER_TEXT = 40
LEFT = 58
"""Room for axis texts; the same in all plots over time, so they line up."""
Values = NDArray[np.float64]


class TimedBuffer:
    """The last `seconds` of a multi-channel signal with its time stamps."""

    def __init__(self, channels: int, fs: float, seconds: float) -> None:
        self._capacity = max(2, math.ceil(max(fs, 1.0) * seconds) + 1)
        self.times: Values = np.zeros(0)
        self.data = np.zeros((0, channels), np.float32)

    def append(self, times: Values, data: NDArray[np.float32]) -> None:
        self.times = np.concatenate((self.times, times))[-self._capacity :]
        self.data = np.concatenate((self.data, data))[-self._capacity :]

    def clear(self) -> None:
        self.times, self.data = self.times[:0], self.data[:0]


def _thin(x: Values, y: Values, pixels: int) -> tuple[Values, Values]:
    """Minimum and maximum per pixel, so that short peaks stay visible."""
    per = len(x) // max(1, pixels)
    if per < 3:
        return x, y
    n = len(x) // per
    blocks = y[: n * per].reshape(n, per)
    start = np.arange(n) * per
    first, second = blocks.argmin(axis=1), blocks.argmax(axis=1)
    index = np.sort(np.column_stack((start + first, start + second)), axis=1).ravel()
    return x[index], y[index]


def shorten(text: str) -> str:
    return text if len(text) <= MAX_MARKER_TEXT else text[: MAX_MARKER_TEXT - 1] + "…"


def _time_step(span: float) -> float:
    for limit, step in ((600, 60.0), (120, 10.0), (30, 5.0)):
        if span > limit:
            return step
    return 1.0 if span > 3 else 0.2


class Plot(QWidget):
    def __init__(self, min_height: int = 90) -> None:
        super().__init__()
        self.setMinimumHeight(min_height)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.paint(painter)
        painter.end()

    def paint(self, p: QPainter) -> None:
        raise NotImplementedError

    def _curve(self, p: QPainter, x: Values, y: Values, width: float = 1.4) -> None:
        """`x`, `y` in pixels; NaN leaves a gap."""
        if len(x) > 1:
            p.setPen(QPen(QColor(colors().series), width))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(arrayToQPath(x, y, connect="finite"))

    def _time_grid(self, p: QPainter, start: float, end: float, left: float) -> None:
        span = end - start
        if span <= 0:
            return
        p.setPen(QPen(with_alpha(colors().muted, 0.18), 1))
        step = _time_step(span)
        for i in range(math.ceil(start / step), math.floor(end / step) + 1):
            x = left + (i * step - start) / span * (self.width() - left)
            p.drawLine(QPointF(x, 0), QPointF(x, self.height()))


class StackedPlot(Plot):
    """All channels below each other, each scaled to its own range: to see that signals are
    fine, not to read amplitudes."""

    def __init__(self) -> None:
        super().__init__(200)
        self._labels: Sequence[str] = ()
        self._t: Values = np.zeros(0)
        self._data = np.zeros((0, 0), np.float32)
        self._range = (0.0, 1.0)
        self.markers: Sequence[tuple[float, str]] = ()
        self.beats: Values = np.zeros(0)

    def show_data(
        self,
        labels: Sequence[str],
        times: Values,
        data: NDArray[np.float32],
        start: float,
        end: float,
    ) -> None:
        self._labels, self._t, self._data = labels, times, data
        self._range = (start, end)
        self.update()

    def clear(self) -> None:
        self._labels = ()
        self.update()

    def paint(self, p: QPainter) -> None:
        c = colors()
        start, end = self._range
        w, h = self.width() - LEFT, self.height()

        def px(t: Values) -> Values:
            return LEFT + (t - start) / (end - start) * w

        self._time_grid(p, start, end, LEFT)
        inside = self.beats[(self.beats >= start) & (self.beats <= end)]
        p.setPen(QPen(with_alpha(c.bad, 0.45), 1))
        for x in px(inside):
            p.drawLine(QPointF(x, 0), QPointF(x, h))
        a, b = np.searchsorted(self._t, (start, end))
        count = len(self._labels)
        if count and b - a >= 2:
            row = h / count
            t = px(self._t[a:b])
            for i, name in enumerate(self._labels):
                x, y = _thin(t, self._data[a:b, i].astype(np.float64), w)
                lo, hi = float(np.nanmin(y)), float(np.nanmax(y))
                span = hi - lo if hi > lo else 1.0
                self._curve(p, x, i * row + row * 0.9 - (y - lo) / span * row * 0.8, 1.2)
                if row >= 11:
                    p.setPen(QPen(QColor(c.muted)))
                    box = QRectF(2, i * row, LEFT - 6, row)
                    p.drawText(box, Qt.AlignmentFlag.AlignVCenter, name)
        self._draw_markers(p, start, end, h)

    def _draw_markers(self, p: QPainter, start: float, end: float, h: float) -> None:
        w = self.width() - LEFT
        line = p.fontMetrics().height()
        shown = [(t, text) for t, text in self.markers if start <= t <= end]
        for i, (t, text) in enumerate(shown):
            x = LEFT + (t - start) / (end - start) * w
            p.setPen(QPen(QColor(colors().marker), 1.5))
            p.drawLine(QPointF(x, 0), QPointF(x, h))
            p.setPen(QPen(QColor(colors().text)))
            # In three rows, so texts don't collide; on a background, so traces don't cross them.
            shown_text = shorten(text)
            width = p.fontMetrics().horizontalAdvance(shown_text) + 6
            box = QRectF(x + 2, line * (i % 3), width, line)
            p.fillRect(box, with_alpha(colors().surface, 0.85))
            p.drawText(box, Qt.AlignmentFlag.AlignCenter, shown_text)


class TracePlot(Plot):
    """The newest `seconds` of one signal. With `range_uv` the scale is fixed and the
    background is ECG paper: 0.2 s x 0.5 mV."""

    def __init__(self, seconds: float, min_height: int = 60) -> None:
        super().__init__(min_height)
        self._seconds = seconds
        self.caption = ""
        self.warn = False
        self.range_uv: float | None = None
        self._t: Values = np.zeros(0)
        self._y: Values = np.zeros(0)
        self._beats: Values = np.zeros(0)

    def show_data(self, times: Values, values: NDArray[np.float32], beats: Values) -> None:
        first = np.searchsorted(times, times[-1] - self._seconds) if len(times) else 0
        self._t, self._y = times[first:], values[first:].astype(np.float64)
        self._beats = beats
        self.update()

    def paint(self, p: QPainter) -> None:
        c = colors()
        w, h = self.width(), self.height()
        if len(self._t) >= 2:
            end = float(self._t[-1])
            start = end - self._seconds
            if self.range_uv is not None:
                lo, hi = -self.range_uv, self.range_uv
            else:
                lo, hi = float(self._y.min()), float(self._y.max())
            span = hi - lo if hi > lo else 1.0

            def py(v: Values) -> Values:
                return h * 0.95 - (v - lo) / span * h * 0.9

            if self.range_uv is None:
                self._time_grid(p, start, end, 0)
            else:
                p.setPen(QPen(with_alpha(c.grid, 0.35), 1))
                for i in range(math.ceil(start / 0.2), math.floor(end / 0.2) + 1):
                    x = (i * 0.2 - start) / self._seconds * w
                    p.drawLine(QPointF(x, 0), QPointF(x, h))
                steps = int(self.range_uv // 500)
                for y in py(500.0 * np.arange(-steps, steps + 1, dtype=np.float64)):
                    p.drawLine(QPointF(0, y), QPointF(w, y))
            p.setPen(QPen(with_alpha(c.marker, 0.55), 1.5))
            for beat in self._beats[self._beats >= start]:
                x = (beat - start) / self._seconds * w
                p.drawLine(QPointF(x, 0), QPointF(x, h))
            xs, ys = _thin((self._t - start) / self._seconds * w, py(self._y), w)
            self._curve(p, xs, np.clip(ys, -h, 2 * h), 1.6)
        if self.caption:
            font = p.font()
            font.setBold(True)
            p.setFont(font)
            p.setPen(QPen(c.warning if self.warn else c.text))
            text = f"⚠ {self.caption}" if self.warn else self.caption
            p.drawText(QPointF(4, p.fontMetrics().ascent() + 2), text)


class XYPlot(Plot):
    """Values over time or against each other, with the range at the axis and the values under
    the mouse."""

    def __init__(self, height: int, *, dots: bool = False, over_time: bool = True) -> None:
        super().__init__(height)
        self.setMouseTracking(True)
        self._dots, self._over_time = dots, over_time
        self._x: Values = np.zeros(0)
        self._y: Values = np.zeros(0)
        self._unit = ""
        self._digits = 0
        self.placeholder = ""
        self.zero_line = False
        self.square = False
        """Same range on both axes, with the identity line."""
        self.bands: Sequence[tuple[float, float]] = ()
        self._bounds = (0.0, 1.0, 0.0, 1.0)

    def show_data(self, x: Values, y: Values, unit: str = "", digits: int = 0) -> None:
        self._x, self._y, self._unit, self._digits = x, y, unit, digits
        ok = np.isfinite(x) & np.isfinite(y)
        if ok.any():
            x0, x1 = float(x[ok].min()), float(x[ok].max())
            y0, y1 = float(y[ok].min()), float(y[ok].max())
            if self.square:
                x0 = y0 = min(x0, y0) - 20
                x1 = y1 = max(x1, y1) + 20
            else:
                pad = (y1 - y0) * 0.08 or 1.0
                y0, y1 = y0 - pad, y1 + pad
            self._bounds = (x0, x1 if x1 > x0 else x0 + 1, y0, y1)
        self.update()

    def _area(self) -> QRectF:
        bottom = self.fontMetrics().height() + 4
        w, h = self.width() - LEFT - 8, self.height() - bottom - 4
        if self.square:
            w = h = max(1, min(w, h))
        return QRectF(LEFT, 4, w, h)

    def _pixels(self) -> tuple[Values, Values]:
        r = self._area()
        x0, x1, y0, y1 = self._bounds
        x = r.left() + (self._x - x0) / (x1 - x0) * r.width()
        y = r.bottom() - (self._y - y0) / (y1 - y0) * r.height()
        return x, y

    def _x_text(self, x: float) -> str:
        return clock(x) if self._over_time else number(x, self._digits) + self._unit

    def paint(self, p: QPainter) -> None:
        c, r = colors(), self._area()
        if np.isfinite(self._y).sum() < 2:
            p.setPen(QPen(QColor(c.muted)))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.placeholder)
            return
        x0, x1, y0, y1 = self._bounds
        for a, b in self.bands:
            left = r.left() + (max(a, x0) - x0) / (x1 - x0) * r.width()
            right = r.left() + (min(b, x1) - x0) / (x1 - x0) * r.width()
            if right > left:
                p.fillRect(
                    QRectF(left, r.top(), right - left, r.height()), with_alpha(c.neutral, 0.2)
                )
        p.setPen(QPen(with_alpha(c.muted, 0.5), 1))
        p.drawLine(r.bottomLeft(), r.topLeft())
        p.drawLine(r.bottomLeft(), r.bottomRight())
        dashed = QPen(with_alpha(c.muted, 0.6), 1, Qt.PenStyle.DashLine)
        if self.zero_line and y0 < 0 < y1:
            y = r.bottom() + y0 / (y1 - y0) * r.height()
            p.setPen(dashed)
            p.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))
        if self.square:
            p.setPen(dashed)
            p.drawLine(r.bottomLeft(), r.topRight())
        self._axis_texts(p, r)
        xs, ys = self._pixels()
        if self._dots:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(with_alpha(c.series, 0.55))
            for a, b in zip(xs, ys, strict=True):
                if math.isfinite(a) and math.isfinite(b):
                    p.drawEllipse(QPointF(a, b), 3, 3)
        else:
            self._curve(p, xs, ys, 1.8)

    def _axis_texts(self, p: QPainter, r: QRectF) -> None:
        x0, x1, y0, y1 = self._bounds
        flag = Qt.AlignmentFlag
        p.setPen(QPen(QColor(colors().muted)))
        line = p.fontMetrics().height()
        digits = self._digits if self._digits or y1 - y0 >= 5 else 1
        for value, top in ((y1, r.top()), (y0, r.bottom() - line)):
            text = number(value, digits)
            p.drawText(QRectF(0, top, LEFT - 6, line), flag.AlignRight | flag.AlignVCenter, text)
        middle = QRectF(0, r.center().y() - line / 2, LEFT - 6, line)
        if r.height() > 3 * line:
            p.drawText(middle, flag.AlignRight | flag.AlignVCenter, self._unit.strip())
        below = QRectF(r.left(), r.bottom() + 2, r.width(), line)
        p.drawText(below, flag.AlignLeft, self._x_text(x0))
        p.drawText(below, flag.AlignRight, self._x_text(x1))

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        x, y = self._pixels()
        ok = np.isfinite(x) & np.isfinite(y)
        if not ok.any() or not self._area().contains(event.position()):
            QToolTip.hideText()
            return
        dx, dy = x - event.position().x(), y - event.position().y()
        distance = np.where(ok, np.hypot(dx, dy) if self._dots else np.abs(dx), np.inf)
        i = int(distance.argmin())
        if distance[i] > 30:
            QToolTip.hideText()
            return
        value = number(float(self._y[i]), self._digits) + self._unit
        text = f"{self._x_text(float(self._x[i]))} · {value}"
        QToolTip.showText(event.globalPosition().toPoint(), text, self)


class BeatPlot(Plot):
    """Median beat of one lead with the measured points (P onset, QRS onset, J, T end)."""

    def __init__(self, height: int) -> None:
        super().__init__(height)
        self._y: Values = np.zeros(0)
        self._fs = 1.0
        self._range = 500.0
        self._points: Sequence[int] = ()
        self._caption = ""

    def show_beat(
        self,
        caption: str,
        y: NDArray[np.float32],
        fs: float,
        range_uv: float,
        points: Sequence[int],
    ) -> None:
        self._caption, self._y, self._fs = caption, y.astype(np.float64), fs
        self._range, self._points = range_uv, points
        self.update()

    def paint(self, p: QPainter) -> None:
        c = colors()
        w, h, n = self.width(), self.height(), len(self._y)
        if n < 2:
            return
        p.setPen(QPen(with_alpha(c.grid, 0.25), 1))
        for i in range(int(n / (0.2 * self._fs)) + 1):
            x = i * 0.2 * self._fs / (n - 1) * w
            p.drawLine(QPointF(x, 0), QPointF(x, h))
        p.setPen(QPen(with_alpha(c.muted, 0.4), 1))
        p.drawLine(QPointF(0, h / 2), QPointF(w, h / 2))
        p.setPen(QPen(QColor(c.warning), 1.2, Qt.PenStyle.DashLine))
        for i in self._points:
            x = i / (n - 1) * w
            p.drawLine(QPointF(x, 0), QPointF(x, h))
        self._curve(p, np.arange(n) / (n - 1) * w, h / 2 - self._y / self._range * h / 2, 1.6)
        p.setPen(QPen(QColor(c.text)))
        p.drawText(QPointF(3, p.fontMetrics().ascent() + 1), self._caption)


class StateStrip(Plot):
    """States over time as coloured stripes, in line with an `XYPlot` above."""

    def __init__(self) -> None:
        super().__init__(24)
        self.setFixedHeight(24)
        self._runs: Sequence[tuple[float, float, str]] = ()

    def show_runs(self, runs: Sequence[tuple[float, float, str]]) -> None:
        """(start, end, colour); an empty colour is left out."""
        self._runs = runs
        self.update()

    def paint(self, p: QPainter) -> None:
        if not self._runs:
            return
        start, end = self._runs[0][0], self._runs[-1][1]
        scale = (self.width() - LEFT - 8) / max(end - start, 1e-9)
        for a, b, color in self._runs:
            if color:
                rect = QRectF(LEFT + (a - start) * scale, 0, (b - a) * scale + 0.5, self.height())
                p.fillRect(rect, with_alpha(color, 0.85))
