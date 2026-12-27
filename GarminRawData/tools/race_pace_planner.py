#!/usr/bin/env python3
"""
race_pace_planner.py — Race Day Pace Planner

วางแผนวันแข่งแบบ segment-by-segment โดยอิงจาก:
  - VDOT จาก config.py
  - Elevation profile (ถ้ามี CSV/GPX)
  - Aid station intervals
  - HR targets ต่อ segment

ถ้าไม่มี elevation → flat assumption, ใช้ race pace เดียวตลอด
ถ้ามี elevation → adjust pace ตาม grade (+/- sec/km per % grade)

Usage:
    python3 race_pace_planner.py --race my_hm_tuneup           # a race key from races.json
    python3 race_pace_planner.py --race my_marathon
    python3 race_pace_planner.py --race sponsor21 --goal 110    # goal 1:50
    python3 race_pace_planner.py --race my_marathon --elevation course.csv
    python3 race_pace_planner.py --vdot 40 --race sponsor21     # override VDOT
"""

from __future__ import annotations

import sys
import csv
import json
import math
import argparse
from datetime import date
from pathlib import Path
from i18n import tr

BASE_DIR  = Path(__file__).parent.parent
TOOLS_DIR = Path(__file__).parent
COACH_MCP = BASE_DIR.parent / "skills" / "garmin_coach_mcp"

sys.path.insert(0, str(TOOLS_DIR))
sys.path.insert(0, str(COACH_MCP))

from config import ATHLETE, VDOT_PACES, HR_ZONE_BOUNDS  # noqa: E402

# ---------------------------------------------------------------------------
# Race profiles
# ---------------------------------------------------------------------------
# SINGLE SOURCE: races.json via race_registry (no hardcoded dates/Fuji).
def _build_races() -> dict:
    try:
        from race_registry import load_races
        out = {}
        for k, r in load_races().items():
            if not r.get("active", True):
                continue
            stations = sorted(float(x) for x in (r.get("stations_km") or []) if 0 < float(x) < r["dist_km"])
            aid = round(r["dist_km"] / (len(stations) + 1), 1) if stations else 5.0
            out[k] = {
                "name":             f"{r['name']} ({r['dist_km']:.0f}km)",
                "distance_km":      r["dist_km"],
                "date":             date.fromisoformat(r["date"]),
                "aid_every_km":     aid,
                "stations_km":      stations,
                "terrain":          r.get("terrain", "flat"),
                "default_goal_min": r.get("goal_min"),
                "goal_tiers":       {k2: v2 for k2, v2 in (r.get("goal_tiers") or {}).items() if v2},
                "expected_temp_c":  r.get("expected_temp_c", 27),
            }
        return out
    except Exception:
        print("❌ race_registry unavailable — check GarminRawData/races.json exists and is valid")
        print("   Fix: cp GarminRawData/races.example.json GarminRawData/races.json")
        sys.exit(1)

RACES = _build_races()

# Pace adjustment for elevation grade (sec/km per % grade)
# Based on Jack Daniels / Minetti (2002) approximation
MARATHON_MIN_KM = 30.0  # from here the endurance factor applies
SHORT_RACE_KM   = 15.0  # 5K/10K are run above threshold, and close to even pace
SHORT_FIVE_KM   = 7.0
START_STEPS_S   = (8, 3, 0, -3)   # sec/km against goal pace per quarter of the race
SHORT_STEPS_S   = (3, 1, 0, -2)
GRADE_FACTOR    = 8.0   # +8 sec/km per +1% uphill
DOWNHILL_FACTOR = 6.0   # -6 sec/km per -1% downhill


def _heat_penalty_pct(temp_c: float) -> float:
    """Race slowdown % from ambient heat — the shared Ely model (climate);
    this file used to carry its own interpolation table (+4.6 % at 26 °C vs +5.2 %)."""
    from climate import ely_penalty_fraction
    return round(ely_penalty_fraction(temp_c) * 100, 1)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
from vdot_math import fmt_pace as _fmt_pace  # noqa: E402


def _fmt_time(total_sec: float) -> str:
    h = int(total_sec // 3600)
    m = int((total_sec % 3600) // 60)
    s = int(total_sec % 60)
    return f"{h}:{m:02d}:{s:02d}" if h > 0 else f"{m}:{s:02d}"


def _hr_zone(hr: float) -> str:
    for zone, (lo, hi) in HR_ZONE_BOUNDS.items():
        if lo <= hr < hi:
            return zone
    return "Z5_R" if hr >= HR_ZONE_BOUNDS["Z5_R"][0] else "Z1_E"


def _vdot_to_race_pace(vdot: float, distance_km: float) -> float:
    """Race pace (sec/km) for a given distance — delegates to vdot_math.

    FIX (2026-06-09): previously this rolled its own %VO2max buckets
    (HM=92%, FM=83.5%) which assume an elite ~70-min HM. For a VDOT-40 runner
    whose HM takes ~110 min, the true sustainable intensity is ~84% VO2max, so
    the old buckets over-predicted by 8–20 sec/km (HM 4:55 vs true 5:15) and
    produced dangerously aggressive race paces. vdot_math.predict_race_time()
    uses Daniels' duration-dependent %VO2max curve — the validated model and
    the single source of truth (its docstring: "DO NOT duplicate elsewhere").
    """
    from vdot_math import predict_race_time
    finish_min = predict_race_time(vdot, distance_km * 1000)
    return round(finish_min * 60 / distance_km)


def _load_elevation_csv(path: Path) -> list[tuple[float, float]]:
    """
    Load elevation profile CSV.
    Expected columns: distance_km, elevation_m  (or km, m)
    Returns: list of (distance_km, elevation_m)
    """
    points = []
    try:
        with open(path, newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                dist_key = next((k for k in row if "dist" in k.lower() or k.lower() == "km"), None)
                elev_key = next((k for k in row if "elev" in k.lower() or k.lower() in ("m", "alt")), None)
                if dist_key and elev_key:
                    try:
                        points.append((float(row[dist_key]), float(row[elev_key])))
                    except ValueError:
                        continue
    except Exception as e:
        print(f"⚠️  Could not load elevation CSV: {e}")
    return sorted(points, key=lambda x: x[0])


# ---------------------------------------------------------------------------
# Segment planner
# ---------------------------------------------------------------------------
def _build_segments(race: dict, goal_min: float, vdot: float,
                    elevation_points: list[tuple[float, float]]) -> list[dict]:
    dist_km  = race["distance_km"]
    aid_step = race["aid_every_km"]
    base_pace_sec = goal_min * 60 / dist_km

    # Segment boundaries at the real aid stations (races.json stations_km);
    # even spacing only when none are listed (v1.8.1: ATM [6,12,18] came out
    # as 7/14/21 because dist/len(stations) was used)
    if race.get("stations_km"):
        boundaries = [round(k, 2) for k in race["stations_km"]] + [dist_km]
    else:
        boundaries = []
        km = 0.0
        while km < dist_km:
            km = min(km + aid_step, dist_km)
            boundaries.append(round(km, 2))
        if boundaries[-1] < dist_km:
            boundaries.append(dist_km)

    segments = []
    prev_km = 0.0
    hr_plan = race_hr_plan(dist_km)

    for seg_end in boundaries:
        seg_start = prev_km
        seg_dist  = seg_end - seg_start
        seg_frac  = seg_start / dist_km

        # Elevation grade for this segment
        grade_pct = 0.0
        if len(elevation_points) >= 2:
            def _interp_elev(km_pos: float) -> float:
                if km_pos <= elevation_points[0][0]:
                    return elevation_points[0][1]
                if km_pos >= elevation_points[-1][0]:
                    return elevation_points[-1][1]
                for i in range(len(elevation_points) - 1):
                    d0, e0 = elevation_points[i]
                    d1, e1 = elevation_points[i+1]
                    if d0 <= km_pos <= d1:
                        t = (km_pos - d0) / (d1 - d0) if d1 > d0 else 0
                        return e0 + t * (e1 - e0)
                return 0.0

            e_start = _interp_elev(seg_start)
            e_end   = _interp_elev(seg_end)
            rise_m  = e_end - e_start
            grade_pct = rise_m / (seg_dist * 1000) * 100

        # Grade adjustment
        pace_adj = grade_pct * GRADE_FACTOR if grade_pct > 0 else grade_pct * DOWNHILL_FACTOR

        # Conservative start strategy (made zero-mean below so the plan
        # still adds up to the goal time — v1.8.1: a flat 4:00 projected 4:01)
        conserve_adj = _start_steps(dist_km)[min(3, int(seg_frac * 4))]

        target_pace = base_pace_sec + pace_adj + conserve_adj

        # HR guide = the same zone plan as hr_strategy (race_hr_plan), rising
        # with distance (v1.8.1: a %HRR drift formula reached Z4 on a marathon)
        target_hr = round(hr_plan["lo"] + (hr_plan["hi"] - hr_plan["lo"]) * seg_frac)

        segments.append({
            "segment":         f"km {seg_start:.1f}–{seg_end:.1f}",
            "distance_km":     round(seg_dist, 2),
            "grade_pct":       round(grade_pct, 1),
            "target_pace":     _fmt_pace(target_pace),
            "target_pace_sec": round(target_pace),
            "target_hr":       target_hr,
            "hr_zone":         _hr_zone(target_hr),
            "aid_station":     seg_end < dist_km,
            "cumulative_km":   round(seg_end, 2),
        })
        prev_km = seg_end

    # zero-mean the start/finish strategy over distance → total = goal (flat course)
    if segments and not elevation_points:
        tot = sum(s["target_pace_sec"] * s["distance_km"] for s in segments)
        shift = (tot - goal_min * 60) / dist_km
        for s in segments:
            s["target_pace_sec"] = round(s["target_pace_sec"] - shift)
            s["target_pace"] = _fmt_pace(s["target_pace_sec"])

    return segments


def plan_race(race_key: str, goal_min: float | None, vdot_override: float | None,
              elevation_path: Path | None) -> dict:
    race = RACES[race_key]
    vdot = vdot_override or ATHLETE["vdot"]

    # v1.9: a marathon plan without --goal used the pure VDOT prediction (3:54
    # at VDOT 39) and ignored the athlete's measured endurance factor — the
    # same athlete's real marathons were 17 % slower. Use the personal time.
    lab_min = round(_vdot_to_race_pace(vdot, race["distance_km"]) * race["distance_km"] / 60, 1)
    factor  = float(ATHLETE.get("fm_endurance_factor") or 1.0) if race["distance_km"] >= MARATHON_MIN_KM else 1.0
    personal_min = round(lab_min * factor, 1)
    basis = "goal" if goal_min is not None else ("personal" if factor > 1 else "vdot")
    if goal_min is None:
        # A runner who wants 5:30 is not sent off at 5:06 pace because VDOT allows it.
        own = min((race.get("goal_tiers") or {"A": race.get("default_goal_min") or 0}).values(), default=0)
        if own > personal_min:
            basis = "own_goal"
        goal_min = max(personal_min, own)
        predicted_pace = goal_min * 60 / race["distance_km"]
    else:
        predicted_pace = goal_min * 60 / race["distance_km"]

    elevation_points = []
    if elevation_path and elevation_path.exists():
        elevation_points = _load_elevation_csv(elevation_path)

    segments = _build_segments(race, goal_min, vdot, elevation_points)
    total_sec = sum(s["target_pace_sec"] * s["distance_km"] for s in segments)

    # Heat adjustment (Ely et al. 2007)
    temp_c    = race.get("expected_temp_c")
    heat_pct  = _heat_penalty_pct(temp_c) if temp_c is not None else 0.0
    heat_adj_min = round(goal_min * (1 + heat_pct / 100), 1) if heat_pct > 0 else None

    hr = race_hr_plan(race['distance_km'])
    return {
        "race_name":        race["name"],
        "race_date":        race["date"].isoformat(),
        "distance_km":      race["distance_km"],
        "vdot":             vdot,
        "goal_time":        _fmt_time(goal_min * 60),
        "goal_min":         goal_min,
        "basis":            basis,
        "lab_min":          lab_min,
        "personal_min":     personal_min,
        "endurance_factor": factor,
        "race_goals":       race.get("goal_tiers") or ({"A": race["default_goal_min"]} if race.get("default_goal_min") else {}),
        "projected_finish": _fmt_time(total_sec),
        "target_pace_avg":  _fmt_pace(predicted_pace),
        "has_elevation":    bool(elevation_points),
        "heat_temp_c":      temp_c,
        "heat_pct":         heat_pct,
        "heat_adj_finish":  _fmt_time(heat_adj_min * 60) if heat_adj_min else None,
        "segments":         segments,
        "race_strategy": {
            "start":  f"km 0–{race['distance_km']*0.25:.0f}: start +{_start_steps(race['distance_km'])[0]} sec/km slower",
            "build":  f"km {race['distance_km']*0.25:.0f}–{race['distance_km']*0.75:.0f}: Settle into race pace",
            "finish": f"km {race['distance_km']*0.75:.0f}–{race['distance_km']:.1f}: Negative split — push if HR < {hr['push_below']}",
        },
        "hr_strategy": {
            "rule":   tr(f"Watch HR, not pace — if HR reaches {hr['early_cap']} before km {race['distance_km']*0.75:.0f}, slow down 5–8 sec/km",
                         f"จ้อง HR ไม่ใช่ pace — ถ้า HR แตะ {hr['early_cap']} ก่อน km {race['distance_km']*0.75:.0f} ให้ถอย pace 5–8 sec/km"),
            "target": f"Avg HR: {hr['lo']}–{hr['hi']} bpm ({hr['zone']})",
        },
    }


def _start_steps(distance_km: float) -> tuple:
    return SHORT_STEPS_S if distance_km <= SHORT_RACE_KM else START_STEPS_S


def race_hr_plan(distance_km: float) -> dict:
    """Race HR guide from the athlete's zones (config). LTHR is about one-hour
    race effort, so 5K/10K sit above it, HM ≈ low/mid T zone, FM ≈ upper M zone.
    v2.4: 5K/10K used the HM band, a heart rate too low for the distance."""
    t_lo, t_hi = HR_ZONE_BOUNDS["Z3_T"]
    if distance_km <= SHORT_RACE_KM:
        i_lo, i_hi = HR_ZONE_BOUNDS["Z4_I"]
        top = i_hi if distance_km <= SHORT_FIVE_KM else (i_lo + i_hi) // 2
        return {"lo": i_lo, "hi": top, "early_cap": top, "push_below": top, "zone": "threshold to I zone"}
    m_lo, m_hi = HR_ZONE_BOUNDS["Z2_M"]
    if distance_km >= 30:
        mid = (m_lo + m_hi) // 2
        return {"lo": mid, "hi": m_hi, "early_cap": m_hi, "push_below": mid, "zone": "upper M zone"}
    t_mid = (t_lo + t_hi) // 2
    return {"lo": t_lo, "hi": t_mid, "early_cap": t_mid, "push_below": t_lo, "zone": "low–mid T zone"}


def print_plan(p: dict):
    print(f"\n{'='*60}")
    print(f"🏁 RACE PACE PLAN — {p['race_name']}")
    print(f"   Date: {p['race_date']}  |  VDOT: {p['vdot']}")
    ago = (date.today() - date.fromisoformat(p["race_date"])).days
    if ago > 0:
        print(tr(f"   ⚠️  This race was {ago} days ago — add your next one to races.json",
                 f"   ⚠️  งานนี้ผ่านไปแล้ว {ago} วัน — ใส่งานถัดไปใน races.json"))
    print(f"   Goal: {p['goal_time']}  |  Target: {p['target_pace_avg']}")
    print(tr(f"   Projected finish: {p['projected_finish']}  (sum of the segments below)",
             f"   Projected finish: {p['projected_finish']}  (ผลรวมของ segment ด้านล่าง)"))
    if p["endurance_factor"] > 1:
        print(tr(f"   VDOT alone {_fmt_time(p['lab_min'] * 60)} × endurance factor {p['endurance_factor']:g} = real form today {_fmt_time(p['personal_min'] * 60)}",
                 f"   VDOT ล้วน {_fmt_time(p['lab_min'] * 60)} × endurance factor {p['endurance_factor']:g} "
              f"= ฟอร์มจริงวันนี้ {_fmt_time(p['personal_min'] * 60)}"))
        if p["basis"] == "personal":
            print(tr("   ℹ️  This plan uses your real form today — for a goal-time plan: --goal <minutes>",
                     "   ℹ️  แผนนี้ใช้ฟอร์มจริงวันนี้ — ดูแผนตามเป้า: --goal <นาที>"))
        elif p["goal_min"] < p["personal_min"] - 1:
            print(tr(f"   ⚠️  This goal is {_fmt_time((p['personal_min'] - p['goal_min']) * 60)} min faster than your real form today — use it only after passing the checkpoint",
                     f"   ⚠️  เป้านี้เร็วกว่าฟอร์มจริงวันนี้ {_fmt_time((p['personal_min'] - p['goal_min']) * 60)} นาที "
                  "— ใช้ได้เมื่อผ่าน checkpoint แล้วเท่านั้น"))
    if p["basis"] == "own_goal":
        print(tr(f"   ℹ️  Paced for your own goal. Your form allows about {_fmt_time(p['personal_min'] * 60)}: keep that for the last quarter",
                 f"   ℹ️  วางเพซตามเป้าของคุณ ฟอร์มตอนนี้ไปได้ราว {_fmt_time(p['personal_min'] * 60)}: เก็บแรงส่วนนั้นไว้ช่วงท้าย"))
    if p["race_goals"]:
        print(tr("   Goals in races.json: ",
                 "   เป้าใน races.json: ") + " | ".join(f"{k} {_fmt_time(v * 60)}" for k, v in p["race_goals"].items()))
    if p.get('heat_adj_finish'):
        print(f"   🌡️  Heat-adjusted ({p['heat_temp_c']}°C, +{p['heat_pct']:.0f}%): {p['heat_adj_finish']}  ← realistic")
    if p['has_elevation']:
        print("   📈 Elevation profile loaded")
    print(f"{'='*60}")

    print(f"\n📋 Race Strategy:")
    for v in p['race_strategy'].values():
        print(f"   {v}")

    print(f"\n❤️  HR Strategy:")
    print(f"   {p['hr_strategy']['rule']}")
    print(f"   {p['hr_strategy']['target']}")

    print(f"\n📏 Segment Plan:")
    print(f"   {'Segment':<18} {'Dist':>5} {'Grade':>6} {'Pace':>9} {'HR':>5} {'Zone':<7} {'Aid'}")
    print(f"   {'-'*60}")
    for s in p['segments']:
        aid       = "💧" if s['aid_station'] else ""
        grade_str = f"{s['grade_pct']:+.1f}%" if s['grade_pct'] != 0 else "flat"
        print(f"   {s['segment']:<18} {s['distance_km']:>4.1f}km "
              f"{grade_str:>6} {s['target_pace']:>9} "
              f"{s['target_hr']:>4}bpm {s['hr_zone']:<7} {aid}")

    print(f"\n{'='*60}\n")


def main():
    parser = argparse.ArgumentParser(description="Race Pace Planner")
    from race_registry import active_race_key
    _ak = active_race_key()
    _default_race = _ak if _ak in RACES else next(iter(RACES), None)   # active A-race, not the first key
    parser.add_argument("--race",      choices=list(RACES.keys()), default=_default_race)
    parser.add_argument("--goal",      type=float, default=None,
                        help="Goal time in minutes (e.g. 110 for 1:50)")
    parser.add_argument("--vdot",      type=float, default=None)
    parser.add_argument("--elevation", type=Path,  default=None,
                        help="Path to elevation CSV (distance_km, elevation_m)")
    parser.add_argument("--json",      action="store_true")
    args = parser.parse_args()

    p = plan_race(args.race, args.goal, args.vdot, args.elevation)

    if args.json:
        print(json.dumps(p, ensure_ascii=False, indent=2))
    else:
        print_plan(p)


if __name__ == "__main__":
    main()
