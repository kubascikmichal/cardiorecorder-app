"""Light and dark colours of the app and its plots."""

from dataclasses import dataclass

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

from cardiorecorder.application.settings import Theme


@dataclass(frozen=True, slots=True)
class Colors:
    window: str
    surface: str
    text: str
    muted: str
    series: str
    marker: str
    grid: str
    # Status colours; always shown together with a text.
    good: str
    warning: str
    bad: str
    neutral: str


LIGHT = Colors(
    window="#f3f4f6",
    surface="#ffffff",
    text="#191919",
    muted="#5f6368",
    series="#257de0",
    marker="#6a4ce2",
    grid="#e57373",
    good="#2e7d32",
    warning="#a65f00",
    bad="#c62828",
    neutral="#8a8f98",
)
DARK = Colors(
    window="#121417",
    surface="#191b1f",
    text="#efefef",
    muted="#a3a7ad",
    series="#338ced",
    marker="#9887ef",
    grid="#b05a5a",
    good="#4cb050",
    warning="#e0a030",
    bad="#ef6b6b",
    neutral="#8a8f98",
)


class _Current:
    colors = LIGHT


def colors() -> Colors:
    """Colours in use now; read them when painting, not once."""
    return _Current.colors


def with_alpha(color: str, alpha: float) -> QColor:
    c = QColor(color)
    c.setAlphaF(alpha)
    return c


def _system_is_dark(app: QApplication) -> bool:
    return app.styleHints().colorScheme() is Qt.ColorScheme.Dark


def apply_theme(app: QApplication, theme: Theme) -> None:
    dark = theme is Theme.DARK or (theme is Theme.SYSTEM and _system_is_dark(app))
    c = _Current.colors = DARK if dark else LIGHT
    app.setStyle("Fusion")
    p = QPalette()
    role = QPalette.ColorRole
    for r, color in {
        role.Window: c.window,
        role.WindowText: c.text,
        role.Base: c.surface,
        role.AlternateBase: c.window,
        role.Text: c.text,
        role.Button: "#2a2e34" if dark else "#fbfbfc",
        role.ButtonText: c.text,
        role.ToolTipBase: c.surface,
        role.ToolTipText: c.text,
        role.PlaceholderText: c.muted,
        role.Highlight: "#24598f" if dark else "#cfe3fa",
        role.HighlightedText: c.text,
        role.Link: c.series,
        role.BrightText: c.bad,
    }.items():
        p.setColor(r, QColor(color))
    for r in (role.WindowText, role.Text, role.ButtonText):
        p.setColor(QPalette.ColorGroup.Disabled, r, QColor(c.neutral))
    app.setPalette(p)
    border = "#34383f" if dark else "#dcdfe4"
    app.setStyleSheet(
        f"QFrame#card {{ background: {c.surface}; border: 1px solid {border};"
        " border-radius: 8px; }"
        " QLabel[title='true'] { font-weight: 600; }"
        " QLabel[big='true'] { font-size: 20pt; font-weight: 700; }"
        f" QLabel[note='true'] {{ color: {c.muted}; }}"
        " QPushButton { padding: 5px 12px; }"
        f" QPushButton#record {{ color: {c.bad}; font-weight: 600; }}"
        f" QPushButton:checked {{ background: {p.color(role.Highlight).name()}; }}"
        # Fusion draws these outlines darker than the window: invisible in the dark theme.
        f" QCheckBox::indicator:unchecked {{ border: 1px solid {c.neutral}; border-radius: 3px; }}"
        f" QRadioButton::indicator:unchecked {{ border: 1px solid {c.neutral};"
        " border-radius: 7px; }"
        f" QLineEdit, QPlainTextEdit {{ background: {c.surface}; border: 1px solid {c.neutral};"
        " border-radius: 4px; padding: 3px; }"
        " QScrollArea { border: none; background: transparent; }"
        " QScrollArea > QWidget > QWidget { background: transparent; }"
    )
