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
    border: str
    # Focus, bars and outlines of selected things, and their background.
    accent: str
    soft: str
    # Main actions. Too light for lines or text on a surface: use `accent` there.
    primary: str
    primary_hover: str
    on_primary: str
    record: str
    record_hover: str
    on_record: str
    banner: str
    on_banner: str


LIGHT = Colors(
    window="#eef4fd",
    surface="#ffffff",
    text="#1b2440",
    muted="#55607c",
    series="#2b59c3",
    marker="#b0268c",
    grid="#e57373",
    good="#2e7d32",
    warning="#a65f00",
    bad="#c62828",
    neutral="#7d88a3",
    border="#d5dff0",
    accent="#2b59c3",
    soft="#dbe7fd",
    primary="#ffc93c",
    primary_hover="#ffb71a",
    on_primary="#1b2440",
    record="#d43d2a",
    record_hover="#b83220",
    on_record="#ffffff",
    banner="#dbe7fd",
    on_banner="#1b2440",
)
DARK = Colors(
    window="#121829",
    surface="#1b2338",
    text="#eef2fb",
    muted="#a7b2cc",
    series="#82aaff",
    marker="#f08bd0",
    grid="#b05a5a",
    good="#5cc46a",
    warning="#f0b445",
    bad="#ff8274",
    neutral="#828da8",
    border="#2e3a58",
    accent="#82aaff",
    soft="#2c3f6e",
    primary="#ffd05a",
    primary_hover="#ffdd85",
    on_primary="#1b2440",
    record="#ff8b73",
    record_hover="#ffa592",
    on_record="#1b2440",
    banner="#2c3f6e",
    on_banner="#eef2fb",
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
        role.Button: c.surface,
        role.ButtonText: c.text,
        role.ToolTipBase: c.surface,
        role.ToolTipText: c.text,
        role.PlaceholderText: c.muted,
        role.Highlight: c.soft,
        role.HighlightedText: c.text,
        role.Link: c.series,
        role.BrightText: c.bad,
    }.items():
        p.setColor(r, QColor(color))
    for r in (role.WindowText, role.Text, role.ButtonText):
        p.setColor(QPalette.ColorGroup.Disabled, r, QColor(c.neutral))
    app.setPalette(p)
    app.setStyleSheet(_style(c))


def _style(c: Colors) -> str:
    return f"""
    QFrame#card {{ background: {c.surface}; border: 1px solid {c.border}; border-radius: 14px; }}
    QLabel#banner {{ background: {c.banner}; color: {c.on_banner}; border-radius: 10px;
        padding: 7px 12px; }}
    QFrame#alert {{ background: {c.surface}; border: 2px solid {c.warning};
        border-radius: 10px; }}
    QLabel[title='true'] {{ font-size: 11pt; font-weight: 600; }}
    QLabel[big='true'] {{ font-size: 28pt; font-weight: 700; }}
    QLabel[note='true'] {{ color: {c.muted}; }}

    QPushButton {{ background: {c.surface}; color: {c.text}; border: 1px solid {c.neutral};
        border-radius: 10px; padding: 6px 14px; }}
    QPushButton:hover {{ background: {c.soft}; border-color: {c.accent}; }}
    QPushButton:pressed {{ background: {c.border}; }}
    QPushButton:checked {{ background: {c.soft}; border-color: {c.accent}; }}
    QPushButton:disabled {{ color: {c.neutral}; border-color: {c.border}; }}
    QPushButton#primary:enabled {{ background: {c.primary}; border-color: {c.primary};
        color: {c.on_primary}; font-weight: 600; }}
    QPushButton#primary:enabled:hover {{ background: {c.primary_hover}; }}
    QPushButton#record:enabled {{ background: {c.record}; border-color: {c.record};
        color: {c.on_record}; font-weight: 600; }}
    QPushButton#record:enabled:hover {{ background: {c.record_hover}; }}
    QPushButton:focus {{ border: 2px solid {c.accent}; padding: 5px 13px; }}
    QPushButton#primary:focus, QPushButton#record:focus {{ border: 2px solid {c.text};
        padding: 5px 13px; }}

    QTabWidget::pane {{ border: none; }}
    QTabBar::tab {{ background: transparent; color: {c.muted}; border: 2px solid transparent;
        border-radius: 12px; padding: 7px 16px; margin: 4px 6px 4px 0; }}
    QTabBar::tab:hover {{ background: {c.soft}; color: {c.text}; }}
    QTabBar::tab:selected {{ background: {c.primary}; color: {c.on_primary}; }}
    QTabBar::tab:focus {{ border-color: {c.text}; }}

    QTableView, QListView {{ background: {c.surface}; border: none; }}
    QListView::item {{ padding: 5px 6px; }}
    QProgressBar {{ background: {c.soft}; border: none; border-radius: 5px; }}
    QProgressBar::chunk {{ background: {c.accent}; border-radius: 5px; }}
    QScrollBar:vertical {{ background: transparent; width: 12px; margin: 0; }}
    QScrollBar:horizontal {{ background: transparent; height: 12px; margin: 0; }}
    QScrollBar::handle {{ background: {c.neutral}; border-radius: 4px; margin: 2px; }}
    QScrollBar::handle:vertical {{ min-height: 32px; }}
    QScrollBar::handle:horizontal {{ min-width: 32px; }}
    QScrollBar::handle:hover {{ background: {c.accent}; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
    QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
    QHeaderView::section {{ background: {c.surface}; color: {c.muted}; border: none;
        border-bottom: 1px solid {c.border}; padding: 6px 4px; }}
    QCheckBox::indicator:unchecked {{ border: 1px solid {c.neutral}; border-radius: 3px; }}
    QRadioButton::indicator:unchecked {{ border: 1px solid {c.neutral}; border-radius: 7px; }}
    QLineEdit, QPlainTextEdit {{ background: {c.surface}; border: 1px solid {c.neutral};
        border-radius: 8px; padding: 5px 8px; }}
    QLineEdit:focus, QPlainTextEdit:focus {{ border-color: {c.accent}; }}
    QScrollArea {{ border: none; background: transparent; }}
    QScrollArea > QWidget > QWidget {{ background: transparent; }}
    """
