#!/usr/bin/env python3
"""Check that the coach is set up. Says what is missing and how to fix it.

    python scripts/doctor.py            # local checks, changes nothing
    python scripts/doctor.py --login    # also sign in to Garmin once

Exit 0 = ready. Never prints your login.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "GarminRawData"
ENV = Path.home() / ".config" / "garmin-coach" / ".env"
MIN_PYTHON = (3, 12)        # required by garminconnect
MIN_HISTORY_DAYS = 42       # fitness (CTL) is a 42-day average
failed = False


def report(ok: bool, what: str, fix: str = "", required: bool = True) -> bool:
    global failed
    print(f"{'✅' if ok else '❌' if required else '⚠️ '} {what}")
    if not ok:
        failed |= required
        print(f"     → {fix}")
    return ok


def read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None


def check_login_file() -> None:
    values = {}
    if ENV.exists():
        for line in ENV.read_text(encoding="utf-8").splitlines():
            key, sep, value = line.partition("=")
            if sep and not key.lstrip().startswith("#"):
                values[key.strip()] = value.strip().strip("'\"")
    ok = all(values.get(k) and values[k] not in ("your@email.com", "yourpassword")
             for k in ("GARMIN_USERNAME", "GARMIN_PASSWORD"))
    report(ok, "Garmin login file", f"put GARMIN_USERNAME and GARMIN_PASSWORD in {ENV} (docs/setup.md, step 2)")


def check_settings() -> None:
    for name in ("athlete", "races", "training_plan"):
        path = DATA / f"{name}.json"
        fix = f"copy {name}.example.json to {name}.json" if not path.exists() else "fix the JSON syntax"
        report(read_json(path) is not None, f"GarminRawData/{name}.json", fix)
    if (read_json(DATA / "athlete.json") or {}).get("name") == "Your Name":
        report(False, "athlete.json has your own values",
               "it is still the example: wrong heart-rate zones are unsafe, fill in your own")
    check_values(read_json(DATA / "athlete.json") or {})
    home = (read_json(DATA / "athlete.json") or {}).get("home") or {}
    report(bool(home.get("climate")), f"Home city: {home.get('name', 'not set')}",
           'python scripts/set_home.py "City, XX"   (without it there is no heat advice)', required=False)


def check_values(a: dict) -> None:
    """Typing mistakes that would quietly give wrong zones."""
    rhr, mhr, lthr, vdot = (a.get(k) for k in ("rhr", "mhr", "lthr", "vdot"))
    if not all(isinstance(v, (int, float)) for v in (rhr, mhr, vdot)):
        report(False, "vdot, rhr and mhr in athlete.json", "all three are needed (docs/setup.md, step 3)")
        return
    report(30 <= rhr <= 100 and 130 <= mhr <= 225 and 20 <= vdot <= 85, f"VDOT {vdot}, resting HR {rhr}, max HR {mhr}",
           "one of these does not look right: check it in athlete.json")
    if not lthr:
        report(False, "Threshold heart rate (lthr)", "not set: the coach uses 90% of max HR until you do a 30-minute test", required=False)
    else:
        report(0.78 <= lthr / mhr <= 0.97, f"Threshold HR {lthr} = {lthr / mhr:.0%} of max HR",
               "usually 80-95%: check lthr and mhr in athlete.json", required=False)


def check_plan() -> None:
    races, plan = read_json(DATA / "races.json") or {}, read_json(DATA / "training_plan.json") or {}
    race = (races.get("races") or {}).get(races.get("active_race")) or {}
    day, today = str(race.get("date", "")), date.today().isoformat()
    if report(day >= today, f"Next race: {race.get('name', 'none')} {day}", "put your next race in races.json", required=False):
        ends = max((str(p.get("end", "")) for p in plan.get("phases", [])), default="")
        starts = min((str(p.get("start", "9")) for p in plan.get("phases", [])), default="9")
        report(starts <= today and ends >= day, "Season plan covers today until the race",
               "python scripts/make_plan.py --write", required=False)


def check_history() -> None:
    runs = read_json(DATA / "running_activities_all.json") or []
    days = sorted(r["startTimeLocal"][:10] for r in runs if r.get("startTimeLocal"))
    span = (date.today() - date.fromisoformat(days[0])).days if days else 0
    report(span >= MIN_HISTORY_DAYS, f"Run history: {len(days)} runs" + (f", last {days[-1]}" if days else ""),
           "python GarminRawData/fetch_incremental.py --lookback-days 90", required=False)


def check_login() -> None:
    sys.path[:0] = [str(DATA / "tools"), str(ROOT / "skills" / "garmin_coach_mcp")]
    try:
        from garmin_client import get_client
        get_client()
        report(True, "Garmin sign-in")
    except Exception as e:
        reason = next((ln.strip() for ln in str(e).splitlines() if ln.strip()), type(e).__name__)
        report(False, f"Garmin sign-in: {reason}", "see Troubleshooting in docs/setup.md")


def main() -> int:
    p = argparse.ArgumentParser(description="Check the coach's setup")
    p.add_argument("--login", action="store_true", help="also sign in to Garmin")
    a = p.parse_args()
    report(sys.version_info >= MIN_PYTHON, f"Python {sys.version_info.major}.{sys.version_info.minor}",
           f"needs {MIN_PYTHON[0]}.{MIN_PYTHON[1]} or newer")
    packages = report(all(importlib.util.find_spec(m) for m in ("garminconnect", "dotenv", "pydantic")), "Python packages",
                      "python -m pip install -r requirements.txt")
    check_login_file()
    check_settings()
    check_plan()
    check_history()
    if a.login and packages:
        check_login()
    print("\nNot ready yet: fix the ❌ lines above." if failed else "\nReady. Ask your agent: \"What should I run today?\"")
    return int(failed)


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")     # Windows consoles default to a legacy code page
    sys.exit(main())
