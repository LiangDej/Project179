"""
readiness.py — the ONE readiness + taper engine (v1.8).

daily_brief (today) and session_prescriber (the week) both decide here, so the
brief and the weekly plan can no longer disagree (before v1.8 each had its own
rules: the prescriber ignored RHR, used other BB cut-offs and never applied the
strictest-rule-wins logic).

Taper (by race tier) follows the taper research rather than "no quality":
Bosquet et al. 2007 (meta-analysis, MSSE 39:1358) and Mujika & Padilla 2003 —
cut VOLUME 41–60 % progressively, KEEP INTENSITY and frequency. So an A-race
keeps a short maintenance T session until T-5; only the last 4 days are easy.
"""
from __future__ import annotations

import math
from datetime import date
from i18n import tr

from coach_rules import RULES

_R = RULES["readiness"]              # cut-offs live in coach_rules.json
_AFTER = RULES["after_race"]
RHR_WARN_DELTA = _R["rhr_warn_delta"]    # bpm above baseline → no quality/long today
RHR_HIGH_DELTA = _R["rhr_high_delta"]    # bpm above baseline → easy/short only (illness/overreach)
BB_REST = _R["bb_rest"]
BB_LOW = _R["bb_low"]
BB_QUALITY_OK = _R["bb_quality_ok"]
BB_STRENGTH_MIN = _R["bb_strength_min"]
STRENGTH_RECOVERY_FRACTION = 1 / 3   # first third of the JD window: mobility only (coach rule)
EASY_CAP_KM = _R["easy_cap_km"]      # default distance cap when a hard day is downgraded
SHORT_CAP_KM = _R["short_cap_km"]
MIN_RUN_KM = _R["min_run_km"]        # less room than this = not worth a run → rest

#   window      days before race where taper rules start
#   no_quality  quality becomes easy at ≤ this many days (intensity kept before)
#   race_week   ≤ this many days = "Race Week" (bigger volume cut)
#   long_cap    max long-run km inside the window
#   vol_early / vol_race  volume cut vs peak week (Bosquet: 41–60 %)
TAPER_PROFILES = {
    "A": {"window": 14, "no_quality": 4, "race_week": 7, "long_cap": 12,
          "vol_early": "40%", "vol_race": "60%"},
    "B": {"window": 7,  "no_quality": 3, "race_week": 3, "long_cap": 14,
          "vol_early": "20%", "vol_race": "40%"},
    "C": {"window": 3,  "no_quality": 2, "race_week": 2, "long_cap": 10,
          "vol_early": "0%",  "vol_race": "20%"},
}


def taper_profile(race: dict) -> dict:
    """Taper rules for a race entry (tier-based; races.json taper_days and
    taper_long_cap override — e.g. a marathon keeps ~20 km two weeks out
    while a 10K A-race uses the tier's 12 km)."""
    prof = dict(TAPER_PROFILES.get(race.get("tier") or "A", TAPER_PROFILES["A"]))
    if race.get("taper_days"):
        prof["window"] = int(race["taper_days"])
    if race.get("taper_long_cap"):
        prof["long_cap"] = int(race["taper_long_cap"])
        prof["long_cap_fixed"] = True      # the runner's own number: never raised
    return prof


def active_races(active_only: bool = True) -> list[dict]:
    """Races from races.json (race_registry). [] if none — no fallback race."""
    try:
        from race_registry import list_races
        return [{"name": r["name"], "date": date.fromisoformat(r["date"]),
                 "tier": r.get("tier", "A"), "taper_days": r.get("taper_days"),
                 "taper_long_cap": r.get("taper_long_cap"),
                 "dist_km": float(r.get("dist_km") or 0),
                 "active": r.get("active", True), "recovery": r.get("recovery", True)}
                for _, r in list_races(active_only=active_only)
                if r.get("tier") not in ("template", "archived")]
    except Exception:
        return []


# JD post-race recovery: one easy day (no quality, no long) per 3 km raced
# (Daniels' Running Formula — "1 easy day for every 3 km of the race").
JD_RECOVERY_KM_PER_DAY = 3.0


def post_race_recovery(on_date: date, races: list[dict] | None = None):
    """(race name, days since, recovery days) if on_date is inside the JD
    post-race easy window, else None.

    Only races that were actually RACED count: archived/template races are
    excluded upstream (v1.8.1 — archived Fuji 13 Dec locked out 14–28 Dec),
    races with active=false are skipped, and races.json → "recovery": false
    marks a race run as training (pacer duty, C-race at easy effort, DNS)."""
    best = None
    for r in (active_races(active_only=False) if races is None else races):
        if r.get("active") is False or r.get("recovery") is False or r.get("tier") in ("archived", "template"):
            continue
        since = (on_date - r["date"]).days
        need = math.ceil((r.get("dist_km") or 0) / JD_RECOVERY_KM_PER_DAY)
        if 1 <= since <= need and (best is None or since < best[1]):
            best = (r["name"], since, need)
    return best


def active_taper(on_date: date, races: list[dict] | None = None):
    """Nearest race whose OWN tier window covers on_date → (name, days, profile)."""
    live = []
    for r in (active_races() if races is None else races):
        days = (r["date"] - on_date).days
        if days < 0:
            continue
        prof = taper_profile(r)
        if days <= prof["window"]:
            live.append((days, r["name"], prof))
    if not live:
        return None, None, None
    days, name, prof = min(live, key=lambda x: x[0])
    return name, days, prof


def readiness_assess(bb, hrv_status, day_type, pain="none", taper_days=None,
                     rhr=None, rhr_baseline=None, no_quality=None, planning=False,
                     recovery=None, day_km=None, room_km=None, back=None):
    """Evaluate EVERY readiness rule and return the STRICTEST outcome.

    REST beats MODIFY beats CAUTION beats GO; among MODIFYs the smallest
    distance cap wins; the other triggered reasons are kept.

    no_quality : taper says no quality today (from the race's taper profile).
                 None → derived from the A-race profile and taper_days.
    planning   : True for FUTURE days in a weekly plan — today's BB/HRV/RHR
                 say nothing about next Sunday, so only pain/taper rules apply.
    recovery   : post_race_recovery() tuple → quality/long become easy.
    day_km, room_km : km planned today and km left under the weekly ACWR cap
                 (coach_gate.week_state) → today is shortened or becomes rest.

    back : coach_gate.break_state() → after a week or more off, hard days wait.

    Returns dict: decision, reason, cap_km (None = no cap), others [str].
    """
    if day_type == "rest":
        return {"decision": "REST", "reason": tr("🛌 Scheduled rest day — no training at all",
                                                 "🛌 วันพักตามตาราง ห้ามซ้อมเด็ดขาด"),
                "cap_km": 0, "others": []}
    if day_type == "strength":
        # v1.8.1: strength used to check BB only — day 1 after a marathon, a
        # moderate knee, HRV crash or RHR +8 all still said "GO squat".
        why = []
        if pain in ("moderate", "stop"):
            why.append(tr(f"🟡 Pain level {pain} — mobility only", f"🟡 เจ็บระดับ {pain} — Mobility เท่านั้น"))
        if recovery and recovery[1] <= math.ceil(recovery[2] * STRENGTH_RECOVERY_FRACTION):
            why.append(tr(f"🟡 Race recovery {recovery[0]}, day {recovery[1]} — mobility only",
                          f"🟡 ฟื้นหลังแข่ง {recovery[0]} วันที่ {recovery[1]} — Mobility เท่านั้น"))
        if not planning:
            if bb is not None and bb < BB_STRENGTH_MIN:
                why.append(tr("🟡 Very low BB — swap weight training for mobility only",
                              "🟡 BB ต่ำมาก — ลด Weight Training เหลือ Mobility เท่านั้น"))
            if (hrv_status or "").lower() == "unbalanced":
                why.append(tr("🟡 HRV last night below the normal range — mobility only",
                              "🟡 HRV เมื่อคืนต่ำกว่าช่วงปกติ — Mobility เท่านั้น"))
            if rhr and rhr_baseline and rhr - rhr_baseline >= RHR_HIGH_DELTA:
                why.append(tr(f"🟡 RHR +{rhr - rhr_baseline:g} — you may be getting ill: mobility only",
                              f"🟡 RHR +{rhr - rhr_baseline:g} — อาจป่วย: Mobility เท่านั้น"))
        if why:
            return {"decision": "MODIFY", "reason": why[0], "cap_km": None, "others": why[1:]}
        return {"decision": "GO", "reason": tr("✅ Do strength as planned",
                                               "✅ ทำ Strength ตามแผน"), "cap_km": None, "others": []}

    is_q = day_type in ("quality1", "quality2")
    is_hard = is_q or day_type == "long"
    if no_quality is None:
        no_quality = taper_days is not None and taper_days <= TAPER_PROFILES["A"]["no_quality"]
    hrv = (hrv_status or "unknown").lower()
    rhr_d = round(rhr - rhr_baseline, 1) if (rhr and rhr_baseline) else None
    votes = []   # (decision, cap_km, msg)

    if recovery and is_hard:
        votes.append(("MODIFY", EASY_CAP_KM,
                      tr(f"🟡 Race recovery {recovery[0]}, day {recovery[1]}/{recovery[2]} (JD: 1 easy day per {JD_RECOVERY_KM_PER_DAY:g} km raced)",
                         f"🟡 ฟื้นหลังแข่ง {recovery[0]} วันที่ {recovery[1]}/{recovery[2]} "
                      f"(JD: easy 1 วันต่อ {JD_RECOVERY_KM_PER_DAY:g} km ที่แข่ง)")))
    if recovery and recovery[2] >= _AFTER["long_race_days"] and recovery[1] <= _AFTER["rest_days"]:
        votes.append(("REST", 0, tr(f"🔴 Day {recovery[1]} after {recovery[0]} — no running yet; a walk is fine",
                                    f"🔴 วันที่ {recovery[1]} หลัง {recovery[0]} — ยังไม่วิ่ง เดินได้")))
    if back and is_hard:
        votes.append(("MODIFY", EASY_CAP_KM,
                      tr(f"🟡 Back after {back['missed']} days without running — easy only for the first {back['need']} days (day {back['since'] + 1})",
                         f"🟡 กลับมาหลังไม่ได้วิ่ง {back['missed']} วัน — easy อย่างเดียว {back['need']} วันแรก (วันที่ {back['since'] + 1})")))
    if no_quality and is_q:
        votes.append(("MODIFY", EASY_CAP_KM, tr(f"🟡 Taper T-{taper_days} — late taper: Quality → Easy",
                                                f"🟡 Taper T-{taper_days} — ช่วงท้าย taper: Quality → Easy")))
    if pain == "stop":
        votes.append(("REST", 0, tr("🔴 Pain has reached the stop limit — no running (elliptical only if it does not hurt)",
                                    "🔴 เจ็บถึงเกณฑ์หยุดวิ่ง — พักวิ่ง (elliptical ได้เฉพาะถ้าไม่เจ็บ)")))
    if pain in ("mild", "moderate") and is_hard:
        votes.append(("MODIFY", EASY_CAP_KM if pain == "mild" else _R["moderate_cap_km"],
                      tr(f"🟡 Injury symptoms ({pain}) — reduced to an Easy Run only",
                         f"🟡 มีอาการบาดเจ็บ ({pain}) — ลดระดับเป็น Easy Run เท่านั้น")))
    if pain == "moderate" and not is_hard:
        votes.append(("MODIFY", _R["moderate_cap_km"], tr("🟡 Injury symptoms (moderate) — short easy run only",
                                                          "🟡 มีอาการบาดเจ็บ (moderate) — easy สั้นเท่านั้น")))
    if not planning:
        low_bb = bb is not None and bb < BB_QUALITY_OK
        if hrv == "unbalanced" and rhr_d is not None and (rhr_d >= RHR_HIGH_DELTA or rhr_d >= RHR_WARN_DELTA and low_bb):
            votes.append(("REST", 0, tr(f"🔴 Resting HR +{rhr_d:g} and HRV below the normal range together — you may be ill: rest today",
                                        f"🔴 RHR +{rhr_d:g} และ HRV ต่ำกว่าช่วงปกติพร้อมกัน — อาจป่วย: พักวันนี้")))
        if room_km is not None and day_km and day_km > room_km:
            if room_km < MIN_RUN_KM:
                votes.append(("REST", 0, tr("🔴 This week's distance has reached the ACWR cap — no running",
                                            "🔴 ระยะสัปดาห์นี้เต็มเพดาน ACWR แล้ว — พักวิ่ง")))
            else:
                votes.append(("MODIFY", int(room_km), tr(f"🟡 {room_km:g} km left under the ACWR cap — do not run more than this",
                                                         f"🟡 เหลือระยะใต้เพดาน ACWR อีก {room_km:g} km — วิ่งไม่เกินนี้")))
        if bb is None:
            votes.append(("CAUTION", None, tr("⚠️ No Body Battery data — go by how you feel",
                                              "⚠️ ไม่พบข้อมูล Body Battery — ใช้ความรู้สึกตัวเองตัดสิน")))
        if rhr_d is not None:
            if rhr_d >= RHR_HIGH_DELTA:
                votes.append(("MODIFY", SHORT_CAP_KM, tr(f"🟡 RHR {rhr} is +{rhr_d:g} bpm above baseline — not recovered/maybe ill: short Easy ≤40 min, or rest",
                                                         f"🟡 RHR {rhr} สูงกว่า baseline +{rhr_d:g} bpm — "
                                                      "ยังไม่ฟื้น/อาจป่วย: Easy สั้น ≤40 นาที หรือพัก")))
            elif rhr_d >= RHR_WARN_DELTA and is_hard:
                votes.append(("MODIFY", EASY_CAP_KM,
                              tr(f"🟡 RHR {rhr} is +{rhr_d:g} bpm above baseline — Quality/Long → Easy",
                                 f"🟡 RHR {rhr} สูงกว่า baseline +{rhr_d:g} bpm — ตัด Quality/Long → Easy")))
        if hrv == "unbalanced":
            if bb is not None and bb < BB_STRENGTH_MIN:
                votes.append(("REST", 0, tr("🔴 HRV below the normal range + very low BB — built-up fatigue, rest 100%",
                                            "🔴 HRV ต่ำกว่าช่วงปกติ + BB ต่ำมาก — ร่างกายล้าสะสม พักผ่อน 100%")))
            else:
                votes.append(("MODIFY", EASY_CAP_KM if is_hard else SHORT_CAP_KM,
                              tr("🟡 HRV last night below the normal range — nervous system not ready, lower the intensity",
                                 "🟡 HRV เมื่อคืนต่ำกว่าช่วงปกติ — ระบบประสาทไม่พร้อม ปรับลดความหนักลง")))
        if bb is not None:
            if bb < BB_REST:
                votes.append(("REST", 0, tr("🔴 Very low BB — rest, do not push", "🔴 BB ต่ำมาก — พักผ่อน อย่าฝืน")))
            elif bb < BB_LOW:
                votes.append(("MODIFY", SHORT_CAP_KM, tr("🟡 Low BB — short Easy only",
                                                         "🟡 BB ต่ำ — Easy สั้นเท่านั้น")))
            elif (bb < BB_QUALITY_OK or hrv in ("unbalanced", "high")) and is_q:
                votes.append(("MODIFY", EASY_CAP_KM, tr("🟡 Medium BB/HRV not balanced — Easy Run instead of Quality",
                                                        "🟡 BB ปานกลาง/HRV ไม่ balanced — ลด Quality → Easy Run แทน")))
        if hrv in ("unknown", "") and is_q:
            # no HRV (watch off / API) is not evidence of fatigue — caution only
            votes.append(("CAUTION", None, tr("⚠️ No HRV for last night — use BB/RHR/how you feel",
                                              "⚠️ ไม่มีค่า HRV เมื่อคืน — ใช้ BB/RHR/ความรู้สึกประกอบ")))

    rank = {"REST": 3, "MODIFY": 2, "CAUTION": 1}
    if votes:
        votes.sort(key=lambda v: (-rank[v[0]], v[1] if v[1] is not None else 99))
        d, cap, msg = votes[0]
        return {"decision": d, "reason": msg, "cap_km": cap,
                "others": [v[2] for v in votes[1:]]}
    if is_q:
        return {"decision": "GO", "reason": tr("✅ Fully ready — run Quality as planned",
                                               "✅ พร้อมเต็มที่ — วิ่ง Quality ตามแผน"), "cap_km": None, "others": []}
    return {"decision": "GO", "reason": tr("✅ Ready — run as planned",
                                           "✅ พร้อม — วิ่งตามแผน"), "cap_km": None, "others": []}


def readiness_decision(bb, hrv_status, day_type, pain="none", taper_days=None,
                       rhr=None, rhr_baseline=None):
    """Back-compat wrapper → (decision, reason)."""
    a = readiness_assess(bb, hrv_status, day_type, pain, taper_days, rhr, rhr_baseline)
    return a["decision"], a["reason"]
