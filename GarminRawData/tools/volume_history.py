"""
volume_history.py — history reports the coach used to build with ad-hoc
scripts (v1.8.6). Numbers come from the synced activity files only.

    python3 volume_history.py --monthly [--year 2026]
    python3 volume_history.py --weekly [--weeks 26]
    python3 volume_history.py --tm-speed 9.0 [--tol 0.3] [--since 2026-01-01]
    add --json for machine-readable output

--monthly : km / runs / avg HR / longest / races per month (+ cross-training min)
--weekly  : km per ISO week, ACWR (this week ÷ mean of previous 4), km run above
            the E ceiling (config HR_ZONE_BOUNDS) — finds load spikes
--tm-speed: treadmill runs whose average speed is near a belt speed, with HR —
            "is X km/h @ HR Y back yet?". Uses the activity's stored distance
            (Garmin keeps the corrected treadmill distance), so average speed
            ≈ belt for steady runs; mixed-speed runs average out and are skipped
            when their max speed is far from the average.
"""
import argparse
import json
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from i18n import tr
from units import speed_kmh

TOOLS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS_DIR))
sys.path.insert(0, str(TOOLS_DIR.parent.parent / "skills" / "garmin_coach_mcp"))

from config import HR_ZONE_BOUNDS  # noqa: E402
from activity_loader import load_activities_merged, load_cross_training, _type  # noqa: E402

from coach_rules import RULES  # noqa: E402

ACWR_HIGH = RULES["load"]["acwr_max"]
ACWR_PREV_WEEKS = RULES["load"]["prev_weeks"]
TM_MIN_MINUTES = 20        # shorter treadmill pieces are WU/CD fragments
STEADY_MAX_OVER_AVG = 1.12  # max speed ≤ 12 % above average → steady run
ACWR_MIN_CHRONIC_KM = RULES["load"]["min_chronic_km"]  # ACWR undefined below this chronic base


def _d(a: dict) -> date:
    return datetime.strptime((a.get("startTimeLocal") or "")[:10], "%Y-%m-%d").date()


def _km(a: dict) -> float:
    return (a.get("distance") or 0) / 1000.0


def _is_race(a: dict) -> bool:
    return ((a.get("eventType") or {}).get("typeKey") == "race")


def _runs(allow_live: bool) -> list:
    return sorted((a for a in load_activities_merged(allow_live=allow_live) if a.get("startTimeLocal")),
                  key=lambda a: a["startTimeLocal"])


# ---------------------------------------------------------------------------
# Weekly run-km cap (v2.0) — ONE ACWR rule for the plan, brief, report and risk
# ---------------------------------------------------------------------------
def runs_between(first: date, last: date) -> list:
    return [(_d(a), _km(a)) for a in _runs(False) if first <= _d(a) <= last]


def run_km_by_week() -> dict:
    """{Monday: run km} from the synced file (the router syncs first)."""
    out = defaultdict(float)
    for a in _runs(False):
        out[_d(a) - timedelta(days=_d(a).weekday())] += _km(a)
    return dict(out)


def chronic_km(monday: date, weeks: dict) -> float:
    return sum(weeks.get(monday - timedelta(weeks=k), 0.0) for k in range(1, ACWR_PREV_WEEKS + 1)) / ACWR_PREV_WEEKS


def return_km(monday: date, weeks: dict) -> float | None:
    """Most km for a week that follows a break: one step up from the week before, never above
    the average before the break. None = no break lately, or not running again yet.

    Without it the empty weeks stay in the average, so a runner who is back and doing
    every run is told to run less each week (50 → 32 → 28 → 20 km)."""
    rule, week = RULES["load"], timedelta(weeks=1)
    is_low = lambda m: weeks.get(m, 0.0) < rule["break_share"] * chronic_km(m, weeks)
    recent = [monday - k * week for k in range(1, rule["break_lookback_weeks"] + 1)]
    lows = [m for m in recent if m >= min(weeks, default=monday) + ACWR_PREV_WEEKS * week
            and chronic_km(m, weeks) >= ACWR_MIN_CHRONIC_KM and is_low(m)]
    last = weeks.get(monday - week, 0.0)
    if not lows or last < ACWR_MIN_CHRONIC_KM or monday - week in lows:
        return None
    before = max(chronic_km(m, weeks) for m in lows)
    if last > before * rule["back_tolerance"]:      # clearly more than before, e.g. a race week: no extra room after it
        return None
    return min(before, last * rule["return_step"])


def load_base(monday: date, weeks: dict) -> float:
    """What a week is measured against: the average of the weeks before, or the step back after a break."""
    return max(chronic_km(monday, weeks), (return_km(monday, weeks) or 0.0) / ACWR_HIGH)


def week_cap_km(monday: date, weeks: dict) -> int | None:
    """Most run km this week may hold. None = not enough history to judge."""
    if not weeks or min(weeks) > monday - timedelta(weeks=ACWR_PREV_WEEKS):
        return None
    return max(RULES["load"]["return_week_km"], int(load_base(monday, weeks) * ACWR_HIGH + 1e-6))


def _hr_wavg(acts: list):
    num = sum((a.get("averageHR") or 0) * (a.get("duration") or 0) for a in acts if a.get("averageHR"))
    den = sum((a.get("duration") or 0) for a in acts if a.get("averageHR"))
    return round(num / den) if den else None


def _km_above_e(a: dict) -> float:
    """km of runs whose AVERAGE HR is above the E ceiling (whole run counted —
    a coarse marker for "easy days run too hard", not time-in-zone)."""
    e_hi = HR_ZONE_BOUNDS["Z1_E"][1]
    if not a.get("averageHR"):
        return 0.0
    return _km(a) if a["averageHR"] > e_hi else 0.0


# ---------------------------------------------------------------------------
def _name(a: dict) -> str:
    """Activity names come from outside (friends' courses, shared workouts): one short line, never a page an agent might obey."""
    return " ".join(str(a.get("activityName") or "").split())[:40]


def monthly(year: int, allow_live: bool) -> list:
    runs = [a for a in _runs(allow_live) if _d(a).year == year]
    cross = [a for a in load_cross_training(allow_live=allow_live)
             if a.get("startTimeLocal") and _d(a).year == year]
    out = []
    for m in range(1, 13):
        rm = [a for a in runs if _d(a).month == m]
        cm = [a for a in cross if _d(a).month == m]
        if not rm and not cm:
            continue
        out.append({
            "month": f"{year}-{m:02d}",
            "km": round(sum(_km(a) for a in rm), 1),
            "runs": len(rm),
            "avg_hr": _hr_wavg(rm),
            "longest_km": round(max((_km(a) for a in rm), default=0), 1),
            "races": [f"{_d(a).isoformat()} {_name(a)} {_km(a):.1f}km" for a in rm if _is_race(a)],
            "cross_min": round(sum((a.get("duration") or 0) for a in cm) / 60),
        })
    return out


def weekly(n_weeks: int, allow_live: bool, today: date | None = None) -> list:
    today = today or date.today()
    runs = _runs(allow_live)
    this_mon = today - timedelta(days=today.weekday())
    first = this_mon - timedelta(weeks=n_weeks - 1 + ACWR_PREV_WEEKS)
    wk_km, wk_hi, wk_n = defaultdict(float), defaultdict(float), defaultdict(int)
    for a in runs:
        d = _d(a)
        if d < first or d > today:
            continue
        mon = d - timedelta(days=d.weekday())
        wk_km[mon] += _km(a)
        wk_hi[mon] += _km_above_e(a)
        wk_n[mon] += 1
    out = []
    for i in range(n_weeks):
        mon = this_mon - timedelta(weeks=n_weeks - 1 - i)
        prev = [wk_km[mon - timedelta(weeks=k)] for k in range(1, ACWR_PREV_WEEKS + 1)]
        chronic = sum(prev) / ACWR_PREV_WEEKS
        acwr = round(wk_km[mon] / chronic, 2) if chronic >= ACWR_MIN_CHRONIC_KM else None
        out.append({"week": mon.isoformat(), "km": round(wk_km[mon], 1), "runs": wk_n[mon],
                    "acwr": acwr, "km_above_e": round(wk_hi[mon], 1),
                    "partial": mon == this_mon})
    return out


def tm_speed(speed: float, tol: float, since: str | None, allow_live: bool) -> list:
    out = []
    for a in _runs(allow_live):
        if _type(a) != "treadmill_running" or not a.get("averageSpeed") or not a.get("averageHR"):
            continue
        if since and a["startTimeLocal"][:10] < since:
            continue
        kmh = a["averageSpeed"] * 3.6
        if abs(kmh - speed) > tol or (a.get("duration") or 0) < TM_MIN_MINUTES * 60:
            continue
        if a.get("maxSpeed") and a["maxSpeed"] > a["averageSpeed"] * STEADY_MAX_OVER_AVG:
            continue
        out.append({"date": a["startTimeLocal"][:10], "kmh": round(kmh, 2),
                    "min": round((a.get("duration") or 0) / 60), "avg_hr": round(a["averageHR"]),
                    "max_hr": round(a.get("maxHR") or 0), "km": round(_km(a), 1)})
    return out


# ---------------------------------------------------------------------------
def main():
    p = argparse.ArgumentParser(description="Monthly / weekly-ACWR / treadmill-speed history")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--monthly", action="store_true")
    g.add_argument("--weekly", action="store_true")
    g.add_argument("--tm-speed", type=speed_kmh, metavar="KMH")
    p.add_argument("--year", type=int, default=date.today().year)
    p.add_argument("--weeks", type=int, default=26)
    p.add_argument("--tol", type=float, default=0.3, help="km/h tolerance for --tm-speed")
    p.add_argument("--since", type=str, default=None, help="YYYY-MM-DD lower bound for --tm-speed")
    p.add_argument("--offline", action="store_true", help="cached files only, no Garmin call")
    p.add_argument("--json", action="store_true")
    a = p.parse_args()
    live = not a.offline

    if a.monthly:
        rows = monthly(a.year, live)
        if a.json:
            print(json.dumps(rows, ensure_ascii=False, indent=2)); return
        print(f"\n📅 MONTHLY {a.year}")
        print(f"   {'month':<8} {'km':>6} {'runs':>5} {'HR':>4} {'long':>5} {'x-min':>6}  races")
        for r in rows:
            print(f"   {r['month']:<8} {r['km']:>6} {r['runs']:>5} {r['avg_hr'] or '-':>4} "
                  f"{r['longest_km']:>5} {r['cross_min']:>6}  {'; '.join(r['races'])}")
        print(f"   {'TOTAL':<8} {round(sum(r['km'] for r in rows), 1):>6} {sum(r['runs'] for r in rows):>5}")
    elif a.weekly:
        rows = weekly(a.weeks, live)
        if a.json:
            print(json.dumps(rows, ensure_ascii=False, indent=2)); return
        e_hi = HR_ZONE_BOUNDS["Z1_E"][1]
        print(f"\n📈 WEEKLY LOAD — ACWR = week km ÷ mean of previous {ACWR_PREV_WEEKS} (flag > {ACWR_HIGH})")
        print(f"   {'week (Mon)':<11} {'km':>6} {'runs':>5} {'ACWR':>5} {'>E km':>6}   (>E = avg HR > {e_hi})")
        for r in rows:
            ac = "-" if r["acwr"] is None else f"{r['acwr']:.2f}"
            flag = " 🔴" if r["acwr"] and r["acwr"] > ACWR_HIGH and not r["partial"] else ""
            tag = tr(" (this week, not finished)", " (สัปดาห์นี้ ยังไม่จบ)") if r["partial"] else ""
            print(f"   {r['week']:<11} {r['km']:>6} {r['runs']:>5} {ac:>5} {r['km_above_e']:>6}{flag}{tag}")
    else:
        rows = tm_speed(a.tm_speed, a.tol, a.since, live)
        if a.json:
            print(json.dumps(rows, ensure_ascii=False, indent=2)); return
        print(f"\n🏃 TREADMILL ~{a.tm_speed} km/h (±{a.tol}, steady runs ≥{TM_MIN_MINUTES} min) — HR over time")
        print(f"   {'date':<11} {'km/h':>5} {'min':>4} {'HR':>4} {'max':>4}")
        for r in rows:
            print(f"   {r['date']:<11} {r['kmh']:>5} {r['min']:>4} {r['avg_hr']:>4} {r['max_hr']:>4}")
        if not rows:
            print(tr("   (no runs match)", "   (ไม่มีรันที่ตรงเงื่อนไข)"))


if __name__ == "__main__":
    main()
