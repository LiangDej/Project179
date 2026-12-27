"""
sleep_correlator.py — does last night's sleep show in that day's easy run?
Reads wellness/ + running_activities_all.json

Usage:
    python3 sleep_correlator.py
    python3 sleep_correlator.py --days 60
    python3 sleep_correlator.py --insight
    python3 sleep_correlator.py --backfill          # fetch historical health data from Garmin
    python3 sleep_correlator.py --backfill --days 90
"""
import os, sys, json, argparse, math
from datetime import date, timedelta
from pathlib import Path
from collections import defaultdict
from i18n import tr

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "garmin_coach_mcp"))
from config import HR_ZONE_BOUNDS  # noqa: E402
from vdot_math import fmt_pace  # noqa: E402
CACHE_DIR = Path(__file__).resolve().parent.parent / "wellness"


# ---------------------------------------------------------------------------
# Backfill historical health cache from Garmin API
# ---------------------------------------------------------------------------
def backfill_health_cache(days: int = 90):
    """Fetch past health data (sleep/BB/HRV) for all run dates and save to cache.

    Only fetches dates where cache file is missing — never overwrites existing data.
    """
    try:
        from garmin_client import get_client, get_health_cached
    except ImportError:
        print(tr("❌ garmin_client not found — run this from GarminRawData/tools/",
                 "❌ garmin_client ไม่พบ — รันจาก GarminRawData/tools/ ครับ"))
        return

    acts = load_activities()
    if not acts:
        print(tr("❌ running_activities_all.json not found", "❌ ไม่พบ running_activities_all.json"))
        return

    cutoff = date.today() - timedelta(days=days)
    run_dates: set[str] = set()
    for a in acts:
        d_str = a.get("startTimeLocal", "")[:10]
        if not d_str:
            continue
        try:
            d = date.fromisoformat(d_str)
        except ValueError:
            continue
        if d >= cutoff and a.get("distance", 0) > 3000:
            run_dates.add(d_str)

    # Garmin files the night's sleep/HRV under the date it ENDS (wellness_D
    # = the sleep before day D's morning run) — so fetch the run dates
    # themselves (v1.8.1: was D-1 → paired Monday-night sleep with Wednesday)
    dates_to_fetch = sorted(d for d in run_dates if date.fromisoformat(d) >= cutoff)

    print(f"🔄 Backfill health cache — {len(dates_to_fetch)} dates to check ({days}d window)")
    client = get_client()
    fetched = skipped = failed = 0

    for d_str in dates_to_fetch:
        cache_path = CACHE_DIR / f"wellness_{d_str}.json"
        if cache_path.exists():
            print(f"  ⏭  {d_str} — already cached")
            skipped += 1
            continue

        h = get_health_cached(client, d_str, force_refresh=False)
        src = h.get("_source", "?")
        if src == "unavailable":
            print(f"  ❌ {d_str} — unavailable")
            failed += 1
        else:
            print(f"  ✅ {d_str} — {src}")
            fetched += 1

    print(f"\n✅ Done — fetched: {fetched} | skipped: {skipped} | failed: {failed}")
    if fetched > 0:
        print(tr("   Run sleep_correlator.py --insight again to see the result",
                 "   รัน sleep_correlator.py --insight อีกครั้งเพื่อดูผล"))


# ---------------------------------------------------------------------------
# Load health cache
# ---------------------------------------------------------------------------
def load_health(days: int = 90) -> dict:
    today = date.today()
    cutoff = today - timedelta(days=days)
    data = {}
    for f in CACHE_DIR.glob("wellness_*.json"):
        try:
            d = date.fromisoformat(f.stem.replace("wellness_", ""))
            if d < cutoff:
                continue
            with open(f, encoding="utf-8") as fh:
                data[str(d)] = json.load(fh)
        except Exception:
            pass
    return data


# ---------------------------------------------------------------------------
# Load activities
# ---------------------------------------------------------------------------
def load_activities() -> list:
    from activity_loader import load_activities_merged
    return load_activities_merged()


# ---------------------------------------------------------------------------
# Main correlation logic
# ---------------------------------------------------------------------------
MIN_PAIRS = 20          # fewer nights than this cannot show a link
EASY_TOP = HR_ZONE_BOUNDS["Z2_M"][0]


def is_easy(a: dict) -> bool:
    """Only easy runs are comparable: a race after a bad night is not evidence about sleep."""
    return 100 < (a.get("averageHR") or 0) <= EASY_TOP and (a.get("distance") or 0) > 3000 and bool(a.get("duration"))


def metres_per_beat(a: dict) -> float:
    """Distance covered per heartbeat: takes both pace and heart rate into account."""
    return a["distance"] / (a["duration"] / 60 * a["averageHR"])


def link(xs: list, ys: list) -> tuple[float, bool]:
    """(Pearson r, is it more than chance?). |r| must pass 1.96/√n, the usual 95 % limit."""
    n = len(xs)
    if n < 3:
        return 0.0, False
    xm, ym = sum(xs) / n, sum(ys) / n
    den = math.sqrt(sum((x - xm) ** 2 for x in xs) * sum((y - ym) ** 2 for y in ys))
    r = sum((x - xm) * (y - ym) for x, y in zip(xs, ys)) / den if den else 0.0
    return round(r, 2), n >= MIN_PAIRS and abs(r) > 1.96 / math.sqrt(n)


def correlate(days: int = 90, show_insight: bool = False):
    """Does your sleep show in the next easy run? Says "no clear link" when the data cannot tell."""
    from activity_loader import INDOOR_RUN_TYPES, _type
    health, by_day = load_health(days), defaultdict(list)
    for a in load_activities():
        if is_easy(a):
            by_day[(a.get("startTimeLocal") or "")[:10]].append(a)
    rows = []
    for day, h in sorted(health.items()):       # the sleep that ended that morning
        for a in by_day.get(day, []) if h.get("sleep_score") is not None else []:
            rows.append({"day": day, "sleep": h["sleep_score"], "hrv": h.get("hrv_status") or "?", "hr": a["averageHR"],
                         "pace": a["duration"] / (a["distance"] / 1000), "mpb": metres_per_beat(a),
                         "indoor": _type(a) in INDOOR_RUN_TYPES})
    # Watch distance on a treadmill is not comparable with GPS: keep the venue with more runs.
    indoor = sum(r["indoor"] for r in rows) * 2 > len(rows)
    rows = [r for r in rows if r["indoor"] == indoor]
    if not rows:
        print(tr("Not enough data — needs sleep and easy runs on the same days",
                 "ข้อมูลไม่พอ — ต้องมีข้อมูลนอนและวิ่งเบาในวันเดียวกัน"))
        return

    print("=" * 60)
    print(tr("💤 SLEEP → NEXT EASY RUN", "💤 การนอน → วิ่งเบาวันนั้น"))
    print(tr(f"   {len(rows)} easy {'treadmill' if indoor else 'outdoor'} runs (HR ≤ {EASY_TOP}) in {days} days. Hard runs and races are left out",
             f"   วิ่งเบา{'บนลู่' if indoor else 'กลางแจ้ง'} {len(rows)} ครั้ง (HR ≤ {EASY_TOP}) ใน {days} วัน ไม่นับวันหนักและวันแข่ง"))
    print("=" * 60)
    print(f"\n{'Sleep score':<14}{'n':>4}{'HR':>8}{'Pace':>12}{'m/beat':>9}")
    print("-" * 47)
    for label, lo, hi in (("< 60", 0, 60), ("60–79", 60, 80), ("≥ 80", 80, 101)):
        g = [r for r in rows if lo <= r["sleep"] < hi]
        if g:
            avg = {k: sum(r[k] for r in g) / len(g) for k in ("hr", "pace", "mpb")}
            print(f"{label:<14}{len(g):>4}{avg['hr']:>8.0f}{fmt_pace(avg['pace']):>12}{avg['mpb']:>9.3f}")

    r, real = link([x["sleep"] for x in rows], [x["mpb"] for x in rows])
    print(f"\n📊 r = {r:+.2f} (n = {len(rows)})")
    if len(rows) < MIN_PAIRS:
        print(tr(f"   Too few runs to conclude anything (needs {MIN_PAIRS})", f"   ข้อมูลน้อยเกินจะสรุป (ต้องมี {MIN_PAIRS} ครั้ง)"))
    elif not real:
        print(tr("   No clear link in your data: a difference this small can be chance",
                 "   ยังไม่เห็นความสัมพันธ์ชัดเจน: ต่างกันแค่นี้อาจเป็นเรื่องบังเอิญ"))
    elif r > 0:
        print(tr("   You run more efficiently after better sleep (a link, not proof of cause)",
                 "   นอนดีแล้ววิ่งประหยัดแรงกว่า (เป็นความสัมพันธ์ ไม่ใช่ข้อพิสูจน์สาเหตุ)"))
    else:
        print(tr("   Better sleep goes with less efficient runs here: probably something else, such as heat or fatigue",
                 "   นอนดีแต่วิ่งเปลืองแรงกว่า: น่าจะมาจากปัจจัยอื่น เช่น อากาศหรือความล้า"))
    if show_insight:
        print(tr("\n📋 Latest runs:", "\n📋 ครั้งล่าสุด:"))
        for x in rows[:-16:-1]:
            print(f"   {x['day']}  sleep {x['sleep']:>3}  {x['hrv'][:10]:<10} HR {x['hr']:.0f}  {fmt_pace(x['pace'])}  {x['mpb']:.3f}")
    print("=" * 60)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--days",     type=int, default=90)
    parser.add_argument("--insight",  action="store_true")
    parser.add_argument("--backfill", action="store_true",
                        help="Fetch historical health data from Garmin API into local cache")
    args = parser.parse_args()

    if args.backfill:
        backfill_health_cache(args.days)
    else:
        correlate(args.days, args.insight)


if __name__ == "__main__":
    main()
