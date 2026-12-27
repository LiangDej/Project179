#!/usr/bin/env python3
"""One ordinary runner, one thing gone wrong at a time: does the coach notice, or answer nonsense?

    python GarminRawData/tests/simulate_mess.py                  # all, about 20 seconds on 8 cores
    python GarminRawData/tests/simulate_mess.py --case duplicate --show

A watch without heart rate, one run recorded twice, a watch left on, a typing mistake in a
settings file, Garmin down. Every case goes through the real commands and says what the answer
must and must not contain. A Python traceback always fails. Your own data is never read.
"""
from __future__ import annotations

import argparse
import copy
import json
import re
import shutil
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path

from simulate_season import START, Person, Season

RUNNER = Person("Tess", "an ordinary runner", 42, 42, 186, 186, 52, 169, 40, 5, 21.0975, 60, 110, skips=0)
TODAY = START + timedelta(days=1)
CASES: dict = {}


def case(route: str, *must: str, never: tuple = (), stops: bool = False):
    """must / never are regular expressions. stops=True: the right answer is a clear refusal."""
    def add(fn):
        CASES.setdefault(fn.__name__, (fn, []))[1].append((route, must, never, stops))
        return fn
    return add


def last(s: Season) -> dict:
    return s.cloud["runs"][-1]


def again(s: Season, at: str, **change) -> None:
    run = copy.deepcopy(last(s))
    run.update(activityId=run["activityId"] + 5000, startTimeLocal=f"{TODAY} {at}", **change)
    s.cloud["runs"].append(run)


def edit(s: Season, name: str, change) -> None:
    path = s.tools.parent / name
    path.write_text(change(path.read_text(encoding="utf-8")), encoding="utf-8")


def edit_json(s: Season, name: str, change) -> None:
    def fn(text):
        data = json.loads(text)
        change(data)
        return json.dumps(data)
    edit(s, name, fn)


def set_athlete(s: Season, **values) -> None:
    edit_json(s, "athlete.json", lambda a: a.update(values))


# ---- the recording
@case("post", "Perfect easy run")
@case("brief", r"Done so far +: 7\.0 km", never=("Traceback",))
def normal(s): pass


@case("post", "no heart rate in this recording", never=("Too hard",))
@case("load", never=("Traceback",))
def no_heart_rate(s):
    last(s).update(averageHR=None, maxHR=None)
    for lap in last(s)["laps"]:
        lap["hr"] = None


@case("post", "only the average so far", never=("Too hard", "avg 0"))
def still_processing(s): s.env["FAKE_FAULT"] = "processing"


@case("post", "Perfect easy run")
def no_laps(s): s.env["FAKE_FAULT"] = "no_laps"


@case("post", "7\\.0|Perfect easy run", never=("Too hard",))
def second_recording_by_mistake(s):
    again(s, "07:40:00", distance=200.0, duration=100.0, laps=[s.lap(.2, 400)])


@case("post", "Perfect easy run", never=("cross-training",))
def walk_home_afterwards(s): again(s, "07:40:00", activityType={"typeKey": "walking"})


@case("post", "Same day, not analysed here: 7\\.0 km")
@case("brief", r"Done so far +: 14\.0 km")
def two_real_runs(s): again(s, "18:00:00")


@case("brief", r"Done so far +: 7\.1 km")
def watch_and_phone(s): again(s, "06:30:04", distance=last(s)["distance"] * 1.01)


@case("post", "The last 360 min were almost standing still")
def watch_left_on(s): last(s)["laps"].append({"km": .6, "sec": 6 * 3600, "hr": 80, "kind": "ACTIVE"})


@case("post", "Type: easy", "Too hard for an easy run", never=("Grade: S",))
def easy_pace_high_heart_rate(s):
    last(s).update(averageHR=172, maxHR=176)
    for lap in last(s)["laps"]:
        lap["hr"] = 172


@case("post", "Type: easy")
def name_that_looks_like_a_workout(s): last(s)["activityName"] = "Quality I had time for"


@case("post", "0 km for this treadmill run")
def treadmill_without_distance(s):
    last(s).update(activityType={"typeKey": "treadmill_running"}, distance=0, averageSpeed=0)
    for lap in last(s)["laps"]:
        lap["km"] = 0.0


@case("post", "Nothing recorded today: this is the session of 2027-01-03")
def not_synced_yet(s): s.cloud["runs"].pop()


@case("brief", "No Body Battery data")
def watch_not_worn_at_night(s): s.cloud["days"].pop(str(TODAY), None)


# ---- Garmin
@case("post", "password is fine", never=("Check username",), stops=True)
@case("brief", "slow down")
def garmin_too_many_requests(s): s.env["FAKE_FAULT"] = "limit"


@case("post", "internet connection", never=("Check username", "2027-01-03"), stops=True)
@case("brief", "cannot be reached")
def garmin_down(s): s.env["FAKE_FAULT"] = "network"


@case("brief", "refused the login")
def wrong_password(s): s.env["FAKE_FAULT"] = "password"


@case("post", "did not send this run", stops=True)
def garmin_gives_half(s): s.env["FAKE_FAULT"] = "details"


@case("brief", "No Body Battery data", r"Done so far +: 7\.0 km")
def no_health_data(s): s.env["FAKE_FAULT"] = "health"


# ---- the files people edit
@case("brief", r"athlete\.json, line \d+", never=("HR ceiling",), stops=True)
def comma_mistake_in_athlete(s): edit(s, "athlete.json", lambda t: t.rstrip()[:-1] + ",}")


@case("brief", r"HR ceiling ≤169")
def notepad_byte_order_mark(s): edit(s, "athlete.json", lambda t: "\ufeff" + t)


@case("brief", r"HR ceiling ≤169")
def numbers_in_quotes(s): set_athlete(s, vdot="42", mhr="186", training_days_per_week="5")


@case("brief", "swapped", stops=True)
def heart_rates_swapped(s): set_athlete(s, rhr=110, mhr=110)


@case("brief", "cannot be right", stops=True)
def impossible_max_heart_rate(s): set_athlete(s, mhr=18)


@case("week", r"\(Monday\)\n.*(?:REST|No activity)", r"\(Friday\)\n +🛌 REST")
def short_day_names(s): set_athlete(s, rest_days=["Mon", "fri"], long_run_day="Sat")


@case("week", "not a day of the week", stops=True)
def unknown_day_name(s): set_athlete(s, rest_days=["funday"])


@case("brief", r"\d mi\b", never=(r"\d km\b",))
def units_written_as_miles(s): set_athlete(s, units="Miles", language="English")


@case("brief", r"training_plan\.json, line", never=("HR ceiling",), stops=True)
def half_a_training_plan(s): edit(s, "training_plan.json", lambda t: t[:300])


@case("brief", "follow the example plan")
def no_training_plan(s): (s.tools.parent / "training_plan.json").unlink()


@case("race", "write it as 2027-03-07", stops=True)
def race_date_in_words(s): edit_json(s, "races.json", lambda d: d["races"]["my_marathon"].update(date="7 March 2027"))


@case("brief", "no active race", "time trial", stops=True)
def no_race(s): edit_json(s, "races.json", lambda d: d.update(races={}))


@case("post", "Goal A Sub 1:50", never=("Sub 4:00",))
def goal_changed_label_not(s):                      # the label still says Sub 4:00, from the example
    s.workout(TODAY, {"kind": "T", "reps": 3, "rep_km": 1.6, "pace": 300}, False)
    last(s)["startTimeLocal"] = f"{TODAY} 18:00:00"


@case("brief", r"run_notes\.json, line", stops=True)
def damaged_notes(s): (s.tools.parent / "run_notes.json").write_text("{", encoding="utf-8")


@case("brief", r"Done so far +: 7\.0 km")
def damaged_history(s): edit(s, "running_activities_all.json", lambda t: t[:len(t) // 2])


def after_wrong_password(s: Season) -> list:
    """One coach command, one try: Garmin locks accounts after repeated wrong passwords."""
    tries = Path(str(s.cloud_file) + ".tries")
    n = len(tries.read_text(encoding="utf-8")) if tries.exists() else 0
    return [f"{n} login attempts with a wrong password in one brief (at most 2)"] if n > 2 else []


def after_damaged_history(s: Season) -> list:
    data = s.tools.parent
    runs = json.loads((data / "running_activities_all.json").read_text(encoding="utf-8"))
    out = [] if len(runs) == len(s.cloud["runs"]) else [f"history has {len(runs)} of {len(s.cloud['runs'])} runs after the repair"]
    return out + ([] if (data / "running_activities_all.broken.json").exists() else ["the damaged file was not kept"])


def ordinary_past(folder: Path) -> Season:
    s = Season(RUNNER, folder)
    for back in range(70, 0, -1):
        day = START - timedelta(days=back)
        share = {1: .25, 3: .2, 5: .18, 6: .37}.get(day.weekday())
        if share:
            s.easy(day, 40 * share)
    for back in range(60, -2, -1):
        s.night(START - timedelta(days=back))
    for args in (("../fetch_incremental.py", "--lookback-days", "90"), ("../fetch_wellness.py", "--days", "28"), ("../../scripts/make_plan.py", "--write")):
        s.command(START, "05:50:00", *args)
    (s.config / "last_sync").unlink(missing_ok=True)      # its age is real time, not the pretend day
    s.easy(TODAY, 7)
    return s


def play(name: str, show: bool = False) -> list:
    change, checks = CASES[name]
    problems = []
    for route, must, never, stops in checks:
        folder = Path(tempfile.mkdtemp(prefix="p179-mess-"))
        try:
            s = ordinary_past(folder)
            if s.problems:
                return [f"setup: {s.problems}"]
            change(s)
            text = s.command(TODAY, "20:00:00", "coach.py", route) + "\n" + s.report_text
            if show:
                print(f"──── {name}: coach.py {route}\n{text}")
            problems += [f"{route}: missing /{m}/" for m in must if not re.search(m, text)]
            problems += [f"{route}: should not say /{m}/" for m in (*never, "Traceback") if re.search(m, text)]
            if bool(s.problems) != stops:
                problems.append(f"{route}: " + ("should have stopped" if stops else f"failed: {s.problems[0][:300]}"))
            try:
                problems += globals().get(f"after_{name}", lambda s: [])(s)
            except (OSError, ValueError) as e:
                problems.append(f"{route}: left a file nobody can read ({e})")
        finally:
            shutil.rmtree(folder, ignore_errors=True)
    return problems


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--case", nargs="*", choices=sorted(CASES))
    ap.add_argument("--show", action="store_true", help="print what the coach said")
    a = ap.parse_args()
    names = a.case or list(CASES)
    with ThreadPoolExecutor(1 if a.show else 8) as pool:
        results = list(pool.map(lambda n: play(n, a.show), names))
    for name, problems in zip(names, results):
        print(("❌ " if problems else "✅ ") + name.replace("_", " "))
        for p in problems:
            print("     " + p)
    bad = sum(bool(p) for p in results)
    print(f"\n{len(names)} things gone wrong, {bad} answered badly")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
