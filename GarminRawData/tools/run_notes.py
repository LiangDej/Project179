#!/usr/bin/env python3
"""
run_notes.py — what the watch cannot know: knee score, belt speed, gels.

    python3 run_notes.py --knee 1 --belt 8.0 --gels 2 --note "ตึงตอนเช้า"
    python3 run_notes.py --date 2026-12-28 --knee 0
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

NOTES_FILE = Path(__file__).resolve().parent.parent / "run_notes.json"
FIELDS = ("knee", "belt_kmh", "gels", "note")


def load_notes(path: Path | None = None) -> dict[str, dict]:
    path = path or NOTES_FILE
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def note_for(day: str) -> dict:
    return load_notes().get(day, {})


def save_note(day: str, path: Path | None = None, **fields) -> dict:
    path = path or NOTES_FILE
    date.fromisoformat(day)
    knee = fields.get("knee")
    if knee is not None and not 0 <= knee <= 10:
        raise ValueError(tr("knee must be 0–10", "knee ต้องเป็น 0–10"))
    notes = load_notes(path)
    notes.setdefault(day, {}).update({k: v for k, v in fields.items() if k in FIELDS and v is not None})
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(dict(sorted(notes.items())), ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)
    return notes[day]


def _fmt(day: str, n: dict) -> str:
    parts = [tr(f"knee {n['knee']:g}/10",
                f"เข่า {n['knee']:g}/10") if "knee" in n else "", tr(f"belt {n['belt_kmh']} km/h",
                                                                 f"ลู่ {n['belt_kmh']} km/h") if "belt_kmh" in n else "",
             tr(f"gels {n['gels']:g}", f"เจล {n['gels']:g}") if "gels" in n else "", n.get("note", "")]
    return f"   {day}  " + " | ".join(p for p in parts if p)


def main():
    p = argparse.ArgumentParser(description="Knee score / belt speed / gels per day")
    p.add_argument("--date", default=date.today().isoformat())
    p.add_argument("--knee", type=float, help="0–10")
    p.add_argument("--belt", type=float, dest="belt_kmh", help="km/h")
    p.add_argument("--gels", type=float)
    p.add_argument("--note")
    p.add_argument("--list", action="store_true")
    a = p.parse_args()
    fields = {k: getattr(a, k) for k in FIELDS}
    if not a.list:
        if all(v is None for v in fields.values()):
            p.error(tr("give at least one value: --knee --belt --gels --note",
                       "ใส่อย่างน้อยหนึ่งค่า: --knee --belt --gels --note"))
        try:
            print(tr("✅ Saved\n", "✅ บันทึกแล้ว\n") + _fmt(a.date, save_note(a.date, **fields)))
        except ValueError as e:
            p.error(str(e))
        return
    for d, n in list(load_notes().items())[-14:]:
        print(_fmt(d, n))


if __name__ == "__main__":
    main()
