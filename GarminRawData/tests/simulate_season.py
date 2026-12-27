#!/usr/bin/env python3
"""Live with the coach: eight made-up people use it every day from sign-up to after their race.

    python GarminRawData/tests/simulate_season.py                 # everyone, about a minute on 8 cores
    python GarminRawData/tests/simulate_season.py --who tom ken
    python GarminRawData/tests/simulate_season.py --diary out/    # what each person saw and did

simulate_runners.py looks at one morning of a hundred runners. Some mistakes only show over
weeks, so here every day goes through the real commands: sync from a pretend Garmin, read the
brief, run what it says (or not: people skip, overdo it, fall ill and go on holiday), then
`coach.py post`. The body answers: heart rate comes from the pace and the TRUE fitness, which
may differ from what the person typed at setup, and pain grows with too much running.
Your own data is never read.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "tools")]
import simulate_runners  # noqa: E402
from vdot_math import oxygen_cost, predict_race_time  # noqa: E402

START = date(2027, 1, 4)          # a Monday
DAYS_AFTER_RACE = 12
KM_PER_MILE = 1.609344
RACE_ARG = {10: "10k", 21.0975: "hm", 42.195: "m"}


@dataclass
class Person:
    name: str
    story: str
    vdot: float                   # typed at setup
    true_vdot: float              # what the body can do
    mhr: int
    true_mhr: int
    rhr: int
    lthr: int | None
    week_km: float
    days: int
    race_km: float
    race_in: int                  # days from the start
    goal_min: int
    language: str = "en"
    units: str = "metric"
    easy_speed: float = 1.0       # 1.07 = easy runs 7 % too fast
    skips: float = 0.05           # share of runs not done
    extra: float = 0.0            # 0.35 = often runs 35 % further than told, and on rest days
    treadmill: float = 0.0        # share of weekday runs
    bad_sleep: float = 0.0        # share of nights
    flu: tuple = ()               # (first day, first day well again)
    holiday: tuple = ()           # no watch, no runs, no coach


PEOPLE = [
    Person("Mai", "beginner, runs easy days too fast and skips many", 26, 27, 184, 192, 66, None, 12, 3, 10, 55, 75, easy_speed=1.07, skips=.25),
    Person("Tom", "typed a personal best from six years ago", 48, 41, 182, 180, 54, None, 35, 5, 21.0975, 62, 100),
    Person("Ana", "marathon, weekdays on a treadmill", 40, 40.5, 183, 184, 52, 168, 45, 5, 42.195, 69, 240, treadmill=.7),
    Person("Ken", "always does more than told; pain grows", 44, 44, 188, 188, 50, 172, 40, 5, 21.0975, 55, 100, easy_speed=1.05, skips=0, extra=.35),
    Person("Sara", "flu in week 3, holiday in weeks 5 and 6", 37, 37, 186, 185, 57, 168, 30, 4, 10, 62, 54, skips=.1, flu=(15, 19), holiday=(28, 38)),
    Person("Joe", "miles", 46, 46.5, 179, 181, 49, 165, 40, 5, 10, 41, 44, units="imperial", skips=.1, treadmill=.3),
    Person("Lee", "very fast, 110 km a week", 66, 66, 190, 190, 42, 174, 110, 6, 10, 48, 33, skips=.02),
    Person("Pim", "Thai output, night shifts", 33, 33, 190, 189, 60, 170, 25, 4, 21.0975, 62, 140, language="th", skips=.15, treadmill=.5, bad_sleep=.28),
]


def seconds(pace: str) -> int:
    m, s = pace.split(":")
    return int(m) * 60 + int(s)


def read_brief(text: str, imperial: bool) -> dict:
    """What a person takes from the brief: kind of day, distance, pace, heart-rate limit."""
    today = text.split("🎯")[-1].splitlines()
    label, work = (next((x for x in today if mark in x), "") for mark in ("📋", "⏱️"))
    unit = KM_PER_MILE if imperial else 1
    out = {"label": label.replace("📋", "").strip(), "work": work.replace("⏱️", "").strip(), "why": today[1].strip() if len(today) > 1 else ""}
    if "🏁" in label:
        return {**out, "kind": "race"}
    if re.search("REST|Mobility|Strength", label):
        return {**out, "kind": "rest"}
    reps = re.search(r"(\d+)×([\d.]+) ?(min|km|mi|m)\b @ ([TIRM]) (\d+:\d+)–(\d+:\d+)", work)
    if reps:
        pace = (seconds(reps[5]) + seconds(reps[6])) / 2 / unit
        km = {"min": float(reps[2]) * 60 / pace, "km": float(reps[2]), "mi": float(reps[2]) * KM_PER_MILE, "m": float(reps[2]) / 1000}[reps[3]]
        return {**out, "kind": reps[4], "reps": int(reps[1]), "rep_km": km, "pace": pace}
    km, limit = re.search(r"([\d.]+) ?(?:km|mi)\b", work), re.search(r"HR ?< ?(\d+)", work)
    if km:
        return {**out, "kind": "long" if "📏" in label else "easy", "km": float(km[1]) * unit, "limit": int(limit[1]) if limit else None,
                "strides": "Strides" in work}
    return {**out, "kind": "unclear"}


class Season:
    def __init__(self, p: Person, folder: Path):
        self.p, self.r = p, random.Random(p.name)
        self.diary, self.problems = [f"{p.name}: {p.story}"], []
        self.vdot, self.pain, self.km_on = p.true_vdot, 0.0, {}
        self.cloud = {"runs": [], "days": {}, "hrv_range": [46, 62]}
        self.race = START + timedelta(days=p.race_in)
        setup = dict(seed=1, mhr=p.mhr, rhr=p.rhr, vdot=p.vdot, lthr=p.lthr, week_km=p.week_km, days=p.days, strength=False,
                     race_km=p.race_km, race_in=10, easy_too_hard=False, skips=0, pain=0, sick=False, no_watch=True, products=True,
                     language=p.language, units=p.units)
        self.tools, self.env = simulate_runners.set_up(setup, folder)
        data, self.config = self.tools.parent, Path(self.env["HOME"]) / ".config" / "garmin-coach"
        (data / "running_activities_all.json").unlink()
        (data / "training_plan.json").unlink(missing_ok=True)
        (self.config / ".env").write_text("GARMIN_USERNAME=fake\nGARMIN_PASSWORD=fake\n", encoding="utf-8")
        races = json.loads((data / "races.json").read_text(encoding="utf-8"))
        races["races"]["my_marathon"].update(date=str(self.race), name="Goal race", goal_min=p.goal_min)
        (data / "races.json").write_text(json.dumps(races), encoding="utf-8")
        self.cloud_file = folder / "cloud.json"
        self.env.update(PYTHONPATH=str(HERE / "fake_garmin"), FAKE_CLOUD=str(self.cloud_file))

    # ---- the body
    def heart(self, pace: float) -> float:
        return self.p.true_mhr * min(1.0, .37 + .64 * oxygen_cost(60000 / pace) / self.vdot)

    def pace_at(self, hr: float) -> float:
        fast, slow = 150.0, 900.0
        for _ in range(40):
            mid = (fast + slow) / 2
            fast, slow = (mid, slow) if self.heart(mid) > hr else (fast, mid)
        return slow

    def lap(self, km: float, pace: float, kind: str = "ACTIVE", lag: int = 0) -> dict:
        return {"km": km, "sec": km * pace, "hr": round(min(self.p.true_mhr - 1, self.heart(pace) - lag)), "kind": kind}

    def night(self, day: date, sick: bool = False, bad: bool = False) -> None:
        week = sum(self.km_on.get(day - timedelta(days=i), 0) for i in range(1, 8))
        over, yesterday = max(0, week / self.p.week_km - 1), self.km_on.get(day - timedelta(days=1), 0) / self.p.week_km
        g, days = self.r.gauss, self.cloud["days"]
        days[str(day)] = {"rhr": round(self.p.rhr + g(0, 1.2) + 2 * over + 9 * sick + 3 * bad),
                          "bb": round(max(12, min(100, g(80, 7) - 25 * yesterday - 40 * sick - 30 * bad))),
                          "hrv": round(g(54, 3.2) - 4 * over - 5 * yesterday - 14 * sick - 6 * bad),
                          "sleep": round(max(20, min(99, g(80, 6) - 28 * bad - 15 * sick))), "sleep_h": 5 if bad else 7.2}
        last = [days[str(day - timedelta(days=i))]["hrv"] for i in range(7) if str(day - timedelta(days=i)) in days]
        days[str(day)]["hrv_week"] = round(sum(last) / len(last))

    def after_day(self, day: date) -> float:
        week, month = (sum(self.km_on.get(day - timedelta(days=i), 0) for i in range(n)) for n in (7, 28))
        load = week / max(month / 4, 1)
        if self.p.extra:
            self.pain = max(0, min(7, self.pain + (-.6 if not self.km_on.get(day) else 1.1 if load > 1.15 else -.1)))
        self.vdot += .012 if .85 < load < 1.35 else 0
        return load

    # ---- running
    def record(self, day: date, laps: list, treadmill: bool = False) -> None:
        km, sec = sum(x["km"] for x in laps), sum(x["sec"] for x in laps)
        self.km_on[day] = self.km_on.get(day, 0) + km
        self.belt_kmh = km / sec * 3600
        shown = self.r.uniform(.9, .96) if treadmill else 1       # a watch reads the belt too slow
        when = f"{day} 06:30:00"
        self.cloud["runs"].append({
            "activityId": 8_000_000_000 + len(self.cloud["runs"]), "activityName": "Run", "laps": [{**x, "km": x["km"] * shown} for x in laps],
            "activityType": {"typeKey": "treadmill_running" if treadmill else "running"}, "startTimeLocal": when, "startTimeGMT": when,
            "distance": km * shown * 1000, "duration": sec, "movingDuration": sec, "elapsedDuration": sec, "averageSpeed": km * shown * 1000 / sec,
            "averageHR": round(sum(x["hr"] * x["sec"] for x in laps) / sec), "maxHR": max(x["hr"] for x in laps) + 4,
            "averageRunningCadenceInStepsPerMinute": 170, "avgGroundContactTime": 252, "avgVerticalRatio": 8.4, "avgStrideLength": 100,
            "calories": km * 68, "aerobicTrainingEffect": 3, "anaerobicTrainingEffect": .4, "activityTrainingLoad": sec / 30})

    def easy(self, day: date, km: float, limit: int | None = None, strides: bool = False, treadmill: bool = False) -> None:
        pace = self.pace_at(min((limit or 999) - 5, self.p.true_mhr * .77)) / self.p.easy_speed
        laps = [self.lap(1, pace * self.r.uniform(.98, 1.02)) for _ in range(int(km))]
        laps += [self.lap(km % 1, pace)] if km % 1 > .15 else []
        for _ in range(6 if strides else 0):
            laps += [{**self.lap(.1, pace * .7), "hr": laps[0]["hr"] + 8}, {**self.lap(.12, pace * 1.3), "hr": laps[0]["hr"]}]
        self.record(day, laps, treadmill)

    def workout(self, day: date, told: dict, treadmill: bool) -> bool:
        """Runs the reps at the pace told, or as fast as the body allows. True = could not hold the pace."""
        jog = self.pace_at(self.p.true_mhr * .74)
        pace = max(told["pace"], self.pace_at(self.p.true_mhr * .985))
        laps = [self.lap(1, jog, "WARMUP") for _ in range(2)]
        for i in range(told["reps"]):
            laps += [self.lap(.25, jog * 1.25, "RECOVERY")] if i else []
            laps.append(self.lap(told["rep_km"], pace, lag=6 if told["kind"] in "IR" else 0))
        self.record(day, laps + [self.lap(1, jog, "COOLDOWN") for _ in range(2)], treadmill)
        return pace > told["pace"] + 2

    # ---- the coach
    def command(self, day: date, clock: str, *cmd: str) -> str:
        self.cloud_file.write_text(json.dumps(self.cloud), encoding="utf-8")
        r = subprocess.run([sys.executable, *cmd], cwd=self.tools, env={**self.env, "FAKE_NOW": f"{day} {clock}"}, capture_output=True,
                           text=True, encoding="utf-8", timeout=180, stdin=subprocess.DEVNULL)
        if r.returncode or "Traceback" in r.stdout + r.stderr:
            self.problem(day, f"{' '.join(cmd)} failed: {(r.stderr or r.stdout).strip()[-300:]}")
        for word in set(re.findall(r"\bNone\b|\bnan\b", r.stdout)):
            self.problem(day, f"{' '.join(cmd)} prints {word}")
        self.report_text = r.stderr            # coach.py post prints the full report here
        return r.stdout

    def problem(self, day: date, text: str) -> None:
        self.problems.append(f"{day}: {text}")
        self.diary.append(f"      ❗ {text}")

    def live(self) -> None:
        p, r = self.p, self.r
        week = {1: .25, 3: .2, 5: .18, 6: .37} if p.days >= 4 else {1: .28, 3: .28, 6: .44}
        for back in range(70, 0, -1):                      # ten weeks of running before the coach
            day = START - timedelta(days=back)
            if day.weekday() in week and r.random() > p.skips / 2:
                self.easy(day, max(2, p.week_km * week[day.weekday()] * r.uniform(.9, 1.1)))
        for back in range(60, 0, -1):
            self.night(START - timedelta(days=back))
        self.command(START, "05:50:00", "../fetch_incremental.py", "--lookback-days", "90")
        self.command(START, "05:51:00", "../fetch_wellness.py", "--days", "28")
        self.diary.append(self.command(START, "05:52:00", "../../scripts/make_plan.py", "--write"))
        warned = ran_after_race = None
        for i in range(p.race_in + DAYS_AFTER_RACE):
            day = START + timedelta(days=i)
            if p.holiday and p.holiday[0] <= i < p.holiday[1]:
                continue
            sick = bool(p.flu) and p.flu[0] <= i < p.flu[1]
            self.night(day, sick, r.random() < p.bad_sleep)
            (self.config / "last_sync").unlink(missing_ok=True)
            brief = self.command(day, "05:55:00", "coach.py", "brief")
            told = read_brief(brief, p.units == "imperial")
            if "🚩" in brief:
                warned = warned or day
            if day > self.race and told["kind"] != "rest":
                ran_after_race = True
            self.check_advice(day, i, told, sick)
            did = self.act(day, told, sick)
            w = self.cloud["days"][str(day)]
            self.diary.append(f"{day:%a %d %b} bb{w['bb']} hrv{w['hrv']} rhr{w['rhr']} pain{self.pain:.0f} | {told['label']} | {told['work'][:80]} "
                              f"=> {did}" + (f"   [{told['why']}]" if told["kind"] == "rest" else ""))
            load = self.after_day(day)
            if did in ("skipped", "rest"):
                if self.pain >= 1:
                    self.command(day, "20:00:00", "coach.py", "note", "--pain", f"{self.pain:.0f}")
            else:
                self.report(day, told, did)
            if day.weekday() == 6:
                for route in (["week", "--week", "next"], ["risk"], ["load"], ["race"], ["form"]):
                    self.command(day, "20:10:00", "coach.py", *route)
                self.diary.append(f"      == {sum(self.km_on.get(day - timedelta(days=j), 0) for j in range(7)):.0f} km this week, "
                                  f"ACWR {load:.2f}, true VDOT {self.vdot:.1f}")
        gap = p.vdot - p.true_vdot
        if not ran_after_race:
            self.problem(self.race, "never told to run again after the race")
        if gap >= 4 and not (warned and warned < START + timedelta(days=30)):
            self.problem(self.race, "VDOT is far too high and nobody said so within a month")
        if gap < 2 and warned:
            self.problem(warned, "told that VDOT is too high, but it is right")

    def check_advice(self, day: date, i: int, told: dict, sick: bool) -> None:
        p, hard = self.p, told["kind"] in ("long", "T", "I", "R", "M")
        if told["kind"] == "unclear":
            self.problem(day, f"cannot tell what to do today: {told}")
        if (day == self.race) != (told["kind"] == "race"):
            self.problem(day, f"race day mixed up: {told['label']}")
        if sick and told["kind"] != "rest" and i > p.flu[0]:
            self.problem(day, f"told to run with flu: {told['label']}")
        if hard and self.pain >= 1:
            self.problem(day, f"hard day with pain {self.pain:.0f}/10")
        if hard and p.holiday and p.holiday[1] <= i < p.holiday[1] + 7:
            self.problem(day, "hard day in the first week after a holiday")
        if hard and 0 < (day - self.race).days <= p.race_km / 3:
            self.problem(day, "hard day while recovering from the race")

    def act(self, day: date, told: dict, sick: bool) -> str:
        p, r, kind = self.p, self.r, told["kind"]
        if kind == "race":
            self.finish_min = predict_race_time(self.vdot, p.race_km * 1000) * (1.06 if p.race_km > 30 else 1.015)
            pace = self.finish_min * 60 / p.race_km
            self.record(day, [self.lap(1, pace * r.uniform(.98, 1.02)) for _ in range(int(p.race_km))] + ([self.lap(p.race_km % 1, pace)] if p.race_km % 1 else []))
            return f"race {self.finish_min:.0f} min"
        if kind == "rest":
            if p.extra and self.pain < 4 and r.random() < .3:
                self.easy(day, 6)
                return "ran 6 km anyway"
            return "rest"
        if sick or r.random() < p.skips or kind == "unclear":
            return "skipped"
        treadmill = day.weekday() < 5 and r.random() < p.treadmill
        if kind in ("easy", "long"):
            km = round(told["km"] * (1 + p.extra * (r.random() < .6)), 1)
            self.easy(day, km, told["limit"], told["strides"], treadmill)
            return f"easy {km:g} km" + " on the treadmill" * treadmill
        failed = self.workout(day, told, treadmill)
        return f"{kind} done" + " on the treadmill" * treadmill + ", could not hold the pace" * failed

    def report(self, day: date, told: dict, did: str) -> None:
        cmd = ["coach.py", "post"]
        if "treadmill" in did:
            cmd += ["--belt", f"{self.belt_kmh / KM_PER_MILE:.1f}mph" if self.p.units == "imperial" else f"{self.belt_kmh:.1f}"]
        if self.pain >= 1 or self.r.random() < .2:
            cmd += ["--pain", f"{self.pain:.0f}"]
        text = self.command(day, "09:40:00", *cmd)
        called, grade = re.search(r"📌 [^:]*: ?(.*)", text), re.search(r"Grade\s*: (.*)", text + self.report_text)
        called, grade = called[1] if called else "?", grade[1] if grade else ""
        self.diary.append(f"      post: {called} | {grade}")
        if (did.startswith("easy") or "anyway" in did) and "quality" in called:
            self.problem(day, f"easy run done as told, but called {called}")
        if not grade:
            self.problem(day, "the report has no grade")
        if told["kind"] in ("T", "I", "R") and "quality" not in called:
            self.problem(day, f"{told['kind']} session done as told, but called {called}")
        if told["kind"] == "T" and "could not hold" in did and self.p.vdot - self.p.true_vdot >= 4 and "🏆" in grade:
            self.problem(day, "top grade for a session that missed its pace by far")
        if told["kind"] == "race":
            m = self.finish_min
            self.diary.append(self.command(day, "12:00:00", "post_race_updater.py", RACE_ARG[self.p.race_km],
                                           f"{int(m // 60)}:{int(m % 60):02d}:{int(m * 60 % 60):02d}", "--temp", "14c", "--apply"))


def simulate(p: Person) -> Season:
    folder = Path(tempfile.mkdtemp(prefix="p179-season-"))
    try:
        s = Season(p, folder)
        s.live()
        return s
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def main() -> int:
    a = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    a.add_argument("--who", nargs="+", choices=[p.name.lower() for p in PEOPLE])
    a.add_argument("--diary", type=Path, help="folder for one text file per person")
    args = a.parse_args()
    people = [p for p in PEOPLE if not args.who or p.name.lower() in args.who]
    with ThreadPoolExecutor(max(2, min(8, os.cpu_count() or 2))) as pool:
        seasons = list(pool.map(simulate, people))
    for s in seasons:
        print(f"{'❌' if s.problems else '✅'} {s.p.name}: {s.p.story}")
        for text in s.problems[:12]:
            print(f"      {text}")
        if args.diary:
            args.diary.mkdir(parents=True, exist_ok=True)
            (args.diary / f"{s.p.name.lower()}.txt").write_text("\n".join(s.diary), encoding="utf-8")
    bad = sum(len(s.problems) for s in seasons)
    print(f"\n{len(seasons)} people, {bad} problems")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
