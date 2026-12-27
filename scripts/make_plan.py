#!/usr/bin/env python3
"""Build a season plan that fits this runner: race distance, weeks left, and current weekly distance.

    python scripts/make_plan.py                  # preview, changes nothing
    python scripts/make_plan.py --write          # save as training_plan.json (the old one is kept as .bak)
    python scripts/make_plan.py --weekly-km 25   # no synced runs yet: say what you run now

Volume starts from what you really run and grows slowly (coach_rules.json → plan_builder).
The result is a normal training_plan.json: edit any number in it afterwards.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "GarminRawData"
sys.path[:0] = [str(DATA / "tools"), str(ROOT / "skills" / "garmin_coach_mcp")]

from coach_rules import RULES  # noqa: E402
from config import VDOT_PACES  # noqa: E402
from jd_rules import LONG_MAX_MIN, long_run_cap  # noqa: E402
from race_registry import active_race_key, get_race  # noqa: E402
from training_planner import weekly_structure  # noqa: E402
from units import distance_km  # noqa: E402
from volume_history import run_km_by_week, runs_between  # noqa: E402

RULE = RULES["plan_builder"]
WEEK = timedelta(weeks=1)
SPECIFIC_WEEKS, QUALITY_WEEKS = 3, 4      # last hard block, and the block before it
MIN_LONG_KM = 3
RACE_WEEK_SHARE = 0.4
CAP_MARGIN = 0.95          # stay a little under the load cap: real weeks never land exactly on plan

T_INTERVALS = {"type": "T", "rep_min": 8, "reps": 4, "rest": "90s", "note": "Comfortably hard, not a race"}
T_BLOCKS = {"type": "T", "rep_min": 10, "reps": 3, "rest": "2min", "note": "Aim for time, not speed"}
I_REPS = {"type": "I", "rep_min": 3, "reps": 6, "rest": "2min jog", "note": "About 5K effort"}
R_REPS = {"type": "R", "rep_m": 400, "reps": 8, "rest": "400m jog", "note": "Fast and relaxed, full recovery"}
STRIDES = {"type": "E+strides", "km": 6, "strides": 6, "note": "Easy, then short relaxed accelerations"}
M_BLOCK = {"type": "M", "km": 8, "note": "Marathon pace practice"}


def distance_rule(km: float) -> dict:
    return next(d for d in RULE["distances"] if km <= d["up_to_km"])


def split_weeks(build: int) -> list[tuple[str, int]]:
    """Hard blocks sit closest to the race; whatever is left in front is base."""
    specific = min(SPECIFIC_WEEKS, build)
    quality = min(QUALITY_WEEKS * (2 if build >= 20 else 1), build - specific)
    return [(k, n) for k, n in (("base", build - specific - quality), ("quality", quality), ("race_specific", specific)) if n]


def prescriptions(name: str, now_km: float, peak_km: float) -> dict:
    two = 2 if peak_km >= RULE["two_quality_from_km"] else 1
    long = {"start_km": 8, "peak_km": 8, "m_finish_km": 0, "note": "All easy"}
    specific = {"5K": (I_REPS, T_BLOCKS), "10K": (T_INTERVALS, I_REPS), "half": (T_BLOCKS, I_REPS), "marathon": (T_BLOCKS, {**M_BLOCK, "km": max(5, min(24, round(peak_km * RULE["m_week_share"])))})}[name]
    beginner = peak_km < RULE["no_quality_below_km"]      # easy running and strides are enough
    return {
        "base": {"focus": "Build the base: easy distance first", "long": long, "quality1": T_BLOCKS, "quality2": STRIDES,
                 "quality_max": 0 if now_km < RULE["no_quality_below_km"] else 1},
        "quality": {"focus": "Raise threshold and speed", "long": long, "quality1": T_INTERVALS,
                    "quality2": R_REPS if name in ("5K", "10K") else I_REPS, "quality_max": 0 if beginner else two},
        "race_specific": {"focus": f"Get ready for the {name}", "quality1": specific[0], "quality2": specific[1], "quality_max": 0 if beginner else two,
                          "long": {**long, "m_finish_km": 5 if name == "marathon" else 0}},
        "taper": {"focus": "Less distance, same speed: arrive fresh", "long": long, "quality_max": 0 if beginner else 1,
                  "quality1": {**T_BLOCKS, "reps": 2, "note": "Same pace, less of it"}, "quality2": {"type": "easy", "km": 6}},
        "recovery": {"focus": "Easy running only", "long": long, "quality_max": 0},
    }


def build(race: dict, now_km: float, longest_km: float, today: date, days: int, ran: dict) -> dict:
    race_day, name_rule = date.fromisoformat(race["date"]), distance_rule(race["dist_km"])
    first = today - timedelta(days=today.weekday())
    total = ((race_day - timedelta(days=race_day.weekday())) - first).days // 7 + 1
    # A Monday–Wednesday race leaves no easy days in race week, so the taper starts a week earlier.
    tapers = [*name_rule["taper"], *([RACE_WEEK_SHARE] if race_day.weekday() <= 2 else [])][-total:]
    more = RULE["peak_ratio_long"]
    ratio = min(more["max"], RULE["peak_ratio"] + more["per_week"] * max(0, total - more["from_weeks"]))
    peak = max(now_km, min(now_km * ratio, name_rule["enough_km"], days * RULE["km_per_run_day"]))
    marathon = name_rule["name"] == "marathon"
    level, long_level, monday, phases, done_peak, longest = now_km, longest_km, first, [], now_km, longest_km

    def safe(km: float) -> float:
        """Under the weekly-load cap, counting what was really run and then what is planned."""
        before = sum(ran.get(monday - k * WEEK, 0.0) for k in range(1, 5)) / 4
        known = ran and min(ran) <= monday - 4 * WEEK and before >= RULES["load"]["min_chronic_km"]
        return min(km, max(RULES["load"]["return_week_km"], before * RULES["load"]["acwr_max"] * CAP_MARGIN)) if known else km

    def long_for(km: float, wanted: float) -> int:
        cap, _ = long_run_cap(km, VDOT_PACES["E"], "marathon" if marathon else "general", run_days=days)
        if marathon:
            cap = min(cap, km * RULE["long_share"])
        return max(MIN_LONG_KM, int(min(wanted, cap, max(name_rule["long_km"], km * RULE["long_week_share"]))))

    for key, weeks in [*split_weeks(total - len(tapers)), ("taper", len(tapers))]:
        kms, longs = {}, {}
        for i in range(weeks):
            if key == "taper":
                km = done_peak * tapers[i]
                long = long_for(km, longest * tapers[i])
            elif i % 4 == 3:
                km, long = level * RULE["deload"], long_for(level, long_level * RULE["long_deload"])
            else:
                level = safe(min(level * RULE["growth"], peak) if monday > first else level)
                km, long = level, long_for(level, long_level + (RULE["long_step_km"] if monday > first else 0))
                long_level, done_peak, longest = max(long_level, long) if long >= long_level else long, max(done_peak, km), max(longest, long)
            km = safe(km)
            if not (monday == first and today.weekday() == 6):     # on Sunday this week is over: what was run is what counts
                ran = {**ran, monday: max(ran.get(monday, 0.0), km)}
            kms[monday.isoformat()], longs[monday.isoformat()] = round(km), long
            monday += WEEK
        start = date.fromisoformat(next(iter(kms)))
        phases.append({"name": key.replace("_", " ").title(), "phase": key, "start": start.isoformat(),
                       "end": (race_day if key == "taper" else monday - timedelta(days=1)).isoformat(),
                       "weekly_km": [next(iter(kms.values())), list(kms.values())[-1]],
                       **({"long_rule": "marathon"} if marathon else {}), "km_weeks": kms, "long_weeks": longs})
    return {"_comment": f"Built by scripts/make_plan.py on {today} for {race['name']} from {now_km:g} km/week. Edit freely.",
            "phases": phases, "prescriptions": prescriptions(name_rule["name"], now_km, peak)}


def current_volume(today: date) -> tuple[float, float]:
    """(average of the last 4 full weeks, longest run in 6 weeks); 0 when nothing is synced."""
    monday, weeks = today - timedelta(days=today.weekday()), run_km_by_week()
    recent = [weeks.get(monday - k * WEEK, 0.0) for k in range(1, 5)]
    return sum(recent) / 4, max((km for _, km in runs_between(today - timedelta(days=42), today)), default=0.0)


def main() -> int:
    p = argparse.ArgumentParser(description="Build training_plan.json for your race")
    p.add_argument("--race", default=active_race_key(), help="key in races.json (default: the active race)")
    p.add_argument("--weekly-km", type=distance_km, metavar="N", help="what you run per week now, like 25km or 15mi (default: average of the last 4 weeks)")
    p.add_argument("--write", action="store_true", help="save it (keeps the old file as training_plan.json.bak)")
    a = p.parse_args()
    today, race = date.today(), get_race(a.race)
    if date.fromisoformat(race["date"]) < today:
        print(f"❌ {race['name']} ({race['date']}) is over. Put your next race in races.json first.")
        return 1
    now_km, longest = current_volume(today)
    if a.weekly_km and now_km >= RULES["load"]["min_chronic_km"]:
        if a.weekly_km > now_km * RULES["load"]["acwr_max"]:
            print(f"ℹ️  You said {a.weekly_km:g} km, but your synced runs average {now_km:.0f} km. Starting from what was really run.\n")
        else:
            now_km = a.weekly_km
    elif a.weekly_km:
        now_km, longest = a.weekly_km, longest or a.weekly_km * 0.3
    if now_km < RULES["load"]["min_chronic_km"]:
        print("❌ Not enough recent running to start from. Sync your runs, or say what you run now, for example --weekly-km 20km or --weekly-km 12mi")
        return 1
    days = sum(t not in ("rest", "strength") for t in weekly_structure(1).values())
    plan = build(race, now_km, longest, today, days, run_km_by_week())
    print(f"{race['name']} — {race['dist_km']:g} km on {race['date']}. You run about {now_km:.0f} km/week now, {days} days a week.\n")
    for ph in plan["phases"]:
        print(f"{ph['name']:<14} {ph['start']} – {ph['end']}")
        for monday, km in ph["km_weeks"].items():
            print(f"   {monday}  {km:>3} km   long run {ph['long_weeks'][monday]} km")
    top = max(v for ph in plan["phases"] for v in ph["long_weeks"].values())
    need = race["dist_km"] * RULES["scoreboard"]["long_run_share"]
    time_cap = int(long_run_cap(None, VDOT_PACES["E"])[0])
    if race["dist_km"] >= RULES["scoreboard"]["endurance_from_km"] and min(time_cap, need) == time_cap and top >= time_cap - 1:
        print(f"\nℹ️  The longest run is {top} km: about {LONG_MAX_MIN} minutes at your easy pace. Longer costs more recovery than it gives. "
              "On race day start slower than you think you need to.")
    elif race["dist_km"] >= RULES["scoreboard"]["endurance_from_km"] and top < min(need, time_cap):
        print(f"\n⚠️  The longest run only reaches {top} km (a {race['dist_km']:g} km race wants about {min(need, time_cap):.0f}). "
              "A later or shorter race would be safer than forcing more distance.")
    if not a.write:
        print("\nPreview only. Save it with --write")
        return 0
    path = DATA / "training_plan.json"
    if path.exists():
        path.replace(path.with_name("training_plan.json.bak"))
    path.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"\n✅ Saved {path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    sys.exit(main())
