#!/usr/bin/env python3
"""
weekly_load_report.py — JD Analytics Toolkit (P2)
สรุป Training Load รายสัปดาห์: Volume, Easy/Quality Ratio, TSS
Usage:
    python3 weekly_load_report.py
    python3 weekly_load_report.py --weeks 4
"""

from __future__ import annotations

import json
import argparse
import sys
import logging
from pathlib import Path
from datetime import date, timedelta
from i18n import tr

BASE_DIR = Path(__file__).parent.parent
sys.path.append(str(BASE_DIR.parent / "skills" / "garmin_coach_mcp"))
sys.path.append(str(Path(__file__).parent))   # tools dir — for shared training_load import

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger("weekly-load-report")

try:
    from garmin_client import get_client as get_garmin_client
except ImportError:
    get_garmin_client = None
    logger.warning("Could not import get_garmin_client from garmin_client.py — BB data unavailable")

from config import ATHLETE, ZONE_PCT, HR_ZONE_BOUNDS, VDOT_PACES  # noqa: E402
from jd_rules import check_long_run  # noqa: E402

# JD mileage progression (Daniels): raise weekly volume by at most ~1 mile
# (1.6 km) per running session per week, and only after 3–4 weeks at a level.
JD_STEP_KM_PER_SESSION = 1.6
from training_load import calc_hr_tss  # noqa: E402  — single source of truth for TSS

HEALTH_CACHE = BASE_DIR / "wellness"


def load_activities():
    """File history + live Garmin overlay (กัน volume ขาดตอนไฟล์ยังไม่ sync) — shared loader."""
    from activity_loader import load_activities_merged
    return load_activities_merged()


def load_quality_map() -> dict:
    """{activity_id: zone} (and {date: zone} fallback for rows without an id)
    from the quality log — overrides HR classification. Keyed by activity so
    two runs on one day don't collide (v1.8.1)."""
    try:
        from session_logger import load_quality_log   # single log (v1.7.1)
        sessions = load_quality_log()
        result = {}
        for s in sessions:
            if not isinstance(s, dict):
                continue
            key = s.get("activity_id") or s.get("date", "")[:10]
            stype = s.get("session_type", "").lower()
            z = None
            if any(k in stype for k in ("threshold", "(t)")):
                z = "T"
            elif any(k in stype for k in ("interval", "(i)", "repetition", "(r)")):
                z = "I"
            elif any(k in stype for k in ("marathon", "(m)", "tempo")):   # tempo = sustained M-pace
                z = "M"
            elif "easy" in stype or "long" in stype:
                z = "E"
            if z:
                result[key] = z
        return result
    except Exception:
        return {}


def get_zone(pct):
    if pct < ZONE_PCT["E"]: return "E"
    elif pct < ZONE_PCT["M"]: return "M"
    elif pct < ZONE_PCT["T"]: return "T"
    else: return "I"


def classify_activity(act, quality_map: dict | None = None):
    """ใช้ session_type จาก quality log ก่อน (แม่นกว่า avg HR) แล้วค่อย fallback ไป HR"""
    act_date = act.get("startTimeLocal", "")[:10]
    if quality_map:
        if act.get("activityId") in quality_map:
            return quality_map[act["activityId"]]
        if act_date in quality_map:
            return quality_map[act_date]
    avg_hr = act.get("averageHR", 0) or 0
    rhr = ATHLETE["rhr"]
    hrr = ATHLETE["hrr"]
    if avg_hr == 0:
        return "E"
    pct = (avg_hr - rhr) / hrr * 100
    return get_zone(pct)

# NOTE: TSS uses the shared calc_hr_tss() from training_load.py (TrainingPeaks
# threshold-based hrTSS) so weekly numbers match the PMC engine in daily_brief.

def analyze_week(acts, start, end, quality_map: dict | None = None):
    week_acts = [a for a in acts if start <= a.get("startTimeLocal", "")[:10] <= end]
    total_dist = sum(a.get("distance", 0) / 1000 for a in week_acts)
    total_dur  = sum(a.get("duration", 0) / 3600 for a in week_acts)
    total_tss  = sum(calc_hr_tss(a) for a in week_acts)

    zones = {"E": 0, "M": 0, "T": 0, "I": 0}
    for a in week_acts:
        z = classify_activity(a, quality_map)
        zones[z] += a.get("distance", 0) / 1000

    q_sessions = len([a for a in week_acts if classify_activity(a, quality_map) in ["T", "I"]])
    
    long_run = max(week_acts, key=lambda x: x.get("distance", 0), default=None)
    lr_avg_hr = long_run.get("averageHR", 0) if long_run else 0
    lr_max_hr = long_run.get("maxHR", 0) if long_run else 0
    lr_dist = long_run.get("distance", 0)/1000 if long_run else 0
    lr_min = (long_run.get("duration") or 0) / 60 if long_run else 0

    n = len(week_acts)
    return {
        "start": start, "end": end,
        "n_sessions": n,
        "total_km": round(total_dist, 1),
        "total_hours": round(total_dur, 1),
        "tss": round(total_tss, 0),
        "zones": zones,
        "q_sessions": q_sessions,
        "lr_dist": round(lr_dist, 1),
        "lr_avg_hr": int(lr_avg_hr or 0),
        "lr_max_hr": int(lr_max_hr or 0),
        "lr_min": round(lr_min, 1),
    }

def fetch_weekly_bb(client, start_date, end_date):
    """Read BB average for the week from health_cache (offline-first).
    Falls back to live Garmin API only if cache has no data for the week.
    """
    from datetime import datetime as _dt
    vals = []
    try:
        d = _dt.strptime(start_date, "%Y-%m-%d").date()
        end = _dt.strptime(end_date, "%Y-%m-%d").date()
        while d <= end:
            cache_file = HEALTH_CACHE / f"wellness_{d.isoformat()}.json"
            if cache_file.exists():
                try:
                    data = json.loads(cache_file.read_text(encoding="utf-8"))
                    bb = data.get("bb_high") or data.get("body_battery")
                    if bb:
                        vals.append(int(bb))
                except Exception:
                    pass
            d = d + timedelta(days=1)
    except Exception as e:
        logger.warning(f"health_cache read error: {e}")

    if vals:
        return int(sum(vals) / len(vals))

    # Fallback: live Garmin API (requires active connection)
    if client:
        try:
            bb_data = client.get_body_battery(start_date, end_date)
            if bb_data:
                api_vals = []
                for entry in bb_data:
                    for v in entry.get("bodyBatteryValuesArray", []):
                        api_vals.append(v[1])
                if api_vals:
                    return int(sum(api_vals) / len(api_vals))
        except Exception as e:
            logger.warning(f"Garmin API BB fallback failed: {e}")

    return "N/A"

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--weeks", type=int, default=4, help="Number of weeks to show (default: 4)")
    args = parser.parse_args()

    acts = load_activities()
    quality_map = load_quality_map()
    today = date.today()

    client = None
    if get_garmin_client is not None:
        try:
            client = get_garmin_client()
        except Exception as e:
            logger.warning(f"Could not connect to Garmin — BB data will be skipped: {e}")

    print(f"\n{'='*75}")
    print(f"📆 WEEKLY LOAD REPORT — {today}")
    print(f"{'='*75}")

    weeks_data = []
    for w in range(args.weeks):
        # Monday of each week
        mon = today - timedelta(days=today.weekday()) - timedelta(weeks=w)
        sun = mon + timedelta(days=6)
        mon_str = mon.strftime("%Y-%m-%d")
        sun_str = sun.strftime("%Y-%m-%d")
        wd = analyze_week(acts, mon_str, sun_str, quality_map)
        weeks_data.append(wd)

        total = wd['total_km']
        z = wd['zones']
        z_dist = ""
        # Percent of the UNROUNDED zone sum — dividing raw zone km by the
        # 0.1-rounded total printed "E:101%" for a 2.53 km week (v1.7.1 fix).
        total = sum(z.values())
        if total > 0:
            z_dist = f"E:{round(z['E']/total*100)}% M:{round(z['M']/total*100)}% T:{round(z['T']/total*100)}% I:{round(z['I']/total*100)}%"

        week_label = f"Week {mon.strftime('%d/%m')}–{sun.strftime('%d/%m')}"
        marker = " [CURRENT]" if w == 0 else ""
        
        bb_avg = "N/A"
        if w == 0 and client:
            bb_avg = fetch_weekly_bb(client, mon_str, sun_str)
            
        print(f"\n{week_label}{marker}")
        print(f"   🏃‍♂️ Volume: {wd['total_km']} km | {wd['total_hours']} hrs | TSS: {wd['tss']}")
        print(f"   📊 Zones:  {z_dist}")
        print(f"   🔥 Qual:   {wd['q_sessions']} sessions")
        print(f"   🏃‍♂️ Long:   {wd['lr_dist']} km (Avg HR {wd['lr_avg_hr']} / Max {wd['lr_max_hr']})")
        if w == 0:
            print(f"   🔋 BB Avg: {bb_avg}")

    # Trend summary
    if len(weeks_data) >= 2:
        cur, prev = weeks_data[0], weeks_data[1]
        # Current week may not be over yet — comparing its running total
        # straight against last week's FULL 7 days always reads as a big
        # drop mid-week and got mislabeled "Taper Volume ลดลงดีมาก" even on
        # a normal Wednesday. Prorate last week's total to the same number
        # of days elapsed so far for an apples-to-apples comparison.
        days_elapsed = today.weekday() + 1  # Monday=0 -> 1..7
        week_complete = days_elapsed == 7
        prev_prorated = prev['total_km'] * (days_elapsed / 7)
        delta = cur['total_km'] - prev_prorated
        pct   = (delta / prev_prorated * 100) if prev_prorated > 0 else 0
        arrow = "↑" if delta > 0 else "↓"
        print(f"\n{'─'*75}")
        if week_complete:
            print(f"📈 Volume Change vs Last Week: {arrow}{abs(delta):.1f} km ({pct:+.1f}%)")
        else:
            print(f"📈 Volume vs Last Week (prorated to {days_elapsed}/7 days elapsed): "
                  f"{arrow}{abs(delta):.1f} km ({pct:+.1f}%)")

        # JD progression check (replaces the "10 % rule", which JD does not
        # use) — only once the week is over; a partial week can't be judged.
        from coach_gate import week_state
        guard = week_state(today)
        jd_step = JD_STEP_KM_PER_SESSION * max(1, cur['n_sessions'])
        if not week_complete:
            print(tr(f"ℹ️  This week is not finished ({days_elapsed}/7 days) — compliance/taper verdicts wait for the full week",
                     f"ℹ️  สัปดาห์นี้ยังไม่จบ ({days_elapsed}/7 วัน) — ตัวเลข compliance/taper verdict รอครบสัปดาห์ก่อน"))
        elif delta > jd_step:
            print(tr(f"⚠️  Volume up {delta:.1f} km > JD cap {jd_step:.1f} km (≈1 mile × {cur['n_sessions']} sessions) — hold this level 3–4 weeks before adding more",
                     f"⚠️  Volume เพิ่ม {delta:.1f} km > เพดาน JD {jd_step:.1f} km "
                  f"(≈1 mile × {cur['n_sessions']} sessions) — คงระดับนี้ 3–4 สัปดาห์ก่อนเพิ่ม"))
        elif guard["level"] != "ok":
            pass                                  # the ACWR line below is the verdict
        elif pct < -30:
            print(tr(f"✅ Good taper volume drop ({pct:.1f}%)", f"✅ Taper Volume ลดลงดีมาก ({pct:.1f}%)"))
        else:
            print(tr(f"✅ Volume increase is within JD limits (≤ {jd_step:.1f} km)",
                     f"✅ Volume เพิ่มขึ้นอยู่ในเกณฑ์ JD (≤ {jd_step:.1f} km)"))

        if guard["level"] != "ok":
            print(tr(f"{'🔴' if guard['level'] == 'danger' else '🟡'} ACWR {guard['acwr']} — {guard['done_km']} km vs {guard['chronic_km']} km average (cap {guard['cap_km']} km) — do not increase next week",
                     f"{'🔴' if guard['level'] == 'danger' else '🟡'} ACWR {guard['acwr']} — {guard['done_km']} km เทียบเฉลี่ย "
                  f"{guard['chronic_km']} km (เพดาน {guard['cap_km']} km) — สัปดาห์หน้าอย่าเพิ่ม"))

        # JD long-run limit (≤25–30 % of the week, ≤150 min)
        if week_complete and cur['lr_dist']:
            _w = check_long_run(cur['lr_dist'], cur['lr_min'], cur['total_km'], VDOT_PACES["E"])
            if _w:
                print(f"⚠️  {_w}")

        # Quality check
        if cur['q_sessions'] > 2:
            print(tr(f"⚠️  Quality Sessions = {cur['q_sessions']} (more than 2 a week — injury risk)",
                     f"⚠️  Quality Sessions = {cur['q_sessions']} (เกิน 2 ครั้ง/สัปดาห์ — เสี่ยงบาดเจ็บ)"))
        elif cur['q_sessions'] == 2:
            print(tr(f"✅ Quality Sessions = 2 (good, but never on consecutive days)",
                     f"✅ Quality Sessions = 2 (เหมาะสม แต่ห้ามจัดติดกัน 2 วัน)"))
            
        # Long Run HR Check — Z1 Easy ceiling from config (single source)
        if cur['lr_avg_hr'] > HR_ZONE_BOUNDS["Z1_E"][1]:
            print(tr(f"⚠️  Long Run HR above E (Avg {cur['lr_avg_hr']} > {HR_ZONE_BOUNDS['Z1_E'][1]} bpm) — slow down to stay in E",
                     f"⚠️  Long Run HR สูงเกิน E (Avg {cur['lr_avg_hr']} > {HR_ZONE_BOUNDS['Z1_E'][1]} bpm) — ลด pace ให้อยู่ใน E"))
        elif cur['lr_avg_hr'] > 0:
            print(tr(f"✅ Long Run HR is in the safe range", f"✅ Long Run HR อยู่ในเกณฑ์ที่ปลอดภัย"))

    print(f"{'='*75}\n")

if __name__ == "__main__":
    main()
