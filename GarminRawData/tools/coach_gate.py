"""
coach_gate.py — the state every decision is made from.

    pain + weekly km cap  →  readiness.readiness_assess (strictest rule wins)
                          →  session_prescriber (the day)  →  brief / week / watch

This module only answers two questions, once, for every tool:
  pain_now()   how bad is the injury today (notes + athlete.json)
  week_state() how many km this week may still take (ACWR cap)
It never prescribes; readiness.py decides, the prescriber writes the workout.
"""
from __future__ import annotations

import sys
from datetime import date, timedelta
from pathlib import Path
from i18n import tr

TOOLS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS_DIR))
sys.path.insert(0, str(TOOLS_DIR.parent.parent / "skills" / "garmin_coach_mcp"))

from config import ATHLETE  # noqa: E402
from coach_rules import RULES  # noqa: E402
from run_notes import load_notes  # noqa: E402

PAIN_ORDER = ("none", "mild", "moderate", "stop")


def level_of(score: float) -> str:
    return next(r["level"] for r in RULES["pain"]["levels"] if score >= r["min"])


def worst(*levels: str) -> str:
    return max(levels, key=PAIN_ORDER.index)


def pain_now(today: date | None = None, notes: dict | None = None, status: str | None = None) -> dict:
    """{"level", "score", "date", "why"} — strictest of athlete.json and recent scores.

    clear_zero_days scored days in a row at 0 clear the state by themselves, so
    nobody has to remember to reset pain_status. One good day does not."""
    today = today or date.today()
    status = status or ATHLETE.get("pain_status", "none")
    rule = RULES["pain"]
    since = (today - timedelta(days=rule["valid_days"])).isoformat()
    notes = load_notes() if notes is None else notes
    scored = sorted((d, n["knee"]) for d, n in notes.items()
                    if n.get("knee") is not None and since < d <= today.isoformat())
    if not scored:
        return {"level": status, "score": None, "date": None, "why": "athlete.json"}
    day, score = scored[-1]
    out = {"score": score, "date": day}
    zeros = [s for _, s in scored[-rule["clear_zero_days"]:]]
    if len(zeros) == rule["clear_zero_days"] and not any(zeros):
        return {**out, "level": "none", "why": tr(f"0/10 for {len(zeros)} recorded days in a row",
                                                  f"0/10 ติดกัน {len(zeros)} วันที่บันทึก")}
    recent = "mild" if any(level_of(s) != "none" for _, s in scored) else "none"
    return {**out, "level": worst(status, level_of(score), recent), "why": tr(f"{score:g}/10 on {day}",
                                                                              f"{score:g}/10 เมื่อ {day}")}


def week_state(today: date | None = None) -> dict:
    """This week's run km against the ACWR cap. room_km excludes today's own
    runs from "done", so asking again after the run does not change the answer."""
    from volume_history import run_km_by_week, chronic_km, week_cap_km, runs_between
    today = today or date.today()
    monday = today - timedelta(days=today.weekday())
    weeks = run_km_by_week()
    done = round(weeks.get(monday, 0.0), 1)
    ran_today = sum(km for _, km in runs_between(today, today))
    chronic, cap = chronic_km(monday, weeks), week_cap_km(monday, weeks)
    limit = RULES["load"]
    acwr = round(done / chronic, 2) if chronic >= limit["min_chronic_km"] else None
    level = ("danger" if acwr and acwr > limit["acwr_danger"] else
             "high" if acwr and acwr > limit["acwr_max"] else "ok")
    return {"done_km": done, "chronic_km": round(chronic, 1), "cap_km": cap, "acwr": acwr, "level": level,
            "room_km": None if cap is None else round(max(0.0, cap - done + ran_today), 1)}
