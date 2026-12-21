import ast
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication

from cardiorecorder.presentation.i18n import I18N_DIR, LANGUAGES, LanguageManager

pytestmark = pytest.mark.skipif(
    not (I18N_DIR / "cardiorecorder_sk.qm").exists(),
    reason="run scripts/build_translations.py first",
)

BANNER = (
    "Informative only. This software is not a medical device and must not be "
    "used for diagnosis or treatment decisions."
)


@pytest.fixture
def app(qapp: QCoreApplication) -> QCoreApplication:
    # pytest-qt's QApplication; a bare QCoreApplication would break later widget tests.
    return qapp


@pytest.mark.parametrize("code", [c for c in LANGUAGES if c != "en"])
def test_intended_use_banner_is_translated(app: QCoreApplication, code: str) -> None:
    manager = LanguageManager(app)
    assert manager.set_language(code)
    translated = QCoreApplication.translate("MainWindow", BANNER)
    assert translated != BANNER
    assert manager.set_language("en")
    assert QCoreApplication.translate("MainWindow", BANNER) == BANNER


def test_unknown_language_is_rejected(app: QCoreApplication) -> None:
    manager = LanguageManager(app)
    assert not manager.set_language("xx")
    assert manager.code == "en"


def test_every_text_was_extracted() -> None:
    """lupdate silently skips tr() inside an f-string, which then stays English."""
    root = Path(__file__).parent.parent
    known = {
        m.findtext("source") for m in ET.parse(root / "i18n/cardiorecorder_sk.ts").iter("message")
    }
    missing = []
    for path in (root / "src/cardiorecorder").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute | ast.Name)):
                continue
            name = node.func.attr if isinstance(node.func, ast.Attribute) else node.func.id
            position = {"tr": 0, "translate": 1}.get(name)
            if position is None or len(node.args) <= position:
                continue
            text = node.args[position]
            if isinstance(text, ast.Constant) and text.value not in known:
                missing.append(f"{path.name}:{node.lineno} {text.value}")
    assert not missing
