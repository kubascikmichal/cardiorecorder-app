"""Small building blocks shared by the screens."""

import math
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from html import escape
from typing import Any

from PySide6.QtCore import QEvent, QLocale, QObject, Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QLabel,
    QLayout,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from cardiorecorder.presentation.theme import colors


class TranslatedWidget(QWidget):
    """Widget whose texts follow the language: register them with `text`, or set them in
    `refresh`, which also runs when the language or the theme changes."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._texts: list[Callable[[], None]] = []

    def text(self, set_text: Callable[[str], Any], get_text: Callable[[], str]) -> None:
        def update() -> None:
            set_text(get_text())

        self._texts.append(update)
        update()

    def refresh(self) -> None:
        """Show the current state again."""

    def changeEvent(self, event: QEvent) -> None:
        if event.type() == QEvent.Type.LanguageChange:
            for update in self._texts:
                update()
            self.refresh()
        elif event.type() == QEvent.Type.PaletteChange:
            self.refresh()
        super().changeEvent(event)


def label(*, title: bool = False, big: bool = False, note: bool = False) -> QLabel:
    w = QLabel()
    w.setWordWrap(True)
    for name, on in (("title", title), ("big", big), ("note", note)):
        if on:
            w.setProperty(name, True)
    return w


def set_visible_text(w: QLabel, text: str) -> None:
    """Empty texts take no space."""
    w.setText(text)
    w.setVisible(bool(text))


def card(*content: QWidget | QLayout, stretch: int = -1) -> QFrame:
    """Framed box; `stretch`: index of the item that takes the free space."""
    frame = QFrame()
    frame.setObjectName("card")
    box = QVBoxLayout(frame)
    for i, item in enumerate(content):
        if isinstance(item, QWidget):
            box.addWidget(item, 1 if i == stretch else 0)
        else:
            box.addLayout(item, 1 if i == stretch else 0)
    if stretch < 0:
        box.addStretch(1)
    return frame


def scrolled(content: QWidget) -> QScrollArea:
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setWidget(content)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    return area


def fill_combo(combo: QComboBox, items: Sequence[tuple[str, object]], current: object) -> None:
    """Replaces the entries without telling anyone; `current` is matched by equality."""
    combo.blockSignals(True)
    combo.clear()
    for i, (text, value) in enumerate(items):
        combo.addItem(text, value)
        if value == current:
            combo.setCurrentIndex(i)
    combo.blockSignals(False)


def dot(color: str) -> str:
    """Coloured status dot for rich text; always followed by a text."""
    return f'<span style="color:{color}">●</span>&nbsp;'


def number(x: float | None, digits: int = 0) -> str:
    """In the format of the current language; a dash when there is no value."""
    if x is None or math.isnan(x):
        return "–"
    locale = QLocale()
    locale.setNumberOptions(QLocale.NumberOption.OmitGroupSeparator)
    text = locale.toString(float(x), "f", digits)
    return text.replace("-", "−")


def clock(seconds: float) -> str:
    """m:ss or h:mm:ss"""
    s = max(0, int(seconds))
    if s >= 3600:
        return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}"
    return f"{s // 60}:{s % 60:02d}"


Cell = str | tuple[str, bool]
"""Text, or text and whether it lies outside the limits."""


def table_html(rows: Sequence[Sequence[Cell]], header: Sequence[str] = ()) -> str:
    """First column left, others right-aligned. Plain texts are escaped."""
    warning = colors().warning

    def cell(content: Cell, column: int, tag: str) -> str:
        text, warn = content if isinstance(content, tuple) else (content, False)
        body = escape(text)
        if warn:
            body = f'<b style="color:{warning}">{body}</b>'
        align = "left" if column == 0 else "right"
        return f'<{tag} align="{align}" style="padding:2px 14px 2px 0">{body}</{tag}>'

    lines = [
        "<tr>" + "".join(cell(c, i, tag) for i, c in enumerate(row)) + "</tr>"
        for tag, group in (("th", [header] if header else []), ("td", rows))
        for row in group
    ]
    return "<table cellspacing=0>" + "".join(lines) + "</table>"


class Background(QObject):
    """Runs slow work in a thread and hands the result back to the UI thread."""

    _done = Signal(object, object, object)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._pool = ThreadPoolExecutor(1, "ui-background")
        self._done.connect(self._deliver)

    def run(
        self,
        work: Callable[[], Any],
        on_result: Callable[[Any], None],
        on_error: Callable[[str], None],
    ) -> None:
        def job() -> None:
            try:
                result = work()
            except Exception as e:  # noqa: BLE001 - shown to the user
                self._emit(on_error, str(e) or type(e).__name__)
            else:
                self._emit(on_result, result)

        self._pool.submit(job)

    def _emit(self, callback: Callable[[Any], None], value: object) -> None:
        try:
            self._done.emit(callback, value, None)
        except RuntimeError:  # the window was closed in the meantime
            return

    def _deliver(self, callback: Callable[[Any], None], value: object, _: object) -> None:
        callback(value)

    def close(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)
