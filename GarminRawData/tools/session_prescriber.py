#!/usr/bin/env python3
"""
session_prescriber.py — Weekly Training Plan Generator

สร้างแผนซ้อมทั้งสัปดาห์ทีเดียว (จันทร์–อาทิตย์) โดยรวม:
  - Training Phase ปัจจุบัน (จาก config.py)
  - BB + HRV วันนี้ (จาก health cache)
  - Taper status (ถ้าใกล้แข่ง)
  - Hard constraints (ห้ามศุกร์, ห้าม quality ติดกัน)
  - Pain level (optional)

Output: 7-day plan แบบ structured — ใช้ LLM ครั้งเดียว ลด token usage

Usage:
    python3 session_prescriber.py                    # สร้างแผนสัปดาห์หน้า (จันทร์ถัดไป)
    python3 session_prescriber.py --week current     # สัปดาห์ปัจจุบัน
    python3 session_prescriber.py --bb 70 --hrv balanced
    python3 session_prescriber.py --pain mild
    python3 session_prescriber.py --json             # output JSON สำหรับ LLM
"""

from __future__ import annotations

import sys
import json
import argparse
from datetime import date, timedelta
from pathlib import Path
from i18n import tr

BASE_DIR  = Path(__file__).parent.parent
TOOLS_DIR = Path(__file__).parent
COACH_MCP = BASE_DIR.parent / "skills" / "garmin_coach_mcp"

sys.path.insert(0, str(TOOLS_DIR))
sys.path.insert(0, str(COACH_MCP))

from config import (ATHLETE, VDOT_PACES, HR_ZONE_BOUNDS,  # noqa: E402
                    DAY_NUTRITION, QUALITY_FLOORS, render_prescription)
from jd_rules import render_quality, render_long, long_m_finish, fmt_pace  # noqa: E402
from readiness import (TAPER_PROFILES, taper_profile,  # noqa: E402,F401
                       active_races, active_taper, readiness_assess, post_race_recovery)
from training_planner import taper_long_km, week_plan, WU_CD_KM  # noqa: E402
from coach_gate import PAIN_ORDER, break_state, pain_now, week_state  # noqa: E402

# Races: races.json via race_registry — no fallback race (v1.8: the old
# fallback pointed at Bangsaen42 15 Nov 2026 and would taper a dead race).
RACE_DATES = active_races()
ALL_RACES = active_races(active_only=False)   # incl. finished ones (post-race recovery)

WEEKDAY_TH = [tr("Monday",
                 "จันทร์"), tr("Tuesday", "อังคาร"), tr("Wednesday", "พุธ"), tr("Thursday", "พฤหัสบดี"), tr("Friday",
                                                        "ศุกร์"), tr("Saturday", "เสาร์"), tr("Sunday", "อาทิตย์")]
DEFAULT_STRIDES = 6
MIN_EASY_KM = 3
# Pre-race guard (v1.8.7): the weekly template puts the long run on Sunday, so a
# race on a Monday (Dongtan 1 Mar 27) got "long 8 km" the day before the race.
# T-1 → shakeout only; a long run within LONG_MIN_DAYS_BEFORE_RACE → plain easy.
PRE_RACE_SHAKEOUT_DAYS = 1
LONG_MIN_DAYS_BEFORE_RACE = 3
SHAKEOUT_KM = 3
SHAKEOUT_STRIDES = 4
_ROUTINES = {"strength": ATHLETE.get("strength_routine") or tr("Strength as programmed", "Strength ตามโปรแกรม"),
             "mobility": ATHLETE.get("mobility_routine") or "Mobility + Stretching"}


def _active_taper(on_date: date):
    """(name, days, profile) of the race whose tier window covers on_date."""
    return active_taper(on_date, RACE_DATES)


# Where to run — athlete.json → training_venue (Nat 19 Nov 26: easy + E-only
# long on the treadmill to hold HR ≤ E ceiling; quality + long with M outdoor).
VENUE = {k: v for k, v in (ATHLETE.get("training_venue") or {}).items() if not k.startswith("_")}
VENUE_ICON = {"treadmill": tr("🏠 treadmill |", "🏠 ลู่ |"), "outdoor": "🌳 outdoor |"}


def _venue(s: dict) -> str | None:
    if s.get("decision") == "REST" or s.get("type") in ("rest", "strength", "race"):
        return None
    sp_ = s.get("spec") or {}
    t = sp_.get("type")
    if t == "long":
        key = "long_with_m" if sp_.get("m_finish_km") else "long_e_only"
    elif t in ("easy", "E+strides"):
        key = "easy"
    elif t:
        key = "quality"
    else:
        return None
    return VENUE.get(key)


def _get_health_from_cache() -> dict:
    try:
        from garmin_client import _load_health_cache
        cached = _load_health_cache(date.today().strftime("%Y-%m-%d"))
        if cached:
            return cached
    except Exception:
        pass
    return {}


def _done_by_day(first: date, last: date) -> dict:
    """{date: ["10.1 km · HR 150", …]} from synced runs + cross-training."""
    from activity_loader import load_load_activities, _type, RUN_TYPES
    out: dict = {}
    for a in sorted(load_load_activities(allow_live=False), key=lambda a: a.get("startTimeLocal", "")):
        d = (a.get("startTimeLocal") or "")[:10]
        if first.isoformat() <= d <= last.isoformat():
            what = (tr(f"ran {(a.get('distance') or 0) / 1000:.1f} km",
                       f"วิ่ง {(a.get('distance') or 0) / 1000:.1f} km") if _type(a) in RUN_TYPES
                    else tr(f"{_type(a)} {(a.get('duration') or 0) / 60:.0f} min",
                            f"{_type(a)} {(a.get('duration') or 0) / 60:.0f} นาที"))
            hr = f" · HR {a['averageHR']:.0f}" if a.get("averageHR") else ""
            out.setdefault(d, []).append(what + hr)
    return out


def _easy_text(km: float, e_ceil: int) -> str:
    e = VDOT_PACES["E"]
    return f"Easy {km:g}km | Pace {fmt_pace(e[0])}–{fmt_pace(e[1])}/km | HR < {e_ceil}"


def prescribe_day(target_date: date, wi: dict | None = None, bb=None, hrv: str = "unknown",
                  pain: str = "none", rhr=None, rhr_baseline=None, live: bool = False,
                  room_km: float | None = None) -> dict:
    """The ONE day prescription (weekly plan AND daily brief use it).

    wi    : week_plan() of the week (phase, volume, JD-capped long/quality).
    room_km : km left under the weekly ACWR cap (coach_gate.week_state), today only.
    live  : True only for TODAY — today's BB/HRV/RHR then vote; future days
            are planned from pain + taper rules alone.
    """
    monday = target_date - timedelta(days=target_date.weekday())
    wi = wi or week_plan(monday)
    wd = target_date.weekday()
    day_type = wi["structure"][wd]
    e_ceil = HR_ZONE_BOUNDS["Z1_E"][1]
    base = {"date": target_date.isoformat(), "weekday": WEEKDAY_TH[wd], "type": day_type}

    race_today = next((r for r in RACE_DATES if r["date"] == target_date), None)
    if race_today:
        return {**base, "type": "race", "decision": "RACE", "reason": "",
                "label": f"🏁 RACE DAY — {race_today['name']}",
                "workout": tr("Start by the race plan — no training", "ออกตาม race plan — ไม่มีซ้อม"),
                "note": tr("Warm-up 10 min + 2–3 strides before the gun",
                           "Warm-up 10 นาที + strides 2–3 ครั้ง ก่อน gun"),
                "nutrition": DAY_NUTRITION["race"], "others": [], "venue": None}

    t_name, t_days, tp = _active_taper(target_date)
    in_taper = t_days is not None
    no_q = in_taper and t_days <= tp["no_quality"]
    presc = wi["prescription"]
    day_km = {"long": wi["long_km"]}.get(day_type, wi["easy_km"])
    if day_type in ("quality1", "quality2"):
        q = presc.get(day_type) or {}
        day_km = (q.get("quality_km") or 0) + WU_CD_KM if q.get("quality_km") else (q.get("spec") or {}).get("km", day_km)
    recovering = post_race_recovery(target_date, ALL_RACES)
    back = break_state(target_date)
    ra = readiness_assess(bb, hrv, day_type, pain, t_days, rhr, rhr_baseline,
                          day_km=day_km, room_km=room_km,
                          no_quality=no_q, planning=not live,
                          recovery=recovering, back=back)
    s = {**base, "decision": ra["decision"], "reason": ra["reason"], "others": ra["others"]}
    weekly = wi["km_target"]
    cut = 0.0
    # Taper cut only when the race window sits inside a TRAINING phase; a
    # taper phase's weekly_km in training_plan.json is already the cut volume.
    if in_taper and wi["phase"] != "taper":
        cut = float((tp["vol_race"] if t_days <= tp["race_week"] else tp["vol_early"]).rstrip("%")) / 100
    easy_km = max(MIN_EASY_KM, round(wi["easy_km"] * (1 - cut)))

    if ra["decision"] == "REST":
        s.update(label="🛌 REST" if day_type == "rest" else "🔴 REST (readiness)",
                 workout=tr("Rest 100% — no training at all",
                            "พักผ่อน 100% ห้ามซ้อมเด็ดขาด"), nutrition=DAY_NUTRITION["rest"])
        if wd in (wi.get("dropped_days") or []):
            s["note"] = tr(f"Rest to keep the week at its {weekly:g} km target (light elliptical is fine if you want to move)",
                           f"พักเพื่อคุมระยะรวมให้อยู่ที่เป้า {weekly:g} km (elliptical เบาๆ ได้ถ้าอยากขยับ)")
    elif day_type == "strength":
        if ra["decision"] == "MODIFY":
            s.update(label="🟡 Mobility only", workout=_ROUTINES["mobility"])
        else:
            s.update(label="🏋️ Strength & Conditioning", workout=_ROUTINES["strength"],
                     note=(tr(f"Focus on form to prevent injury (pain_status: {pain}) — not heavy weights",
                              f"เน้น Form ป้องกันบาดเจ็บ (pain_status: {pain}) — ไม่ใช่ Heavy Weight")
                           if pain != "none" else tr("Focus on correct form — not heavy weights",
                                                     "เน้น Form ที่ถูกต้อง — ไม่ใช่ Heavy Weight")))
        s["nutrition"] = DAY_NUTRITION["strength"]
    elif ra["decision"] == "MODIFY":
        # A downgrade never makes the day longer than planned (v2.4: a 3 km long run became "easy 8 km").
        hi = min(ra["cap_km"] or easy_km, easy_km if day_type != "long" else min(max(easy_km, 8), wi["long_km"]))
        km = max(MIN_EASY_KM, hi)
        src = {"quality1": "Quality", "quality2": "Quality", "long": "Long Run"}.get(day_type)
        s.update(label=tr(f"🟡 Easy Run instead of {src}", f"🟡 Easy Run แทน {src}") if src else tr("🟡 Short Easy Run", "🟡 Easy Run แบบสั้น"), workout=_easy_text(km, e_ceil),
                 spec={"type": "easy", "km": km}, downgraded=True, nutrition=DAY_NUTRITION["easy"])
    elif day_type in ("quality1", "quality2"):
        spec = (presc.get(day_type) or {}).get("spec")
        if in_taper:
            # Taper keeps intensity (Bosquet 2007): Q1 = short maintenance T, Q2 = easy.
            tps = render_prescription("taper", weekly_km=weekly)
            spec = (tps.get("quality1") or {}).get("spec") if day_type == "quality1" else {"type": "easy", "km": easy_km}
        if not spec:
            spec = {"type": "easy", "km": easy_km}
        r = render_quality(spec, weekly, VDOT_PACES, HR_ZONE_BOUNDS, QUALITY_FLOORS)
        final = r["spec"]   # reps already cut to the JD cap (combo parts too)
        s.update(label=("🔥 Quality — " + r["type"]) if r["type"] not in ("easy",) else "🟢 Easy Run",
                 workout=r["workout"], note=r.get("note", ""), spec=final,
                 jd_notes=r["capped"], quality_km=r["quality_km"],
                 nutrition=DAY_NUTRITION[day_type if r["type"] != "easy" else "easy"])
    elif day_type == "easy":
        s.update(label="🟢 Easy Run", workout=_easy_text(easy_km, e_ceil),
                 spec={"type": "easy", "km": easy_km}, nutrition=DAY_NUTRITION["easy"])
    elif day_type == "easy+strides" and pain != "none":
        s.update(label=tr("🟢 Easy Run (no strides until pain is 0)",
                          "🟢 Easy Run (งด strides จนคะแนนเจ็บ 0)"), workout=_easy_text(easy_km, e_ceil),
                 spec={"type": "easy", "km": easy_km}, nutrition=DAY_NUTRITION["easy"])
    elif day_type == "easy+strides" and (recovering or back):
        s.update(label=tr("🟢 Easy Run (no strides while you recover from the race)",
                          "🟢 Easy Run (งด strides ช่วงฟื้นหลังแข่ง)") if recovering else
                 tr("🟢 Easy Run (no strides in the first days back)", "🟢 Easy Run (งด strides ช่วงแรกที่กลับมาวิ่ง)"), workout=_easy_text(easy_km, e_ceil),
                 spec={"type": "easy", "km": easy_km}, nutrition=DAY_NUTRITION["easy"])
    elif day_type == "easy+strides":
        r = render_quality({"type": "E+strides", "km": easy_km, "strides": DEFAULT_STRIDES},
                           weekly, VDOT_PACES, HR_ZONE_BOUNDS, QUALITY_FLOORS)
        s.update(label="🟢 Easy + Strides", workout=r["workout"],
                 note=tr("Strides: build up over 15 s, then ease off — not a sprint",
                         "Strides: ค่อยๆ เร่ง 15วิ แล้วผ่อน — ไม่ใช่ sprint"),
                 spec={"type": "E+strides", "km": easy_km, "strides": DEFAULT_STRIDES},
                 nutrition=DAY_NUTRITION["easy+strides"])
    elif day_type == "long":
        km = wi["long_km"]
        if in_taper:
            km = min(km, taper_long_km(tp, weekly))
        lspec = presc.get("long_spec") or {}
        s.update(label="📏 Long Run",
                 workout=render_long(lspec, km, VDOT_PACES, HR_ZONE_BOUNDS, weekly_km=weekly),
                 spec={"type": "long", "km": km, "m_finish_km": long_m_finish(lspec, km, weekly)},
                 jd_notes=[wi["long_capped"]] if wi.get("long_capped") and not in_taper else [],
                 nutrition=DAY_NUTRITION["long"])

    days_to_race = min(((r["date"] - target_date).days for r in RACE_DATES
                        if r["date"] > target_date), default=None)
    if (days_to_race is not None and s["decision"] != "REST"
            and day_type not in ("rest", "strength")):
        if days_to_race <= PRE_RACE_SHAKEOUT_DAYS:
            r = render_quality({"type": "E+strides", "km": SHAKEOUT_KM, "strides": SHAKEOUT_STRIDES},
                               weekly, VDOT_PACES, HR_ZONE_BOUNDS, QUALITY_FLOORS)
            s.update(label=tr("🟢 Pre-race shakeout", "🟢 Shakeout ก่อนแข่ง"), workout=r["workout"],
                     note=tr("Day before the race: a short light run, or rest/travel — no long/quality",
                             "วันก่อนแข่ง: วิ่งเบาสั้นๆ หรือพัก/เดินทางได้เลย — ไม่มี long/quality"),
                     spec={"type": "E+strides", "km": SHAKEOUT_KM, "strides": SHAKEOUT_STRIDES},
                     nutrition=DAY_NUTRITION["easy+strides"], pre_race=True)
        elif day_type == "long" and days_to_race <= LONG_MIN_DAYS_BEFORE_RACE:
            s.update(label=tr("🟢 Easy Run (instead of Long — race is close)",
                              "🟢 Easy Run (แทน Long — ใกล้วันแข่ง)"), workout=_easy_text(easy_km, e_ceil),
                     spec={"type": "easy", "km": easy_km}, jd_notes=[],
                     nutrition=DAY_NUTRITION["easy"], pre_race=True)

    # REST (planned or readiness) never carries a runnable spec — the watch
    # pusher must not build a workout for it (v1.8.1: REST on a quality day
    # kept type "quality1" and the pusher uploaded T 3×10min).
    if s["decision"] == "REST":
        s["spec"] = None
    if wi.get("plan_over") and s["decision"] != "REST" and not s.get("note"):
        s["note"] = tr("Your race is done and the plan has ended: easy running keeps you fit. Put your next race in races.json, then run scripts/make_plan.py --write",
                       "แข่งจบและแผนหมดแล้ว: วิ่ง easy รักษาความฟิต ใส่งานถัดไปใน races.json แล้วรัน scripts/make_plan.py --write")
    s["venue"] = _venue(s)
    if s["venue"]:
        s["label"] = f"{VENUE_ICON[s['venue']]} {s['label']}"

    if in_taper and day_type not in ("rest", "strength"):
        race_wk = t_days <= tp["race_week"]
        s["taper_note"] = (tr(f"⚡ TAPER T-{t_days} ({'Race Week' if race_wk else 'Early Taper'}) — cut volume {tp['vol_race'] if race_wk else tp['vol_early']} of the peak week, keep the intensity",
                              f"⚡ TAPER T-{t_days} ({'Race Week' if race_wk else 'Early Taper'}) — "
                           f"ลด volume {tp['vol_race'] if race_wk else tp['vol_early']} ของ peak week, คงความหนัก"))
    return s


# ---------------------------------------------------------------------------
# Main planner
# ---------------------------------------------------------------------------
def generate_week_plan(week: str, bb: int | None, hrv: str,
                       pain: str, verbose: bool = False,
                       target_monday: date | None = None,
                       rhr=None, rhr_baseline=None, room_km=None) -> dict:
    today = date.today()
    if target_monday is not None:
        monday = target_monday
    elif week == "current":
        monday = today - timedelta(days=today.weekday())
    else:
        monday = today + timedelta(days=7 - today.weekday())
    sunday = monday + timedelta(days=6)

    wi = week_plan(monday)
    phase_info = wi["phase_info"]

    taper_name_display = taper_days_display = None
    for _d in range(7):
        _n, _days, _p = _active_taper(monday + timedelta(days=_d))
        if _n:
            taper_name_display, taper_days_display = _n, _days + _d
            break

    sessions = [prescribe_day(monday + timedelta(days=d), wi, bb, hrv, pain, rhr, rhr_baseline,
                              live=(monday + timedelta(days=d) == today),
                              room_km=room_km if monday + timedelta(days=d) == today else None) for d in range(7)]
    done = _done_by_day(monday, min(sunday, today))
    for s in sessions:                       # what happened beats what was planned
        if s["date"] in done or s["date"] < today.isoformat():
            s["actual"] = done.get(s["date"], [])

    return {
        "generated_for": f"{monday.isoformat()} – {sunday.isoformat()}",
        "week":          week,
        "phase":         phase_info["name"] if phase_info else wi["phase"],
        "phase_key":     wi["phase"],
        "focus":         wi["prescription"].get("focus", ""),
        "readiness":     {"bb": bb, "hrv": hrv, "pain": pain},
        "taper": {
            "active":       taper_days_display is not None,
            "race_name":    taper_name_display,
            "days_to_race": taper_days_display,
        },
        "season": {
            "week_num":     wi["week_num"],
            "total_weeks":  wi["total_weeks"],
            "km_target":    wi["km_target"],
            "is_deload":    wi["is_deload"],
            "days_to_race": wi["days_to_race"],
            "race_name":    wi.get("race_name"),
            "long_run_km":  wi["long_km"],
            "long_capped":  wi.get("long_capped"),
            "load_capped":  wi.get("load_capped"),
        },
        "sessions": sessions,
    }


def print_plan(plan: dict):
    print(f"\n{'='*57}")
    print(f"📅 WEEKLY PLAN — {plan['generated_for']}")
    print(f"   Phase: {plan['phase']}")
    if plan['focus']:
        print(f"   Focus: {plan['focus']}")

    # ── Season context (linked from training_planner) ──────────────────────
    s = plan.get("season", {})
    if s.get("week_num"):
        deload_tag = "  🔄 DELOAD" if s.get("is_deload") else ""
        race_tag   = f"  |  🏁 T-{s['days_to_race']}d {s.get('race_name','A-race')}" if s.get("days_to_race") else ""
        print(f"   Season: Week {s['week_num']}/{s['total_weeks']} "
              f"| Target {s.get('km_target','?')}km "
              f"| Long {s.get('long_run_km','?')}km{' (JD cap)' if s.get('long_capped') else ''}"
              f"{deload_tag}{race_tag}")

    if s.get("load_capped"):
        print(f"   🛡️  {s['load_capped']}")
    if plan['taper']['active']:
        print(tr(f"   ⚡ TAPER: T-{plan['taper']['days_to_race']} before {plan['taper']['race_name']}",
                 f"   ⚡ TAPER: T-{plan['taper']['days_to_race']} ก่อน {plan['taper']['race_name']}"))
    r = plan['readiness']
    bb_str = str(r['bb']) if r['bb'] is not None else "N/A"
    print(f"   Readiness: BB={bb_str} | HRV={r['hrv']} | Pain={r['pain']}")
    print(f"{'='*57}")

    for s in plan['sessions']:
        print(f"\n📌 {s['date']} ({s['weekday']})")
        if "actual" in s:
            print(tr("   ✅ Done: ",
                     "   ✅ ทำจริง: ") + " + ".join(s["actual"]) if s["actual"] else tr("   ▫️ No activity",
                                                                                   "   ▫️ ไม่มีกิจกรรม"))
            continue
        print(f"   {s.get('label', s['type'])}")
        if s.get('workout'):
            print(f"   🏃 {s['workout']}")
        if s.get('note'):
            print(f"   📝 {s['note']}")
        if s.get('decision') == "MODIFY" and s.get('reason'):
            print(f"   ↳ {s['reason']}")
        for n in s.get('jd_notes') or []:
            print(f"   ✂️  {n}")
        if s.get('taper_note'):
            print(f"   {s['taper_note']}")
        if s.get('nutrition'):
            print(f"   💊 {s['nutrition']}")

    pain = plan['readiness'].get('pain', 'none')
    if pain and pain != "none":
        print(f"\n{'='*57}")
        print(tr(f"⚕️  Daily injury check: {pain} — check the sore spot before every run, then save the score (coach.py note --pain N)",
                 f"⚕️  Injury Check ทุกวัน: {pain} — เช็คจุดที่เจ็บก่อนวิ่งทุกครั้ง แล้วบันทึกคะแนน (coach.py note --pain N)"))
        print(f"{'='*57}\n")


def main():
    parser = argparse.ArgumentParser(description="Weekly Training Plan Generator")
    parser.add_argument("--week",  choices=["current", "next"], default="next",
                        help=tr("week to plan (default: next)", "สัปดาห์ที่ต้องการวางแผน (default: next)"))
    parser.add_argument("--bb",    type=int, help=tr("today's Body Battery", "Body Battery วันนี้"))
    parser.add_argument("--hrv",   default="unknown",
                        choices=["balanced", "unbalanced", "high", "unknown"],
                        help=tr("today's HRV status", "HRV status วันนี้"))
    parser.add_argument("--pain",  default=None, choices=PAIN_ORDER,
                        help="Pain level — default = coach_gate.pain_now()")
    parser.add_argument("--json",  action="store_true", help="Output JSON")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()

    # Auto-load BB/HRV from cache if not provided
    bb  = args.bb
    hrv = args.hrv
    if bb is None or hrv == "unknown":
        cached = _get_health_from_cache()
        if bb is None:
            # Morning peak (bb_high), not the current/drifted body_battery —
            # readiness decisions must use the day's peak, same fix as
            # daily_brief.py. Otherwise running this tool in the evening
            # (BB already drained from the day) wrongly reads as low-BB and
            # downgrades tomorrow's plan off a stale, already-spent number.
            bb = cached.get("bb_high") if cached.get("bb_high") is not None else cached.get("body_battery")
        if hrv == "unknown":
            # v1.7.2: last night's HRV vs range, not the lagging 7-day status
            from hrv_trend import readiness_hrv
            hrv = readiness_hrv(cached)

    rhr = rhr_b = None
    try:
        from hrv_trend import rhr_baseline as _rhr_baseline
        rhr = _get_health_from_cache().get("resting_hr")
        rhr_b = _rhr_baseline() or ATHLETE.get("rhr")
    except Exception:
        pass
    plan = generate_week_plan(args.week, bb, hrv, args.pain or pain_now()["level"], args.verbose,
                              rhr=rhr, rhr_baseline=rhr_b, room_km=week_state()["room_km"])

    if args.json:
        print(json.dumps(plan, ensure_ascii=False, indent=2))
    else:
        print_plan(plan)


if __name__ == "__main__":
    main()
