#!/usr/bin/env python3
"""Try the coach with a made-up runner. No Garmin account, no setup.

    python scripts/demo.py            # morning brief
    python scripts/demo.py week       # also: load, race, season

Everything runs in a temporary copy with its own HOME, so your data files and
your Garmin login are never read or changed.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ROUTES = ("brief", "week", "load", "race", "season")
WEEKS = 16
# weekday -> (name, share of the week's km, metres/second, average HR)
WEEK = {1: ("Threshold", .22, 3.05, 177), 2: ("Easy", .15, 2.55, 142), 3: ("Easy", .15, 2.55, 143),
        5: ("Easy", .16, 2.55, 141), 6: ("Long run", .32, 2.50, 147)}
CODE = ("GarminRawData/tools", "GarminRawData/tests")
SHARED = ("config.py", "db_helper.py")


def copy_code(dst: Path) -> None:
    """Code and example files only, never personal data."""
    for folder in CODE:
        shutil.copytree(ROOT / folder, dst / folder,
                        ignore=shutil.ignore_patterns("__pycache__", ".*"))
    mcp = Path("skills") / "garmin_coach_mcp"
    (dst / mcp).mkdir(parents=True)
    for name in SHARED:
        shutil.copy(ROOT / mcp / name, dst / mcp / name)
    data = ROOT / "GarminRawData"
    for f in [*data.glob("*.example.json"), data / "coach_rules.json", *data.glob("fetch_*.py")]:
        shutil.copy(f, dst / "GarminRawData" / f.name)


def make_runs(today: date, rng: random.Random) -> list:
    runs, monday = [], today - timedelta(days=today.weekday())
    for back in range(WEEKS, -1, -1):
        week_km = 34 - 0.6 * back - (5 if back % 4 == 0 and back else 0)
        for weekday, (name, share, speed, hr) in WEEK.items():
            day = monday - timedelta(weeks=back) + timedelta(days=weekday)
            if day >= today:
                continue
            km = round(week_km * share * rng.uniform(.95, 1.05), 2)
            speed_now, hr_now = speed * rng.uniform(.985, 1.015), hr + rng.randint(-3, 3)
            seconds = km * 1000 / speed_now
            start = f"{day} 05:45:00"
            runs.append({
                "activityId": 9_000_000_000 + len(runs), "activityName": f"Demo {name}",
                "activityType": {"typeKey": "running"}, "startTimeLocal": start, "startTimeGMT": start,
                "distance": km * 1000, "duration": seconds, "movingDuration": seconds, "elapsedDuration": seconds,
                "averageSpeed": speed_now, "maxSpeed": speed_now * 1.15,
                "averageHR": hr_now, "maxHR": hr_now + 11,
                "averageRunningCadenceInStepsPerMinute": rng.randint(166, 172),
                "avgGroundContactTime": rng.randint(248, 262), "avgVerticalRatio": round(rng.uniform(8.0, 8.6), 1),
                "avgVerticalOscillation": 8.4, "avgStrideLength": 95.0, "avgPower": None,
                "calories": km * 68, "lapCount": int(km) + 1, "elevationGain": 12, "elevationLoss": 12,
                "aerobicTrainingEffect": 3.1, "anaerobicTrainingEffect": 0.4, "activityTrainingLoad": seconds / 30,
            })
    return runs


def make_wellness(folder: Path, today: date, rng: random.Random) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for back in range(60, -1, -1):
        day = today - timedelta(days=back)
        battery, hrv = rng.randint(68, 88), rng.randint(46, 56)
        (folder / f"wellness_{day}.json").write_text(json.dumps({
            "date": str(day), "fetched_at": datetime.now().isoformat(), "snapshots": [],
            "body_battery": battery, "bb_high": battery, "bb_low": 22, "bb_latest": battery,
            "bb_morning": battery, "bb_morning_confirmed": True,
            "hrv_status": "BALANCED", "hrv_last_night": hrv, "hrv_weekly_avg": 51,
            "hrv_balanced_low": 44, "hrv_balanced_high": 60,
            "resting_hr": rng.randint(43, 46), "stress_avg": rng.randint(22, 30), "sleep_score": rng.randint(76, 90),
            "sleep_deep_min": 82, "sleep_rem_min": 95, "sleep_light_min": 250, "sleep_awake_min": 14,
        }), encoding="utf-8")


def main() -> int:
    p = argparse.ArgumentParser(description="Run the coach on made-up data")
    p.add_argument("route", nargs="?", default="brief", choices=ROUTES)
    route = p.parse_args().route
    today, rng = date.today(), random.Random(179)
    with tempfile.TemporaryDirectory(prefix="p179-demo-") as tmp:
        work, home = Path(tmp) / "repo", Path(tmp) / "home"
        copy_code(work)
        data = work / "GarminRawData"
        (home / ".config" / "garmin-coach").mkdir(parents=True)
        (home / ".config" / "garmin-coach" / "last_sync").touch()      # "just synced": no Garmin call
        env = {k: v for k, v in os.environ.items() if not k.startswith(("GARMIN_", "OPENWEATHER_")) and k != "PYTHONPATH"}
        env.update(HOME=str(home), USERPROFILE=str(home), PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
        subprocess.run([sys.executable, str(data / "tests" / "make_fixtures.py")], check=True, env=env,
                       stdout=subprocess.DEVNULL)
        (data / "running_activities_all.json").write_text(json.dumps(make_runs(today, rng)), encoding="utf-8")
        make_wellness(data / "wellness", today, rng)
        print(f"DEMO: made-up runner, made-up data. Route: {route}", flush=True)
        cmd = [sys.executable, "coach.py", route, *(["--offline"] if route == "brief" else [])]
        # stderr holds only the "no Garmin login" notice, unless something broke
        r = subprocess.run(cmd, cwd=data / "tools", env=env, stderr=subprocess.PIPE, text=True, encoding="utf-8")
        if r.returncode:
            print(r.stderr, file=sys.stderr)
        return r.returncode


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")     # Windows consoles default to a legacy code page
    sys.exit(main())
