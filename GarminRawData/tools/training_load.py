#!/usr/bin/env python3
"""
training_load.py — ATL / CTL / TSB Performance Management Chart (PMC)

คำนวณ Training Load ด้วย Exponential Weighted Moving Average (TrainingPeaks model):
  CTL (Chronic Training Load, τ=42 วัน)  = Fitness
  ATL (Acute Training Load,   τ=7  วัน)  = Fatigue
  TSB (Training Stress Balance)           = Form = CTL - ATL

hrTSS formula (HR-based, ไม่ใช่ Power-based):
  Intensity Factor = (avgHR - RHR) / (T-HR_threshold - RHR)
  hrTSS = duration_hours × IF² × 100

Usage:
    python3 training_load.py               # แสดง 42 วันล่าสุด
    python3 training_load.py --days 90     # ดูย้อนหลัง 90 วัน
    python3 training_load.py --race-plan   # แสดง CTL target สำหรับ A-race ปัจจุบัน
"""

import sys
import json
import math
import argparse
from pathlib import Path
from datetime import date, timedelta
from i18n import tr

BASE_DIR = Path(__file__).parent.parent
sys.path.append(str(BASE_DIR.parent / "skills" / "garmin_coach_mcp"))
from config import ATHLETE, HR_ZONE_BOUNDS  # noqa: E402

RHR = ATHLETE["rhr"]
MHR = ATHLETE["mhr"]
# hrTSS IF=1.0 must sit AT lactate threshold (LTHR), per the TrainingPeaks
# hrTSS definition. Was the bottom of the T zone (174) — that inflated every
# TSS by ((LTHR-RHR)/(174-RHR))² ≈ +14%, so CTL/ATL were on a private scale
# (2026-11-17 review fix). Trends are unchanged; absolute CTL drops ~12-13%.
T_HR = ATHLETE["lthr"]

# Exponential decay constants
K_CTL = 1 - math.exp(-1 / 42)   # τ = 42 days (Fitness)
K_ATL = 1 - math.exp(-1 / 7)    # τ = 7  days (Fatigue)


def load_activities():
    """Runs + cardio cross-training (file + live) — PMC is physiological load,
    so an elliptical session counts (v1.8; was runs only)."""
    from activity_loader import load_load_activities
    return load_load_activities()


def calc_hr_tss(act):
    """Calculate HR-based TSS for a single activity."""
    avg_hr  = act.get("averageHR", 0) or 0
    dur_sec = act.get("duration", 0) or 0
    if avg_hr <= RHR or dur_sec == 0:
        return 0.0
    hrr_denom = T_HR - RHR
    if hrr_denom <= 0:
        return 0.0
    intensity = (avg_hr - RHR) / hrr_denom
    tss = (dur_sec / 3600) * (intensity ** 2) * 100
    return round(tss, 1)


def daily_tss_map(activities, start_date, end_date):
    """Build {date_str: total_tss} for every day in range."""
    tss_map = {}
    cur = start_date
    while cur <= end_date:
        ds = cur.strftime("%Y-%m-%d")
        day_acts = [a for a in activities if a.get("startTimeLocal", "")[:10] == ds]
        tss_map[ds] = round(sum(calc_hr_tss(a) for a in day_acts), 1)
        cur += timedelta(days=1)
    return tss_map


def calc_pmc(tss_map, start_date, end_date):
    """
    Calculate CTL, ATL, TSB series using PMC exponential model.
    Returns list of (date_str, tss, ctl, atl, tsb) tuples.
    """
    ctl = 0.0
    atl = 0.0
    result = []

    cur = start_date
    while cur <= end_date:
        ds  = cur.strftime("%Y-%m-%d")
        tss = tss_map.get(ds, 0.0)

        ctl = ctl * (1 - K_CTL) + tss * K_CTL
        atl = atl * (1 - K_ATL) + tss * K_ATL
        tsb = ctl - atl

        result.append((ds, tss, round(ctl, 1), round(atl, 1), round(tsb, 1)))
        cur += timedelta(days=1)

    return result


# ACWR (Williams et al. 2017, BJSM 51:209): EWMA with λ = 2/(N+1), acute N=7,
# chronic N=28 — the windows the 0.8–1.3 / 1.5 thresholds (Gabbett 2016) were
# derived on. NOT ATL/CTL (τ 7/42): a 42-day chronic window reads lower ratios.
ACWR_ACUTE_N, ACWR_CHRONIC_N = 7, 28


def ewma_acwr(activities=None, today=None, warmup_days: int = 120):
    """(acwr, acute, chronic) from daily hrTSS (runs + cardio cross-training)."""
    today = today or date.today()
    activities = activities if activities is not None else load_activities()
    start = today - timedelta(days=warmup_days)
    tss = daily_tss_map(activities, start, today)
    la, lc = 2 / (ACWR_ACUTE_N + 1), 2 / (ACWR_CHRONIC_N + 1)
    a = c = 0.0
    cur = start
    while cur <= today:
        x = tss.get(cur.strftime("%Y-%m-%d"), 0.0)
        a = x * la + (1 - la) * a
        c = x * lc + (1 - lc) * c
        cur += timedelta(days=1)
    return (round(a / c, 2) if c > 0 else None), round(a, 1), round(c, 1)


# Warmup so CTL (42-day EWMA) effectively fully converges (~5×τ) before 'today'.
# FIXED start (not stacked on display window) → every tool gets IDENTICAL CTL/ATL/TSB.
PMC_WARMUP_DAYS = 200


def compute_current_pmc(activities=None, today=None, display_days=0):
    """Canonical PMC series ending today — SINGLE SOURCE of CTL/ATL/TSB for all tools.

    The seed start is fixed at today-PMC_WARMUP_DAYS (expanded only if a caller
    needs a display window longer than that), so the CTL/ATL/TSB AT TODAY is the
    same number no matter who calls it. Returns list of (date_str, tss, ctl, atl, tsb).
    """
    if today is None:
        today = date.today()
    if activities is None:
        activities = load_activities()
    lookback = max(PMC_WARMUP_DAYS, display_days + 60)
    start = today - timedelta(days=lookback)
    return calc_pmc(daily_tss_map(activities, start, today), start, today)


def pmc_confidence(activities, today=None):
    """How many days of real activity history exist, and whether CTL/TSB
    should be trusted yet. CTL is a 42-day EWMA — a fresh clone that's only
    synced 1-2 weeks of Garmin history will show an artificially low CTL and
    an inflated TSB (often +20 to +30), which reads as "very fit, fully
    rested" when it really just means "not enough data yet" — that's an easy
    way to prescribe a much harder week than the athlete can actually handle.
    Returns (days_of_history, confidence, warning_or_None).
    """
    if today is None:
        today = date.today()
    dates = []
    for a in activities:
        d = a.get("startTimeLocal") or a.get("date")
        if d:
            try:
                dates.append(date.fromisoformat(str(d)[:10]))
            except Exception:
                pass
    if not dates:
        return 0, "NONE", tr("⚠️  No activity history at all — CTL/ATL/TSB mean nothing yet; use RPE/pace instead",
                             "⚠️  ไม่พบ activity history เลย — CTL/ATL/TSB ยังไม่มีความหมาย ให้ดู RPE/pace แทน")
    days_history = (today - min(dates)).days
    if days_history < 14:
        return days_history, "LOW", (
            tr(f"⚠️  Only {days_history} days of history — CTL/TSB are not reliable yet (they need ~42 days to settle). Do not prescribe from these numbers; use RPE/pace/BB for now",
               f"⚠️  มีประวัติแค่ {days_history} วัน — CTL/TSB ยังไม่น่าเชื่อถือเลย "
            f"(ต้องการ ~42 วันขึ้นไปถึงจะเริ่มนิ่ง) อย่าเพิ่ง prescribe จากตัวเลขพวกนี้ ให้ดู RPE/pace/BB แทนไปก่อน")
        )
    elif days_history < 42:
        return days_history, "WARMUP", (
            tr(f"🟡 {days_history}/42 days of history — CTL has not fully converged; it probably still reads below your real fitness, so do not worry if it looks low",
               f"🟡 มีประวัติ {days_history}/42 วัน — CTL ยังไม่ converge เต็มที่ "
            f"ตัวเลขน่าจะยังต่ำกว่าความฟิตจริง อย่าตกใจถ้า CTL ดูต่ำ")
        )
    return days_history, "OK", None


def tsb_label(tsb):
    """Classify TSB (Form) into training state."""
    if tsb > 25:
        return tr("🏁 Race Ready — fit and rested", "🏁 Race Ready — พร้อมแข่ง ร่างกายฟิตและพัก")
    elif tsb > 10:
        return tr("✅ Fresh — rested, good for Quality", "✅ Fresh — พักพอ เหมาะซ้อม Quality")
    elif tsb > 0:
        return tr("🟢 Neutral — balanced, train as normal", "🟢 Neutral — สมดุล ซ้อมได้ตามปกติ")
    elif tsb > -10:
        return tr("🟡 Productive — building fitness, acceptable", "🟡 Productive — Fitness กำลังสร้าง ยอมรับได้")
    elif tsb > -25:
        return tr("⚠️  Overreaching — fatigue building up, cut volume",
                  "⚠️  Overreaching — เริ่มล้าสะสม ลด Volume ลง")
    else:
        return tr("🔴 Overtraining — rest now, stop hard training", "🔴 Overtraining — พักทันที หยุดซ้อมหนัก")


def print_pmc_table(pmc_series, lookback=14):
    """Print the last N days of PMC data."""
    recent = pmc_series[-lookback:] if len(pmc_series) > lookback else pmc_series
    print(f"\n{'─'*65}")
    print(f"  {'Date':<12} {'TSS':>6} {'CTL':>7} {'ATL':>7} {'TSB':>7}  State")
    print(f"{'─'*65}")
    for ds, tss, ctl, atl, tsb in recent:
        state = "→ Today" if ds == date.today().strftime("%Y-%m-%d") else ""
        tsb_color = "+" if tsb >= 0 else ""
        print(f"  {ds:<12} {tss:>6.1f} {ctl:>7.1f} {atl:>7.1f} {tsb_color}{tsb:>6.1f}  {state}")
    print(f"{'─'*65}")


def race_plan_targets():
    """Display CTL targets needed to hit the current A-race goal."""
    try:
        from race_registry import active_race
        _race = active_race()
        _title = f"{_race['name']} — CTL Targets"
        if _race.get("goal_label"):
            _title += f" ({_race['goal_label']})"
    except Exception:
        _title = "RACE PLAN — CTL Targets"
    print(tr(f"""
{'='*65}
🏁 {_title}
{'='*65}
  Phase              | Target CTL | Justification
  ─────────────────────────────────────────────────
  Base Building      | 55–65      | Aerobic foundation
  Quality Phase      | 65–75      | Lactate threshold work
  Race Specific      | 70–80      | Peak load before taper
  Taper (10d before) | 55–65      | TSB +10 to +25 = Race Ready
  Race Day           | 60–70      | CTL maintained, ATL drops
  ─────────────────────────────────────────────────
  Notes:
  • Build CTL by no more than +3–5 a week (JD: add volume in steps, hold each 3–4 weeks)
  • If TSB stays below -30 for 2 weeks → cut volume at once
  • Target Race Day TSB: +10 to +25 (fresh, not sluggish)
{'='*65}""",
             f"""
{'='*65}
🏁 {_title}
{'='*65}
  Phase              | Target CTL | Justification
  ─────────────────────────────────────────────────
  Base Building      | 55–65      | Aerobic foundation
  Quality Phase      | 65–75      | Lactate threshold work
  Race Specific      | 70–80      | Peak load before taper
  Taper (10d before) | 55–65      | TSB +10 to +25 = Race Ready
  Race Day           | 60–70      | CTL maintained, ATL drops
  ─────────────────────────────────────────────────
  Notes:
  • สร้าง CTL ไม่เกิน +3–5 ต่อสัปดาห์ (JD: เพิ่ม volume ทีละขั้น คงระดับ 3–4 สัปดาห์)
  • ถ้า TSB ต่ำกว่า -30 ต่อเนื่อง 2 สัปดาห์ → ลด Volume ทันที
  • Target Race Day TSB: +10 ถึง +25 (Fresh แต่ไม่ sluggish)
{'='*65}"""))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--days",      type=int, default=42,
                        help=tr("number of days in the PMC table (default: 42)",
                                "จำนวนวันที่แสดงใน PMC table (default: 42)"))
    parser.add_argument("--race-plan", action="store_true",
                        help=tr("show CTL targets for the current A-race",
                                "แสดง CTL target สำหรับ A-race ปัจจุบัน"))
    args = parser.parse_args()

    activities = load_activities()
    today      = date.today()

    # Canonical PMC (shared warmup → matches season_summary/daily_brief exactly)
    display_days = args.days
    pmc_series   = compute_current_pmc(activities, today, display_days=display_days)

    # Latest values
    _, tss_today, ctl, atl, tsb = pmc_series[-1]
    state = tsb_label(tsb)

    print(f"\n{'='*65}")
    print(f"📈 TRAINING LOAD — PMC Report ({today})")
    print(f"{'='*65}")

    _, _confidence, _warning = pmc_confidence(activities, today)
    if _warning:
        print(f"\n  {_warning}")

    print(f"\n  🏋️  CTL (Fitness)  : {ctl:6.1f}")
    print(f"  ⚡ ATL (Fatigue)  : {atl:6.1f}")
    print(f"  🎯 TSB (Form)     : {tsb:+6.1f}   {state}")
    print(f"  📊 TSS Today      : {tss_today:6.1f}")

    # Trend: CTL change over last 7 days
    if len(pmc_series) >= 8:
        ctl_7d_ago = pmc_series[-8][2]
        ctl_delta  = ctl - ctl_7d_ago
        arrow = "↑" if ctl_delta > 0 else "↓"
        print(f"  📈 CTL 7-day Δ   : {arrow}{abs(ctl_delta):.1f}  ", end="")
        if ctl_delta > 5:
            print(tr("⚠️  Rising too fast — risk of overreaching", "⚠️  เพิ่มเร็วเกินไป — เสี่ยง Overreaching"))
        elif ctl_delta < -5:
            print(tr("ℹ️  Falling fast — normal in taper/recovery", "ℹ️  ลดลงเร็ว — ปกติช่วง taper/recovery"))
        elif ctl_delta > 0:
            print(tr("✅ Building fitness safely", "✅ กำลังสร้าง Fitness อย่างปลอดภัย"))
        else:
            print(tr("🔵 CTL is falling (taper or recovery this week)",
                     "🔵 CTL ลดลง (Taper หรือ Recovery สัปดาห์นี้)"))

    print_pmc_table(pmc_series, lookback=min(args.days, len(pmc_series)))

    # Next race countdown
    from datetime import datetime as dt
    try:
        from race_registry import list_races
        races = [(r["name"], date.fromisoformat(r["date"]))
                 for _, r in list_races(active_only=True)]
    except Exception:
        races = []
    print("\n  🏁 Race Countdown:")
    for name, rdate in races:
        delta = (rdate - today).days
        if delta >= 0:
            # Predict CTL on race day (rough: assume daily TSS continues)
            recent_tss = [row[1] for row in pmc_series[-7:]]
            avg_7d_tss = sum(recent_tss) / len(recent_tss) if recent_tss else 0
            # Simple forward projection (flat load)
            proj_ctl = ctl
            proj_atl = atl
            for _ in range(delta):
                proj_ctl = proj_ctl * (1 - K_CTL) + avg_7d_tss * K_CTL
                proj_atl = proj_atl * (1 - K_ATL) + avg_7d_tss * K_ATL
            proj_tsb = proj_ctl - proj_atl
            print(tr(f"     {name}: {delta} days | proj CTL {proj_ctl:.1f} | TSB {proj_tsb:+.1f} {tsb_label(proj_tsb)[:20]}",
                     f"     {name}: {delta} วัน | proj CTL {proj_ctl:.1f} | TSB {proj_tsb:+.1f} {tsb_label(proj_tsb)[:20]}"))

    if args.race_plan:
        race_plan_targets()

    print(f"\n{'='*65}\n")


if __name__ == "__main__":
    main()
