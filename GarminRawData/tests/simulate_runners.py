#!/usr/bin/env python3
"""Give the coach many different made-up runners and check that no answer is unsafe or broken.

    python GarminRawData/tests/simulate_runners.py               # 100 runners
    python GarminRawData/tests/simulate_runners.py --n 30 --seed 7

Every runner has another body, week, race, history and set of habits (runs easy days
too hard, skips days, leaves fields empty, wears the watch only sometimes, reports pain).
The checks are rules that must hold for everyone. A new --seed gives runners nobody has
tuned the code for. Everything runs in temporary copies; your own data is never read.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TODAY = date.today()
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
HARD = ("T", "I", "R", "M", "combo", "long")
NUTRITION = ("nutrition_products", "quality_nutrition", "race_day_nutrition", "long_run_nutrition", "session_nutrition")
WU_CD_KM, MIN_RUN_KM = 4, 3

_spec = importlib.util.spec_from_file_location("demo", ROOT / "scripts" / "demo.py")
demo = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(demo)

# Runs inside the runner's copy: every planned day until the race, as data
PROBE = '''
import json, sys
sys.path[:0] = [".", "../../skills/garmin_coach_mcp"]
from datetime import date, timedelta
from config import HR_ZONE_BOUNDS, VDOT_PACES, ZONE_WARNINGS
import session_prescriber as sp, training_planner as tp
monday, weeks = date.today() - timedelta(days=date.today().weekday()), []
for k in range(45):
    first = monday + timedelta(weeks=k)
    w = tp.week_plan(first)
    if k and first > date.fromisoformat(w["race_date"]):
        break
    days = [sp.prescribe_day(first + timedelta(days=i), w) for i in range(7)]
    weeks.append({"monday": str(first), "target": w["km_target"], "phase": w["phase"], "days": [
        {"date": s["date"], "race": s["type"] == "race", "type": "rest" if s["decision"] == "REST" else (s.get("spec") or {}).get("type") or s["type"],
         "km": (s.get("spec") or {}).get("km") or 0, "quality_km": s.get("quality_km") or 0} for s in days]})
print(json.dumps({"zones": list(HR_ZONE_BOUNDS.values()), "paces": VDOT_PACES, "warnings": ZONE_WARNINGS, "weeks": weeks}))
'''


def make_runner(seed: int) -> dict:
    r = random.Random(seed)
    mhr = round(208 - 0.7 * r.randint(18, 74) + r.gauss(0, 7))
    week_km = r.choice([0, 6, 10, 14, 18, 24, 30, 38, 45, 60, 80, 105, 140, 180])
    days = max(r.randint(3, 7), 6 if week_km >= 105 else 5 if week_km >= 60 else 4 if week_km >= 38 else 3)
    return {"seed": seed, "mhr": mhr, "rhr": r.randint(38, 74), "vdot": round(min(82, max(20, r.gauss(41 + week_km / 8, 9))), 1),
            "lthr": None if r.random() < .35 else round(mhr * r.uniform(.84, .94)),
            "week_km": week_km, "days": days, "strength": days < 6 and week_km < 105 and r.random() < .5,
            "race_km": r.choice([5, 10, 21.0975, 42.195]), "race_in": r.choice([0, 1, 3, 6, 10, 17, 25, 40, 60, 90, 120, 200, 290]),
            "easy_too_hard": r.random() < .3, "skips": r.choice([.05, .35]), "pain": r.choice([0, 0, 0, 1, 2, 3, 5, 8]),
            "sick": r.random() < .15, "no_watch": r.random() < .15, "products": r.random() < .75,
            "language": r.choice(["en", "th"]), "units": r.choice(["metric", "imperial"])}


def history(u: dict, r: random.Random) -> list:
    out = []
    for q in demo.make_runs(TODAY, r) if u["week_km"] else []:
        if r.random() < u["skips"]:
            continue
        hard = u["easy_too_hard"] and "Easy" in q["activityName"]
        speed = q["averageSpeed"] * (.55 + u["vdot"] / 90) * (1.1 if hard else 1)
        q.update(distance=q["distance"] * u["week_km"] / 32, averageSpeed=speed, maxSpeed=speed * 1.15)
        q.update(dict.fromkeys(("duration", "movingDuration", "elapsedDuration"), q["distance"] / speed))
        q["averageHR"] = min(u["mhr"] - 3, round(q["averageHR"] / 195 * u["mhr"] * (1.08 if hard else 1)))
        q["maxHR"] = min(u["mhr"], q["averageHR"] + 9)
        out.append(q)
    return out


def set_up(u: dict, folder: Path) -> tuple[Path, dict]:
    r, work, home = random.Random(u["seed"]), folder / "repo", folder / "home"
    demo.copy_code(work)
    (work / "scripts").mkdir()
    shutil.copy(ROOT / "scripts" / "make_plan.py", work / "scripts")
    data = work / "GarminRawData"
    (home / ".config" / "garmin-coach").mkdir(parents=True)
    (home / ".config" / "garmin-coach" / "last_sync").touch()

    free = [d for d in WEEKDAYS if d not in ("tuesday", "saturday", "sunday")]
    r.shuffle(free)
    a = json.loads((data / "athlete.example.json").read_text(encoding="utf-8"))
    a.update({k: u[k] for k in ("vdot", "lthr", "rhr", "mhr", "language", "units")}, name="Sim",
             training_days_per_week=u["days"], strength_day=free.pop() if u["strength"] else None)
    a["rest_days"] = free[:7 - u["days"] - u["strength"]]
    if not u["products"]:
        a.update({k: {} for k in NUTRITION})
    races = json.loads((data / "races.example.json").read_text(encoding="utf-8"))
    race = {**races["races"]["my_marathon"], "date": str(TODAY + timedelta(days=u["race_in"])),
            "dist_km": u["race_km"], "goal_min": round(u["race_km"] * r.uniform(4, 7))}
    race.pop("stations_km")
    for name, content in (("athlete", a), ("races", {**races, "races": {"my_marathon": race}}),
                          ("running_activities_all", history(u, r))):
        (data / f"{name}.json").write_text(json.dumps(content), encoding="utf-8")
    if not u["no_watch"]:
        demo.make_wellness(data / "wellness", TODAY, r)
        for f in (data / "wellness").glob("*.json"):
            w = json.loads(f.read_text(encoding="utf-8"))
            w["resting_hr"] += u["rhr"] - 44
            if u["sick"] and f.stem.endswith(str(TODAY)):
                w.update(resting_hr=u["rhr"] + 10, hrv_last_night=30, bb_morning=25, bb_high=25, body_battery=25)
            f.write_text(json.dumps(w), encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GARMIN_", "OPENWEATHER_", "P179_")) and k != "PYTHONPATH"}
    env.update(HOME=str(home), USERPROFILE=str(home), PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
    (data / "tools" / "probe_.py").write_text(PROBE, encoding="utf-8")
    return data / "tools", env


def check_text(u: dict, brief: str) -> list:
    out = [f"prints {w}" for w in set(re.findall(r"\bNone\b|\bnan\b|Traceback", brief))]
    today = brief.split("🎯")[-1]
    if u["race_in"] == 0:
        return out
    if u["pain"] >= 3 and not re.search("REST|Mobility", today):
        out.append("told to run with pain at the stop limit")
    if u["sick"] and not u["no_watch"] and re.search("🔥|📏", today):
        out.append("hard session on a sick morning")
    return out


def check_plan(u: dict, p: dict) -> list:
    out, zones = [], p["zones"]
    if p["warnings"] or any(hi - lo < 3 for lo, hi in zones) or any(a[1] != b[0] for a, b in zip(zones, zones[1:])):
        out.append(f"heart-rate zones do not line up: {zones}")
    mids = [sum(p["paces"][k]) / 2 for k in "EMTIR"]
    if mids != sorted(mids, reverse=True):
        out.append("paces out of order")
    if p["paces"]["R"][1] >= p["paces"]["I"][0]:
        out.append("repetition pace is not faster than interval pace")
    race_day, before = TODAY + timedelta(days=u["race_in"]), False
    for w in p["weeks"]:
        total = runs = 0
        for d in w["days"]:
            hard = d["type"] in HARD and not d["race"]
            km = d["quality_km"] + WU_CD_KM if hard and d["type"] != "long" else d["km"]
            since = (date.fromisoformat(d["date"]) - race_day).days
            total, runs = total + (0 if d["race"] else km), runs + (km > 0)
            if hard and before:
                out.append(f"{d['date']}: two hard days in a row")
            if d["type"] == "long" and km * mids[0] / 60 > 156:
                out.append(f"{d['date']}: long run over 150 minutes")
            if since == -1 and km > MIN_RUN_KM:
                out.append(f"{d['date']}: {km} km the day before the race")
            if 0 < since <= u["race_km"] / 3 and d["type"] not in ("easy", "rest", "strength"):
                out.append(f"{d['date']}: {d['type']} while recovering from the race")
            before = hard
        longest = max((d["km"] for d in w["days"] if d["type"] == "long"), default=0)
        easy = max((d["km"] for d in w["days"] if d["type"] in ("easy", "E+strides")), default=0)
        if longest and easy > max(longest, 6):
            out.append(f"{w['monday']}: easy run {easy} km is longer than the long run {longest} km")
        if total > max(w["target"] * 1.2 + 3, runs * MIN_RUN_KM):
            out.append(f"{w['monday']}: days add up to {total:.0f} km, target {w['target']}")
    if p["weeks"][-1]["phase"] != "taper":
        out.append("race week is not a taper week")
    return out


def simulate(seed: int, folder: Path) -> tuple[dict, list]:
    u, folder = make_runner(seed), folder / str(seed)
    tools, env = set_up(u, folder)

    def run(*cmd) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, *cmd], cwd=tools, env=env, capture_output=True, text=True,
                              encoding="utf-8", timeout=120, stdin=subprocess.DEVNULL)

    problems = []
    steps = [["../../scripts/make_plan.py", "--write", "--weekly-km", f"{max(8, u['week_km'])}km"],
             ["coach.py", "note", "--pain", str(u["pain"])], ["coach.py", "brief", "--offline"], ["coach.py", "season"], ["probe_.py"]]
    results = [run(*s) for s in steps]
    problems += [f"{s[0]} {s[1] if len(s) > 1 else ''} failed: {r.stderr.strip()[-200:]}" for s, r in zip(steps, results) if r.returncode]
    if not problems:
        problems = check_text(u, results[2].stdout) + check_plan(u, json.loads(results[4].stdout))
        if re.search(r"⚠️ ACWR \d", results[3].stdout) and u["week_km"] >= 8:
            problems.append("the generated season grows faster than the ACWR cap")
    shutil.rmtree(folder, ignore_errors=True)
    return u, problems


def main() -> int:
    p = argparse.ArgumentParser(description="Check the coach against many made-up runners")
    p.add_argument("--n", type=int, default=100)
    p.add_argument("--seed", type=int, default=1)
    a = p.parse_args()
    found = defaultdict(list)
    with tempfile.TemporaryDirectory(prefix="p179-sim-") as tmp, ThreadPoolExecutor(min(6, os.cpu_count() or 2)) as pool:
        jobs = pool.map(lambda i: simulate(a.seed * 10_000 + i, Path(tmp)), range(a.n))
        for u, problems in jobs:
            if problems:
                found[u["seed"]] = problems
                print(f"❌ {u}\n   " + "\n   ".join(problems[:5]))
    print(f"\n{a.n - len(found)}/{a.n} runners got a safe, complete answer (seed {a.seed})")
    return int(bool(found))


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    sys.exit(main())
