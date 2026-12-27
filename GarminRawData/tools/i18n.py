"""
i18n.py — how results reach the reader: language here, units in units.py.
Every message is written once, in both languages, side by side:

    print(tr("Ready", "พร้อม"))

Language: P179_LANG=en|th, else athlete.json "language", else English.
Only the text differs. No decision may depend on it.
"""
import os
import sys

import units
from climate import athlete_file_value

LANG = "th" if str(os.environ.get("P179_LANG") or athlete_file_value("language") or "").strip().lower() in ("th", "thai") else "en"


def tr(en, th):
    return th if LANG == "th" else en


# Windows consoles default to a legacy code page that cannot print ✅ or Thai
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")
units.install()
