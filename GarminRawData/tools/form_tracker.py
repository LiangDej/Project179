#!/usr/bin/env python3
"""
form_tracker.py — Running-Form Trend & Form→HR Correlation

ติดตามพัฒนาการ running dynamics (Cadence, Vertical Ratio, GCT, Vertical
Oscillation, Stride) ข้ามหลายสัปดาห์ แล้ววัดว่า "ฟอร์มดีขึ้น = HR ลดลงจริงไหม"

────────────────────────────────────────────────────────────────────────────
SCIENTIFIC BASIS (verified sources)
────────────────────────────────────────────────────────────────────────────
1. Cadence / step-rate manipulation — Heiderscheit et al. (2011),
   "Effects of Step Rate Manipulation on Joint Mechanics during Running,"
   Medicine & Science in Sports & Exercise 43(2). 45 recreational runners,
   treadmill, constant speed. เพิ่ม step rate +10% เหนือ preferred →
   center-of-mass vertical excursion, braking impulse, peak knee flexion
   และ energy absorption ลดลง = โหลดข้อต่อ/แรงกระแทกน้อยลง.
   → https://pubmed.ncbi.nlm.nih.gov/20581720/
   นั่นแปลว่า cadence ต่ำ + stride ยาว = vertical bounce มาก = เสียพลังงาน
   = HR สูงขึ้นที่ความเร็วเดียวกัน (ตรงกับที่ Nat สังเกตเอง).

2. Garmin Running Dynamics — vertical ratio = vertical oscillation / stride
   length. นักวิ่งที่เก่ง/มีประสบการณ์มี GCT สั้นกว่า, vertical oscillation
   ต่ำกว่า, vertical ratio ต่ำกว่า, cadence สูงกว่า (color gauge อิง percentile).
   → Garmin Forerunner Owner's Manual, "Running Dynamics."

3. Targets จาก config.BASELINES: cadence_min 164 spm | vr_good 8.5% |
   gct_max 275 ms (+20 TM). ใช้ thresholds เดียวกับ post_session_analyzer.

DATA-ANALYTICS DISCIPLINE
   - เทียบเฉพาะ easy run สนามเดียวกัน ความเร็วใกล้กัน (v2.0) และการเปลี่ยน
     ที่เล็กกว่า "meaningful" ใน coach_rules.json = noise ไม่ใช่แนวโน้ม.
   - Form→HR correlation = Pearson r แต่คุม confounder: ใช้เฉพาะ Easy run
     บนลู่ (treadmill = อุณหภูมิคุมได้) ในกรอบความเร็วแคบ. รายงาน n + ช่วง
     ความเร็ว + เตือนชัดว่า correlation ≠ causation. ถ้า n < 5 = "ข้อมูลไม่พอ".

Usage:
    python3 form_tracker.py                 # 60 วันล่าสุด
    python3 form_tracker.py --days 90
    python3 form_tracker.py --easy-speed 8.4 9.2   # speed band สำหรับ corr
"""

import sys
import json
import argparse
from datetime import datetime, timedelta
from pathlib import Path
from i18n import tr

BASE_DIR = Path(__file__).parent.parent
sys.path.append(str(BASE_DIR.parent / "skills" / "garmin_coach_mcp"))
from config import ATHLETE, BASELINES, ZONE_PCT, HR_ZONE_BOUNDS  # noqa: E402

from activity_loader import INDOOR_RUN_TYPES, RUN_TYPES  # noqa: E402
from coach_rules import RULES  # noqa: E402

RULE = RULES["form"]


# ---------------------------------------------------------------------------
# Load activities (live + file, merged & deduped)
# ---------------------------------------------------------------------------
def load_activities(limit=80):
    """Shared loader (file + live) — was a private copy of activity_loader."""
    from activity_loader import load_activities_merged
    return sorted(load_activities_merged(limit), key=lambda a: a.get("startTimeLocal", ""))


def parse_runs(acts, days):
    cutoff = datetime.now() - timedelta(days=days)
    runs = []
    for a in acts:
        tk = (a.get("activityType") or {}).get("typeKey", "")
        if tk not in RUN_TYPES:
            continue
        if a.get("avgVerticalRatio") is None:
            continue
        ts = a.get("startTimeLocal", "")
        try:
            dt = datetime.strptime(ts[:19], "%Y-%m-%d %H:%M:%S")
        except Exception:
            continue
        if dt < cutoff:
            continue
        cad = a.get("averageRunningCadenceInStepsPerMinute")
        spd = a.get("averageSpeed") or 0
        runs.append({
            "dt": dt,
            "date": ts[:10],
            "tk": tk,
            "is_tm": tk in INDOOR_RUN_TYPES,
            "km": round((a.get("distance") or 0) / 1000, 2),
            "cadence": round(cad, 1) if cad else None,
            "vr": a.get("avgVerticalRatio"),
            "vo": a.get("avgVerticalOscillation"),
            "gct": a.get("avgGroundContactTime"),
            "stride": a.get("avgStrideLength"),
            "hr": a.get("averageHR"),
            "kmh": round(spd * 3.6, 2) if spd else None,
        })
    runs.sort(key=lambda r: r["dt"])
    return runs


# ---------------------------------------------------------------------------
# Stats helpers
# ---------------------------------------------------------------------------
def _pearson(xs, ys):
    n = len(xs)
    if n < 3:
        return None
    mx = sum(xs) / n
    my = sum(ys) / n
    sx = sum((x - mx) ** 2 for x in xs) ** 0.5
    sy = sum((y - my) ** 2 for y in ys) ** 0.5
    if sx == 0 or sy == 0:
        return None
    cov = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    return cov / (sx * sy)


def _r_strength(r):
    a = abs(r)
    if a >= 0.7:
        s = tr("strong", "แรง")
    elif a >= 0.4:
        s = tr("moderate", "ปานกลาง")
    elif a >= 0.2:
        s = tr("weak", "อ่อน")
    else:
        s = tr("almost none", "แทบไม่มี")
    return s


METRICS = {"cadence": ("Cadence", "spm", False), "gct": ("GCT", "ms", True), "vr": ("VR", "%", True)}


def easy_runs(runs: list) -> list:
    """Easy runs long enough to judge — races, TT and warm-up pieces are out."""
    e_hi = HR_ZONE_BOUNDS["Z1_E"][1]
    return [r for r in runs if r["hr"] and r["hr"] <= e_hi and r["kmh"] and r["km"] >= RULE["min_km"]]


def like_for_like(runs: list) -> list[dict]:
    """Recent easy runs against earlier ones at the SAME venue and SIMILAR speed.

    Form follows speed: slower running alone means lower cadence and longer
    ground contact. The old trend mixed marathons, races and slow treadmill
    jogs, so a month of easy running read as "form getting worse"."""
    out = []
    for venue, tm in ((tr("treadmill", "ลู่"), True), ("outdoor", False)):
        rs = [r for r in easy_runs(runs) if r["is_tm"] is tm]
        recent = rs[-RULE["recent_runs"]:]
        g = {"venue": venue, "n_now": len(recent), "n_before": 0, "kmh": None, "metrics": {}}
        if recent:
            mid = sorted(r["kmh"] for r in recent)[len(recent) // 2]
            near = lambda r: abs(r["kmh"] - mid) <= RULE["speed_band_kmh"]
            before = [r for r in rs[:-RULE["recent_runs"]] if near(r)]
            recent = [r for r in recent if near(r)]
            g.update(kmh=round(mid, 1), n_now=len(recent), n_before=len(before))
            if min(len(recent), len(before)) >= RULE["min_runs"]:
                for key, (label, unit, lower_better) in METRICS.items():
                    a = [r[key] for r in before if r[key] is not None]
                    b = [r[key] for r in recent if r[key] is not None]
                    if not a or not b:
                        continue
                    a, b = sum(a) / len(a), sum(b) / len(b)
                    change = b - a
                    verdict = ("same" if abs(change) < RULE["meaningful"][key]
                               else "better" if (change < 0) == lower_better else "worse")
                    g["metrics"][key] = {"label": label, "unit": unit, "before": round(a, 1), "now": round(b, 1),
                                         "change": round(change, 1), "verdict": verdict}
        out.append(g)
    return out


VERDICT = {"better": tr("✅ better", "✅ ดีขึ้น"), "worse": tr("🔴 worse",
                                             "🔴 แย่ลง"), "same": tr("→ steady (difference too small to matter)",
                                                                "→ คงที่ (ต่างกันน้อยกว่าระดับที่มีความหมาย)")}


def print_like_for_like(groups: list):
    target = {"cadence": BASELINES["cadence_min"], "gct": BASELINES["gct_max"], "vr": BASELINES["vr_good"]}
    print(tr("\n📈 Like for like (easy runs only, same venue, similar speed)",
             "\n📈 เทียบเหมือนกับเหมือน (easy เท่านั้น, สนามเดียวกัน, ความเร็วใกล้กัน)"))
    for g in groups:
        if g["kmh"] is None:
            print(tr(f"   {g['venue']}: no easy runs in this period",
                     f"   {g['venue']}: ไม่มี easy run ในช่วงนี้"))
            continue
        print(tr(f"   {g['venue']} ~{g['kmh']} km/h  (last {g['n_now']} runs vs {g['n_before']} before)",
                 f"   {g['venue']} ~{g['kmh']} km/h  (ล่าสุด {g['n_now']} ครั้ง เทียบก่อนหน้า {g['n_before']} ครั้ง)"))
        if not g["metrics"]:
            print(tr(f"      Not enough data — needs at least {RULE['min_runs']} runs in both periods",
                     f"      ข้อมูลยังไม่พอ — ต้องมีอย่างน้อย {RULE['min_runs']} ครั้งทั้งสองช่วง"))
        for k, m in g["metrics"].items():
            print(tr(f"      {m['label']:<8} {m['before']} → {m['now']} {m['unit']} ({m['change']:+})  {VERDICT[m['verdict']]}  | target {target[k]}",
                     f"      {m['label']:<8} {m['before']} → {m['now']} {m['unit']} ({m['change']:+})  {VERDICT[m['verdict']]}"
                  f"  | เป้า {target[k]}"))


# ---------------------------------------------------------------------------
# Form → HR correlation (confounder-controlled)
# ---------------------------------------------------------------------------
def form_hr_corr(runs, speed_lo, speed_hi):
    # Easy runs only — JD E ceiling from config (v1.8.1: used the M-zone top)
    easy_ceiling = HR_ZONE_BOUNDS["Z1_E"][1]

    subset = [r for r in runs
              if r["is_tm"] and r.get("hr") and r.get("kmh")
              and speed_lo <= r["kmh"] <= speed_hi
              and r["hr"] <= easy_ceiling
              and r.get("cadence") and r.get("vr")]
    print(f"\n{'─'*60}")
    print(f"🔗 FORM → HR CORRELATION (confounder-controlled)")
    print(f"   subset: Easy treadmill runs, {speed_lo}–{speed_hi} km/h, "
          f"HR ≤ {easy_ceiling:.0f} bpm")
    print(f"   n = {len(subset)}")
    if len(subset) < 5:
        print(tr("   ⚠️  n < 5 → not enough data for a correlation (avoid overfitting)",
                 "   ⚠️  n < 5 → ข้อมูลไม่พอจะสรุป correlation (avoid overfitting)"))
        print(tr("   → do two or three more easy treadmill runs at a similar speed first",
                 "   → เก็บ Easy TM runs ความเร็วใกล้กันเพิ่มอีกสองสามครั้งก่อน"))
        return

    cad = [r["cadence"] for r in subset]
    vr = [r["vr"] for r in subset]
    hr = [r["hr"] for r in subset]
    speeds = [r["kmh"] for r in subset]
    sp_range = max(speeds) - min(speeds)

    r_cad = _pearson(cad, hr)
    r_vr = _pearson(vr, hr)
    if r_cad is not None:
        exp = tr("higher cadence → lower HR (as theory says)",
                 "cadence สูง → HR ต่ำ (ตามทฤษฎี)") if r_cad < 0 else tr("higher cadence → higher HR",
                                                                     "cadence สูง → HR สูง")
        print(f"   Cadence ↔ HR : r = {r_cad:+.2f} ({_r_strength(r_cad)})  [{exp}]")
    if r_vr is not None:
        exp = tr("higher VR → higher HR (vertical bounce = wasted energy)",
                 "VR สูง → HR สูง (เด้งแนวตั้ง = เปลืองพลังงาน)") if r_vr > 0 else tr("higher VR → lower HR",
                                                                                  "VR สูง → HR ต่ำ")
        print(f"   VR ↔ HR      : r = {r_vr:+.2f} ({_r_strength(r_vr)})  [{exp}]")
    print(f"\n   📐 caveats (data-analytics honesty):")
    print(tr(f"      • correlation ≠ causation; n={len(subset)} is still small",
             f"      • correlation ≠ causation; n={len(subset)} ยังเล็ก"))
    print(tr(f"      • speed in this band still varies by {sp_range:.1f} km/h — a remaining confounder",
             f"      • speed ในกรอบนี้ยังกระจาย {sp_range:.1f} km/h — เป็น confounder ที่เหลือ"))
    print(tr(f"      • heat/sleep/fatigue are not fully controlled → a signal, not a conclusion",
             f"      • heat/sleep/fatigue คุมไม่ได้ครบ → ใช้เป็น signal ไม่ใช่ข้อสรุป"))


# ---------------------------------------------------------------------------
# Weekly table
# ---------------------------------------------------------------------------
def run_table(runs: list, last: int = 12):
    """Recent easy runs one by one, so the coach can quote real numbers."""
    print(tr(f"\n{'─'*60}\n📅 RECENT EASY RUNS", f"\n{'─'*60}\n📅 EASY RUNS ล่าสุด"))
    print(tr(f"   {'date':<11} {'where':<8} {'km/h':>5} {'HR':>4} {'cad':>5} {'GCT':>5} {'VR':>5}",
             f"   {'date':<11} {'ที่':<8} {'km/h':>5} {'HR':>4} {'cad':>5} {'GCT':>5} {'VR':>5}"))
    for r in easy_runs(runs)[-last:]:
        print(tr(f"   {r['date']:<11} {'indoor' if r['is_tm'] else 'outdoor':<8} {r['kmh']:>5.1f} {r['hr']:>4.0f} {r['cadence'] or 0:>5.0f} {r['gct'] or 0:>5.0f} {r['vr'] or 0:>5.1f}",
                 f"   {r['date']:<11} {'ลู่' if r['is_tm'] else 'outdoor':<8} {r['kmh']:>5.1f} {r['hr']:>4.0f} "
              f"{r['cadence'] or 0:>5.0f} {r['gct'] or 0:>5.0f} {r['vr'] or 0:>5.1f}"))


def main():
    p = argparse.ArgumentParser(description="Running-form trend + form→HR correlation")
    p.add_argument("--days", type=int, default=60)
    p.add_argument("--easy-speed", type=float, nargs=2, default=[8.2, 9.4],
                   metavar=("LO", "HI"), help=tr("speed band (km/h) for the correlation",
                                                 "speed band (km/h) สำหรับ correlation"))
    args = p.parse_args()

    acts = load_activities()
    runs = parse_runs(acts, args.days)

    print(f"\n{'='*60}")
    print(tr(f"🏃 FORM TRACKER — last {args.days} days", f"🏃 FORM TRACKER — {args.days} วันล่าสุด"))
    print(tr(f"   {len(runs)} runs ({runs[0]['date'] if runs else '-'} → {runs[-1]['date'] if runs else '-'})",
             f"   วิ่ง {len(runs)} ครั้ง ({runs[0]['date'] if runs else '-'} → "
          f"{runs[-1]['date'] if runs else '-'})"))
    print(f"{'='*60}")
    if len(runs) < 3:
        print(tr("❌ Not enough data (needs at least 3 runs with running dynamics)",
                 "❌ ข้อมูลไม่พอ (ต้องมีอย่างน้อย 3 runs ที่มี running dynamics)"))
        return

    print_like_for_like(like_for_like(runs))
    run_table(runs)
    form_hr_corr(runs, args.easy_speed[0], args.easy_speed[1])
    print(f"\n{'='*60}")


if __name__ == "__main__":
    main()
