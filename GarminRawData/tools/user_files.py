"""
user_files.py — reading the JSON files a person edits by hand.

Missing file = use the example (a fresh clone must still run). Broken file = stop
and say which line. Until v2.4 a missing comma in athlete.json silently switched
the coach to the example runner's heart rates and paces.

Only the standard library here: config.py and i18n.py both load after this.
"""
import json
from datetime import date
from pathlib import Path

DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
# Wide on purpose: this catches typing mistakes, not unusual runners.
LIMITS = {"vdot": (10, 95), "rhr": (25, 110), "mhr": (110, 235), "lthr": (80, 225)}


def tr(en: str, th: str) -> str:
    from i18n import tr as translate          # late: i18n itself reads athlete.json
    return translate(en, th)


def _stop(message: str):
    raise SystemExit("❌ " + message)


def read(path: Path, example: Path | None = None, default=None):
    src = path if path.exists() else example
    if src is None or not src.exists():
        return {} if default is None else default
    try:
        return json.loads(src.read_text(encoding="utf-8-sig"))      # -sig: Windows Notepad adds a BOM
    except json.JSONDecodeError as e:
        _stop(tr(f"{src.name}, line {e.lineno}: {e.msg}. Often a missing or extra comma, or curly quotes “ ” instead of \".\n"
              f"   Nothing was calculated, so no wrong number is shown. Fix that line and run again.",
              f"{src.name} บรรทัด {e.lineno}: {e.msg} มักเป็นลูกน้ำขาด/เกิน หรือเครื่องหมายคำพูดโค้ง “ ” แทน \"\n"
              f"   ยังไม่ได้คำนวณอะไร จะได้ไม่มีตัวเลขผิด แก้บรรทัดนั้นแล้วรันใหม่"))
    except (UnicodeDecodeError, OSError) as e:
        _stop(tr(f"{src.name} cannot be read: {e}", f"อ่าน {src.name} ไม่ได้: {e}"))


def _number(key: str, value):
    if isinstance(value, str):
        try:
            value = float(value.strip())
        except ValueError:
            _stop(tr(f"athlete.json: {key} must be a number, not \"{value}\"", f"athlete.json: {key} ต้องเป็นตัวเลข ไม่ใช่ \"{value}\""))
        value = int(value) if value == int(value) else value
    return value


def _day(key: str, value: str) -> str:
    name = str(value).strip().lower()
    match = [d for d in DAYS if len(name) >= 3 and d.startswith(name.rstrip("s."))]
    if not match:
        _stop(tr(f"athlete.json: {key} \"{value}\" is not a day of the week (write monday, tuesday, …)",
              f"athlete.json: {key} \"{value}\" ไม่ใช่ชื่อวัน (เขียน monday, tuesday, …)"))
    return match[0]


def clean_athlete(a: dict) -> dict:
    """The same data with "42" → 42 and "Mon" → "monday". Stops on impossible values."""
    a = dict(a)
    for key in (*LIMITS, "weight_kg", "training_days_per_week"):
        if a.get(key) is not None:
            a[key] = _number(key, a[key])
    for key, (lo, hi) in LIMITS.items():
        if a.get(key) and not lo <= a[key] <= hi:
            _stop(tr(f"athlete.json: {key} {a[key]} cannot be right (expected {lo}–{hi})", f"athlete.json: {key} {a[key]} ไม่น่าถูก (ควรอยู่ {lo}–{hi})"))
    if a.get("rhr") and a.get("mhr") and a["rhr"] >= a["mhr"]:
        _stop(tr(f"athlete.json: rhr {a['rhr']} is not below mhr {a['mhr']}; are they swapped?", f"athlete.json: rhr {a['rhr']} ไม่ต่ำกว่า mhr {a['mhr']} สลับกันหรือเปล่า"))
    if a.get("lthr") and a.get("mhr") and a["lthr"] >= a["mhr"]:
        _stop(tr(f"athlete.json: lthr {a['lthr']} is not below mhr {a['mhr']}", f"athlete.json: lthr {a['lthr']} ไม่ต่ำกว่า mhr {a['mhr']}"))
    if a.get("rest_days") is not None:
        days = [a["rest_days"]] if isinstance(a["rest_days"], str) else a["rest_days"]
        a["rest_days"] = [_day("rest_days", d) for d in days]
    for key in ("long_run_day", "strength_day"):
        if a.get(key):
            a[key] = _day(key, a[key])
    return a


def check_dates(file: str, items, fields) -> None:
    """items: (name, dict) pairs. Every field must be a real YYYY-MM-DD date."""
    for name, item in items:
        for f in fields:
            try:
                date.fromisoformat(str(item.get(f)))
            except ValueError:
                _stop(tr(f"{file}: {name} → {f} is \"{item.get(f)}\"; write it as 2027-03-07 (year-month-day)",
                      f"{file}: {name} → {f} เป็น \"{item.get(f)}\" ต้องเขียนแบบ 2027-03-07 (ปี-เดือน-วัน)"))
