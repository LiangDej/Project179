#!/usr/bin/env python3
"""
race_scoreboard.py — one page: is the race goal still alive?

    python3 race_scoreboard.py [--race KEY] [--json]

Goal tiers, what each demands, checkpoints with a pass/fail, and plan vs actual.
Everything comes from data: races.json (goal_tiers, checkpoints), athlete.json,
training_plan.json and the synced runs. Checkpoint format in races.json:
    "checkpoints": [{"date": "YYYY-MM-DD", "what": "...", "metric": "vdot|long_km|week_km", "target": N}]
"""
from __future__ import annotations

import argparse
import json
from datetime import date, timedelta
from i18n import tr

from coach_gate import pain_now, week_state
from coach_rules import RULES
from fitness_check import message as fitness_message, verdict
from config import ATHLETE, TRAINING_PHASES, VDOT_PACES
from jd_rules import LONG_MAX_MIN, long_run_cap
from race_predictor import fm_goal_requirements, fmt_time
from race_registry import active_race_key, get_race, race_choices
from training_planner import get_current_phase, week_plan
from vdot_math import compute_vdot, predict_race_time
from volume_history import run_km_by_week, runs_between

FULL_KM = 42.0      # personal endurance factor applies from the marathon up


def goal_rows(race: dict, days_left: int = 0) -> list[dict]:
    """Per goal tier: time, VDOT needed, predicted time now, met or not."""
    vdot, km = ATHLETE["vdot"], race["dist_km"]
    factor = (ATHLETE.get("fm_endurance_factor") or 1.0) if km >= FULL_KM else 1.0
    now = predict_race_time(vdot, km * 1000) * factor
    out = []
    for key, goal in (race.get("goal_tiers") or {"A": race.get("goal_min")}).items():
        if not goal:
            continue
        row = {"tier": key, "goal_min": goal, "goal": fmt_time(goal), "now": fmt_time(now), "met": now <= goal}
        if km >= FULL_KM:
            req = fm_goal_requirements(goal, vdot, factor)
            row.update(vdot_needed=req["vdot_needed"], factor_now=factor,
                       factor_needed=req["factor_needed_at_current_vdot"])
        else:
            row["vdot_needed"] = round(compute_vdot(km * 1000, goal), 1)
        row["gap"] = round(row["vdot_needed"] - vdot, 1)
        row["far"] = not row["met"] and row["gap"] > 1 + days_left / RULES["scoreboard"]["days_per_vdot"]
        out.append(row)
    return out


def measure(metric: str, day: date, today: date) -> float | None:
    """Best value reached so far inside the window that ends at the checkpoint."""
    if metric == "vdot":
        return ATHLETE["vdot"]
    first, last = day - timedelta(days=RULES["scoreboard"]["window_days"]), min(day, today)
    if first > today:
        return None                      # window not open yet: no number beats a misleading 0
    if metric == "long_km":
        return round(max((km for _, km in runs_between(first, last)), default=0.0), 1)
    if metric == "week_km":
        return round(max((km for monday, km in run_km_by_week().items() if first <= monday <= last), default=0.0), 1)
    raise ValueError(f"unknown checkpoint metric: {metric}")


def checkpoint_rows(race: dict, today: date) -> list[dict]:
    out = []
    for c in sorted(race.get("checkpoints") or [], key=lambda c: c["date"]):
        day = date.fromisoformat(c["date"])
        now = measure(c["metric"], day, today)
        status = "pass" if now is not None and now >= c["target"] else "missed" if day < today else "open"
        out.append({**c, "now": now, "days": (day - today).days, "status": status})
    return out


def plan_vs_actual(today: date, weeks: int = 4) -> list[dict]:
    monday, ran = today - timedelta(days=today.weekday()), run_km_by_week()
    days = [monday - timedelta(weeks=i) for i in range(weeks, 0, -1)]
    days = [d for d in days if (get_current_phase(d) or {}).get("weekly_km")]      # before the plan began there is nothing to compare
    return [{"week": d.isoformat(), "plan": week_plan(d)["km_target"], "actual": round(ran.get(d, 0.0), 1)} for d in days]


def endurance_facts(today: date, km: float, days_left: int) -> dict | None:
    """What a VDOT time takes for granted from 10 km up: long runs."""
    if km < RULES["scoreboard"]["endurance_from_km"]:
        return None
    days = RULES["scoreboard"]["window_days"]
    runs = runs_between(today - timedelta(days=days), today)
    longest = max((d for _, d in runs), default=0.0)
    # Nobody is asked for more than the time cap: at 8:30/km, 25 km would be 3.5 hours.
    minutes = max([LONG_MAX_MIN, *(p.get("long_max_min") or 0 for p in TRAINING_PHASES)])
    need = min(km * RULES["scoreboard"]["long_run_share"], int(long_run_cap(None, VDOT_PACES["E"], max_min=minutes)[0]))
    return {"days": days, "longest_km": round(longest, 1), "week_km": round(sum(d for _, d in runs) / days * 7, 1),
            "need_km": round(need, 1), "short": longest < need, "info": km >= RULES["scoreboard"]["endurance_info_from_km"], "urgent": longest < need and days_left <= days}


def build(key: str, today: date | None = None) -> dict:
    today, race = today or date.today(), get_race(key)
    return {"race": race["name"], "date": race["date"],
            "days_left": (date.fromisoformat(race["date"]) - today).days, "vdot": ATHLETE["vdot"],
            "endurance": endurance_facts(today, race["dist_km"], (date.fromisoformat(race["date"]) - today).days),
            "fitness": verdict(today),
            "goals": goal_rows(race, (date.fromisoformat(race["date"]) - today).days), "checkpoints": checkpoint_rows(race, today),
            "weeks": plan_vs_actual(today), "load": week_state(today), "pain": pain_now(today)}


def show(b: dict) -> None:
    mark = {"pass": tr("✅ passed",
                       "✅ ผ่าน"), "missed": tr("❌ missed", "❌ ไม่ผ่าน"), "open": tr("⏳ not yet", "⏳ ยังไม่ถึง")}
    when = (tr(f"{b['days_left']} days left", f"อีก {b['days_left']} วัน") if b["days_left"] >= 0 else
            tr(f"{-b['days_left']} days ago — add your next race to races.json",
               f"ผ่านไปแล้ว {-b['days_left']} วัน — ใส่งานถัดไปใน races.json"))
    print(f"\n🏁 {b['race']} — {b['date']} ({when}) | VDOT {b['vdot']}")
    print(tr("\n🎯 Goals", "\n🎯 เป้า"))
    risky = (b["endurance"] or {}).get("urgent") or b["fitness"]
    for g in b["goals"]:
        icon = "⏳" if not g["met"] else "⚠️" if risky else "✅"      # fast enough, but the long runs are missing
        extra = (tr(f" or endurance factor ≤ {g['factor_needed']} (now {g['factor_now']})",
                    f" หรือ endurance factor ≤ {g['factor_needed']} (ตอนนี้ {g['factor_now']})")
                 if (g.get("factor_needed") or 0) >= 1 and not g["met"] else "")
        print(tr(f"   {g['tier']}  {g['goal']:<8} predicted now {g['now']}  {icon}  needs VDOT {g['vdot_needed']}{extra}",
                 f"   {g['tier']}  {g['goal']:<8} คาดตอนนี้ {g['now']}  {icon}  ต้องการ VDOT {g['vdot_needed']}{extra}"))
        if g["far"]:
            print(tr(f"      🚩 Out of reach for this race: {g['gap']:g} VDOT points away, and about one point every 4-6 weeks is normal. "
                     f"Aim for {g['now']} now and keep {g['goal']} as a long-term goal",
                     f"      🚩 งานนี้ยังไปไม่ถึง: ห่าง {g['gap']:g} แต้ม VDOT ปกติขึ้นราว 1 แต้มทุก 4-6 สัปดาห์ "
                     f"งานนี้ตั้งไว้ที่ {g['now']} แล้วเก็บ {g['goal']} เป็นเป้าระยะยาว"))
    if b["fitness"]:
        print(f"   {fitness_message(b['fitness'])}")
    e = b["endurance"]
    if e and (e["urgent"] or e["info"]):
        print(tr(f"   ℹ️  The time comes from VDOT and assumes the long runs are done. Last {e['days']} days: "
                 f"longest {e['longest_km']:g} km, average {e['week_km']:g} km/week",
                 f"   ℹ️  เวลานี้มาจาก VDOT และถือว่าซ้อมยาวครบแล้ว {e['days']} วันล่าสุด: "
                 f"ยาวสุด {e['longest_km']:g} km, เฉลี่ย {e['week_km']:g} km/สัปดาห์"))
        if e["urgent"]:
            print(tr(f"   ⚠️  Longest run is under {e['need_km']:g} km: expect to finish slower than this",
                     f"   ⚠️  ระยะยาวสุดไม่ถึง {e['need_km']:g} km: วันจริงมีแนวโน้มช้ากว่านี้"))
    print("\n🚦 Checkpoints")
    for c in b["checkpoints"]:
        print(tr(f"   {c['date']}  {c['what']:<34} target {c['target']:g}  now {'—' if c['now'] is None else format(c['now'], 'g')}  {mark[c['status']]}",
                 f"   {c['date']}  {c['what']:<34} เป้า {c['target']:g}  ตอนนี้ {'—' if c['now'] is None else format(c['now'], 'g')}  {mark[c['status']]}"))
    if not b["checkpoints"]:
        print(tr("   (none in races.json yet)", "   (ยังไม่มีใน races.json)"))
    if b["weeks"]:
        print(tr("\n📊 Plan vs actual (km)", "\n📊 แผน vs จริง (km)"))
    for w in b["weeks"]:
        print(f"   {w['week']}  {w['plan']:>3} → {w['actual']:g}")
    load = b["load"]
    print(tr(f"\n🛡️  This week {load['done_km']} km | ACWR {load['acwr'] or '—'} (cap {RULES['load']['acwr_max']}) | pain: {b['pain']['level']} ({b['pain']['why']})",
             f"\n🛡️  สัปดาห์นี้ {load['done_km']} km | ACWR {load['acwr'] or '—'} (เพดาน {RULES['load']['acwr_max']}) | "
          f"เจ็บ: {b['pain']['level']} ({b['pain']['why']})"))


def main():
    p = argparse.ArgumentParser(description="Race goal scoreboard")
    p.add_argument("--race", choices=race_choices(), default=active_race_key())
    p.add_argument("--json", action="store_true")
    a = p.parse_args()
    b = build(a.race)
    print(json.dumps(b, ensure_ascii=False, indent=2)) if a.json else show(b)


if __name__ == "__main__":
    main()
