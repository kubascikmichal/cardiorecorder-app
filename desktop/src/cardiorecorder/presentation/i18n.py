"""UI language handling (Qt Linguist .qm files compiled from i18n/*.ts)."""

from pathlib import Path

from PySide6.QtCore import QCoreApplication, QLocale, QTranslator

# Native names, shown in the language selector regardless of the current language.
LANGUAGES = {"en": "English", "sk": "Slovenčina", "de": "Deutsch", "es": "Español"}
SOURCE_LANGUAGE = "en"
I18N_DIR = Path(__file__).resolve().parent.parent / "resources" / "i18n"


def load_translator(app: QCoreApplication, code: str) -> QTranslator | None:
    translator = QTranslator(app)
    if translator.load(str(I18N_DIR / f"cardiorecorder_{code}.qm")):
        return translator
    return None


def default_language() -> str:
    code = QLocale.system().name()[:2]
    return code if code in LANGUAGES else SOURCE_LANGUAGE


class LanguageManager:
    """Switches the UI language at runtime; widgets retranslate on LanguageChange."""

    def __init__(self, app: QCoreApplication) -> None:
        self._app = app
        self._translator: QTranslator | None = None
        self.code = SOURCE_LANGUAGE

    def set_language(self, code: str) -> bool:
        if code not in LANGUAGES:
            return False
        new = None if code == SOURCE_LANGUAGE else load_translator(self._app, code)
        if code != SOURCE_LANGUAGE and new is None:
            return False
        QLocale.setDefault(QLocale(code))  # number and date formats
        if self._translator is not None:
            self._app.removeTranslator(self._translator)
        if new is not None:
            self._app.installTranslator(new)
        self._translator = new
        self.code = code
        return True
