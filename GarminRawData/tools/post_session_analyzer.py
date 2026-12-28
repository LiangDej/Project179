#!/usr/bin/env python3
"""
post_session_analyzer.py — JD Analytics Toolkit (P1)
วิเคราะห์เซสชันที่วิ่งจบ: Decoupling, Zone%, Power, GCT, Cadence, Stamina
รองรับทั้ง Quality Run (T/I/R) และ Easy Run depth analysis

Usage:
    python3 post_session_analyzer.py --latest
    python3 post_session_analyzer.py --id <activity_id>
    python3 post_session_analyzer.py --latest --update-log   # บันทึกผลลง session log
"""

from __future__ import annotations

import os
import re
import sys
import json
import argparse
from pathlib import Path
from datetime import date, datetime
from i18n import tr
from units import speed_kmh
from dotenv import load_dotenv

# --- Config ---
BASE_DIR = Path(__file__).parent.parent
SECURE_ENV = Path.home() / ".config" / "garmin-coach" / ".env"
# Load only from secure path — never from project/synced directory
load_dotenv(dotenv_path=SECURE_ENV)

# Import athlete constants from single source of truth
sys.path.append(str(BASE_DIR.parent / "skills" / "garmin_coach_mcp"))
from config import ATHLETE, HR_ZONES, BASELINES, ZONE_PCT  # noqa: E402
from coach_rules import RULES  # noqa: E402
from form_analysis import detect_strides, hr_outside  # noqa: E402
from run_notes import note_for  # noqa: E402
import fitness_check  # noqa: E402

ZONE_LABELS = ["Z1(Easy)", "Z2(M)", "Z3(T)", "Z4(I)", "Z5(R)"]
ZONES = HR_ZONES  # alias for compatibility

# v1.7.1: single session log — graded results go into sessions_master.json
# (record["analysis"]) via session_logger.save_analysis; sessions.json retired.
SESSION_LOG_PATH = BASE_DIR / "QualitySessionLog" / "sessions_master.json"


# ---------------------------------------------------------------------------
# Garmin client helpers
# ---------------------------------------------------------------------------
def get_garmin_client():
    """The shared client (IPv4-first, MFA guard) — was a second login copy here."""
    from garmin_client import get_client
    try:
        return get_client()
    except (OSError, ValueError, RuntimeError, ImportError) as e:
        raise SystemExit(f"❌ {str(e).strip().lstrip('❌ ')}")   # the reason, without a traceback


def fetch_activity(act_id):
    qd_dir = BASE_DIR / "QualityDetails"
    cache_dir = BASE_DIR / "SessionCache"

    # 1. Try QualityDetails first (pattern: quality_*_{act_id}.json)
    if qd_dir.exists():
        for f in qd_dir.glob(f"quality_*_{act_id}.json"):
            print(f"📂 Loading session {act_id} from QualityDetails ({f.name})...")
            with open(f, "r", encoding="utf-8") as fh:
                return json.load(fh)

    # 2. Try SessionCache (pattern: session_{act_id}.json)
    cache_dir.mkdir(exist_ok=True)
    cache_file = cache_dir / f"session_{act_id}.json"
    if cache_file.exists():
        print(f"📂 Loading session {act_id} from SessionCache...")
        with open(cache_file, "r", encoding="utf-8") as f:
            return json.load(f)

    # 3. Download to SessionCache
    print(f"📡 Downloading session {act_id} from Garmin...")
    client = get_garmin_client()
    try:
        data = client.get_activity_details(act_id)
    except Exception as e:
        raise SystemExit(tr(f"❌ Garmin did not send this run ({e}). Nothing was analysed; try again in a few minutes.",
                            f"❌ Garmin ไม่ส่งข้อมูลการวิ่งนี้ ({e}) ยังไม่ได้วิเคราะห์อะไร ลองใหม่ในอีกไม่กี่นาที"))

    # Attach summary DTO (for canonical avg pace — fixes TM speed-sample bias)
    try:
        summary = client.get_activity(act_id)
        if isinstance(summary, dict):
            data["_activitySummary"] = summary
    except Exception as e:
        print(f"⚠️  summary fetch failed: {e}")

    # Attach lap splits (for per-rep quality analysis)
    try:
        splits = client.get_activity_splits(act_id)
        if isinstance(splits, dict):
            data["_activitySplits"] = splits
    except Exception as e:
        print(f"⚠️  splits fetch failed: {e}")

    # A run opened seconds after the upload, or on a bad connection, arrives in pieces.
    # Keep it only when complete, or the half answer would come back for ever.
    if data.get("activityDetailMetrics") and "_activitySummary" in data and "_activitySplits" in data:
        with open(cache_file, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
    return data


def _is_training(a: dict) -> bool:
    """Not the walk home, the stretching, or a 200 m recording started by mistake."""
    kind = (a.get("activityType") or {}).get("typeKey")
    return kind in CROSS_TYPES or (kind in RUN_TYPE_KEYS and ((a.get("distance") or 0) >= 1000 or (a.get("duration") or 0) >= 600))


def pick_latest(acts: list) -> tuple:
    """(the session meant by "my last run", the others of that day)."""
    acts = sorted(acts, key=lambda a: a.get("startTimeLocal") or "", reverse=True)
    day = [a for a in acts if (a.get("startTimeLocal") or "")[:10] == (acts[0].get("startTimeLocal") or "")[:10]]
    real = drop_double_recordings([a for a in day if _is_training(a)]) or day[:1]
    return real[0], real[1:]


def get_latest_activity_id():
    """Fetch latest activity from Garmin live (fixes stale cache bug)."""
    today = date.today().isoformat()
    try:
        from garmin_client import get_client
        acts = get_client().get_activities(0, 10)
    except Exception as e:
        why = str(e).strip().lstrip("❌ ")
        from activity_loader import load_load_activities
        acts = [a for a in load_load_activities(allow_live=False) if (a.get("startTimeLocal") or "")[:10] == today]
        if not acts:       # an older run would be reported as if it were today's
            raise SystemExit(tr(f"❌ {why}\n  Today's run is not saved here yet, so nothing was analysed (--id analyses an older one).",
                                f"❌ {why}\n  ยังไม่มีการวิ่งของวันนี้ในเครื่อง จึงยังไม่ได้วิเคราะห์อะไร (ใช้ --id ถ้าจะดูการวิ่งเก่า)"))
        print(tr(f"⚠️  Garmin is not answering: using today's run as last synced ({why.splitlines()[0]})",
                 f"⚠️  Garmin ไม่ตอบ: ใช้การวิ่งของวันนี้จาก sync ล่าสุด ({why.splitlines()[0]})"))
    if not acts:
        raise SystemExit(tr("❌ No activity on Garmin yet", "❌ ยังไม่มีกิจกรรมใน Garmin"))
    a, others = pick_latest(acts)
    if a["startTimeLocal"][:10] != today:
        print(tr(f"⚠️  Nothing recorded today: this is the session of {a['startTimeLocal'][:10]}. Just finished? Sync the watch to the phone first.",
                 f"⚠️  วันนี้ยังไม่มีการบันทึก นี่คือของวันที่ {a['startTimeLocal'][:10]} ถ้าเพิ่งวิ่งเสร็จให้ sync นาฬิกากับมือถือก่อน"))
    for o in others:
        print(tr(f"ℹ️  Same day, not analysed here: {(o.get('distance') or 0) / 1000:.1f} km at {o['startTimeLocal'][11:16]} (--id {o['activityId']})",
                 f"ℹ️  วันเดียวกันที่ยังไม่ได้วิเคราะห์: {(o.get('distance') or 0) / 1000:.1f} km เวลา {o['startTimeLocal'][11:16]} (--id {o['activityId']})"))
    return a["activityId"], a["startTimeLocal"]


def get_activity_meta(act_id, data: dict | None = None):
    """(startTimeLocal, duration) — runs AND cross-training, else the fetched
    activity's own summary (v1.8: --id on an elliptical gave date 'custom')."""
    from activity_loader import load_load_activities
    for a in load_load_activities():
        if a["activityId"] == act_id:
            return a["startTimeLocal"], a.get("duration", 0)
    sd = ((data or {}).get("_activitySummary") or {}).get("summaryDTO") or {}
    if sd.get("startTimeLocal"):
        return sd["startTimeLocal"].replace("T", " ")[:19], sd.get("duration", 0)
    return None, 0


from activity_loader import CROSS_TYPES, INDOOR_RUN_TYPES, RUN_TYPES as RUN_TYPE_KEYS, drop_double_recordings  # noqa: E402


def cross_training_report(act_id: int, data: dict) -> dict:
    """Non-running cardio (elliptical, bike, swim…): HR-based summary only —
    pace/cadence/GCT/decoupling/form are running metrics and are skipped, and
    nothing is written to the RUNNING session log."""
    from training_load import calc_hr_tss
    s = (data.get("_activitySummary") or {})
    sd = s.get("summaryDTO") or {}
    tk = (s.get("activityTypeDTO") or {}).get("typeKey", "?")
    hrs = [m["metrics"][i] for m in data.get("activityDetailMetrics", [])
           for i, d in enumerate(data.get("metricDescriptors", []))
           if d.get("key") == "directHeartRate" and m["metrics"][i] is not None] \
        if data.get("metricDescriptors") else []
    zones = {}
    if hrs:
        for name, lo, hi in HR_ZONES:
            zones[name] = round(sum(1 for h in hrs if lo <= h < hi or (name == HR_ZONES[-1][0] and h >= lo)) / len(hrs) * 100, 1)
    act = {"averageHR": sd.get("averageHR"), "duration": sd.get("duration")}
    out = {"activity_id": act_id, "type": tk, "date": (sd.get("startTimeLocal") or "")[:10],
           "duration_min": round((sd.get("duration") or 0) / 60, 1),
           "avg_hr": sd.get("averageHR"), "max_hr": sd.get("maxHR"),
           "hr_tss": calc_hr_tss(act), "zone_pct": zones,
           "aerobic_te": sd.get("trainingEffect"), "anaerobic_te": sd.get("anaerobicTrainingEffect"),
           "e_ceiling": HR_ZONES[0][2]}
    return out


def print_cross_training(r: dict):
    print(f"\n{'=' * 55}\n🚴 CROSS-TRAINING REPORT | {r['date']} | {r['type']}\n{'=' * 55}")
    print(f"⏱️  {r['duration_min']} min | ❤️  HR avg {r['avg_hr']} / max {r['max_hr']} (E ceiling {r['e_ceiling']})")
    if r["zone_pct"]:
        print("📊 Zones: " + "  ".join(f"{k.split()[0]} {v}%" for k, v in r["zone_pct"].items()))
    from activity_loader import CROSS_TYPES
    counted = tr("counted in PMC/ACWR",
                 "นับเข้า PMC/ACWR แล้ว") if r["type"] in CROSS_TYPES else tr("not counted in PMC (strength/walk etc.)",
                                                                          "ไม่นับเข้า PMC (strength/walk ฯลฯ)")
    print(f"📈 hrTSS {r['hr_tss']} ({counted}) | Aerobic TE {r['aerobic_te']} | Anaerobic TE {r['anaerobic_te']}")
    print(tr("ℹ️  No pace/cadence/form analysis (not a run), and not saved to the running session log",
             "ℹ️  ไม่วิเคราะห์ pace/cadence/form (ไม่ใช่การวิ่ง) และไม่บันทึกลง running session log"))
    print("=" * 55)


# ---------------------------------------------------------------------------
# Analytics helpers
# ---------------------------------------------------------------------------
def get_val(p, idx):
    if idx is not None and idx < len(p):
        return p[idx]
    return None


def classify_session(avg_hr, avg_pace_min_km, rhr=None, mhr=None):
    rhr = rhr or ATHLETE["rhr"]
    mhr = mhr or ATHLETE["mhr"]
    hrr = mhr - rhr
    hr_pct = (avg_hr - rhr) / hrr * 100
    if hr_pct < ZONE_PCT["E"]:
        return "Easy Run"
    elif hr_pct < ZONE_PCT["M"]:
        return "Marathon Pace"
    elif hr_pct < ZONE_PCT["T"]:
        return "Threshold (T)"
    elif hr_pct < ZONE_PCT["I"]:
        return "Interval (I)"
    else:
        return "Repetition (R)"


def is_easy_too_hard(laps: list, avg_hr: float, pace_min_km: float, is_treadmill: bool) -> bool:
    """A steady run a few beats over the E ceiling is an easy run done too hard (v2.4).
    Before, 147 bpm under a 145 ceiling became "Marathon Pace", a quality session graded S.
    A watch reads belt speed low, so on a treadmill only heart rate counts."""
    rule, ceiling = RULES["session"], ZONES[0][2]
    rows = [(l.get("averageHR") or avg_hr, l["duration"], l["duration"] / l["distance"] * 1000)
            for l in laps if (l.get("distance") or 0) > 50 and l.get("duration")]
    rows = rows or [(avg_hr, float("inf"), pace_min_km * 60)]
    hard = sum(sec for hr, sec, pace in rows if hr > ceiling + rule["easy_margin_bpm"]
               and (is_treadmill or _classify_speed(3600 / pace) != "E"))
    return hard < rule["hard_min"] * 60


def left_running_min(laps: list) -> int:
    """Minutes the watch was still recording after the run (a long lap at less than 3 km/h at the end)."""
    last = laps[-1] if laps else {}
    sec, metres = last.get("duration") or 0, last.get("distance") or 0
    return round(sec / 60) if sec >= 1200 and metres / sec < 3 / 3.6 else 0


def _is_race_day(data: dict) -> bool:
    from readiness import active_races
    day = str(((data.get("_activitySummary") or {}).get("summaryDTO") or {}).get("startTimeLocal") or "")[:10]
    return any(str(r["date"]) == day for r in active_races(active_only=False))


def calculate_decoupling(metrics, hr_idx, dist_idx, speed_idx):
    valid = [p for p in metrics if get_val(p, hr_idx) and get_val(p, speed_idx) and get_val(p, speed_idx) > 1.0]
    if len(valid) < 200:
        return None, None, None
    mid = len(valid) // 2
    h1, h2 = valid[:mid], valid[mid:]

    def eff(pts):
        avg_hr = sum(get_val(p, hr_idx) for p in pts) / len(pts)
        spd = [get_val(p, speed_idx) for p in pts if get_val(p, speed_idx) and get_val(p, speed_idx) > 1.0]
        avg_spd = sum(spd) / len(spd) if spd else 1
        return avg_hr / avg_spd if avg_spd > 0 else 0

    e1, e2 = eff(h1), eff(h2)
    dc = round(((e2 / e1) - 1) * 100, 1) if e1 > 0 else 0
    hr1 = int(sum(get_val(p, hr_idx) for p in h1) / len(h1))
    hr2 = int(sum(get_val(p, hr_idx) for p in h2) / len(h2))
    return dc, hr1, hr2


def _zone_pct(hrs: list) -> list:
    counts = [0] * 5
    for h in hrs:
        for i, (_, lo, hi) in enumerate(ZONES):
            if lo <= h < hi or (i == len(ZONES) - 1 and h >= lo):   # ≥ MHR → Z5, not dropped
                counts[i] += 1
                break
    return [round(c / (len(hrs) or 1) * 100, 1) for c in counts]


def session_tags(session_type: str, km: float) -> list:
    """The one place a run is classed: any of "quality", "long" (or neither).
    Replaces detect_session.py, which used other criteria and could disagree."""
    return (["quality"] if session_type != "Easy Run" else []) + (["long"] if km >= RULES["session"]["long_km"] else [])


def analyze(data):
    desc = {d["key"]: d["metricsIndex"] for d in data.get("metricDescriptors") or []}
    metrics = [m.get("metrics") or [] for m in data.get("activityDetailMetrics") or []]

    hr_idx      = desc.get("directHeartRate")
    dist_idx    = desc.get("sumDistance")
    speed_idx   = desc.get("directSpeed")
    cad_idx     = desc.get("directRunCadence")
    gct_idx     = desc.get("directGroundContactTime")
    pow_idx     = desc.get("directPower")
    stam_idx    = desc.get("directAvailableStamina")
    elapsed_idx = desc.get("sumElapsedDuration")
    vr_idx      = desc.get("directVerticalRatio")
    stride_idx  = desc.get("directStrideLength")

    # Detect treadmill — check both legacy + summary DTO paths
    type_key = (data.get("activityType") or {}).get("typeKey")
    if not type_key:
        type_key = (((data.get("_activitySummary") or {})
                     .get("activityTypeDTO") or {}).get("typeKey"))
    is_treadmill = type_key in INDOOR_RUN_TYPES

    active = [p for p in metrics if get_val(p, speed_idx) and get_val(p, speed_idx) > 1.5]

    hrs = [get_val(p, hr_idx) for p in metrics if get_val(p, hr_idx)]
    avg_hr = int(sum(hrs) / len(hrs)) if hrs else 0
    max_hr = int(max(hrs)) if hrs else 0

    spds = [get_val(p, speed_idx) for p in active if get_val(p, speed_idx)]
    avg_speed = sum(spds) / len(spds) if spds else 0
    pace = 1000 / (avg_speed * 60) if avg_speed > 0 else 0

    if not hrs:                 # no trace (still being processed, or none recorded): the averages may be there
        _dto = (data.get("_activitySummary") or {}).get("summaryDTO") or {}
        avg_hr, max_hr = int(_dto.get("averageHR") or 0), int(_dto.get("maxHR") or 0)

    # Canonical pace override from Garmin summary (fixes TM speed-sample bias)
    # Garmin's averageSpeed = distance / movingDuration → mathematically correct
    summary = data.get("_activitySummary") or {}
    s = summary.get("summaryDTO", summary) if isinstance(summary, dict) else {}
    canonical_speed = s.get("averageSpeed")
    if canonical_speed and canonical_speed > 0:
        canonical_pace = 1000 / (canonical_speed * 60)
        # Use canonical if it differs >5% from sample-avg (catches TM bias)
        if pace == 0 or abs(canonical_pace - pace) / max(pace, 0.01) > 0.05:
            pace = canonical_pace
            avg_speed = canonical_speed

    # Garmin streams single-leg cadence (~80-90) — double to full spm BEFORE
    # rounding to int, not after, or truncating the raw mean first (e.g.
    # int(82.8)=82 -> *2=164) systematically undercounts by 1-3 spm vs
    # Garmin's own summary field (which doubles at full precision first).
    cads = [get_val(p, cad_idx) for p in active if get_val(p, cad_idx)]
    avg_cad_raw = sum(cads) / len(cads) if cads else 0
    if 0 < avg_cad_raw < 120:
        avg_cad_raw *= 2
    avg_cad = round(avg_cad_raw)

    gcts = [get_val(p, gct_idx) for p in active if get_val(p, gct_idx)]
    avg_gct = int(sum(gcts) / len(gcts)) if gcts else 0

    vrs = [get_val(p, vr_idx) for p in active if get_val(p, vr_idx)]
    avg_vr = round(sum(vrs) / len(vrs), 1) if vrs else None

    lens = [get_val(p, stride_idx) for p in active if get_val(p, stride_idx)]
    avg_stride = round(sum(lens) / len(lens) / 100, 2) if lens else None

    pows = [get_val(p, pow_idx) for p in active if get_val(p, pow_idx) and get_val(p, pow_idx) > 50]
    avg_pow = int(sum(pows) / len(pows)) if pows else 0

    stams = [get_val(p, stam_idx) for p in metrics if get_val(p, stam_idx)]
    stam_start = int(stams[0]) if stams else None
    stam_end   = int(stams[-1]) if stams else None

    dur_raw = get_val(metrics[-1], elapsed_idx) if metrics and elapsed_idx is not None else 0
    dur_sec = int(dur_raw) if dur_raw else 0

    zone_pct = _zone_pct(hrs)

    dc, hr1, hr2 = calculate_decoupling(metrics, hr_idx, dist_idx, speed_idx)

    _zone_to_type = {"R": "Repetition (R)", "I": "Interval (I)",
                      "T": "Threshold (T)", "M": "Marathon Pace",
                      "E": "Easy Run", "TT": "Interval (I)"}      # a time trial is about 5K effort

    # Priority 1: cross-check against the prescribed workout name itself.
    # garmin_workout_pusher.py names every pushed session "Quality <T/I/R>
    # ..." (see build_threshold/build_interval) — if that tag is on the
    # activity, it IS the prescribed type, no need to infer anything.
    _act_name = (data.get("_activitySummary") or {}).get("activityName") or ""
    _tag_match = re.search(r"\bQuality\s+(TT|[EMTIR])(?=\s*(?:\d|—|$))", _act_name)   # not "Quality I had time for"

    # Priority 2 (no tag — manual/watch-recorded run): rep-window PACE (via
    # _classify_speed, auto-tracks VDOT), for genuine multi-rep interval/
    # threshold structures (≥2 reps split by recovery/WU/CD). Pace is the
    # JD-prescribed target and stays stable rep-to-rep, while avg_hr is not
    # — WU+CD dilute it toward Easy/M, and fatigue/heat drift it upward
    # within the work block itself (see decoupling above), so HR-based
    # classification can land on the wrong zone either way.

    # Priority 3 (fallback): whole-session avg_hr — used as-is for true
    # easy/long runs, and for a single unbroken block (TT/race/continuous
    # tempo effort) where there's no prescribed pace to key off and HR is
    # the truer intensity signal.
    session_type = classify_session(avg_hr, pace)
    form_scope = "whole_session"
    work = None
    _splits_for_type = data.get("_activitySplits")
    if _splits_for_type:
        _lap_data = analyze_laps(_splits_for_type, is_treadmill)
        if _lap_data and len(_lap_data["reps"]) > 1:
            _reps = _lap_data["reps"]
            _tot_t = sum(rp["duration_s"] for rp in _reps) or 1
            _rep_pace = sum(rp["pace_min_km"] * rp["duration_s"] for rp in _reps) / _tot_t
            _rep_speed_kmh = 60.0 / _rep_pace if _rep_pace > 0 else 0
            if _rep_speed_kmh > 0:
                session_type = _zone_to_type[_classify_speed(_rep_speed_kmh)]
            _rep_hr = sum(rp["avg_hr"] * rp["duration_s"] for rp in _reps) / _tot_t
            _rep_min = _tot_t / len(_reps) / 60
            if is_treadmill and session_type == "Easy Run" and _rep_min >= RULES["fitness_check"]["min_rep_min"]:
                session_type = classify_session(_rep_hr, _rep_pace)   # the watch reads the belt 4-10% slow; the heart does not
            if not is_treadmill:
                work = {"pace_s": round(_rep_pace * 60), "hr": round(_rep_hr), "rep_min": round(_rep_min, 1)}

            # Same dilution problem as HR/pace classification above, but for
            # form metrics: WU/CD/recovery jogs sit inside the plain speed>1.5
            # "active" filter used below, so headline Cadence/GCT/Power/VR
            # would otherwise blend easy-jog form with work-rep form. For a
            # real multi-rep quality session, report form AS EXECUTED during
            # the work reps only — duration-weighted across reps.
            avg_cad   = sum(rp["avg_cadence"] * rp["duration_s"] for rp in _reps) / _tot_t
            avg_pow   = sum(rp["avg_power"]   * rp["duration_s"] for rp in _reps) / _tot_t
            avg_gct   = sum(rp["avg_gct"]     * rp["duration_s"] for rp in _reps) / _tot_t
            avg_vr    = sum(rp["avg_vr"]      * rp["duration_s"] for rp in _reps) / _tot_t
            avg_stride = sum(rp["avg_stride"] * rp["duration_s"] for rp in _reps) / _tot_t
            avg_cad, avg_pow, avg_gct = round(avg_cad), round(avg_pow), round(avg_gct)
            avg_vr, avg_stride = round(avg_vr, 1), round(avg_stride, 2)
            form_scope = "work_reps"
    if (form_scope == "whole_session" and session_type != "Easy Run" and type_key != "trail_running" and not _is_race_day(data)
            and is_easy_too_hard((_splits_for_type or {}).get("lapDTOs") or [], avg_hr, pace, is_treadmill)):
        session_type = "Easy Run"
    if _tag_match:
        session_type = _zone_to_type[_tag_match.group(1)]

    strides = detect_strides(data) if session_type == "Easy Run" else None
    easy_hrs = hr_outside(data, strides["start_s"], strides["end_s"]) if strides else []

    # --- Garmin-native assessment (Plan A Tier 1) ---
    # Fields live in 3 places depending on which API returned them:
    #   1. _activitySummary top-level
    #   2. _activitySummary.summaryDTO  (preferred for trainingEffect)
    #   3. running_activities_all.json list entry (has hrTimeInZone_*, normPower, aerobicTrainingEffect)
    parent_summary = data.get("_activitySummary") or {}
    summary_dto = s if isinstance(s, dict) else {}

    # Fallback to running_activities_all.json by activityId
    act_id = data.get("activityId") or parent_summary.get("activityId")
    list_entry: dict = {}
    if act_id:
        try:
            from activity_loader import load_activities_merged
            list_entry = next((a for a in load_activities_merged() if a.get("activityId") == act_id), {})
        except Exception:
            pass

    def _g(*keys):
        """Try multiple keys across all 3 sources, return first non-None."""
        for src in (parent_summary, summary_dto, list_entry):
            for k in keys:
                v = src.get(k)
                if v is not None:
                    return v
        return None

    # summaryDTO uses "trainingEffect" (no "aerobic" prefix), list uses "aerobicTrainingEffect"
    garmin_aerobic_te    = _g("aerobicTrainingEffect", "trainingEffect")
    garmin_anaerobic_te  = _g("anaerobicTrainingEffect")
    garmin_te_label      = _g("trainingEffectLabel")
    garmin_aerobic_msg   = _g("aerobicTrainingEffectMessage")
    garmin_anaerobic_msg = _g("anaerobicTrainingEffectMessage")
    # HR time-in-zone (seconds) — only in list_entry typically
    garmin_hr_zone_sec = [(_g(f"hrTimeInZone_{i}") or 0) for i in range(1, 6)]
    # Normalized power
    garmin_norm_power = _g("normPower")

    return {
        "session_type": session_type,
        "form_scope": form_scope,
        "work": work,
        "strides": strides,
        "easy_zone_pct": _zone_pct(easy_hrs) if easy_hrs else None,
        "easy_avg_hr": int(sum(easy_hrs) / len(easy_hrs)) if easy_hrs else None,
        "duration_sec": dur_sec,
        "avg_hr": avg_hr,
        "max_hr": max_hr,
        "hr1": hr1, "hr2": hr2,
        "pace": pace,
        "cadence": avg_cad,
        "gct": avg_gct,
        "power": avg_pow,
        "stam_start": stam_start,
        "stam_end": stam_end,
        "zone_pct": zone_pct,
        "decoupling": dc,
        "is_treadmill": is_treadmill,
        "vr": avg_vr,
        "stride": avg_stride,
        "_splits": data.get("_activitySplits"),
        # Plan A Tier 1: Garmin native + derived metrics
        "garmin_aerobic_te":    garmin_aerobic_te,
        "garmin_anaerobic_te":  garmin_anaerobic_te,
        "garmin_te_label":      garmin_te_label,
        "garmin_aerobic_msg":   garmin_aerobic_msg,
        "garmin_anaerobic_msg": garmin_anaerobic_msg,
        "garmin_hr_zone_sec":   garmin_hr_zone_sec,
        "garmin_norm_power":    garmin_norm_power,
    }


# ---------------------------------------------------------------------------
# Easy run depth analysis (Gap 5)
# ---------------------------------------------------------------------------
def analyze_easy_run(r):
    """Additional metrics for Easy Run sessions — aerobic discipline check."""
    # The stride block is prescribed fast running — grade the easy part only.
    z = r.get("easy_zone_pct") or r["zone_pct"]
    # v1.8.1: easy = JD E zone (Z1) ONLY. Z1+Z2 counted marathon-HR time as
    # easy — a run at 170 bpm graded "A Truly aerobic" under the 154 ceiling.
    z1_e = z[0]
    above_easy = z[1] + z[2] + z[3] + z[4]
    avg_hr = r.get("easy_avg_hr") or r["avg_hr"]
    hr_delta = avg_hr - ZONES[0][2]  # diff vs E ceiling (config)

    if not avg_hr or not sum(z):
        no_hr = (tr("— no heart rate in this recording, so the effort cannot be graded", "— ไม่มีข้อมูลหัวใจ จึงให้เกรดความหนักไม่ได้") if not avg_hr else
                 tr("— Garmin has only the average so far; run this again in a few minutes", "— Garmin มีแค่ค่าเฉลี่ย ลองใหม่ในอีกไม่กี่นาที"))
        return {"z1_e_pct": 0, "above_easy_pct": 0, "hr_trend": no_hr, "aerobic_efficiency": "—", "grade": no_hr}

    if z1_e >= EASY_GRADE_A_PCT and hr_delta <= 0:
        grade = tr("A ✅  — Perfect easy run, truly aerobic", "A ✅  — Easy run สมบูรณ์แบบ Truly aerobic")
    elif z1_e >= EASY_GRADE_B_PCT:
        grade = tr(f"B 🟡 — Went above E at times; slow down to keep HR under {HR_ZONES[0][2]} bpm",
                   f"B 🟡 — หลุดเหนือ E บางช่วง ลด Pace ให้ HR อยู่ใต้ {HR_ZONES[0][2]} bpm")
    else:
        grade = tr(f"C ⚠️  — Too hard for an easy run; keep HR under {HR_ZONES[0][2]} bpm",
                   f"C ⚠️  — Easy run หนักเกินไป ลด HR ให้อยู่ใต้ {HR_ZONES[0][2]} bpm")

    hr_trend = tr("✅ in the E zone",
                  "✅ อยู่ใน E-zone") if hr_delta <= 0 else tr(f"⚠️ {hr_delta:+} bpm over the E-zone ceiling",
                                                          f"⚠️ เกิน E-zone ceiling {hr_delta:+} bpm")

    dc = r["decoupling"]
    if dc is not None:
        if dc <= 5:
            ae_comment = tr("✅ Very good aerobic efficiency (drift < 5%)",
                            "✅ Aerobic Efficiency ดีมาก (drift < 5%)")
        elif dc <= 10:
            ae_comment = tr("🟡 Fair aerobic efficiency (drift 5–10%)",
                            "🟡 Aerobic Efficiency ปานกลาง (drift 5–10%)")
        else:
            ae_comment = tr("⚠️ Low aerobic efficiency (drift > 10%) — slow down",
                            "⚠️ Aerobic Efficiency ต่ำ (drift > 10%) — ควรลด Pace")
    else:
        ae_comment = tr("N/A (not enough data to calculate drift)", "N/A (ข้อมูลไม่พอคำนวณ drift)")

    return {
        "z1_e_pct": z1_e,
        "above_easy_pct": above_easy,
        "hr_trend": hr_trend,
        "aerobic_efficiency": ae_comment,
        "grade": grade,
    }


# ---------------------------------------------------------------------------
# Quality run grading
# ---------------------------------------------------------------------------
DC_GRADE_A, DC_GRADE_B = 8, 12   # decoupling % bands below Friel's 5 % "good"
EASY_GRADE_A_PCT, EASY_GRADE_B_PCT = 90, 75   # % of easy-run time inside JD E


def grade_session(r):
    """S/A need low decoupling + form inside the athlete's own baselines
    (athlete.json → form_baselines; v1.8 — cadence 155/153 + VR 8.5/9.5 were
    typed in here, separate from BASELINES)."""
    dc  = r["decoupling"] or 0
    cad = r["cadence"] or 0
    vr  = r["vr"] or 0
    B = BASELINES
    if fitness_check.too_fast(r.get("work_vdot")):
        return tr(f"C ⚠️ — Heart at threshold or above, but the pace was that of VDOT {r['work_vdot']:g}, not {ATHLETE['vdot']:g}",
                  f"C ⚠️ — หัวใจถึง threshold หรือเกิน แต่ pace เทียบได้ VDOT {r['work_vdot']:g} ไม่ใช่ {ATHLETE['vdot']:g}")
    if dc < B["decoupling_good"] and cad >= B["grade_cadence_s"] and (vr == 0 or vr <= B["vr_good"]):
        return "S 🏆"
    elif dc < DC_GRADE_A and cad >= B["grade_cadence_a"] and (vr == 0 or vr <= B["vr_warn"]):
        return "A ✅"
    elif dc < DC_GRADE_B:
        return "B 🟡"
    else:
        return "C ⚠️"


def flag_issues(r):
    """v1.8.6: cadence / VR / power floors in form_baselines are speed-bound
    (set from T/I/race efforts). On an Easy Run at E pace — e.g. treadmill
    8.0 km/h — they fired on EVERY run (cadence 164, VR 8.5, power 238 are
    unreachable at 7:30/km), drowning the real flags. Easy runs now skip the
    speed-bound form flags; the values are still printed in the report."""
    flags = []
    easy = r.get("session_type") == "Easy Run"
    if not easy and r["cadence"] and r["cadence"] < BASELINES["cadence_min"]:
        flags.append(tr(f"⚠️  Low Cadence ({r['cadence']} spm < {BASELINES['cadence_min']} target) — check form/compensation",
                        f"⚠️  Cadence ต่ำ ({r['cadence']} spm < {BASELINES['cadence_min']} เป้าหมาย) — ตรวจสอบ form/compensation"))

    gct_threshold = BASELINES["gct_max"] + (BASELINES["gct_treadmill_add"] if r.get("is_treadmill") else 0)
    if r["gct"] and r["gct"] > gct_threshold:
        tag = " (Treadmill +20ms)" if r.get("is_treadmill") else ""
        flags.append(tr(f"⚠️  High GCT ({r['gct']}ms > {gct_threshold}ms) — too long on the ground{tag}",
                        f"⚠️  GCT สูง ({r['gct']}ms > {gct_threshold}ms) — Ground contact นานเกินไป{tag}"))

    if r["vr"] and not easy:
        if r["vr"] > BASELINES["vr_warn"]:
            flags.append(tr(f"🔴 High Vertical Ratio ({r['vr']}%) — energy lost to bounce (target ≤{BASELINES['vr_good']}%)",
                            f"🔴 Vertical Ratio สูง ({r['vr']}%) — สูญเสียพลังงานแนวตั้ง (เป้า ≤{BASELINES['vr_good']}%)"))

    # Power band is one fixed range, not speed-aware: the floor only means
    # something on quality (struggling), the ceiling only on easy (running
    # the easy day too hard). v1.8.6: the all-out TT (329 W) was flagged
    # "Power สูง" and every 8.0 km/h easy run "Power ต่ำ".
    if r["power"]:
        if not easy and BASELINES.get("power_min") and r["power"] < BASELINES["power_min"]:
            flags.append(tr(f"🟡 Low power ({r['power']}W < {BASELINES['power_min']}W)",
                            f"🟡 Power ต่ำ ({r['power']}W < {BASELINES['power_min']}W)"))
        elif easy and BASELINES.get("power_max") and r["power"] > BASELINES["power_max"]:
            flags.append(tr(f"🟡 Power too high for an easy day ({r['power']}W > {BASELINES['power_max']}W)",
                            f"🟡 Power สูงเกินสำหรับวัน easy ({r['power']}W > {BASELINES['power_max']}W)"))

    dc = r["decoupling"]
    if dc is not None:
        if dc > BASELINES["decoupling_warn"]:
            flags.append(tr(f"🔴 Very high HR Drift ({dc}%) — your aerobic base does not support this pace yet",
                            f"🔴 HR Drift สูงมาก ({dc}%) — Aerobic base ยังไม่รองรับ Pace นี้"))
        elif dc > BASELINES["decoupling_good"]:
            flags.append(tr(f"🟡 Moderate HR Drift ({dc}%) — acceptable, but keep an eye on it",
                            f"🟡 HR Drift ปานกลาง ({dc}%) — ยอมรับได้แต่ควรสังเกต"))

    if r["stam_start"] and r["stam_end"]:
        drain = r["stam_start"] - r["stam_end"]
        if drain > BASELINES["stamina_drain_max"]:
            flags.append(tr(f"🔴 Stamina drained fast ({drain}% drain) — session too hard; recover 48h+",
                            f"🔴 Stamina หมดเร็ว ({drain}% drain) — เซสชันหนักเกิน Recovery 48h+"))

    bb_drain = (r["bb_start"] - r["bb_end"]) if r.get("bb_start") and r.get("bb_end") \
        else (-r["bb_delta"] if r.get("bb_delta") is not None else None)
    if bb_drain is not None:
        if bb_drain > 35:
            flags.append(tr(f"🔴 Large Body Battery drop (-{bb_drain}) — this session took too much out of you",
                            f"🔴 Body Battery ลดลงเยอะมาก (-{bb_drain}) — ร่างกายใช้พลังงานเกินในเซสชันนี้"))
    return flags


# ---------------------------------------------------------------------------
# BB drain helper
# ---------------------------------------------------------------------------
def get_bb_drain(client, date_str, start_str, duration_sec):
    """Return (bb_start, bb_end) sampled as close as possible to the run's
    actual start/end times. Garmin's bodyBatteryValuesArray is sometimes
    very sparse (as few as 5-6 points/day if the watch isn't tracking
    continuously) — matching to whatever's nearest without a distance check
    can silently pair a point hours away from the run (e.g. that morning's
    BB, or that evening's) and report a huge "drain" that's really just the
    rest of the day's normal drift, not the run. Discard any match more
    than BB_MATCH_MAX_GAP_MS away rather than use a stale value unflagged.
    """
    from datetime import timedelta
    BB_MATCH_MAX_GAP_MS = 20 * 60 * 1000  # 20min — beyond this, don't trust the match
    try:
        bb_data = client.get_body_battery(date_str, date_str)
        if not bb_data or not isinstance(bb_data, list):
            return None, None
        vals = bb_data[0].get("bodyBatteryValuesArray", [])
        if not vals:
            return None, None

        start_dt = datetime.strptime(start_str, "%Y-%m-%d %H:%M:%S")
        end_dt   = start_dt + timedelta(seconds=duration_sec)
        start_ms = start_dt.timestamp() * 1000
        end_ms   = end_dt.timestamp() * 1000

        bb_start = bb_end = None
        for v in reversed(vals):
            if v[0] <= start_ms:
                if start_ms - v[0] <= BB_MATCH_MAX_GAP_MS:
                    bb_start = int(v[1])
                break
        for v in vals:
            if v[0] >= end_ms:
                if v[0] - end_ms <= BB_MATCH_MAX_GAP_MS:
                    bb_end = int(v[1])
                break
        return bb_start, bb_end
    except Exception:
        return None, None


# ---------------------------------------------------------------------------
# Formatting helpers
# ---------------------------------------------------------------------------
def format_dur(sec):
    h = sec // 3600
    m = (sec % 3600) // 60
    s = sec % 60
    if h > 0:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def analyze_laps(splits: dict, is_treadmill: bool = False,
                 rep_speeds_kmh: list | None = None) -> dict | None:
    """Group lap splits into reps (ACTIVE blocks separated by REST/WU/CD).

    Returns dict with: reps[], recoveries[], wu_km, cd_km, structure_str
    Each rep: {n, dist_km, duration_s, pace_min_km, avg_hr, max_hr, lap_ids}
    """
    if not splits or not isinstance(splits, dict):
        return None
    laps = splits.get("lapDTOs") or []
    if not laps:
        return None

    reps = []
    recoveries = []
    strides = []
    wu_km = cd_km = 0.0
    cur = None  # current rep buffer
    rep_n = 0

    # Some workouts (seen on structured-workout pushes) tag every lap
    # "INTERVAL" with no WARMUP/RECOVERY/COOLDOWN at all — the jog-recovery
    # laps between reps are still there, just mistagged as INTERVAL like the
    # work laps. Left alone, the pre-pass below can misfile a slow recovery
    # lap as a "stride" (short + followed by another ACTIVE lap), and reps
    # split by GPS/distance auto-lap (e.g. one 8min rep crossing a 1km mark)
    # get counted as separate reps instead of one. Use PACE, not just
    # duration/tag, to tell recovery jogs and true reps apart.
    from config import VDOT_PACES as _VP
    _fast_thresh = _VP["M"][1]   # slower than this -> not a stride candidate
    _slow_thresh = _VP["E"][1]   # slower than this -> definitely a recovery jog

    def _lap_pace_sec_km(lap):
        dist_km = (lap.get("distance") or 0) / 1000
        dur = lap.get("duration") or 0
        return (dur / dist_km) if dist_km > 0.01 else None

    # Reference work-pace: some sessions (e.g. a treadmill interval with the
    # recovery jog set to a brisk ~9km/h, not a slow shuffle) have recovery
    # laps that are still faster than VDOT_PACES["E"]'s slow end — the
    # absolute _slow_thresh check below misses those entirely, so every lap
    # stays tagged INTERVAL and analyze_laps() can't split reps from
    # recovery, which then makes the caller fall back to whole-session
    # avg HR/pace and misclassify the whole thing as an Easy run. Fix: also
    # flag a lap as recovery when it's meaningfully slower (>=15%) than the
    # session's own fast-lap (work-rep) pace, not just slower than a fixed
    # VDOT-derived floor.
    _fast_lap_paces = [p for p in (_lap_pace_sec_km(l) for l in laps)
                        if p is not None and p <= _fast_thresh]
    _work_pace_ref = (sum(_fast_lap_paces) / len(_fast_lap_paces)
                       if _fast_lap_paces else None)

    # Pre-pass: reclassify short ACTIVE laps as STRIDE when:
    #   - duration < 180s
    #   - NOT followed by RECOVERY/REST (i.e. they precede a real rep)
    #   - pace is actually fast (rules out a short slow recovery-jog lap)
    laps = list(laps)
    for i, lap in enumerate(laps):
        t = (lap.get("intensityType") or "ACTIVE").upper()
        if t in ("ACTIVE", "INTERVAL"):
            dur = lap.get("duration") or 0
            nxt = laps[i + 1] if i + 1 < len(laps) else None
            nxt_t = (nxt.get("intensityType") or "").upper() if nxt else ""
            pace = _lap_pace_sec_km(lap)
            is_fast = pace is not None and pace <= _fast_thresh
            # short ACTIVE + next is ACTIVE (not recovery) + fast pace → stride/lead-in
            if dur < 180 and nxt_t in ("ACTIVE", "INTERVAL") and is_fast:
                lap["_reclassified"] = "STRIDE"
            # slow vs a fixed VDOT floor, OR meaningfully slower than this
            # session's own work-rep pace → jog recovery, mistagged as
            # INTERVAL/ACTIVE by the watch
            elif pace is not None and (
                pace >= _slow_thresh
                or (_work_pace_ref is not None and pace >= _work_pace_ref * 1.15)
            ):
                lap["_reclassified"] = "RECOVERY"

    def _close(buf):
        if not buf or buf["dist_km"] <= 0.05:
            return
        # weight HR by lap duration for accuracy
        total_t = sum(l["duration"] for l in buf["_laps"])
        weighted_hr = sum((l.get("averageHR") or 0) * l["duration"] for l in buf["_laps"])
        avg_hr = weighted_hr / total_t if total_t > 0 else 0
        max_hr = max((l.get("maxHR") or l.get("averageHR") or 0) for l in buf["_laps"])
        pace = (buf["duration_s"] / 60) / buf["dist_km"] if buf["dist_km"] > 0 else 0

        def _wavg(field):
            vals = [(l.get(field) or 0) * l["duration"] for l in buf["_laps"]]
            return sum(vals) / total_t if total_t > 0 else 0

        avg_cadence = _wavg("averageRunCadence")
        avg_power   = _wavg("averagePower")
        avg_gct     = _wavg("groundContactTime")
        avg_vr      = _wavg("verticalRatio")
        avg_stride  = _wavg("strideLength") / 100  # cm → m
        # Garmin TM lap pace unreliable — recompute from averageSpeed if available
        if is_treadmill:
            spds = [l.get("averageSpeed") or 0 for l in buf["_laps"]]
            dur  = [l["duration"] for l in buf["_laps"]]
            if any(s > 0 for s in spds):
                tot_d = sum(s * t for s, t in zip(spds, dur))  # meters
                pace = (sum(dur) / 60) / (tot_d / 1000) if tot_d > 0 else pace
        buf.update({
            "avg_hr": round(avg_hr, 1),
            "max_hr": int(max_hr) if max_hr else 0,
            "pace_min_km": round(pace, 3),
            "avg_cadence": round(avg_cadence),
            "avg_power": round(avg_power),
            "avg_gct": round(avg_gct),
            "avg_vr": round(avg_vr, 1),
            "avg_stride": round(avg_stride, 2),
        })
        del buf["_laps"]
        reps.append(buf)

    for lap in laps:
        t = (lap.get("intensityType") or "ACTIVE").upper()
        if lap.get("_reclassified") == "STRIDE":
            t = "STRIDE"
        elif lap.get("_reclassified") == "RECOVERY":
            t = "RECOVERY"
        d = (lap.get("distance") or 0) / 1000
        dur = lap.get("duration") or 0
        if t == "WARMUP":
            wu_km += d
            if cur:
                _close(cur); cur = None
        elif t == "COOLDOWN":
            cd_km += d
            if cur:
                _close(cur); cur = None
        elif t == "STRIDE":
            strides.append({"dist_km": d, "duration_s": dur,
                            "avg_hr": lap.get("averageHR")})
            if cur:
                _close(cur); cur = None
        elif t == "RECOVERY" or t == "REST":
            recoveries.append({"dist_km": d, "duration_s": dur,
                               "avg_hr": lap.get("averageHR")})
            if cur:
                _close(cur); cur = None
        else:  # ACTIVE / INTERVAL / unknown → counts as rep
            if cur is None:
                rep_n += 1
                cur = {"n": rep_n, "dist_km": 0.0, "duration_s": 0.0, "_laps": []}
            cur["dist_km"]    += d
            cur["duration_s"] += dur
            cur["_laps"].append(lap)
    if cur:
        _close(cur)

    if not reps:
        return None

    # Override pace from user-provided actual TM speeds (km/h)
    if rep_speeds_kmh and is_treadmill:
        for i, rep in enumerate(reps):
            if i < len(rep_speeds_kmh) and rep_speeds_kmh[i] > 0:
                kmh = rep_speeds_kmh[i]
                rep["pace_min_km"] = 60.0 / kmh
                rep["dist_km"] = kmh * (rep["duration_s"] / 3600)
                rep["_speed_override"] = kmh

    structure = f"WU {wu_km:.1f}k"
    if strides:
        structure += f" + {len(strides)}×stride"
    structure += f" → {len(reps)}× rep → CD {cd_km:.1f}k"
    return {
        "reps": reps,
        "recoveries": recoveries,
        "strides": strides,
        "wu_km": round(wu_km, 2),
        "cd_km": round(cd_km, 2),
        "structure": structure,
    }


def print_lap_analysis(lap_data: dict, is_treadmill: bool, has_override: bool = False):
    """Print per-rep table with HR drift between reps."""
    reps = lap_data["reps"]
    recs = lap_data["recoveries"]
    if is_treadmill:
        tm_tag = " ✅ TM speeds (manual)" if has_override else " ⚠️ TM pace UNRELIABLE — use --rep-speeds"
    else:
        tm_tag = ""

    print(f"\n{'─'*68}")
    print(f"🔁 PER-REP ANALYSIS — {lap_data['structure']}{tm_tag}")
    print(f"{'─'*68}")
    print(f"  {'Rep':<5}{'Dist':<8}{'Time':<8}{'Pace':<10}{'avgHR':<8}{'maxHR':<8}{'Δ HR':<8}"
          f"{'Cad':<6}{'Pwr':<6}{'GCT':<6}")
    base_hr = reps[0]["avg_hr"] if reps else 0
    for rep in reps:
        pm = int(rep["pace_min_km"])
        ps = int((rep["pace_min_km"] - pm) * 60)
        pace_str = f"{pm}:{ps:02d}/km"
        t_min = int(rep["duration_s"] // 60)
        t_sec = int(rep["duration_s"] % 60)
        time_str = f"{t_min}:{t_sec:02d}"
        delta = rep["avg_hr"] - base_hr
        delta_str = f"{delta:+.1f}" if rep["n"] > 1 else "—"
        print(f"  {rep['n']:<5}{rep['dist_km']:<8.2f}{time_str:<8}"
              f"{pace_str:<10}{rep['avg_hr']:<8.1f}{rep['max_hr']:<8}{delta_str:<8}"
              f"{rep.get('avg_cadence', 0):<6}{rep.get('avg_power', 0):<6}{rep.get('avg_gct', 0):<6}")

    if recs:
        avg_rec = sum(r["duration_s"] for r in recs) / len(recs)
        print(f"\n  Recovery: {len(recs)}× avg {int(avg_rec)}s")

    # Coaching insight
    if len(reps) >= 2:
        drift = reps[-1]["avg_hr"] - reps[0]["avg_hr"]
        print(f"\n  📊 HR Drift across reps: {drift:+.1f} bpm")
        if drift <= 3:
            print(tr(f"     ✅ Excellent — pacing/aerobic capacity on target",
                     f"     ✅ Excellent — pacing/aerobic capacity ตรง target"))
        elif drift <= 7:
            print(tr(f"     🟡 Normal — usual cardiac drift from lactate + fatigue",
                     f"     🟡 Normal — cardiac drift จาก lactate + fatigue ปกติ"))
        elif drift <= 12:
            print(tr(f"     ⚠️  High — getting too hard, maybe over-paced the first rep",
                     f"     ⚠️  High — เริ่มหนักเกิน อาจ over-pace rep แรก"))
        else:
            print(tr(f"     🔴 Excessive — slow down 5-10s/km or cut reps",
                     f"     🔴 Excessive — ลด pace 5-10s/km หรือลด rep count"))

        # Pace consistency
        paces = [r["pace_min_km"] for r in reps]
        pace_range = max(paces) - min(paces)
        if pace_range > 0.5:  # >30s/km variation
            print(tr(f"     ⚠️  Pace variation {pace_range*60:.0f}s/km — uneven",
                     f"     ⚠️  Pace variation {pace_range*60:.0f}s/km — ไม่สม่ำเสมอ"))


def print_report(act_id, date_str, r):
    pm  = int(r["pace"])
    ps  = int((r["pace"] - pm) * 60)
    dc  = r["decoupling"]
    dc_str   = f"{dc}%" if dc is not None else "N/A"
    dc_emoji = "✅" if dc is not None and dc <= 5 else ("🟡" if dc is not None and dc <= 10 else "🔴")

    stam_str = f"{r['stam_start']}% → {r['stam_end']}%" if r["stam_start"] else "N/A"
    bb_str   = f"{r.get('bb_start') if r.get('bb_start') is not None else 'N/A'} → {r.get('bb_end') if r.get('bb_end') is not None else 'N/A'}"

    if r.get("bb_start") and r.get("bb_end"):
        bb_drain = r["bb_start"] - r["bb_end"]
        bb_str += f" (-{bb_drain})"
    elif r.get("bb_delta") is not None:
        bb_str = tr(f"{r['bb_delta']:+d} during the run (Garmin activity summary)",
                    f"{r['bb_delta']:+d} ระหว่างรัน (Garmin activity summary)")
    if r["stam_start"] and r["stam_end"]:
        stam_drain = r["stam_start"] - r["stam_end"]
        stam_str += f" (-{stam_drain}%)"

    hr_drift   = f"{r['hr1']}→{r['hr2']} bpm" if r["hr1"] else "N/A"
    z          = r["zone_pct"]
    treadmill_tag = " (Treadmill 🏃‍♂️)" if r.get("is_treadmill") else ""
    vr_str     = f"{r['vr']}%" if r["vr"] else "N/A"
    stride_str = f"{r['stride']}m" if r["stride"] else "N/A"
    form_scope_tag = "  (work reps only)" if r.get("form_scope") == "work_reps" else "  (whole session)"
    is_easy    = r["session_type"] == "Easy Run"
    # v1.8.6: on a treadmill the watch/footpod pace is not the belt — it read
    # 6:5x while the belt was 8.0 km/h (7:30/km). Show the belt when given.
    if r.get("is_treadmill") and r.get("belt_kmh"):
        _bs = 3600 / r["belt_kmh"]
        pace_line = (tr(f"⚡ Pace(belt): {int(_bs // 60)}:{int(round(_bs % 60)) % 60:02d}/km @ {r['belt_kmh']} km/h  (watch {pm}:{ps:02d}/km — not used)",
                        f"⚡ Pace(belt): {int(_bs // 60)}:{int(round(_bs % 60)) % 60:02d}/km "
                     f"@ {r['belt_kmh']} km/h  (watch {pm}:{ps:02d}/km — ไม่ใช้)"))
    elif r.get("is_treadmill"):
        pace_line = (tr(f"⚡ Pace(watch): {pm}:{ps:02d}/km  ⚠️ treadmill — watch pace does not match the belt; add --belt-kmh <speed> to use the real pace",
                        f"⚡ Pace(watch): {pm}:{ps:02d}/km  ⚠️ ลู่ — เพซนาฬิกาไม่ตรงสายพาน "
                     f"ใส่ --belt-kmh <ความเร็ว> เพื่อใช้เพซจริง"))
    else:
        pace_line = f"⚡ Pace(active): {pm}:{ps:02d}/km"

    print(f"""
{'='*55}
📊 POST-SESSION REPORT | {date_str}{treadmill_tag}
{'='*55}
🏷️  Type: {r['session_type']} | Activity ID: {act_id}
⏱️  Time: {format_dur(r['duration_sec'])}
{pace_line}

❤️  HR:  avg {r['avg_hr']} / max {r['max_hr']} bpm
🔄 Drift: {hr_drift} | Decoupling: {dc_str} {dc_emoji}

📊 Zone Distribution:
   Z1(E): {z[0]}%  Z2(M): {z[1]}%  Z3(T): {z[2]}%  Z4(I): {z[3]}%  Z5(R): {z[4]}%

🦵 Cadence: {r['cadence']} spm  |  GCT: {r['gct']}ms  |  Stride: {stride_str}{form_scope_tag}
📈 Power: {r['power']}W  |  Vertical Ratio: {vr_str}
📉 Stamina: {stam_str}
🔋 Body Battery: {bb_str}""")

    # --- Garmin Native Assessment (Plan A Tier 1) ---
    ga_te = r.get("garmin_aerobic_te")
    gn_te = r.get("garmin_anaerobic_te")
    if ga_te is not None or gn_te is not None:
        def _te_icon(v):
            if v is None: return ""
            if v >= 4.0: return "🔥 highly improving"
            if v >= 3.0: return "🟢 improving"
            if v >= 2.0: return "🟡 maintaining"
            if v >= 1.0: return "🔵 minor benefit"
            return "⚪ no benefit"
        label = r.get("garmin_te_label") or ""
        label_str = f" [{label}]" if label else ""
        print(f"\n🎯 GARMIN ASSESSMENT{label_str}")
        if ga_te is not None:
            print(f"   Aerobic TE   : {ga_te:.1f}  {_te_icon(ga_te)}")
        if gn_te is not None:
            print(f"   Anaerobic TE : {gn_te:.1f}  {_te_icon(gn_te)}")
        msg = r.get("garmin_aerobic_msg") or ""
        if msg:
            # e.g. "HIGHLY_IMPROVING_LACTATE_THRESHOLD_13" → readable
            readable = msg.replace("_", " ").title()
            print(f"   Stimulus     : {readable}")

    # --- Garmin HR Zone Time Distribution (Plan A Tier 1) ---
    zone_sec = r.get("garmin_hr_zone_sec") or []
    if zone_sec and sum(zone_sec) > 0:
        total_s = sum(zone_sec)
        z_pcts = [round(z / total_s * 100, 1) for z in zone_sec]
        polar_low  = z_pcts[0] + z_pcts[1]    # Z1+Z2 (easy)
        polar_high = z_pcts[3] + z_pcts[4]    # Z4+Z5 (hard)
        polar_mid  = z_pcts[2]                # Z3 (threshold gray)
        print(tr(f"\n📊 GARMIN WATCH ZONE TIME (zones set in the watch — not the JD zones above)",
                 f"\n📊 GARMIN WATCH ZONE TIME (โซนตั้งในนาฬิกา — ไม่ใช่ JD zones ด้านบน)"))
        z_labels = ["G-Z1", "G-Z2", "G-Z3", "G-Z4", "G-Z5"]
        for lbl, s_, p in zip(z_labels, zone_sec, z_pcts):
            mm, ss = divmod(int(s_), 60)
            bar = "█" * int(p / 3)
            print(f"   {lbl}: {mm:>3}:{ss:02d}  {p:>5.1f}%  {bar}")
        # Polarization check (80/20 rule per Seiler)
        polar_icon = "✅" if (polar_low >= 75 or polar_high >= 75) else "🟡"
        print(f"   Polarization: Low {polar_low:.0f}% / Mid {polar_mid:.0f}% / High {polar_high:.0f}%  {polar_icon}")

    # --- Power/HR Efficiency Ratio (Plan A Tier 1) ---
    if r.get("power") and r.get("avg_hr"):
        ratio = r["power"] / r["avg_hr"]
        norm_p = r.get("garmin_norm_power")
        np_str = f" | NP/AP {norm_p/r['power']:.3f}" if norm_p and r["power"] else ""
        good, ok, ref = (BASELINES.get("power_hr_good"), BASELINES.get("power_hr_ok"), BASELINES.get("power_hr_ref"))
        ratio_icon = ("🟢" if ratio >= good else ("🟡" if ratio >= ok else "🔴")) if good and ok else "⚪"
        print(f"\n⚡ EFFICIENCY")
        print(f"   Power/HR     : {ratio:.2f} W/bpm  {ratio_icon}{f'  (ref: {ref})' if ref else ''}{np_str}")

    if is_easy:
        ea = analyze_easy_run(r)
        if r.get("strides"):
            from form_analysis import print_strides
            print_strides(r["strides"])
        print(f"""
{'─'*40}
🟢 EASY RUN ANALYSIS
   E-zone (Z1)    : {ea['z1_e_pct']}%  |  Above E: {ea['above_easy_pct']}%
   HR vs E-ceiling: {ea['hr_trend']}
   Aerobic Drift  : {ea['aerobic_efficiency']}
   Aerobic Grade  : {ea['grade']}""")
    else:
        # Per-rep lap analysis (quality sessions)
        splits = r.get("_splits")
        if splits:
            lap_data = analyze_laps(splits, r.get("is_treadmill", False),
                                    rep_speeds_kmh=r.get("_rep_speeds_override"))
            if lap_data:
                print_lap_analysis(lap_data, r.get("is_treadmill", False),
                                   has_override=bool(r.get("_rep_speeds_override")))

        grade = grade_session(r)
        print(f"\n🎯 Session Grade: {grade}")

    flags = flag_issues(r)
    print(f"{'─'*40}")
    if flags:
        print("📌 Issues Found:")
        for f in flags:
            print(f"   {f}")
    else:
        print(tr("   ✅ No problems found — a perfect session", "   ✅ ไม่พบปัญหา — เซสชันสมบูรณ์แบบ"))
    print("=" * 55)


# ---------------------------------------------------------------------------
# Treadmill phase helpers
# ---------------------------------------------------------------------------
def _speed_to_pace_str(speed_kmh: float) -> str:
    """แปลง km/h → pace string m:ss/km"""
    if speed_kmh <= 0:
        return "N/A"
    total_sec = 3600 / speed_kmh
    m, s = divmod(int(total_sec), 60)
    return f"{m}:{s:02d}/km"


def _classify_speed(speed_kmh: float) -> str:
    """จัดโซน JD จาก treadmill speed (km/h) — derive boundaries จาก config VDOT_PACES
    (auto-track VDOT; เดิม hardcode VDOT-38 magic numbers ที่ผิด — 12.0km/h=5:00=T
    ถูก label เป็น 'R' ทั้งที่ R จริง=4:20-4:30). Boundary = midpoint ระหว่างขอบ
    zone ที่ติดกัน (sec/km). Fixed 2026-06-09.
    """
    pace_sec = 3600 / speed_kmh if speed_kmh > 0 else 999
    from config import VDOT_PACES as VP
    # zone (fast_lo, slow_hi) sec/km — faster zone first
    r_hi, i_lo = VP["R"][1], VP["I"][0]
    i_hi, t_lo = VP["I"][1], VP["T"][0]
    t_hi, m_lo = VP["T"][1], VP["M"][0]
    m_hi, e_lo = VP["M"][1], VP["E"][0]
    b_ri = (r_hi + i_lo) / 2   # R|I
    b_it = (i_hi + t_lo) / 2   # I|T
    b_tm = (t_hi + m_lo) / 2   # T|M
    b_me = (m_hi + e_lo) / 2   # M|E
    if pace_sec <= b_ri:
        return "R"
    elif pace_sec <= b_it:
        return "I"
    elif pace_sec <= b_tm:
        return "T"
    elif pace_sec <= b_me:
        return "M"
    else:
        return "E"


def _prompt_treadmill_phases() -> list | None:
    """
    ถาม user กรอก treadmill phases หลัง session
    Format: "8.4x5,11.2x7,8.4x2"  (speed_kmh × distance_km)
    ใช้ distance เพราะดูจากหน้าจอลู่วิ่งได้ตรงกว่า
    """
    print(tr("\n🏃 Treadmill Session — enter the phases (or press Enter to skip)",
             "\n🏃 Treadmill Session — กรอก Phases (หรือ Enter เพื่อ skip)"))
    print(tr("   Format: speed1xkm1,speed2xkm2,...  e.g.  8.4x5,11.2x7,8.4x2",
             "   Format: speed1xkm1,speed2xkm2,...  เช่น  8.4x5,11.2x7,8.4x2"))
    if not sys.stdin.isatty():
        print(tr("   (non-interactive — skipped; use --belt-kmh instead)",
                 "   (non-interactive — skip; ใช้ --belt-kmh แทน)"))
        return None
    raw = input("   Phases: ").strip()
    if not raw:
        return None

    phases = []
    for part in raw.split(","):
        part = part.strip()
        if "x" not in part:
            continue
        try:
            spd_str, km_str = part.split("x", 1)
            speed      = float(spd_str)
            dist_km    = float(km_str)
            dur_min    = dist_km / speed * 60  # คำนวณ duration จาก distance ÷ speed
            phases.append({
                "speed_kmh":    speed,
                "distance_km":  dist_km,
                "duration_min": round(dur_min, 1),
                "pace":         _speed_to_pace_str(speed),
                "zone":         _classify_speed(speed),
            })
        except ValueError:
            print(tr(f"   ⚠️  Skipped a part that could not be read: {part}",
                     f"   ⚠️  ข้ามส่วนที่อ่านไม่ได้: {part}"))

    return phases if phases else None


def _treadmill_effective_stats(phases: list) -> dict:
    """คำนวณ effective pace + session_type จาก treadmill phases (distance-based)"""
    total_km  = sum(p["distance_km"] for p in phases)
    total_dur = sum(p["duration_min"] for p in phases)
    if total_km == 0 or total_dur == 0:
        return {}

    # Effective pace = total distance ÷ total time (แม่นกว่า weighted avg speed)
    effective_pace_min = total_dur / total_km
    eff_m = int(effective_pace_min)
    eff_s = int((effective_pace_min - eff_m) * 60)
    effective_pace = f"{eff_m}:{eff_s:02d}/km"

    peak_speed  = max(p["speed_kmh"] for p in phases)
    peak_zone   = _classify_speed(peak_speed)

    quality_km  = sum(p["distance_km"] for p in phases if p["zone"] in ("T", "I", "R", "M"))
    quality_pct = round(quality_km / total_km * 100) if total_km > 0 else 0

    zone_to_type = {
        "R": "Repetition (R)",
        "I": "Interval (I)",
        "T": "Threshold (T)",
        "M": "Marathon Pace",
        "E": "Easy Run",
    }
    return {
        "effective_pace":         effective_pace,
        "effective_session_type": zone_to_type.get(peak_zone, "Easy Run"),
        "peak_speed_kmh":         peak_speed,
        "peak_zone":              peak_zone,
        "quality_pct":            quality_pct,
        "total_km_actual":        round(total_km, 2),
        "total_dur_min":          round(total_dur, 1),
    }


# ---------------------------------------------------------------------------
# Session log (Gap 1 — auto-update)
# ---------------------------------------------------------------------------
def load_session_log():
    """Analysed sessions (legacy row shape) — single log since v1.7.1."""
    from session_logger import load_quality_log
    return {"sessions": load_quality_log()}


def log_session(act_id, date_str, r):
    """Store the graded session result on its sessions_master.json record."""
    log = load_session_log()

    # Check if already logged
    existing_ids = {s.get("activity_id") for s in log["sessions"]}
    if act_id in existing_ids:
        print(f"ℹ️  Session {act_id} already in log — skipping.")
        return

    pm = int(r["pace"])
    ps = int((r["pace"] - pm) * 60)

    # --- Treadmill phase logging ---
    treadmill_phases = None
    effective_stats  = {}
    rep_speeds_override = r.get("_rep_speeds_override")
    if r.get("is_treadmill") and rep_speeds_override:
        # Skip interactive prompt — use --rep-speeds (non-interactive path)
        kmh = max(rep_speeds_override)
        rep_pace_sec = 3600 / kmh
        m, s = divmod(int(rep_pace_sec), 60)
        effective_stats = {"effective_pace": f"{m}:{s:02d}/km",
                           "quality_pct": None,
                           "effective_session_type": None}
        # Classify session type from rep-window HR (not session avg — WU/CD biased)
        rep_pace_min = rep_pace_sec / 60
        splits = r.get("_splits")
        rep_hr = r["avg_hr"]
        if splits:
            lap_data = analyze_laps(splits, True, rep_speeds_override)
            if lap_data and lap_data["reps"]:
                hrs = [rep["avg_hr"] for rep in lap_data["reps"] if rep.get("avg_hr")]
                if hrs:
                    rep_hr = sum(hrs) / len(hrs)
        eff_type = classify_session(rep_hr, rep_pace_min)
        if eff_type:
            r["session_type"] = eff_type
            effective_stats["effective_session_type"] = eff_type
        print(f"   ✅ Rep speeds applied | Effective pace: {effective_stats['effective_pace']}"
              f" | Type: {r['session_type']}")
    elif r.get("is_treadmill"):
        treadmill_phases = _prompt_treadmill_phases()
        if treadmill_phases:
            effective_stats = _treadmill_effective_stats(treadmill_phases)
            # Override session_type with actual treadmill peak zone
            eff_type = effective_stats.get("effective_session_type")
            if eff_type:
                r["session_type"] = eff_type
            print(f"   ✅ Phases logged | Effective pace: {effective_stats.get('effective_pace')}"
                  f" | Type: {r['session_type']} | Quality: {effective_stats.get('quality_pct')}%")

    is_easy = r["session_type"] == "Easy Run"
    grade   = "—" if is_easy else grade_session(r)

    # Use actual treadmill pace if available, else Garmin recorded pace
    logged_pace = effective_stats.get("effective_pace") or f"{pm}:{ps:02d}/km"

    entry = {
        "date":         date_str,
        "activity_id":  act_id,
        "session_type": r["session_type"],
        "is_treadmill": r.get("is_treadmill", False),
        "pace":         logged_pace,
        "avg_hr":       r["avg_hr"],
        "max_hr":       r["max_hr"],
        "cadence":      r["cadence"],
        "power":        r["power"],
        "gct":          r["gct"],
        "vr":           r["vr"],
        "stride":       r["stride"],
        "decoupling":   r["decoupling"],
        "zone_pct":     r["zone_pct"],
        "stam_start":   r["stam_start"],
        "stam_end":     r["stam_end"],
        "bb_start":     r.get("bb_start"),
        "bb_end":       r.get("bb_end"),
        "grade":        grade,
        "work_vdot":    r.get("work_vdot"),
        "logged_at":    datetime.now().isoformat(timespec="seconds"),
    }

    # Treadmill-specific fields (เพิ่มเฉพาะถ้ามี phases)
    if treadmill_phases:
        entry["treadmill_phases"]  = treadmill_phases
        entry["total_km_actual"]   = effective_stats.get("total_km_actual")
        entry["quality_pct"]       = effective_stats.get("quality_pct")

    from session_logger import save_analysis
    if save_analysis(entry):
        print(f"✅ Session analysis logged → {SESSION_LOG_PATH.name}")
    else:
        print(f"ℹ️  Session {act_id} already analysed — skipping.")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser(description="Analyze a Garmin running session (JD Protocol)")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--latest", action="store_true", help="Analyze most recent activity")
    group.add_argument("--id", type=int, help="Garmin Activity ID to analyze")
    parser.add_argument("--update-log", action="store_true",
                        help="Log graded result into QualitySessionLog/sessions_master.json (analysis block)")
    parser.add_argument("--rep-speeds", type=str, default=None,
                        help="TM only: actual rep speeds in km/h, comma-separated "
                             "(e.g. '11.5,11.5,11.5'). Overrides unreliable Garmin TM pace.")
    parser.add_argument("--belt-kmh", type=speed_kmh, default=None,
                        help="TM steady run: belt speed in km/h (e.g. 9.0). Per-km form table "
                             "uses belt pace instead of the unreliable watch TM pace.")
    parser.add_argument("--json", action="store_true",
                        help="Print a machine-readable JSON summary to stdout "
                             "(human report goes to stderr) — for AI agents to narrate, not compute.")
    args = parser.parse_args()
    if args.json:
        import contextlib
        _real_stdout = sys.stdout
        with contextlib.redirect_stdout(sys.stderr):
            result = _run(args)
        _real_stdout.write(json.dumps(result, ensure_ascii=False, default=str, indent=2) + "\n")
        return
    _run(args)


def _safe_flags(r):
    try:
        return flag_issues(r)
    except Exception:
        return []


def _run(args):

    rep_speeds = None
    if args.rep_speeds:
        try:
            rep_speeds = [float(x.strip()) for x in args.rep_speeds.split(",")]
        except ValueError:
            print("⚠️  --rep-speeds parse error, ignoring")

    if args.latest:
        act_id, date_str = get_latest_activity_id()
        print(f"📡 Fetching latest activity: {act_id} ({date_str[:10]})...")
    else:
        act_id = args.id
        date_str = "custom"
        print(f"📡 Fetching activity ID: {act_id}...")

    data      = fetch_activity(act_id)
    _tk = ((data.get("_activitySummary") or {}).get("activityTypeDTO") or {}).get("typeKey")
    if _tk and _tk not in RUN_TYPE_KEYS:
        ct = cross_training_report(act_id, data)
        if not args.json:
            print_cross_training(ct)
        return {"activity_id": act_id, "date": ct["date"], "cross_training": ct}
    r         = analyze(data)
    if r["is_treadmill"] and not (((data.get("_activitySummary") or {}).get("summaryDTO") or {}).get("distance") or data.get("distance")):
        print(tr("⚠️  Garmin has 0 km for this treadmill run, so it is missing from your weekly km. Type the distance from the display into Garmin Connect, then sync again.",
                 "⚠️  Garmin บันทึกการวิ่งลู่นี้เป็น 0 km ระยะรวมสัปดาห์จึงขาดไป ใส่ระยะจากหน้าจอลู่ใน Garmin Connect แล้ว sync ใหม่"))
    idle = left_running_min((data.get("_activitySplits") or {}).get("lapDTOs") or [])
    if idle:
        print(tr(f"⚠️  The last {idle} min were almost standing still: was the watch left on? Time, average pace and heart rate include it. Trim the activity in Garmin Connect, then sync again.",
                 f"⚠️  {idle} นาทีสุดท้ายแทบไม่ขยับ ลืมกดหยุดนาฬิกาหรือเปล่า เวลา pace และหัวใจเฉลี่ยรวมช่วงนั้นด้วย ตัดออกใน Garmin Connect แล้ว sync ใหม่"))

    start_str, duration = get_activity_meta(act_id, data)
    if start_str:
        try:
            client = get_garmin_client()
            d_str  = start_str[:10]
            bb_start, bb_end = get_bb_drain(client, d_str, start_str, duration)
        except Exception as e:
            print(f"⚠️  Body Battery fetch failed ({e}) — skipping")
            bb_start, bb_end = None, None
        r["bb_start"] = bb_start
        r["bb_end"]   = bb_end
        report_date = start_str[:10]
    else:
        r["bb_start"] = r["bb_end"] = None
        report_date = str(date_str)[:10]

    if args.belt_kmh is None and r.get("is_treadmill"):
        args.belt_kmh = note_for(report_date).get("belt_kmh")     # said once, kept
    r["_rep_speeds_override"] = rep_speeds
    if r.get("work"):
        w = r["work"]
        r["work_vdot"] = fitness_check.implied_vdot(w["pace_s"], w["hr"], w["rep_min"], date.fromisoformat(report_date))
    r["belt_kmh"] = args.belt_kmh
    # v1.8.6: the BB day array is often 5–6 points/day, so the ±20 min match
    # in get_bb_drain finds nothing and the report said N/A on almost every
    # run. Garmin's own per-activity summary carries differenceBodyBattery.
    r["bb_delta"] = ((data.get("_activitySummary") or {}).get("summaryDTO") or {}).get("differenceBodyBattery")
    print_report(act_id, report_date, r)

    # Per-km form + wrist-HR cadence-lock check (fixed, tested code — replaces
    # the ad-hoc scripts the coach agent used to write for every analysis)
    form = None
    try:
        from form_analysis import analyze_form, print_form
        form = analyze_form(data, belt_kmh=args.belt_kmh)
        print_form(form)
    except Exception as e:
        print(f"\n⚠️  Form analysis unavailable ({e})")

    # Long Run → show Energy Efficiency Score inline so it never
    # depends on remembering to run energy_efficiency_scorer.py separately.
    s = (data.get("_activitySummary") or {}).get("summaryDTO", {})
    dist_m = data.get("distance") or s.get("distance") or 0
    total_km = round(dist_m / 1000, 2)
    tags = session_tags(r["session_type"], total_km)
    if "long" in tags and r.get("stam_start") and r.get("stam_end") and r.get("bb_start") and r.get("bb_end"):
        try:
            from energy_efficiency_scorer import _efficiency_score, _score_label
            stamina_drain_pct = r["stam_start"] - r["stam_end"]
            bb_drop = r["bb_start"] - r["bb_end"]
            score = _efficiency_score(stamina_drain_pct, bb_drop)
            print(f"\n⚡ ENERGY EFFICIENCY: {score}  {_score_label(score)}"
                  f"  (stamina retained/BB unit — {total_km}km long run)")
        except Exception as e:
            print(f"\n⚠️  Energy efficiency score unavailable ({e})")

    # Lap-level log first (sessions_master.json) — unconditional for Easy Run
    # (short easy runs need no graded analysis); quality types require
    # --update-log so an ad-hoc "just check this run" call writes nothing.
    # Runs BEFORE log_session so the analysis attaches to the full lap record
    # (v1.7.1 single log); if lap logging is skipped/fails, save_analysis
    # creates a stub that a later session_logger run upgrades in place.
    is_easy_session = r.get("session_type") == "Easy Run"
    if is_easy_session or args.update_log:
        try:
            from session_logger import auto_log
            auto_log(act_id, data, r, report_date)
        except Exception:
            pass

    if args.update_log and tags:
        log_session(act_id, report_date, r)

    _keys = ("session_type", "avg_hr", "max_hr", "pace", "decoupling", "cadence", "gct",
             "vr", "stride", "zone_pct", "grade", "stam_start", "stam_end", "bb_start", "bb_end", "bb_delta")
    _summary = {k: r.get(k) for k in _keys if k in r}
    _p = _summary.pop("pace", None)
    if isinstance(_p, (int, float)) and _p > 0:
        _summary["pace_watch"] = f"{int(_p)}:{int(round((_p % 1) * 60)) % 60:02d}/km"
        if r.get("is_treadmill"):
            _summary["pace_watch_note"] = "treadmill: watch pace unreliable — use belt speed"
    if args.belt_kmh:
        _summary["belt_kmh"] = args.belt_kmh
        _summary["pace_belt"] = f"{int(60 / args.belt_kmh)}:{int(round((60 / args.belt_kmh % 1) * 60)) % 60:02d}/km"
    return {"activity_id": act_id, "date": report_date,
            "is_treadmill": r.get("is_treadmill"),
            "summary": _summary,
            "km": total_km, "tags": tags,
            "easy": analyze_easy_run(r) if r["session_type"] == "Easy Run" else None,
            "strides": r.get("strides"),
            "flags": _safe_flags(r),
            "form": form}


if __name__ == "__main__":
    main()
