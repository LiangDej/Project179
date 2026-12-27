#!/usr/bin/env python3
"""
heat_acclimation.py — TRIMP heat-adjusted training load + heat-acclimation transition tracker

Science:
  - TRIMP (Bannister 1991): duration_min × HR_ratio × e^(b × HR_ratio)
    where HR_ratio = (avgHR - RHR) / (maxHR - RHR), b=1.92 (men), 1.67 (women)
  - Heat-adjusted TRIMP: TRIMP × WBGT_multiplier
    WBGT from your home city's monthly climate (Stull 2011 approximation)
  - Heat acclimation: substantial adaptation ~10–14 days heat exposure
    (Nielsen & Nybo 2003; Lorenzo et al. 2010)
  - Acclimation decay: ~50% retained at 2 weeks, lost by 4 weeks
    (Pandolf 1988; Armstrong & Maresh 1991)
  - Plasma volume: ~8–10% expansion (Convertino 1991). Performance benefit is
    solid IN THE HEAT (~4-7%, Periard 2015); cool-condition carry-over (e.g. Fuji
    in Dec) is CONTESTED (Lorenzo 2010 found ~3%; Karlsen/Keiser 2015 found none).
    (Convertino 1991; Lorenzo et al. 2010)

Usage:
    python3 heat_acclimation.py                  # current acclimation status
    python3 heat_acclimation.py --days 60        # 60-day window
    python3 heat_acclimation.py --race-plan      # (kept for compatibility)
"""

import sys, os, json, math, argparse
from datetime import date, timedelta
from pathlib import Path
from i18n import tr

TOOLS_DIR = Path(__file__).parent
BASE_DIR  = TOOLS_DIR.parent
COACH_MCP = BASE_DIR.parent / "skills" / "garmin_coach_mcp"

sys.path.insert(0, str(TOOLS_DIR))
sys.path.insert(0, str(COACH_MCP))

from config import ATHLETE  # noqa: E402
from coach_rules import RULES  # noqa: E402

HEAT = RULES["heat"]

CACHE_DIR  = Path(__file__).resolve().parent.parent / "wellness"

RHR = ATHLETE["rhr"]
MHR = ATHLETE["mhr"]

# Race date — SINGLE SOURCE: races.json (active race).
try:
    from race_registry import active_race
    _RACE = active_race()
    RACE_DATE = date.fromisoformat(_RACE["date"])
    RACE_NAME = _RACE.get("name", "A-race")
    RACE_TEMP = _RACE.get("expected_temp_c")
except Exception:
    print("❌ race_registry unavailable — check GarminRawData/races.json exists and is valid")
    print("   Fix: cp GarminRawData/races.example.json GarminRawData/races.json")
    sys.exit(1)

# ---------------------------------------------------------------------------
# Monthly WBGT at your home city and running hour (Stull 2011 approx)
# ---------------------------------------------------------------------------
# Derived from athlete.json home (climate.py) + Stull WBGT
# (weather_adjuster.calc_wbgt) — was a separate hand-typed table (v1.8.1).
from activity_loader import INDOOR_RUN_TYPES  # noqa: E402
from climate import home_name, month_climate  # noqa: E402
from weather_adjuster import calc_wbgt  # noqa: E402
HOME_WBGT = {m: round(calc_wbgt(c[0], c[1]), 1) for m in range(1, 13) if (c := month_climate(m))}
HEAT_WBGT = 21.0     # below this a run is no heat exposure
COOL_RACE_C = 20.0   # race expected below this → acclimation not race-relevant

# WBGT → heat stress multiplier for TRIMP
# Below 21°C (temperate): no heat stress bonus
# Above 28°C: significant cardiovascular strain
def wbgt_multiplier(wbgt: float) -> float:
    if wbgt < HEAT_WBGT:
        return 1.0
    elif wbgt < 24:
        return 1.08 + (wbgt - 21) / 3 * 0.07   # 1.08–1.15
    elif wbgt < 27:
        return 1.15 + (wbgt - 24) / 3 * 0.10   # 1.15–1.25
    else:
        return min(1.35, 1.25 + (wbgt - 27) * 0.05)


# ---------------------------------------------------------------------------
# TRIMP (Bannister 1991; separate factors for men and women)
# ---------------------------------------------------------------------------
def calc_trimp(avg_hr: float, duration_sec: float) -> float:
    if avg_hr <= RHR or duration_sec <= 0:
        return 0.0
    hrr_denom = MHR - RHR
    if hrr_denom <= 0:
        return 0.0
    hr_ratio = (avg_hr - RHR) / hrr_denom
    hr_ratio  = max(0.0, min(hr_ratio, 1.0))
    dur_min  = duration_sec / 60.0
    a, b = (0.86, 1.67) if ATHLETE.get("sex") == "female" else (0.64, 1.92)
    # divided by the men's factor: the 100/200 thresholds were set on that scale
    return round(dur_min * hr_ratio * a / 0.64 * math.exp(b * hr_ratio), 1)


# ---------------------------------------------------------------------------
# Acclimation score: rolling 14-day weighted sum of heat TRIMP
# Weights decay linearly with age (day 1 = weight 1.0, day 14 = 0.07)
# Threshold for "well acclimated": score ≥ 200 heat-TRIMP points
# ---------------------------------------------------------------------------
ACCL_THRESHOLD_GOOD = 200   # well acclimated
ACCL_THRESHOLD_FAIR = 100   # partial acclimation

def acclimation_score(daily_heat_trimp: dict[str, float], as_of: date, window: int = 14) -> float:
    total = 0.0
    for i in range(window):
        d     = as_of - timedelta(days=i)
        ds    = str(d)
        htrimp = daily_heat_trimp.get(ds, 0.0)
        weight = (window - i) / window   # linear decay, today=1.0, oldest=1/14
        total += htrimp * weight
    return round(total, 1)


# ---------------------------------------------------------------------------
# Acclimation decay after last heat exposure
# Pandolf 1988: ~50% loss at 14 days, near-complete at 28+ days
# ---------------------------------------------------------------------------
def acclimation_retained(days_since_heat: int, peak_score: float) -> float:
    if days_since_heat <= 0:
        return peak_score
    decay = math.exp(-days_since_heat / 20.0)  # τ≈20 days
    return round(peak_score * decay, 1)


# ---------------------------------------------------------------------------
# Load activities and compute daily heat-adjusted TRIMP
# ---------------------------------------------------------------------------
def load_heat_trimp(days: int = 90) -> dict[str, dict]:
    today  = date.today()
    cutoff = today - timedelta(days=days)

    from activity_loader import load_activities_merged
    acts = load_activities_merged()

    daily: dict[str, dict] = {}

    for a in acts:
        ts = a.get("startTimeLocal", "")[:10]
        if not ts:
            continue
        try:
            d = date.fromisoformat(ts)
        except ValueError:
            continue
        if d < cutoff:
            continue

        if (a.get("activityType") or {}).get("typeKey") in INDOOR_RUN_TYPES:
            continue   # indoor treadmill: no outdoor heat stress (v1.8.1)
        avg_hr   = a.get("averageHR", 0) or 0
        dur_sec  = a.get("duration", 0) or 0
        trimp    = calc_trimp(avg_hr, dur_sec)

        wbgt     = HOME_WBGT.get(d.month)          # None: no home city, heat unknown
        mult     = wbgt_multiplier(wbgt) if wbgt is not None else 1.0
        h_trimp  = round(trimp * mult, 1)
        bonus    = round(h_trimp - trimp, 1)

        ds = str(d)
        if ds not in daily:
            daily[ds] = {"trimp": 0.0, "h_trimp": 0.0, "wbgt": wbgt,
                         "mult": mult, "bonus": 0.0, "sessions": 0}   # was init to bonus then += (double count)
        daily[ds]["trimp"]    += trimp
        daily[ds]["h_trimp"]  += h_trimp
        daily[ds]["bonus"]    += bonus
        daily[ds]["sessions"] += 1

    return daily


# ---------------------------------------------------------------------------
# Main analysis function for API and CLI
# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# Main analysis function for API and CLI
# ---------------------------------------------------------------------------
def analyze(days: int = 60) -> dict:
    today = date.today()
    daily = load_heat_trimp(days)

    # Build daily heat_trimp lookup (date_str -> h_trimp)
    # Only days warm enough to adapt to: seven winter runs in London are not heat training.
    daily_ht = {ds: v["h_trimp"] for ds, v in daily.items() if (v["wbgt"] or 0) >= HEAT_WBGT}

    # Current acclimation score (14-day window)
    score_now = acclimation_score(daily_ht, today, window=14)

    # Status needs load AND repeated exposure: one long race effort scored
    # "well acclimated" after a month on an air-conditioned treadmill (Dec 2026).
    sessions_14d = sum(str(today - timedelta(days=i)) in daily_ht for i in range(14))   # days, not files
    if score_now >= ACCL_THRESHOLD_GOOD and sessions_14d >= HEAT["sessions_good"]:
        accl_status = "Well acclimated"
    elif score_now >= ACCL_THRESHOLD_FAIR and sessions_14d >= HEAT["sessions_fair"]:
        accl_status = "Partially acclimated"
    else:
        accl_status = "Minimal acclimation"

    # Rolling 7-day plain TRIMP and heat TRIMP
    trimp_7d   = sum(daily.get(str(today - timedelta(days=i)), {}).get("trimp",   0) for i in range(7))
    h_trimp_7d = sum(daily.get(str(today - timedelta(days=i)), {}).get("h_trimp", 0) for i in range(7))
    heat_bonus_7d = round(h_trimp_7d - trimp_7d, 1)

    exposure = min(1.0, sessions_14d / HEAT["sessions_good"])
    pv_benefit = min(10.0, score_now / ACCL_THRESHOLD_GOOD * 10) * exposure

    # Pace protection = how much of the heat pace penalty acclimation offsets.
    # Evidence: heat acclimation reliably improves performance IN THE HEAT by ~4-7%
    # and lowers cardiovascular strain (Periard 2015; Lorenzo 2010). We scale to a
    # conservative max ~4% "protection" (offsetting part of the 6-8% heat penalty),
    # NOT 7% — the larger figures and any cool-condition carry-over are contested
    # (Karlsen 2015 / Keiser 2015 found no cool-weather transfer once PV normalized).
    pv_perf    = round(pv_benefit * 0.4, 1)   # up to ~4% heat pace protection

    # Weekly history (8 weeks)
    history = []
    for w_offset in range(7, -1, -1):
        ws     = today - timedelta(days=today.weekday() + w_offset * 7)
        w_trimp = sum(daily.get(str(ws + timedelta(days=i)), {}).get("trimp",   0) for i in range(7))
        w_htrimp= sum(daily.get(str(ws + timedelta(days=i)), {}).get("h_trimp", 0) for i in range(7))
        w_wbgt  = HOME_WBGT.get(ws.month)
        w_bonus = round(w_htrimp - w_trimp, 1)
        history.append({
            "week_start": str(ws),
            "trimp": round(w_trimp, 1),
            "h_trimp": round(w_htrimp, 1),
            "bonus": w_bonus,
            "wbgt": w_wbgt,
            "is_current": w_offset == 0
        })

    days_to_race  = (RACE_DATE - today).days

    # Hot race at home: adaptation is kept (still training in the heat).
    # Cool race (expected < COOL_RACE_C): heat adaptation is not what limits
    # the race — report it decaying instead of "100 % retained" (v1.8.1).
    cool_race = RACE_TEMP is not None and float(RACE_TEMP) < COOL_RACE_C
    score_race_day = acclimation_retained(max(0, days_to_race), score_now) if cool_race else score_now
    pv_race = min(10.0, score_race_day / ACCL_THRESHOLD_GOOD * 10) * exposure
    pv_race_perf = round(pv_race * 0.4, 1)  # heat pace protection (conservative)

    # Phase recommendations for Hot Weather Maintenance
    phases = []
    if days_to_race > 28:
        phases.append({
            "range": f"Now–{str(RACE_DATE - timedelta(days=28))[:10]}",
            "desc": "Train normally — maintain heat exposure passively/actively",
            "status": "normal"
        })
        phases.append({
            "range": "Last 4 weeks at home",
            "desc": "Maintain 1-2 saunas/week (20min post-run) to protect stroke volume",
            "status": "sauna_active"
        })
    else:
        phases.append({
            "range": f"Now–{str(RACE_DATE - timedelta(days=7))[:10]}",
            "desc": "Active heat maintenance — 1-2 saunas/week post-run",
            "status": "sauna_active"
        })

    phases.append({
        "range": f"{str(RACE_DATE - timedelta(days=7))[:10]}–{RACE_DATE}",
        "desc": "Taper & Maintain — light heat run, stay highly hydrated",
        "status": "taper"
    })
    phases.append({
        "range": str(RACE_DATE),
        "desc": "Race day — Full heat pace protection active, lower cardiovascular strain",
        "status": "race"
    })

    return {
        "cool_race":      cool_race,
        "as_of": str(today),
        "score": score_now,
        "status": accl_status,
        "sessions_14d": sessions_14d,
        "trimp_7d": round(trimp_7d, 1),
        "h_trimp_7d": round(h_trimp_7d, 1),
        "heat_bonus_7d": heat_bonus_7d,
        "pv_benefit": round(pv_benefit, 1),
        "pv_perf": pv_perf,
        "days_to_race": days_to_race,
        "score_race_day": score_race_day,
        "pv_race": round(pv_race, 1),
        "pv_race_perf": pv_race_perf,
        "history": history,
        "phases": phases
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--days",      type=int, default=60)
    parser.add_argument("--race-plan", action="store_true",
                        help="(kept for compatibility — the race plan is always shown)")
    args = parser.parse_args()

    if not HOME_WBGT:
        print(tr("ℹ️  Heat tracking needs your city: python scripts/set_home.py \"City, XX\"",
                 "ℹ️  ต้องตั้งเมืองที่ซ้อมก่อน: python scripts/set_home.py \"City, XX\""))
        return
    r = analyze(args.days)

    status_emoji = {"Well": "🟢", "Partially": "🟡"}.get(r["status"].split()[0], "🔴")

    print("=" * 65)
    print(f"🌡️  HEAT ACCLIMATION TRACKER — {r['as_of']}")
    print(f"   {home_name()} training → Race Day ({RACE_DATE})")
    print("=" * 65)
    print()

    print(f"📊 Current Status:")
    print(f"   Acclimation score (14d) : {r['score']}  {status_emoji} {r['status']}")
    print(tr(f"   Outdoor runs in 14 days : {r['sessions_14d']} days  (needs ≥{HEAT['sessions_good']} to count as heat-adapted)",
             f"   วิ่ง outdoor ใน 14 วัน   : {r["sessions_14d"]} วัน  (ต้องมี ≥{HEAT['sessions_good']} ถึงนับว่าชินร้อน)"))
    print(f"   TRIMP 7d (plain)        : {r['trimp_7d']:.0f}")
    print(f"   TRIMP 7d (heat-adj)     : {r['h_trimp_7d']:.0f}  (+{r['heat_bonus_7d']:.0f} heat bonus)")
    print()

    print(f"💓 Cardiovascular Protection:")
    print(f"   Estimated PV expansion  : ~{r['pv_benefit']:.1f}%  (target ~8–10%)")
    print(f"   Heat pace protection    : ~+{r['pv_perf']:.1f}% in hot races (offsets part of 6–8% heat penalty)")
    print(tr(f"      ℹ️  The benefit is clear only for hot races — for a cool A-race the carry-over is still debated (~0–3%)",
             f"      ℹ️  benefit ชัดเจนเฉพาะแข่งร้อน — ถ้า A-race เป็นแข่งอากาศเย็น carry-over ยังถกเถียงอยู่ (~0–3%)"))
    print()

    print(f"📅 Weekly Heat Load (last 8 weeks):")
    print(tr(f"   {'week':<12} {'TRIMP':>7} {'Heat-TRIMP':>11} {'Bonus':>7}  WBGT",
             f"   {'สัปดาห์':<12} {'TRIMP':>7} {'Heat-TRIMP':>11} {'Bonus':>7}  WBGT"))
    print(f"   {'─'*50}")
    
    # Display in reverse for correct chronology
    for item in reversed(r["history"]):
        cur_tag = " ◄ current" if item["is_current"] else ""
        print(f"   {item['week_start']:<12} {item['trimp']:>7.0f} {item['h_trimp']:>11.0f} {item['bonus']:>7.1f}  {item['wbgt']}°C{cur_tag}")

    print()

    if True:   # always show the race plan
        print(f"🏃‍♂️ {RACE_NAME} — Heat Acclimation Plan:")
        print(f"   Days to race          : {r['days_to_race']}d ({RACE_DATE})")
        print(f"   Acclimation score now : {r['score']}")
        if r["cool_race"]:
            print(tr(f"   Score on race day     : ~{r['score_race_day']:.0f}  (cool course {RACE_TEMP}°C — heat acclimation is not the limiter, natural decay)",
                     f"   Score on race day     : ~{r['score_race_day']:.0f}  (สนามเย็น {RACE_TEMP}°C — heat acclimation ไม่ใช่ตัวจำกัด, decay ตามธรรมชาติ)"))
        else:
            print(tr(f"   Score on race day     : ~{r['score_race_day']:.0f}  (still training in heat → maintained)",
                     f"   Score on race day     : ~{r['score_race_day']:.0f}  (ยังซ้อมในอากาศร้อน → คงไว้ได้)"))
        print()

        print(f"   Pace protection on race day : ~+{r['pv_race_perf']:.1f}% pace protection")
        print()

        # Phase recommendations
        print(f"   📋 Phase Recommendations:")
        for phase in r["phases"]:
            print(f"   {phase['range']:<21} : {phase['desc']}")
        print()

        print(f"   ⚠️  Key insight (Lorenzo 2010):")
        print(f"      Heat training protects against cardiovascular drift & sweat rate dehydration in a hot local race.")
        print(f"      This adaptation keeps heart rate stable and prevents severe performance decay under heat.")

    print("=" * 65)


if __name__ == "__main__":
    main()
