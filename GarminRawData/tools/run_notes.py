#!/usr/bin/env python3
"""
run_notes.py — what the watch cannot know: pain score, belt speed, gels.

    python3 run_notes.py --pain 1 --belt 8.0 --gels 2 --note "stiff in the morning"
    python3 run_notes.py --date 2026-12-28 --pain 0
    python3 run_notes.py --list

One entry per date (a second call the same day updates only the fields given).
Stored in GarminRawData/run_notes.json — personal, gitignored. Readers:
coach_gate (pain level), post_session_analyzer (belt), energy_efficiency_scorer (gels).
"""
from __future__ import annotations

import argparse
import json
import os
from datetime import date
from pathlib import Path
from i18n import tr
from units import speed_kmh

NOTES_FILE = Path(__file__).resolve().parent.parent / "run_notes.json"
FIELDS = ("pain", "belt_kmh", "gels", "note")


def load_notes(path: Path | None = None) -> dict[str, dict]:
    path = path or NOTES_FILE
    notes = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    for n in notes.values():
        if "knee" in n:                      # the field's name until v2.3
            n.setdefault("pain", n.pop("knee"))
    return notes


def note_for(day: str) -> dict:
    return load_notes().get(day, {})


def save_note(day: str, path: Path | None = None, **fields) -> dict:
    path = path or NOTES_FILE
    date.fromisoformat(day)
    pain = fields.get("pain")
    if pain is not None and not 0 <= pain <= 10:
        raise ValueError(tr("pain must be 0–10", "คะแนนเจ็บต้องเป็น 0–10"))
    notes = load_notes(path)
    notes.setdefault(day, {}).update({k: v for k, v in fields.items() if k in FIELDS and v is not None})
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(dict(sorted(notes.items())), ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)
    return notes[day]


def _fmt(day: str, n: dict) -> str:
    parts = [tr(f"pain {n['pain']:g}/10",
                f"เจ็บ {n['pain']:g}/10") if "pain" in n else "", tr(f"belt {n['belt_kmh']} km/h",
                                                                 f"ลู่ {n['belt_kmh']} km/h") if "belt_kmh" in n else "",
             tr(f"gels {n['gels']:g}", f"เจล {n['gels']:g}") if "gels" in n else "", n.get("note", "")]
    return f"   {day}  " + " | ".join(p for p in parts if p)


def main():
    p = argparse.ArgumentParser(description="Pain score / belt speed / gels per day")
    p.add_argument("--date", default=date.today().isoformat())
    p.add_argument("--pain", "--knee", type=float, dest="pain", help="0–10 at your sore spot")
    p.add_argument("--belt", type=speed_kmh, dest="belt_kmh", help="8.0 (km/h) or 5mph")
    p.add_argument("--gels", type=float)
    p.add_argument("--note")
    p.add_argument("--list", action="store_true")
    a = p.parse_args()
    fields = {k: getattr(a, k) for k in FIELDS}
    if not a.list:
        if all(v is None for v in fields.values()):
            p.error(tr("give at least one value: --pain --belt --gels --note",
                       "ใส่อย่างน้อยหนึ่งค่า: --pain --belt --gels --note"))
        try:
            print(tr("✅ Saved\n", "✅ บันทึกแล้ว\n") + _fmt(a.date, save_note(a.date, **fields)))
        except ValueError as e:
            p.error(str(e))
        return
    for d, n in list(load_notes().items())[-14:]:
        print(_fmt(d, n))


if __name__ == "__main__":
    main()
