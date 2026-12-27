#!/usr/bin/env python3
"""
injury_risk_detector.py — Early Injury Risk Warning System

วิเคราะห์ trend ของ biomechanical + training load signals ย้อนหลัง 14 วัน
เพื่อตรวจจับความเสี่ยงบาดเจ็บล่วงหน้า (จุดเฝ้าระวังส่วนตัว: athlete.json → injury_watch)

Risk Signals (limits: coach_rules.json):
  1. Pain now (coach_gate.pain_now: knee scores + athlete.json)
  2. Run-km ACWR this week (coach_gate.week_state) — impact load on the legs
  3. Load ACWR (EWMA hrTSS, runs + elliptical) — whole-body load
  4. Run streak longer than the planned running days per week
  5. Form worse than usual on comparable easy runs (form_tracker)
  6. Decoupling สูงต่อเนื่องใน 2 sessions

Usage:
    python3 injury_risk_detector.py              # วิเคราะห์ 14 วันล่าสุด
    python3 injury_risk_detector.py --days 21    # ขยายเป็น 21 วัน
    python3 injury_risk_detector.py --json
"""

from __future__ import annotations

import sys
import json
import argparse
import logging
from datetime import date, datetime, timedelta
from pathlib import Path
from i18n import tr

BASE_DIR  = Path(__file__).parent.parent
TOOLS_DIR = Path(__file__).parent
COACH_MCP = BASE_DIR.parent / "skills" / "garmin_coach_mcp"

sys.path.insert(0, str(TOOLS_DIR))
sys.path.insert(0, str(COACH_MCP))

from config import ATHLETE  # noqa: E402
INJURY_WATCH = ATHLETE.get("injury_watch") or []

logging.basicConfig(level=logging.WARNING)
logger = logging.getLogger(__name__)

# Risk thresholds
from coach_rules import RULES  # noqa: E402
ACWR_CAUTION   = RULES["load"]["acwr_max"]      # บนสุดของ sweet spot (Gabbett 2016)
ACWR_DANGER    = RULES["load"]["acwr_danger"]   # injury "danger zone" (Gabbett 2016, BJSM)
DECOUPLE_HIGH  = RULES["injury"]["decouple_high_pct"]
# The agreed week decides the streak: a fixed 4 flagged every normal 6-day week.
MAX_RUN_STREAK = ATHLETE.get("training_days_per_week") or RULES["injury"]["default_run_days"]

RISK_LEVELS = {0: "✅ LOW", 1: "🟡 MODERATE", 2: "🔴 HIGH", 3: "🚨 CRITICAL"}


# ---------------------------------------------------------------------------
# Data helpers
# ---------------------------------------------------------------------------
def _load_activities(lookback_days: int) -> list[dict]:
    from activity_loader import load_activities_merged
    all_acts = load_activities_merged()
    cutoff = date.today() - timedelta(days=lookback_days)
    result = []
    for a in all_acts:
        dt_str = a.get("startTimeLocal", "")[:10]
        try:
            dt = datetime.strptime(dt_str, "%Y-%m-%d").date()
        except ValueError:
            continue
        if dt >= cutoff:
            result.append({**a, "_date": dt})
    return sorted(result, key=lambda x: x["_date"])


def _load_quality_log(lookback_days: int) -> list[dict]:
    """Load session log สำหรับ GCT + Cadence + Decoupling data"""
    try:
        from session_logger import load_quality_log   # single log (v1.7.1)
        sessions = load_quality_log()
    except Exception:
        return []
    cutoff = date.today() - timedelta(days=lookback_days)
    result = []
    for s in sessions:
        dt_str = s.get("date", "")[:10]
        try:
            dt = datetime.strptime(dt_str, "%Y-%m-%d").date()
        except ValueError:
            continue
        if dt >= cutoff:
            result.append({**s, "_date": dt})
    return sorted(result, key=lambda x: x["_date"])


# ---------------------------------------------------------------------------
# Risk checks
# ---------------------------------------------------------------------------
def _check_pain() -> dict | None:
    """A sore knee is a risk even when every number looks fine — the detector
    said LOW on 26-27 Dec 2026 while pain_status was "mild"."""
    from coach_gate import pain_now
    p = pain_now()
    sev = {"none": 0, "mild": 1, "moderate": 2, "stop": 3}[p["level"]]
    if not sev:
        return None
    return {"signal": f"Pain: {p['level']}", "severity": sev, "detail": p["why"],
            "action": tr("no quality/long/strides until pain is 0/10",
                         "งด quality/long/strides จนเจ็บ 0/10") if sev < 3 else tr("stop running", "หยุดวิ่ง")}


def _check_run_load() -> dict | None:
    """Run km only: elliptical keeps total load smooth and hid a 1.58 km spike."""
    from coach_gate import week_state
    w = week_state()
    if w["level"] == "ok":
        return None
    return {"signal": tr("Run km ACWR high", "Run km ACWR สูง"), "severity": 2 if w["level"] == "danger" else 1,
            "detail": tr(f"ACWR {w['acwr']} — {w['done_km']} km vs {w['chronic_km']} km average (cap {w['cap_km']} km)",
                         f"ACWR {w['acwr']} — {w['done_km']} km เทียบเฉลี่ย {w['chronic_km']} km (เพดาน {w['cap_km']} km)"),
            "action": tr("Do not make up missed distance — get back under the cap next week",
                         "ไม่ต้องเก็บระยะที่ขาด — สัปดาห์หน้ากลับมาอยู่ใต้เพดาน")}


def _check_form() -> dict | None:
    """Form drop on COMPARABLE easy runs. The old GCT/cadence checks needed
    3 quality sessions in 14 days and read keys the log never had → never fired."""
    from form_tracker import load_activities, parse_runs, like_for_like
    worse = [f"{g['venue']} {m['label']} {m['before']}→{m['now']}"
             for g in like_for_like(parse_runs(load_activities(), 60)) for m in g["metrics"].values()
             if m["verdict"] == "worse"]
    if not worse:
        return None
    return {"signal": tr("Form is worse", "Form แย่ลง"), "severity": 1, "detail": "; ".join(worse),
            "action": tr("Legs may be tired — add a rest day, then check again",
                         "ขาอาจล้า — เพิ่มวันพัก แล้วเช็กอีกครั้ง")}


def _check_atl_spike(activities: list[dict]) -> dict | None:
    """Acute:Chronic Workload Ratio (ACWR) — Gabbett 2016 (Br J Sports Med 50:273).

    ACWR = acute (7-day load) / chronic (28-day AVERAGE weekly load).
      • 0.8–1.3 = "sweet spot" (lowest injury risk)
      • 1.3–1.5 = caution
      • > 1.5   = "danger zone" (sharp rise in injury risk)

    Why this replaces the old raw week-over-week %: the chronic 28-day window
    smooths out deload weeks, so a normal week after a deload no longer reads as
    a false "spike + CRITICAL". Load is hrTSS (intensity-aware) when HR exists —
    same engine as training_load.py — else falls back to distance (km).
    """
    # ACWR via EWMA 7/28 (Williams et al. 2017) on hrTSS of runs + cardio
    # cross-training — training_load.ewma_acwr, one implementation.
    # Impellizzeri 2020 questions ACWR's predictive value → a soft warning only.
    try:
        from training_load import ewma_acwr, pmc_confidence
        acwr, atl, ctl = ewma_acwr()
        if acwr is None:
            return None
    except Exception:
        return None

    # Cold start (<14 days history): chronic EWMA not converged → skip.
    try:
        # full load history — the 14-day slice made confidence LOW whenever
        # day today-14 was a rest day, silently disabling ACWR (v1.8.1)
        from activity_loader import load_load_activities
        _, confidence, _ = pmc_confidence(load_load_activities())
        if confidence in ("NONE", "LOW"):
            return None
    except Exception:
        pass

    if ctl < 1:
        return None

    if acwr <= ACWR_CAUTION:
        return None

    severity = 2   # soft warning only (Impellizzeri 2020) — never CRITICAL by itself
    return {
        "signal":   tr("High total Workload (running + elliptical)", "Workload รวมสูง (วิ่ง + elliptical)"),
        "severity": severity,
        "detail":   f"ACWR {acwr:.2f} (acute {atl:.0f} / chronic {ctl:.0f}, EWMA 7/28) — sweet spot 0.8–1.3",
        "action":   tr(f"ACWR > {ACWR_DANGER} = danger zone (Gabbett 2016) — cut load until ACWR is < {ACWR_CAUTION} again",
                       f"ACWR > {ACWR_DANGER} = danger zone (Gabbett 2016) — ลด load ให้ ACWR กลับ < {ACWR_CAUTION}"),
    }


def _check_run_streak(activities: list[dict]) -> dict | None:
    """วิ่งติดกันเกิน MAX_RUN_STREAK วัน ไม่มี rest"""
    run_dates = sorted({a["_date"] for a in activities})
    if len(run_dates) < MAX_RUN_STREAK:
        return None

    max_streak = 1
    cur_streak = 1
    for i in range(1, len(run_dates)):
        if (run_dates[i] - run_dates[i-1]).days == 1:
            cur_streak += 1
            max_streak = max(max_streak, cur_streak)
        else:
            cur_streak = 1

    if max_streak > MAX_RUN_STREAK:
        severity = 2 if max_streak > MAX_RUN_STREAK + 2 else 1
        return {
            "signal":   f"Run Streak {max_streak} Days",
            "severity": severity,
            "detail":   tr(f"Ran {max_streak} days in a row with no rest day (max: {MAX_RUN_STREAK})",
                           f"วิ่งติดกัน {max_streak} วันไม่มี rest day (max: {MAX_RUN_STREAK})"),
            "action":   tr("Rest at least 1 day before the next quality session",
                           "พักอย่างน้อย 1 วันก่อนวิ่ง quality session ถัดไป"),
        }
    return None


def _check_decoupling_trend(quality_sessions: list[dict]) -> dict | None:
    """Decoupling สูง >10% ต่อเนื่อง 2 sessions → aerobic stress accumulating"""
    dec_vals = [s.get("decoupling") for s in quality_sessions if s.get("decoupling")]
    if len(dec_vals) < 2:
        return None

    high_count = sum(1 for d in dec_vals[-3:] if d > DECOUPLE_HIGH)
    if high_count >= 2:
        severity = 2 if dec_vals[-1] > 15 else 1
        return {
            "signal":   "High Decoupling Trend",
            "severity": severity,
            "detail":   tr(f"Decoupling >10% in {high_count}/3 of the last sessions (last: {dec_vals[-1]:.1f}%)",
                           f"Decoupling >10% ใน {high_count}/3 sessions ล่าสุด "
                        f"(last: {dec_vals[-1]:.1f}%)"),
            "action":   tr("Lower quality intensity — favour easy volume until next week",
                           "ลด quality intensity — เน้น easy volume ก่อนสัปดาห์หน้า"),
        }
    return None


# ---------------------------------------------------------------------------
# Main analysis
# ---------------------------------------------------------------------------
def analyze(lookback_days: int) -> dict:
    activities      = _load_activities(lookback_days)
    quality_sessions = _load_quality_log(lookback_days)

    risks: list[dict] = []

    checks = [
        _check_pain(),
        _check_run_load(),
        _check_form(),
        _check_atl_spike(activities),
        _check_run_streak(activities),
        _check_decoupling_trend(quality_sessions),
    ]
    risks = [c for c in checks if c is not None]

    if not risks:
        overall_severity = 0
    else:
        overall_severity = min(3, max(r["severity"] for r in risks))

    # Specific injury site mapping
    injury_sites = []
    for r in risks:
        sig = r["signal"]
        if "Pain" in sig:
            injury_sites += [f"🩹 {w}" for w in INJURY_WATCH[:1]] or [tr("🩹 Sore spot", "🩹 จุดที่เจ็บ")]
        if "Form" in sig:
            injury_sites.append("⚠️  Form-related" + (tr(f" — watching: {', '.join(INJURY_WATCH)}",
                                                         f" — เฝ้าระวัง: {', '.join(INJURY_WATCH)}") if INJURY_WATCH else ""))
        if "Workload" in sig or "Run km" in sig or "Streak" in sig:
            injury_sites.append("⚠️  Overuse (shin / IT band / Achilles)")
        if "Decoupling" in sig:
            injury_sites.append(tr("⚠️  General fatigue — form breaks down easily",
                                   "⚠️  General fatigue — form เสียง่าย") + (f" ({INJURY_WATCH[0]})" if INJURY_WATCH else ""))

    return {
        "analysis_date":    date.today().isoformat(),
        "lookback_days":    lookback_days,
        "activities_found": len(activities),
        "quality_sessions_found": len(quality_sessions),
        "overall_risk":     RISK_LEVELS[overall_severity],
        "risk_score":       overall_severity,
        "injury_sites":     list(set(injury_sites)),
        "risks":            risks,
        "data_quality":     "ok" if activities else "no runs in window",
    }


def print_report(r: dict):
    print(f"\n{'='*57}")
    print(f"🩺 INJURY RISK DETECTOR — {r['analysis_date']}")
    print(tr(f"   Lookback: {r['lookback_days']} days | {r['activities_found']} runs analyzed",
             f"   Lookback: {r['lookback_days']} วัน | {r['activities_found']} runs analyzed"))
    print(f"{'='*57}")
    print(f"\n🎯 Overall Risk: {r['overall_risk']}")

    if r['injury_sites']:
        print(f"\n🦵 Risk Sites:")
        for site in r['injury_sites']:
            print(f"   {site}")

    if not r['risks']:
        print(tr("\n✅ No risk signals found — training load looks reasonable",
                 "\n✅ ไม่พบ risk signals — training load ดูสมเหตุสมผล"))
    else:
        print(f"\n⚠️  Risk Signals ({len(r['risks'])} found):")
        for i, risk in enumerate(r['risks'], 1):
            sev_icon = "🔴" if risk['severity'] >= 2 else "🟡"
            print(f"\n   {i}. {sev_icon} {risk['signal']}")
            print(f"      Detail: {risk['detail']}")
            print(f"      Action: {risk['action']}")

    if r['data_quality'] != "ok":
        print(f"\n💡 Note: {r['data_quality']}")

    print(f"\n{'='*57}\n")


def main():
    parser = argparse.ArgumentParser(description="Injury Risk Detector")
    parser.add_argument("--days", type=int, default=14,
                        help="Lookback window in days (default: 14)")
    parser.add_argument("--json", action="store_true", help="Output JSON")
    args = parser.parse_args()

    result = analyze(args.days)

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print_report(result)


if __name__ == "__main__":
    main()
