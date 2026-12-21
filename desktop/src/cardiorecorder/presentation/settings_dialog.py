"""Personal settings: language and theme. Changes apply at once."""

from collections.abc import Callable
from dataclasses import replace
from functools import partial

from PySide6.QtWidgets import QButtonGroup, QHBoxLayout, QPushButton, QVBoxLayout

from cardiorecorder.application.settings import Theme
from cardiorecorder.presentation.i18n import LANGUAGES
from cardiorecorder.presentation.model import AppModel
from cardiorecorder.presentation.widgets import TranslatedWidget, label


class SettingsPanel(TranslatedWidget):
    def __init__(self, model: AppModel, apply: Callable[[], None]) -> None:
        super().__init__()
        self._model, self._apply = model, apply
        language, theme = label(title=True), label(title=True)
        self.text(language.setText, lambda: self.tr("Language"))
        self.text(theme.setText, lambda: self.tr("Theme"))
        box = QVBoxLayout(self)
        box.addWidget(language)
        self.languages = QButtonGroup(self)
        self._codes = ["", *LANGUAGES]
        for i, code in enumerate(self._codes):
            button = QPushButton(LANGUAGES.get(code, ""))
            if not code:
                self.text(button.setText, lambda: self.tr("Same as the computer"))
            button.setCheckable(True)
            button.setChecked(code == model.settings.language)
            self.languages.addButton(button, i)
            box.addWidget(button)
        box.addWidget(theme)
        self.themes = QButtonGroup(self)
        row = QHBoxLayout()
        for i, mode in enumerate(Theme):
            button = QPushButton()
            self.text(button.setText, partial(self._theme_name, mode))
            button.setCheckable(True)
            button.setChecked(mode is model.settings.theme)
            self.themes.addButton(button, i)
            row.addWidget(button)
        box.addLayout(row)
        self.languages.idClicked.connect(self._on_language)
        self.themes.idClicked.connect(self._on_theme)

    def _theme_name(self, mode: Theme) -> str:
        return {
            Theme.SYSTEM: self.tr("Automatic"),
            Theme.LIGHT: self.tr("Light"),
            Theme.DARK: self.tr("Dark"),
        }[mode]

    def _on_language(self, index: int) -> None:
        self._model.change_settings(lambda s: replace(s, language=self._codes[index]))
        self._apply()

    def _on_theme(self, index: int) -> None:
        self._model.change_settings(lambda s: replace(s, theme=list(Theme)[index]))
        self._apply()
