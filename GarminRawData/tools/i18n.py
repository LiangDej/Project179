"""
i18n.py — output language. Every message is written once, in both languages, side by side:

    print(tr("Ready", "พร้อม"))

Language: P179_LANG=en|th, else athlete.json "language", else English.
Only the text differs. No decision may depend on it.
"""
import json
import os
from pathlib import Path


def _language() -> str:
    lang = os.environ.get("P179_LANG")
    if not lang:
        try:
            f = Path(__file__).resolve().parent.parent / "athlete.json"
            lang = json.loads(f.read_text(encoding="utf-8")).get("language")
        except (OSError, ValueError):
            pass
    return "th" if lang == "th" else "en"


LANG = _language()


def tr(en, th):
    return th if LANG == "th" else en
