"""
training_planner.py — Full season plan from VDOT + race dates + current phase
Works backwards from target race → builds periodized weekly blocks

Usage:
    python3 training_planner.py --race bangsaen
    python3 training_planner.py --race bangsaen --weeks 8
    python3 training_planner.py --race sponsor21 --date 2026-05-17
"""

from __future__ import annotations
import sys, os, argparse, re
from datetime import date, timedelta
from i18n import tr

sys.path.insert(0, os.path.dirname(__file__))
_mcp = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "skills", "garmin_coach_mcp"))
if os.path.isdir(_mcp):
    sys.path.insert(0, _mcp)
try:
    from config import (ATHLETE, VDOT_PACES, HR_ZONE_BOUNDS, TRAINING_PHASES, QUALITY_FLOORS,
                        PHASE_PRESCRIPTIONS, get_current_phase, render_prescription)
    from jd_rules import long_run_cap, long_m_finish, render_quality
    from vdot_math import predict_race_time
    from coach_rules import RULES
    from readiness import active_taper
    from volume_history import run_km_by_week, chronic_km, load_base, return_km, week_cap_km
except ImportError:
    print("❌ config.py not found — run from GarminRawData/tools/")
    sys.exit(1)

# ---------------------------------------------------------------------------
# Race targets
# ---------------------------------------------------------------------------
# SINGLE SOURCE: races.json via race_registry (no hardcoded dates/Fuji).
try:
    from race_registry import load_races, active_race_key
    RACE_TARGETS = {
        k: {"name": f"{r['name']} ({r['dist_km']:.0f}km)",
            "dist_km": r["dist_km"],
            "date": date.fromisoformat(r["date"])}
        for k, r in load_races().items() if r.get("active", True)
    }
    DEFAULT_RACE = active_race_key()
except (KeyError, TypeError, ValueError) as e:
    print(f"❌ races.json: {type(e).__name__} {e} — every race needs name, dist_km and date")
    print("   Fix: cp GarminRawData/races.example.json GarminRawData/races.json")
    sys.exit(1)

# ---------------------------------------------------------------------------
# Phase weekly km targets (progression) — DYNAMIC, derived per-athlete at runtime.
# ---------------------------------------------------------------------------
# Base/quality/race_specific "max" are computed from the athlete's own training
# history (see _historical_peak_km / _target_peak_km), not a fixed table — a
# runner with a 40km/wk history gets a different plan than one with 62km/wk.
# Ratios below (base:quality:race_specific relative to peak) preserve the
# progressive-overload shape that MASTER_PLAN_2026 validated for this athlete
# (62:65:70 ≈ 0.886:0.929:1.0), applied proportionally to whatever peak the
# CURRENT athlete's history supports.
PHASE_PEAK_RATIO = {"base": 0.886, "quality": 0.929, "race_specific": 1.0}
BASE_FLOOR_KM    = 20   # generic sanity floor if activity history is empty/corrupt
STRETCH_FACTOR   = 1.13  # peak plan = historical peak + 13% realistic stretch
DELOAD_FACTOR    = 0.80  # deload week = 80% of that week's peak
WU_CD_KM         = 4     # warm-up + cool-down around a quality session
EASY_MIN_KM, EASY_MAX_KM = 6, 14
SMALL_WEEK_KM = 20    # below this, 6 km easy days would not fit: they shrink with the week …
SMALL_WEEK_MIN_KM = 3
EASY_MAX_SHARE = 0.18  # a 100 km week needs easy days longer than 14 km
SECOND_QUALITY_OVER = 0.1  # hard days + long run this far over the week: the second hard day becomes easy
DAY_SHARE_MAX = 0.5   # … and no single day may take more than half of it
SHAKEOUT_KM = 3       # day before a race (= session_prescriber)
OVER_TARGET_PCT = 0.05  # planned days may exceed the week target by this much …
PRE_RACE_LONG_GUARD_DAYS = 3  # race ≤3 days after Sunday → no long that Sunday (= session_prescriber)

# Generic taper science (Mujika & Padilla): volume drops progressively as % of
# peak, floor at ~15% shakeout the week before race, 0 on race week itself.
TAPER_PCT = {4: 0.75, 3: 0.55, 2: 0.35, 1: 0.15, 0: 0.0}

# ---------------------------------------------------------------------------
# Determine phase name from week offset to race
# Boundaries revised 2026-07-01 (MASTER_PLAN_2026):
#   Taper 5wk | Race Specific 3wk | Quality 6wk | Base = rest
# ---------------------------------------------------------------------------
def get_phase_for_week(weeks_to_race: int, total_weeks: int) -> str:
    if weeks_to_race < 5:
        return "taper"
    elif weeks_to_race < 8:
        return "race_specific"
    elif weeks_to_race < 14:
        return "quality"
    else:
        return "base"


# ---------------------------------------------------------------------------
# Dynamic starting km — actual recent weekly km (last 4 complete weeks)
# ---------------------------------------------------------------------------
def _current_weekly_km() -> float:
    import json as _json
    from collections import defaultdict
    from activity_loader import load_activities_merged
    try:
        acts = load_activities_merged()
        weekly: dict = defaultdict(float)
        today = date.today()
        cutoff = today - timedelta(weeks=6)
        for a in acts:
            ts = (a.get("startTimeLocal") or "")[:10]
            if not ts:
                continue
            d = date.fromisoformat(ts)
            if d < cutoff:
                continue
            ws = str(d - timedelta(days=d.weekday()))
            weekly[ws] += (a.get("distance") or 0) / 1000
        current_week = str(today - timedelta(days=today.weekday()))
        complete = sorted([(k, v) for k, v in weekly.items() if k < current_week])
        recent = [v for _, v in complete[-4:]]
        return round(sum(recent) / len(recent)) if recent else float(BASE_FLOOR_KM)
    except Exception:
        return float(BASE_FLOOR_KM)


def _historical_peak_km(lookback_weeks: int = 52) -> float:
    """Highest single completed week (km) in the last `lookback_weeks` weeks.

    This is the athlete's own proof of capacity — used instead of a fixed
    per-athlete number so a new runner and a 60km/wk veteran each get a peak
    target calibrated to what THEY have actually demonstrated they can handle.
    """
    import json as _json
    from collections import defaultdict
    from activity_loader import load_activities_merged
    try:
        acts = load_activities_merged()
        weekly: dict = defaultdict(float)
        today = date.today()
        cutoff = today - timedelta(weeks=lookback_weeks)
        current_week = str(today - timedelta(days=today.weekday()))
        for a in acts:
            ts = (a.get("startTimeLocal") or "")[:10]
            if not ts:
                continue
            d = date.fromisoformat(ts)
            if d < cutoff:
                continue
            ws = str(d - timedelta(days=d.weekday()))
            if ws >= current_week:
                continue  # exclude in-progress week
            weekly[ws] += (a.get("distance") or 0) / 1000
        return max(weekly.values()) if weekly else 0.0
    except Exception:
        return 0.0


def _target_peak_km(current_weekly_km: float, historical_peak_km: float) -> int:
    """Dynamic peak-week volume target, rounded to nearest 5km.

    Grows from whichever is higher — current training load or the athlete's
    best-ever demonstrated week — by STRETCH_FACTOR. Never set below current
    load + one progression step, so a runner mid-buildup isn't handed a lower
    target than where they already are.
    """
    baseline = max(historical_peak_km, current_weekly_km, BASE_FLOOR_KM)
    stretched = baseline * STRETCH_FACTOR
    floor = current_weekly_km + 5
    return max(int(round(stretched / 5) * 5), int(round(floor / 5) * 5))


def _build_phase_km(base_start_km: float, target_peak_km: int) -> dict:
    """Base/quality/race_specific min-max-step, scaled off target_peak_km."""
    base_max = max(int(round(target_peak_km * PHASE_PEAK_RATIO["base"] / 5) * 5), int(base_start_km) + 5)
    quality_max = max(int(round(target_peak_km * PHASE_PEAK_RATIO["quality"] / 5) * 5), base_max + 3)
    race_max = max(target_peak_km, quality_max + 2)
    return {
        "base":          {"min": int(base_start_km), "max": base_max,    "step": 3},
        "quality":       {"min": base_max,            "max": quality_max, "step": 3},
        "race_specific": {"min": quality_max,         "max": race_max,    "step": 2},
    }


def after_race_km(race: dict, monday: date, race_key: str | None = None) -> int:
    """Weekly km once the plan has ended: a share of what the runner did before the race, and
    never more than the ACWR cap allows after the easy weeks (v2.5: 27 → 43 km in one step)."""
    from math import ceil
    from readiness import JD_RECOVERY_KM_PER_DAY
    rule, weeks, week = RULES["after_race"], run_km_by_week(), timedelta(weeks=1)
    race_monday = race["date"] - timedelta(days=race["date"].weekday())
    this_monday = date.today() - timedelta(days=date.today().weekday())
    before = [weeks.get(race_monday - k * week, 0.0) for k in range(1, rule["weeks_before"] + 1)]
    normal = sum(before) / len(before)
    m = max(this_monday, race_monday - RULES["load"]["prev_weeks"] * week)
    while m <= race_monday:                                 # weeks still to come count as planned
        km = week_plan(m, race_key, race["date"])["km_target"] + (race.get("dist_km") or 0) * (m == race_monday)
        weeks[m] = max(weeks.get(m, 0.0), km)
        m += week
    m = race_monday + week
    while True:
        recovering = m <= race["date"] + timedelta(days=ceil((race.get("dist_km") or 0) / JD_RECOVERY_KM_PER_DAY))
        km = normal * (rule["recovery_share"] if recovering else rule["hold_share"])
        cap = max(RULES["load"]["return_week_km"], int(chronic_km(m, weeks) * RULES["load"]["acwr_max"]))
        km = max(SMALL_WEEK_MIN_KM * 3, round(min(km, cap)))
        if m >= monday:
            return km
        weeks[m] = weeks.get(m, 0.0) if m < this_monday else max(weeks.get(m, 0.0), km)
        m += week


def _taper_km(weeks_to_race: int, peak_km: int) -> int:
    """Taper-week volume as a % of peak_km (generic taper curve, not a fixed table)."""
    pct = TAPER_PCT.get(weeks_to_race, TAPER_PCT[4])
    return int(round(peak_km * pct))


# ---------------------------------------------------------------------------
# Weekly session schedule — driven by athlete.json training_days_per_week /
# rest_days, so a 4-day/week runner and a 6-day/week runner each get a
# schedule that fits the days they actually have, instead of a fixed
# Mon-Str/Tue-Q1/Wed-E/Thu-Q2/Fri-REST/Sat-E+strides/Sun-Long template.
# ---------------------------------------------------------------------------
_DAY_ORDER = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
_DAY_ABBR  = {"monday": "Mon", "tuesday": "Tue", "wednesday": "Wed", "thursday": "Thu",
              "friday": "Fri", "saturday": "Sat", "sunday": "Sun"}


def _load_schedule_config() -> tuple[int, set, str | None]:
    """Read training_days_per_week / rest_days / strength_day from athlete.json.

    Reads the raw json (not the curated ATHLETE dict from config.py) so this
    stays a two-file change (athlete.json + this file) without also touching
    the protected config.py whitelist.

    training_days_per_week counts RUNNING days only — strength_day is separate
    (a training day, but not a rest day and not a running day).
    """
    # config already loaded athlete.json (or athlete.example.json on a fresh clone)
    from config import _AJ as aj
    rest_days = {d.lower() for d in aj.get("rest_days", ["friday"])}
    strength_day = aj.get("strength_day")
    strength_day = strength_day.lower() if strength_day else None
    non_running = len(rest_days) + (1 if strength_day else 0)
    training_days = aj.get("training_days_per_week", 7 - non_running)
    return training_days, rest_days, strength_day


def _preferred_long_day() -> str:
    from config import _AJ as aj
    day = str(aj.get("long_run_day") or "sunday").lower()
    return day if day in _DAY_ORDER else "sunday"


def run_days() -> int:
    return sum(t not in ("rest", "strength") for t in weekly_structure(1).values())


def taper_long_km(taper: dict, km_target: float) -> int:
    """12 km is short for most, but less than an average day at 130 km a week."""
    cap = taper["long_cap"]
    return cap if taper.get("long_cap_fixed") else max(cap, round((km_target or 0) / run_days()))


def easy_min_km(km_target: float) -> int:
    return EASY_MIN_KM if km_target >= SMALL_WEEK_KM else max(SMALL_WEEK_MIN_KM, round(km_target / 5))


def _days_apart(a: str, b: str) -> int:
    d = abs(_DAY_ORDER.index(a) - _DAY_ORDER.index(b))
    return min(d, 7 - d)          # Sunday and Monday are neighbours


def weekly_structure(q_max: int) -> dict:
    """{weekday 0=Mon..6: day_type} from athlete.json schedule — the ONE weekly
    template (session_prescriber + daily_brief used to hardcode their own).
    day_type ∈ strength | quality1 | quality2 | easy | easy+strides | long | rest.
    """
    training_days, rest_cfg, strength_day = _load_schedule_config()
    excluded = rest_cfg | ({strength_day} if strength_day else set())
    active = [d for d in _DAY_ORDER if d not in excluded]
    while len(active) > training_days and len(active) > 3:
        spare = [d for d in active if d != _preferred_long_day()]
        active.remove(active[len(active) // 2] if active[len(active) // 2] in spare else spare[len(spare) // 2])  # trim a mid-week day first

    schedule = {d: "rest" for d in _DAY_ORDER}
    if strength_day:
        schedule[strength_day] = "strength"
    want = _preferred_long_day()
    long_day = want if want in active else (active[-1] if active else _DAY_ORDER[-1])
    schedule[long_day] = "long"
    remaining = [d for d in active if d != long_day]
    # Hard days never touch (v2.4): not each other, not the long run on either side.
    quality_days = []
    free = [d for d in remaining if _days_apart(d, long_day) > 1]
    if free and q_max >= 1:        # recovery phase: quality_max 0 → no quality day
        quality_days.append(free[0])
        mid = _DAY_ORDER.index(remaining[len(remaining) // 2])
        second = sorted((d for d in free if _days_apart(d, free[0]) > 1), key=lambda d: abs(_DAY_ORDER.index(d) - mid))
        if q_max >= 2 and len(remaining) >= 3 and second:
            quality_days.append(second[0])
    for i, d in enumerate(quality_days):
        schedule[d] = f"quality{i + 1}"
    other = [d for d in remaining if d not in quality_days]
    if other:
        schedule[other[-1]] = "easy+strides"
        for d in other[:-1]:
            schedule[d] = "easy"
    return {i: schedule[d] for i, d in enumerate(_DAY_ORDER)}


_SHORT = {"strength": "Str", "rest": "REST", "quality1": "Q1", "quality2": "Q2",
          "easy": "E", "easy+strides": "E+strides"}


def _build_session_schedule(q_max: int, long_km, structure: dict | None = None) -> tuple[str, str]:
    """(schedule_str, quality_days) for the season table — from weekly_structure."""
    ws = structure or weekly_structure(q_max)
    parts, qd = [], []
    for i, d in enumerate(_DAY_ORDER):
        t = ws[i]
        parts.append(f"{_DAY_ABBR[d]}:{f'Long {long_km}km' if t == 'long' else _SHORT[t]}")
        if t.startswith("quality"):
            qd.append(d)
    return " | ".join(parts), ",".join(qd)


# ---------------------------------------------------------------------------
# Format pace
# ---------------------------------------------------------------------------
from vdot_math import fmt_pace  # noqa: E402


# ---------------------------------------------------------------------------
# Build weekly plan
# ---------------------------------------------------------------------------
def build_plan(race_key: str, target_date: date, num_weeks: int):
    race = RACE_TARGETS[race_key]
    race_date = target_date or race["date"]
    today = date.today()
    weeks_total = num_weeks

    # Start from Monday of current week
    start = today - timedelta(days=today.weekday())

    vdot = ATHLETE["vdot"]
    e_pace  = VDOT_PACES["E"]
    m_pace  = VDOT_PACES["M"]
    t_pace  = VDOT_PACES["T"]
    i_pace  = VDOT_PACES["I"]

    print("=" * 70)
    print(f"📅 TRAINING PLANNER — {race['name']}")
    print(tr(f"   VDOT {vdot} | Race: {race_date} | {weeks_total} weeks",
             f"   VDOT {vdot} | Race: {race_date} | {weeks_total} สัปดาห์"))
    print(f"   Generated: {today}")
    print("=" * 70)
    print()

    # Header
    print(tr(f"{'#':<4} {'week':<12} {'Phase':<14} {'km':>5} {'Quality':>8}  Sessions",
             f"{'#':<4} {'สัปดาห์':<12} {'Phase':<14} {'km':>5} {'Quality':>8}  Sessions"))
    print("-" * 70)

    mondays = [start + timedelta(weeks=w) for w in range(weeks_total)]
    race_km = {m: sum(r["dist_km"] for r in RACE_TARGETS.values() if m <= r["date"] <= m + timedelta(days=6))
               for m in mondays}
    acwr = projected_acwr([(m, week_plan(m, race_key, race_date)["km_target"], race_km[m]) for m in mondays])
    over, hard_weeks = [], []
    peak_km = 0
    for w in range(weeks_total):
        week_start = start + timedelta(weeks=w)
        week_end   = week_start + timedelta(days=6)
        weeks_to_race = max(0, (race_date - week_start).days // 7)

        wp = week_plan(week_start, race_key, race_date)
        phase_name, presc, km = wp["phase"], wp["prescription"], wp["km_target"]
        if phase_name not in ("taper", "recovery"):
            peak_km = max(peak_km, km)
        q_max = presc.get("quality_max", 1)
        q1 = presc.get("quality1") or {"type": "-"}
        q2 = presc.get("quality2")
        sched_str, _ = _build_session_schedule(q_max, wp["long_km"], wp["structure"])
        qual_str = f"{q1['type']}+{q2['type']}" if (q_max >= 2 and q2) else q1["type"]
        sessions = sched_str.replace("Q1", q1["type"]).replace("Q2", q2["type"] if q2 else "")
        # Race early next week (e.g. Monday) → Sunday long sits right before it;
        # session_prescriber turns it into shakeout/easy — show the same here.
        _gap = (race_date - week_end).days
        if 1 <= _gap <= PRE_RACE_LONG_GUARD_DAYS:
            sessions = re.sub(r"Long \d+km", "Shakeout" if _gap == 1 else "E (no long)", sessions)

        # Markers
        marker = ""
        if week_start <= race_date <= week_end:
            marker = "🏁 RACE"
            sessions = tr(f"🏁 {race['name']} — {race_date} (km = without the race itself)",
                          f"🏁 {race['name']} — {race_date} (km = ไม่รวมระยะแข่ง)")
        elif wp["is_deload"]:
            marker = "🔄 deload"
        elif km == peak_km and phase_name not in ("taper", "recovery"):
            marker = "⭐ peak"

        if acwr.get(week_start, 0) > RULES["load"]["acwr_max"] and week_start > today:
            over.append(week_start)
            marker += f"  ⚠️ ACWR {acwr[week_start]}"
        if hard_warning(wp["hard_share"]) and not race_km[week_start]:
            hard_weeks.append(week_start)
            marker += tr(f"  ⚠️ hard {wp['hard_share']:.0%}", f"  ⚠️ หนัก {wp['hard_share']:.0%}")

        phase_label = phase_name.replace("_", " ").title()
        print(f"{w+1:<4} {str(week_start):<12} {phase_label:<14} {km:>5}  {qual_str:>8}  "
              f"L{wp['long_km']:<3} {marker}{'  ✂️ JD' if wp['long_capped'] else ''}")
        print(f"     {sessions}")

    print()
    print(f"⭐ Peak week: {peak_km} km")
    if not acwr:
        print(tr("⚠️ No synced runs yet: this plan is NOT checked against what you really run",
                 "⚠️ ยังไม่มีข้อมูลวิ่ง: แผนนี้ยังไม่ได้เทียบกับระยะที่วิ่งจริง"))
    else:
        print(tr(f"⚠️ {len(over)} weeks above the ACWR cap {RULES['load']['acwr_max']} — change km_weeks in training_plan.json",
                 f"⚠️ {len(over)} สัปดาห์เกินเพดาน ACWR {RULES['load']['acwr_max']} — ปรับ km_weeks ใน training_plan.json")
              if over else tr(f"✅ Every week is under the ACWR cap {RULES['load']['acwr_max']}",
                              f"✅ ทุกสัปดาห์อยู่ใต้เพดาน ACWR {RULES['load']['acwr_max']}"))
    limit = RULES["intensity"]["hard_share_max"]
    print(tr(f"⚠️ {len(hard_weeks)} weeks with more than {limit:.0%} of the time hard — lower a typed m_finish_km, or drop a hard day (training_plan.json)",
             f"⚠️ {len(hard_weeks)} สัปดาห์วิ่งหนักเกิน {limit:.0%} ของเวลา — ลด m_finish_km ที่ใส่เอง หรือลดวันหนัก 1 วัน (training_plan.json)")
          if hard_weeks else tr(f"✅ No week has more than {limit:.0%} of its time hard",
                                f"✅ ไม่มีสัปดาห์ไหนวิ่งหนักเกิน {limit:.0%} ของเวลา"))
    print()

    # Paces reference
    print("📐 VDOT {} Pace Reference:".format(vdot))
    print(f"   E (Easy)      : {fmt_pace(e_pace[0])}–{fmt_pace(e_pace[1])}")
    print(f"   M (Marathon)  : {fmt_pace(m_pace[0])}–{fmt_pace(m_pace[1])}")
    print(f"   T (Threshold) : {fmt_pace(t_pace[0])}–{fmt_pace(t_pace[1])}")
    print(f"   I (Interval)  : {fmt_pace(i_pace[0])}–{fmt_pace(i_pace[1])}")
    print()

    # Phase legend
    print("📋 Phase Sessions:")
    for phase_key, presc in PHASE_PRESCRIPTIONS.items():
        q1 = presc.get("quality1") or {"workout": "— (easy only)"}
        q2 = presc.get("quality2")
        long_note = presc.get("long_note", "")
        print(f"   {phase_key.replace('_',' ').title():<16} Q1: {q1['workout']}")
        if q2 and presc.get("quality_max", 1) >= 2:
            print(f"   {'':16} Q2: {q2['workout']}")
        print(f"   {'':16} Long: {long_note}")
    print("=" * 70)


# ---------------------------------------------------------------------------
# Public API — used by session_prescriber to link short + long term plans
# ---------------------------------------------------------------------------

def progressive_long_km(phase_info: dict, monday: date) -> int:
    """
    Linear interpolation: long_km_start → long_km (peak) across the phase.
    Deload weeks (every 4th week within a phase) get ~75% of that week's value.
    Taper phase counts DOWN (start=high → peak=low) to reflect volume reduction.
    Returns nearest even integer (clean distances: 16, 18, 20…).
    """
    if not phase_info:
        return PHASE_PRESCRIPTIONS.get("quality", {}).get("long_km", 20)

    prescription = PHASE_PRESCRIPTIONS.get(phase_info["phase"], {})
    long_start   = prescription.get("long_km_start")
    long_peak    = prescription.get("long_km", 16)

    # No progression defined → use fixed peak
    if long_start is None or long_start == long_peak:
        return long_peak

    phase_start  = phase_info["start"]
    phase_end    = phase_info["end"]
    total_weeks  = max(1, round((phase_end - phase_start).days / 7))
    week_num     = max(0, (monday - phase_start).days // 7)  # 0-indexed

    # Linear interpolation t: 0.0 (week 1) → 1.0 (last week) — clamped to [0,1]
    t = min(1.0, week_num / max(1, total_weeks - 1))
    raw = long_start + (long_peak - long_start) * t

    # Deload every 4th week within the phase (week_num 3, 7, 11…) → 75%
    # Skip deload logic for taper phase — volume reduction is already built-in
    is_deload = (week_num + 1) % 4 == 0 and phase_info["phase"] != "taper"
    if is_deload:
        raw *= 0.75

    # Round to nearest 2km for clean prescription
    return max(8, round(raw / 2) * 2)


def _phase_week_km(phase_info: dict, monday: date) -> tuple[int, bool]:
    """(km, is_deload) from training_plan.json weekly_km [first, last] — linear
    across the phase, every 4th week of a non-taper phase = DELOAD_FACTOR."""
    lo, hi = phase_info["weekly_km"]
    total = max(1, round((phase_info["end"] - phase_info["start"]).days / 7))
    wk = max(0, (monday - phase_info["start"]).days // 7)
    raw = lo + (hi - lo) * min(1.0, wk / max(1, total - 1))
    deload = (wk + 1) % 4 == 0 and phase_info["phase"] not in ("taper", "recovery")
    explicit = (phase_info.get("km_weeks") or {}).get(monday.isoformat())
    if explicit is not None:      # training_plan.json: one agreed number for this week
        return int(explicit), deload
    return int(round(raw * (DELOAD_FACTOR if deload else 1.0))), deload


def _acwr_capped(phase_info: dict, monday: date, km: int) -> tuple[int, str | None]:
    """Hold this week and next week under the ACWR cap, from the km really run.
    Later weeks are only a plan: build_plan flags them instead of changing them."""
    this_monday = date.today() - timedelta(days=date.today().weekday())
    if not this_monday <= monday <= this_monday + timedelta(days=7):
        return km, None
    weeks = run_km_by_week()
    if monday > this_monday and date.today().weekday() < 6 and weeks:
        now = get_current_phase(this_monday)      # week still running: assume it ends as planned
        if now and now.get("weekly_km"):
            plan_now, _ = _acwr_capped(now, this_monday, _phase_week_km(now, this_monday)[0])
            weeks[this_monday] = max(weeks.get(this_monday, 0.0), plan_now)
    cap = week_cap_km(monday, weeks)
    if cap is None:
        return km, tr("no history of 4 weeks yet: this distance is not checked against what you really run",
                      "ข้อมูลวิ่งยังไม่ครบ 4 สัปดาห์: ระยะนี้ยังไม่ได้เทียบกับที่วิ่งจริง")
    if km <= cap:
        return km, None
    back = return_km(monday, weeks)
    if back and int(back + 1e-6) >= cap:
        last = weeks.get(monday - timedelta(weeks=1), 0.0)
        return cap, tr(f"distance {km}→{cap} km (building back after a break: last week {last:.0f} km, one step at a time)",
                       f"ระยะ {km}→{cap} km (กำลังกลับมาหลังหยุด: สัปดาห์ก่อน {last:.0f} km เพิ่มทีละขั้น)")
    return cap, (tr(f"distance {km}→{cap} km (ACWR ≤ {RULES['load']['acwr_max']}: average of the last {RULES['load']['prev_weeks']} weeks {chronic_km(monday, weeks):.0f} km)",
                    f"ระยะ {km}→{cap} km (ACWR ≤ {RULES['load']['acwr_max']}: "
                 f"เฉลี่ย {RULES['load']['prev_weeks']} สัปดาห์ก่อน {chronic_km(monday, weeks):.0f} km)"))


def projected_acwr(plan: list) -> dict:
    """{Monday: ACWR} for [(monday, km, race_km)] — real history, then the plan.
    Race km count as load for later weeks but a race week is not judged itself."""
    weeks, out = run_km_by_week(), {}
    if not weeks:
        return out
    for monday, km, race_km in plan:
        base = load_base(monday, weeks)
        if not race_km and base >= RULES["load"]["min_chronic_km"] and km > RULES["load"]["return_week_km"]:
            out[monday] = round(km / base, 2)
        weeks[monday] = max(weeks.get(monday, 0.0), km + race_km)
    return out


def _long_override(phase_info: dict | None, monday: date) -> dict | None:
    """Explicit long run for one week — training_plan.json phase "long_weeks":
    {"<Monday>": km} or {"<Monday>": {"km": km, "m_finish_km": km}}.
    A straight start→peak line cannot alternate big and small long runs."""
    v = ((phase_info or {}).get("long_weeks") or {}).get(monday.isoformat())
    if v is None:
        return None
    return dict(v) if isinstance(v, dict) else {"km": v}


def hard_share(ws: dict, presc: dict, easy_km: float, long_km: float, km_target: float) -> float | None:
    """Share of the week's planned running TIME at marathon pace or faster. Warm-up, cool-down and
    strides count as easy. The km cap cannot see this: two weeks of 40 km can hold very different work."""
    mid = lambda k: sum(VDOT_PACES[k]) / 2
    easy = hard = 0.0
    for t in ws.values():
        q = (presc.get(t) or {}) if t.startswith("quality") else {}
        if q.get("quality_km"):
            spec = q.get("spec") or {}
            parts = spec.get("parts") or [spec]
            paces = [sum(p["pace"]) / 2 if p.get("pace") else mid(k if k in VDOT_PACES else "T")
                     for p in parts for k in [p.get("kind") or p.get("type")]]
            hard += q["quality_km"] * sum(paces) / len(paces)
            easy += WU_CD_KM * mid("E")
        elif t == "long":
            m = long_m_finish(presc.get("long_spec") or {}, long_km, km_target)
            hard += m * mid("M")
            easy += (long_km - m) * mid("E")
        elif t not in ("rest", "strength"):
            easy += ((q.get("spec") or {}).get("km") or easy_km) * mid("E")
    return round(hard / (easy + hard), 2) if easy + hard else None


def fit_m_finish(ws: dict, presc: dict, easy_km: float, long_km: float, km_target: float, is_deload: bool) -> float:
    """Marathon-pace km that this week's long run has room for: half in a lighter week, then
    shortened until the week is under the hard limit. Less than min_m_km is not worth a pace change."""
    rule = RULES["intensity"]
    m = long_m_finish(presc.get("long_spec") or {}, long_km, km_target) * (rule["deload_m_share"] if is_deload else 1)
    share = lambda km: hard_share(ws, {**presc, "long_spec": {"m_finish_km": km}}, easy_km, long_km, km_target) or 0
    m = int(m)          # whole km: nobody plans 2.5
    while m > 0 and share(m) > rule["hard_share_max"]:
        m -= 1
    return m if m >= rule["min_m_km"] else 0


def _apply_quality_weeks(presc: dict, phase_info: dict | None, monday: date, km_target: float) -> dict:
    """training_plan.json phase "quality_weeks": {"<Monday>": {"quality1": spec, "quality2": spec}} swaps
    the hard days of one week. {"type": "TT", "km": 5} = time trial, paced from today's VDOT.
    The other hard day of a time trial week is easy unless it is named too."""
    swap = dict(((phase_info or {}).get("quality_weeks") or {}).get(monday.isoformat()) or {})
    if any(s.get("type") == "TT" for s in swap.values()):
        for slot in ("quality1", "quality2"):
            if presc.get(slot):
                swap.setdefault(slot, {"type": "easy", "km": easy_min_km(km_target)})
    for slot in ("quality1", "quality2"):           # a time trial written straight into the phase
        spec = (presc.get(slot) or {}).get("spec") or {}
        if spec.get("type") == "TT":
            swap.setdefault(slot, spec)
    for slot, spec in swap.items():
        if spec.get("type") == "TT":
            sec = predict_race_time(ATHLETE["vdot"], spec["km"] * 1000) * 60 / spec["km"]
            spec = {**spec, "pace": [round(sec * 0.99), round(sec * 1.01)]}
        presc = {**presc, slot: {**render_quality(spec, km_target, VDOT_PACES, HR_ZONE_BOUNDS, QUALITY_FLOORS), "spec": spec}}
    return presc


def hard_warning(share: float | None) -> str | None:
    limit = RULES["intensity"]["hard_share_max"]
    if share is None or share <= limit:
        return None
    return tr(f"{share:.0%} of the running time is hard (limit {limit:.0%}): make the long run all easy or drop a hard day",
              f"เวลาวิ่งหนัก {share:.0%} (เกณฑ์ {limit:.0%}): ให้ long เป็น easy ล้วน หรือลดวันหนักลง 1 วัน")


def _long_index(ws: dict) -> int:
    return next(i for i, t in ws.items() if t == "long")


def _fit_week(ws: dict, monday: date, km_target: float, long_km: float,
              presc: dict) -> tuple[dict, int, list]:
    """(structure, easy_km, dropped weekdays) so the DAYS add up to km_target.

    v1.9: an "easy" quality2 (13–15 km medium-long run) was counted as 4 km of
    warm-up, and EASY_MIN_KM pushed deload/taper weeks over target: the 68 km
    Berlin peak week really added up to 81 km, a 53 km deload week to 65.
    Now real km are counted, and when the easy-day minimum still overshoots,
    plain easy days become rest, last one first (Friday in the default week).
    Race km are not part of km_target.
    """
    ws = dict(ws)
    if km_target <= 0:   # full rest week (after a marathon)
        return {i: "rest" for i in ws}, EASY_MIN_KM, [i for i, t in ws.items() if t != "rest"]
    races = {r["date"] for r in RACE_TARGETS.values()}

    def fixed(i, t):
        """km already decided for that day; None = an easy day we can size."""
        d = monday + timedelta(days=i)
        if t == "rest" or t == "strength" or d in races:
            return 0
        if d + timedelta(days=1) in races:
            return SHAKEOUT_KM
        if t == "long":
            near = any(0 < (r - d).days <= PRE_RACE_LONG_GUARD_DAYS for r in races)
            return None if near else long_km
        if t in ("quality1", "quality2"):
            q = presc.get(t) or {}
            spec = q.get("spec") or {}
            if not spec:
                return None
            if spec.get("type") in ("easy", "E+strides"):
                return spec.get("km") or easy_min
            return q.get("quality_km", 0) + WU_CD_KM
        return None

    easy_min = easy_min_km(km_target)
    for i, t in ws.items():       # a small week has no room for a full quality session
        if t.startswith("quality") and (fixed(i, t) or 0) > km_target * DAY_SHARE_MAX:
            ws[i] = "easy"
    second = next((i for i, t in ws.items() if t == "quality2"), None)
    if second is not None and (presc.get("quality2") or {}).get("quality_km") \
            and sum(fixed(i, t) or 0 for i, t in ws.items()) > km_target * (1 + SECOND_QUALITY_OVER):
        ws[second] = "easy"   # two hard days and the long run alone are already far over the week

    dropped = []
    while True:
        vals = {i: fixed(i, t) for i, t in ws.items()}
        base = sum(v for v in vals.values() if v)
        n = sum(1 for v in vals.values() if v is None)
        top = long_km if "long" in ws.values() and vals[_long_index(ws)] else km_target   # the long run stays the longest
        easy = max(easy_min, min(top, max(EASY_MAX_KM, round(km_target * EASY_MAX_SHARE)), round(max(0, km_target - base) / max(1, n))))
        over = base + n * easy - km_target
        can = [i for i, v in vals.items() if v is None and ws[i] == "easy"]
        # only drop when it lands closer to the target than keeping the day
        if not can or over <= km_target * OVER_TARGET_PCT or over <= easy / 2:
            return ws, easy, dropped
        ws[can[-1]] = "rest"
        dropped.append(can[-1])


def week_plan(monday: date = None, race_key: str | None = None,
              race_date: date | None = None) -> dict:
    """ONE computation of a training week (phase, volume, long run, quality,
    easy km). get_week_info (brief / prescriber) and build_plan (season
    table) both call this — they used to each "mirror" the logic by copy.

    Volume: training_plan.json phase weekly_km when present (the agreed plan),
    else the history-based dynamic fallback.
    """
    if monday is None:
        today = date.today()
        monday = today - timedelta(days=today.weekday())

    race      = RACE_TARGETS[race_key or DEFAULT_RACE]
    race_date = race_date or race["date"]
    _season_floor = race_date - timedelta(weeks=52)
    plan_start = next(
        (p["start"] for p in TRAINING_PHASES
         if p["phase"] == "base" and _season_floor < p["start"] <= race_date),
        race_date - timedelta(weeks=26),  # no base phase in training_plan.json
    )
    week_idx      = max(0, (monday - plan_start).days // 7)
    weeks_to_race = max(0, (race_date - monday).days // 7)
    total_weeks   = max(1, round((race_date - plan_start).days / 7))
    days_to_race  = (race_date - monday).days

    # Phase: training_plan.json (by date) is the source; week-offset rule only
    # for dates the plan doesn't cover.
    phase_info = get_current_phase(monday)
    phase_name = phase_info["phase"] if phase_info else get_phase_for_week(weeks_to_race, total_weeks)

    load_capped = None
    plan_over = phase_info is None and race_date < monday
    if plan_over:                # v2.4: the taper curve ends at 0 km, so every day after the race said "no training at all"
        phase_name, is_deload, vol_src = "recovery", False, "after_race"
        km_target = after_race_km({**race, "date": race_date}, monday, race_key)
    elif phase_info and phase_info.get("weekly_km"):
        km_target, is_deload = _phase_week_km(phase_info, monday)
        km_target, load_capped = _acwr_capped(phase_info, monday, km_target)
        vol_src = "plan"
    else:
        actual_recent_km   = _current_weekly_km()
        historical_peak_km = _historical_peak_km()
        base_start_km      = max(BASE_FLOOR_KM, int(actual_recent_km / 5) * 5)
        target_peak_km     = _target_peak_km(actual_recent_km, historical_peak_km)
        phase_km           = _build_phase_km(base_start_km, target_peak_km)
        if phase_name == "taper":
            km_target, is_deload = _taper_km(weeks_to_race, target_peak_km), False
        else:
            cfg = phase_km[phase_name]
            raw = (base_start_km if phase_name == "base" else cfg["min"]) + min(week_idx, 10) * cfg["step"]
            raw = min(raw, cfg["max"])
            is_deload = (week_idx + 1) % 4 == 0
            km_target = int(raw * DELOAD_FACTOR) if is_deload else raw
        vol_src = "dynamic"

    # Long run: phase progression, then the JD cap (≤25–30 % of the week and
    # ≤150 min) outside taper; inside taper the taper profile caps it.
    presc     = render_prescription(phase_name, weekly_km=km_target)
    if plan_over:
        presc = {**presc, "quality_max": 0, "long_km": int(long_run_cap(km_target, VDOT_PACES["E"], run_days=run_days())[0]), "long_spec": {}}
    q_max     = presc.get("quality_max", 1)
    long_plan = progressive_long_km(phase_info, monday) if phase_info else presc.get("long_km", 16)
    override  = _long_override(phase_info, monday)
    if override:
        long_plan = override["km"]
        if "m_finish_km" in override:
            presc["long_spec"] = {**(presc.get("long_spec") or {}), "m_finish_km": override["m_finish_km"]}
    long_km, long_capped = long_plan, None
    long_rule = (phase_info or {}).get("long_rule", "general")
    if phase_name not in ("taper", "recovery"):
        cap, why = long_run_cap(km_target, VDOT_PACES["E"], long_rule,
                                (phase_info or {}).get("long_max_min"), run_days())
        if cap and long_plan > cap:
            long_km = max(easy_min_km(km_target), int(cap))
            long_capped = f"Long {long_plan}→{long_km} km ({why})"

    # The daily plan caps the long run inside a race's taper; show the same here.
    _, _, taper = active_taper(monday + timedelta(days=_DAY_ORDER.index(_preferred_long_day())))
    if taper:
        long_km = min(long_km, taper_long_km(taper, km_target))
    if km_target and long_km > km_target * DAY_SHARE_MAX:
        long_km = max(SMALL_WEEK_MIN_KM, int(km_target * DAY_SHARE_MAX))

    presc = _apply_quality_weeks(presc, phase_info, monday, km_target)
    ws, easy_km, dropped = _fit_week(weekly_structure(q_max), monday, km_target, long_km, presc)
    if "m_finish_km" not in (override or {}):      # the runner's own number is kept: it only gets a warning
        presc["long_spec"] = {**(presc.get("long_spec") or {}),
                              "m_finish_km": fit_m_finish(ws, presc, easy_km, long_km, km_target, is_deload)}

    return {
        "week_num":     week_idx + 1,
        "total_weeks":  total_weeks,
        "km_target":    km_target,
        "volume_source": vol_src,
        "load_capped":  load_capped,
        "hard_share":   hard_share(ws, presc, easy_km, long_km, km_target),
        "is_deload":    is_deload,
        "phase":        phase_name,
        "plan_over":    plan_over,
        "days_to_race": days_to_race,
        "weeks_to_race": weeks_to_race,
        "race_name":    race["name"],
        "race_date":    str(race_date),
        "easy_km":      easy_km,
        "long_km":      long_km,
        "long_capped":  long_capped,
        "phase_info":   phase_info,
        "prescription": presc,
        "structure":    ws,
        "dropped_days": dropped,
    }


def get_week_info(monday: date = None) -> dict:
    """Week context for the active A-race (races.json) — see week_plan()."""
    return week_plan(monday)


def build_chart(race_key: str, target_date: date, num_weeks: int):
    """
    ASCII bar chart of the full season — km target per week, coloured by phase.
    Shows current week with ► marker and actual km if available.
    """
    import json as _json

    race = RACE_TARGETS[race_key]
    today = date.today()
    start = today - timedelta(days=today.weekday())

    # Actual weekly km — shared activity loader
    from activity_loader import load_activities_merged
    actual_by_week: dict[str, float] = {}
    try:
        acts = load_activities_merged()
        for a in acts:
            dist_km = (a.get("distance") or 0) / 1000
            ts = a.get("startTimeLocal", "")[:10]
            if ts:
                d = date.fromisoformat(ts)
                ws = str(d - timedelta(days=d.weekday()))
                actual_by_week[ws] = actual_by_week.get(ws, 0) + dist_km
    except Exception:
        pass

    PHASE_COLORS = {
        "base": "·",
        "quality": "▪",
        "race_specific": "█",
        "taper": "░",
        "recovery": "-",
    }

    BAR_SCALE = 1.2   # chars per km
    MAX_KM    = 80    # max for scale

    print("=" * 72)
    print(f"📊 SEASON CHART — {race['name']} ({target_date})")
    print(f"   · base  ▪ quality  █ race_specific  ░ taper  ► current week")
    print("=" * 72)
    print(f"  {'Wk':<4} {'Date':<12} {'Phase':<14} {'km':>4}  Chart (actual/plan)")
    print("  " + "─" * 66)

    for w in range(num_weeks):
        week_start    = start + timedelta(weeks=w)
        week_end      = week_start + timedelta(days=6)
        # v1.8.1: same week computation as build_plan / the brief (week_plan);
        # the chart used to re-run the pre-v1.8 dynamic logic.
        wp         = week_plan(week_start, race_key, target_date)
        phase_name = wp["phase"]
        char       = PHASE_COLORS.get(phase_name, "·")
        km         = wp["km_target"]

        is_current = (week_start <= today <= week_end)
        is_past    = week_end < today
        marker     = "►" if is_current else " "

        # Actual bar
        ws_str  = str(week_start)
        actual  = actual_by_week.get(ws_str)

        bar_len = int(min(km, MAX_KM) * BAR_SCALE)
        bar     = char * bar_len

        if actual is not None and is_past:
            act_bar_len = int(min(actual, MAX_KM) * BAR_SCALE)
            # Show actual as separate indicator: filled vs hollow
            bar = ("█" * act_bar_len).ljust(bar_len, "░") if act_bar_len <= bar_len else "█" * bar_len + "+"
            actual_str = f" ({actual:.0f}km actual)"
        elif actual is not None and is_current:
            actual_str = f" ({actual:.0f}km so far)"
        else:
            actual_str = ""

        phase_label = phase_name.replace("_", " ").title()
        print(f" {marker}{w+1:<3} {str(week_start):<12} {phase_label:<14} {km:>3}  {bar}{actual_str}")

    print("  " + "─" * 66)
    print("=" * 72)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--race",  default=DEFAULT_RACE, choices=list(RACE_TARGETS.keys()))
    parser.add_argument("--weeks", type=int, default=None)
    parser.add_argument("--date",  default=None, help="Override race date YYYY-MM-DD")
    parser.add_argument("--chart", action="store_true", help="ASCII season bar chart")
    args = parser.parse_args()

    target_date = date.fromisoformat(args.date) if args.date else RACE_TARGETS[args.race]["date"]
    today = date.today()
    # Through race week itself. v1.9: a 32-week limit cut off the last 8 weeks
    # before Berlin (race-specific + taper), and counting from today instead of
    # Monday dropped the race week of a Monday race.
    this_monday = today - timedelta(days=today.weekday())
    num_weeks = args.weeks or max(4, (target_date - this_monday).days // 7 + 1)

    if args.chart:
        build_chart(args.race, target_date, num_weeks)
    else:
        build_plan(args.race, target_date, num_weeks)


if __name__ == "__main__":
    main()
