"""
jd_rules.py — Jack Daniels training-load limits + workout rendering (v1.8).

ONE place for the JD rules every planner must respect, and for turning a
structured workout spec (training_plan.json) into the text the athlete sees,
with paces/HR taken from config at call time — never typed into a string.

Pure module: no config import; callers pass paces (sec/km) and zone bounds.

JD limits (Daniels' Running Formula, 3rd ed., ch. 4):
  E   HR ceiling 79 % HRmax (E = 65–79 % HRmax / 59–74 % VO2max)
  M   per session ≤ lesser of 20 % weekly volume or 29 km
  T   per session ≤ 10 % weekly volume, but a 20-min steady tempo (JD's
      basic T workout) is always allowed — so low-volume weeks still get T
  I   per session ≤ lesser of 8 % weekly volume or 10 km
  R   per session ≤ lesser of 5 % weekly volume or 8 km
  L   long run ≤ 25 % weekly volume (30 % if < 64 km/wk) and ≤ 150 min —
      the % part is made monotonic (no drop at 64 km/wk: 30 % of 64 km is
      the floor above it). Marathon build / race-specific phases
      (training_plan.json long_rule "marathon") use JD's marathon-plan limit:
      ≤ 150 min only, no %-of-week cap.
      v1.8.4: a phase may set "long_max_min" in training_plan.json to replace
      the 150-min time cap (coach decision for marathon endurance work beyond
      JD — e.g. 30–32 km long runs). Not set = JD 150 min.
T/I/R are prescribed by PACE (HR lags in 3–5 min reps and wrist HR can lock
onto cadence); HR is shown only as a ceiling.

Personal floors (v1.8.3, optional): athlete.json "quality_floors"
{"T_min_minutes", "I_km", "R_km"} lift the %-of-week cap for an athlete who
has already handled more per session at low weekly volume. They never lift a
cap above JD's absolute limit (I 10 km, R 8 km). No floors = JD rules only.
When whole reps would land below the session minimum (JD's 20-min tempo or a
personal floor), one more rep is allowed if it overshoots the cap by ≤10 %.
"""
from __future__ import annotations

import math
from i18n import tr

JD_E_MAX_PCT_HRMAX = 0.79
QUALITY_CAP = {            # kind: (fraction of weekly km, absolute km cap or None)
    "M": (0.20, 29.0),
    "T": (0.10, None),
    "I": (0.08, 10.0),
    "R": (0.05, 8.0),
}
T_MIN_MINUTES = 20        # JD steady tempo run
REP_ROUND_UP_TOL = 0.10   # one extra rep may overshoot the cap by ≤10 % to reach the minimum
LONG_PCT_HIGH_VOL = 0.25
LONG_PCT_LOW_VOL = 0.30
LONG_LOW_VOL_KM = 64.0      # ≈ 40 mi/wk
LONG_MAX_MIN = 150
LONG_OVER_MEAN = 1.25       # on 3 days a week 30 % is shorter than an average run: allow 1.25 × the mean run


def fmt_pace(sec: float) -> str:
    sec = int(round(sec))
    return f"{sec // 60}:{sec % 60:02d}"


def belt_kmh(sec_per_km: float) -> float:
    return round(3600 / sec_per_km, 1)


def mid(rng) -> float:
    return (rng[0] + rng[1]) / 2


# ---------------------------------------------------------------------------
# Limits
# ---------------------------------------------------------------------------
def personal_floor_km(kind: str, floors: dict | None, pace: tuple | None = None) -> float | None:
    """Athlete's per-session floor in km (athlete.json quality_floors), capped
    at JD's absolute limit. None when not set. T floor is in minutes → needs pace."""
    if not floors or kind not in QUALITY_CAP:
        return None
    if kind == "T":
        mins = floors.get("T_min_minutes")
        fl = mins * 60 / mid(pace) if (mins and pace) else None
    else:
        fl = floors.get(f"{kind}_km")
    if not fl:
        return None
    abs_cap = QUALITY_CAP[kind][1]
    return min(float(fl), abs_cap) if abs_cap else float(fl)


def session_min_km(kind: str, pace: tuple | None = None, floors: dict | None = None) -> float | None:
    """The least `kind` km a session should get: JD 20-min tempo (T) and/or the
    personal floor. None = no minimum."""
    mins = []
    if kind == "T" and pace:
        mins.append(T_MIN_MINUTES * 60 / mid(pace))
    fl = personal_floor_km(kind, floors, pace)
    if fl:
        mins.append(fl)
    return max(mins) if mins else None


def quality_cap_km(kind: str, weekly_km: float | None, pace: tuple | None = None,
                   floors: dict | None = None) -> float | None:
    """Max km of `kind` pace in ONE session. None = no rule / no weekly volume.
    For T, pass the T pace so the 20-min tempo floor can be applied.
    floors = athlete.json quality_floors (optional personal minimums)."""
    rule = QUALITY_CAP.get(kind)
    if rule is None or not weekly_km:
        return None
    pct, abs_cap = rule
    cap = weekly_km * pct
    cap = min(cap, abs_cap) if abs_cap else cap
    if kind == "T" and pace:
        cap = max(cap, T_MIN_MINUTES * 60 / mid(pace))
    fl = personal_floor_km(kind, floors, pace)
    if fl:
        cap = max(cap, fl)
    return round(cap, 1)


def _pct_cap(weekly_km: float, run_days: int | None = None) -> tuple[float, str]:
    """Monotonic %-of-week cap: 30 % below 64 km/wk; above, the larger of
    25 % and the 30 %-of-64 km value (v1.8.1 — 63 km gave 18.9, 64 gave 16.0)."""
    share = LONG_OVER_MEAN / run_days if run_days else 0
    if share > LONG_PCT_LOW_VOL:
        return weekly_km * share, tr(f"≤{share:.0%} of {weekly_km:g} km/week with {run_days} runs",
                                     f"≤{share:.0%} ของ {weekly_km:g} km/สัปดาห์ เมื่อวิ่ง {run_days} วัน")
    if weekly_km < LONG_LOW_VOL_KM:
        return weekly_km * LONG_PCT_LOW_VOL, tr(f"JD ≤30% of {weekly_km:g} km/week",
                                                f"JD ≤30% ของ {weekly_km:g} km/สัปดาห์")
    floor = LONG_LOW_VOL_KM * LONG_PCT_LOW_VOL
    hi = weekly_km * LONG_PCT_HIGH_VOL
    if hi >= floor:
        return hi, tr(f"JD ≤25% of {weekly_km:g} km/week", f"JD ≤25% ของ {weekly_km:g} km/สัปดาห์")
    return floor, tr(f"JD ≤{floor:g} km (30% of {LONG_LOW_VOL_KM:g} km)",
                     f"JD ≤{floor:g} km (30% ของ {LONG_LOW_VOL_KM:g} km)")


def _time_label(max_min) -> str:
    return tr(f"JD ≤{LONG_MAX_MIN} min",
              f"JD ≤{LONG_MAX_MIN} นาที") if not max_min else tr(f"≤{max_min:g} min (set in training_plan)",
                                                             f"≤{max_min:g} นาที (ตั้งใน training_plan)")


def long_run_cap(weekly_km: float | None, e_pace: tuple,
                 rule: str = "general", max_min: float | None = None,
                 run_days: int | None = None) -> tuple[float | None, str]:
    """(max long-run km, reason).
    general  : lesser of the %-of-week cap and the time cap at E pace
    marathon : time cap at E pace only (JD marathon plans)
    max_min  : time cap in minutes (phase "long_max_min"); None = JD 150 min"""
    minutes = max_min or LONG_MAX_MIN
    label = _time_label(max_min)
    time_cap = minutes * 60 / mid(e_pace) if e_pace else None
    if rule == "marathon" or not weekly_km:
        return (round(time_cap, 1) if time_cap else None,
                label + (" (marathon plan)" if rule == "marathon" else ""))
    pct_cap, why = _pct_cap(weekly_km, run_days)
    if time_cap is not None and time_cap < pct_cap:
        return round(time_cap, 1), label
    return round(pct_cap, 1), why


def check_long_run(actual_km: float, actual_min: float, weekly_km: float | None,
                   e_pace: tuple, rule: str = "general",
                   max_min: float | None = None) -> str | None:
    """Warning text when a completed long run broke the JD limit (or the
    phase's own long_max_min), else None."""
    cap, why = long_run_cap(weekly_km, e_pace, rule, max_min)
    minutes = max_min or LONG_MAX_MIN
    over = []
    if cap and actual_km > cap + 0.5:
        over.append(f"{actual_km:.1f} km > {cap:g} km ({why})")
    if actual_min and actual_min > minutes + 5:
        over.append(tr(f"{actual_min:.0f} min > {minutes:g} min", f"{actual_min:.0f} นาที > {minutes:g} นาที"))
    return tr("Long run above the JD cap: ", "Long run เกินเพดาน JD: ") + " | ".join(over) if over else None


def check_quality(kind: str, km: float, weekly_km: float | None,
                  pace: tuple | None = None, floors: dict | None = None) -> str | None:
    cap = quality_cap_km(kind, weekly_km, pace, floors)
    if cap and km > cap * (1 + REP_ROUND_UP_TOL) + 0.3:
        return tr(f"{kind} {km:.1f} km > JD cap {cap:g} km/session",
                  f"{kind} {km:.1f} km > เพดาน JD {cap:g} km/ครั้ง")
    return None


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------
def _rep_km(spec: dict, pace: tuple) -> float:
    if spec.get("rep_km"):
        return float(spec["rep_km"])
    if spec.get("rep_m"):
        return float(spec["rep_m"]) / 1000
    if spec.get("rep_min"):
        return float(spec["rep_min"]) * 60 / mid(pace)
    if spec.get("km"):
        return float(spec["km"])
    return 0.0


def _rep_label(spec: dict) -> str:
    if spec.get("rep_min"):
        return f"{spec['rep_min']}min"
    if spec.get("rep_km"):
        return f"{spec['rep_km']:g}km"
    if spec.get("rep_m"):
        return f"{spec['rep_m']}m"
    return f"{spec.get('km', '?')}km"


def _render_part(spec: dict, weekly_km, paces: dict, zones: dict,
                 floors: dict | None = None) -> dict:
    kind = spec["type"]
    pace = paces[kind]
    rep_km = _rep_km(spec, pace)
    reps = int(spec.get("reps", 1))
    cap = quality_cap_km(kind, weekly_km, pace, floors)
    capped = None
    if cap and rep_km and reps * rep_km > cap + 0.05:
        new = max(1, math.floor(cap / rep_km))
        # Whole reps can fall below the session minimum (2×8 min = 16 < 20-min
        # tempo): allow one more rep if it overshoots the cap by ≤10 %.
        min_km = session_min_km(kind, pace, floors)
        if (min_km and new * rep_km < min_km - 0.05 and new + 1 <= reps
                and (new + 1) * rep_km <= cap * (1 + REP_ROUND_UP_TOL) + 0.05):
            new += 1
        if new < reps:
            capped = tr(f"{kind}: {reps}→{new} reps (JD cap {cap:g} km)",
                        f"{kind}: {reps}→{new} reps (เพดาน JD {cap:g} km)")
            reps = new
    p = tr(f"{fmt_pace(pace[0])}–{fmt_pace(pace[1])}/km (treadmill {belt_kmh(pace[1])}–{belt_kmh(pace[0])} km/h)",
           f"{fmt_pace(pace[0])}–{fmt_pace(pace[1])}/km (ลู่ {belt_kmh(pace[1])}–{belt_kmh(pace[0])} km/h)")
    hr_cap = {"M": zones["Z2_M"][1], "T": zones["Z3_T"][1]}.get(kind)
    hr_txt = tr(f" | HR ceiling ≤{hr_cap}",
                f" | HR เพดาน ≤{hr_cap}") if hr_cap else tr(" | go by pace (HR lags in short reps)",
                                                        " | คุมด้วย pace (HR ขึ้นไม่ทันในรอบสั้น)")
    rest = f" | rec {spec['rest']}" if spec.get("rest") else ""
    head = f"{reps}×{_rep_label(spec)}" if reps > 1 or spec.get("reps") else _rep_label(spec)
    final = dict(spec)
    if spec.get("reps") or capped:
        final["reps"] = reps
    return {"text": f"{head} @ {kind} {p}{hr_txt}{rest}",
            "km": round(reps * rep_km, 1), "kind": kind, "capped": capped, "spec": final}


def render_quality(spec: dict, weekly_km: float | None, paces: dict, zones: dict,
                   floors: dict | None = None) -> dict:
    """Workout spec → {"type","workout","note","quality_km","capped":[..]}.

    spec types: T / I / R / M (reps of rep_min|rep_km|rep_m, or km),
    "combo" (parts: [...]), "E+strides" (km, strides), "easy" (km).
    floors: athlete.json quality_floors (optional personal minimums).
    """
    t = spec.get("type", "T")
    e_ceil = zones["Z1_E"][1]
    e = paces["E"]
    if t == "easy":
        return {"type": "easy", "workout": f"Easy {spec.get('km', 6)}km | {fmt_pace(e[0])}–{fmt_pace(e[1])}/km | HR < {e_ceil}",
                "note": spec.get("note", ""), "quality_km": 0.0, "capped": [], "spec": dict(spec)}
    if t == "E+strides":
        return {"type": t, "spec": dict(spec),
                "workout": (tr(f"{spec.get('km', 8)}km E {fmt_pace(e[0])}–{fmt_pace(e[1])}/km (HR < {e_ceil}) + {spec.get('strides', 6)}×Strides 20s @ R {fmt_pace(paces['R'][0])}/km",
                               f"{spec.get('km', 8)}km E {fmt_pace(e[0])}–{fmt_pace(e[1])}/km (HR < {e_ceil}) "
                            f"+ {spec.get('strides', 6)}×Strides 20วิ @ R {fmt_pace(paces['R'][0])}/km")),
                "note": spec.get("note", ""), "quality_km": 0.0, "capped": []}
    if t == "TT":        # a test is run like a race: no share-of-the-week cap. The planner sets "pace".
        a, b = spec.get("pace") or (paces["I"][0], paces["T"][0])      # no pace yet: between I and T
        pace = f"{fmt_pace(a)}–{fmt_pace(b)}/km"
        return {"type": t, "spec": {**spec, "pace": [a, b]}, "quality_km": float(spec["km"]), "capped": [], "note": spec.get("note", ""),
                "workout": tr(f"{spec['km']:g} km time trial, all out and even | about {pace} at today's VDOT, faster is fine",
                              f"Time trial {spec['km']:g} km เต็มแรง วิ่งให้สม่ำเสมอ | ประมาณ {pace} ตาม VDOT ตอนนี้ เร็วกว่าได้")}
    parts = spec["parts"] if t == "combo" else [spec]
    rendered = [_render_part(p, weekly_km, paces, zones, floors) for p in parts]
    final = ({**spec, "parts": [r["spec"] for r in rendered]} if t == "combo" else rendered[0]["spec"])
    return {"type": t if t != "combo" else "+".join(p["kind"] for p in rendered),
            "spec": final,
            "workout": " + ".join(r["text"] for r in rendered),
            "note": spec.get("note", ""),
            "quality_km": round(sum(r["km"] for r in rendered), 1),
            "capped": [r["capped"] for r in rendered if r["capped"]]}


def long_m_finish(spec: dict, km: float, weekly_km: float | None = None) -> float:
    """M-pace finish km: ≤ half the run and ≤ the JD M cap (20 % week / 29 km)."""
    mf = float(spec.get("m_finish_km") or 0)
    if not mf:
        return 0.0
    mf = min(mf, km * 0.5)
    cap = quality_cap_km("M", weekly_km)
    return round(min(mf, cap) if cap else mf, 1)


def render_long(spec: dict, km: float, paces: dict, zones: dict,
                weekly_km: float | None = None) -> str:
    """Long-run text: E pace + optional M-pace finish (see long_m_finish)."""
    e, m = paces["E"], paces["M"]
    txt = f"{km:g}km E {fmt_pace(e[0])}–{fmt_pace(e[1])}/km (HR < {zones['Z1_E'][1]})"
    mf = long_m_finish(spec, km, weekly_km)
    if mf:
        txt += tr(f" — last {mf:g} km @ M {fmt_pace(m[0])}–{fmt_pace(m[1])}/km (HR ≤{zones['Z2_M'][1]})",
                  f" — {mf:g} km สุดท้าย @ M {fmt_pace(m[0])}–{fmt_pace(m[1])}/km (HR ≤{zones['Z2_M'][1]})")
    if spec.get("note"):
        txt += f" | {spec['note']}"
    return txt
