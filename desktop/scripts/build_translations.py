"""Update and compile UI translations.

    python scripts/build_translations.py            # compile i18n/*.ts -> .qm
    python scripts/build_translations.py --update   # first re-extract strings from sources
    python scripts/build_translations.py --check    # fail if any string is unfinished

Source language is English. Translators edit i18n/cardiorecorder_<lang>.ts with Qt Linguist
(`pyside6-linguist`). Compiled .qm files go to src/cardiorecorder/resources/i18n/ and are
build artifacts (not committed).
"""

import argparse
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TS_DIR = ROOT / "i18n"
QM_DIR = ROOT / "src" / "cardiorecorder" / "resources" / "i18n"
SOURCES = ROOT / "src" / "cardiorecorder" / "presentation"
TRANSLATED_LANGUAGES = ["sk", "de", "es"]


def _tool(name: str) -> str:
    exe = Path(sys.executable).parent / (name + (".exe" if sys.platform == "win32" else ""))
    return str(exe) if exe.exists() else name


def update() -> None:
    sources = sorted(str(p) for p in SOURCES.rglob("*.py"))
    for lang in TRANSLATED_LANGUAGES:
        ts = TS_DIR / f"cardiorecorder_{lang}.ts"
        subprocess.run(
            [
                _tool("pyside6-lupdate"),
                *sources,
                "-no-obsolete",
                "-target-language",
                lang,
                "-ts",
                str(ts),
            ],
            check=True,
        )


def unfinished() -> dict[str, list[str]]:
    result: dict[str, list[str]] = {}
    for lang in TRANSLATED_LANGUAGES:
        tree = ET.parse(TS_DIR / f"cardiorecorder_{lang}.ts")
        missing = [
            msg.findtext("source", "")
            for msg in tree.iter("message")
            if (tr := msg.find("translation")) is None
            or tr.get("type") in {"unfinished", "vanished", "obsolete"}
            or not (tr.text or "").strip()
        ]
        if missing:
            result[lang] = missing
    return result


def compile_all() -> None:
    QM_DIR.mkdir(parents=True, exist_ok=True)
    for lang in TRANSLATED_LANGUAGES:
        subprocess.run(
            [
                _tool("pyside6-lrelease"),
                str(TS_DIR / f"cardiorecorder_{lang}.ts"),
                "-qm",
                str(QM_DIR / f"cardiorecorder_{lang}.qm"),
            ],
            check=True,
        )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--update", action="store_true")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if args.update:
        update()
    if args.check and (missing := unfinished()):
        for lang, sources in missing.items():
            print(f"[{lang}] {len(sources)} unfinished:", *sources, sep="\n  ")
        return 1
    compile_all()
    return 0


if __name__ == "__main__":
    sys.exit(main())
