"""
fitness_check.py — does the VDOT in athlete.json still fit what the runner does?

VDOT is only ever RAISED or LOWERED by a race or a test. But a personal best from years
ago gives paces nobody can hold, and the plan would ask for them week after week. This
module notices that and says so; it never changes a number.

The evidence: a work rep of min_rep_min or longer with the heart at or above threshold,
yet slower than threshold pace. The oxygen cost of that pace divided by the effort is the
VDOT the runner has today, estimated on the high side.
"""
from __future__ import annotations

from datetime import date, timedelta

from coach_rules import RULES
from config import ATHLETE
from i18n import tr
from vdot_math import JD_PCT, fmt_pace, jd_paces, oxygen_cost

_R = RULES["fitness_check"]


def effort_share(hr: float) -> float:
    """Share of VO2max at this heart rate: the slow end of T at threshold, rising to 100 % at
    max HR. Only half of the rise is counted, because heat and long reps lift the heart too."""
    above = min(1.0, max(0.0, (hr - ATHLETE["lthr"]) / max(1, ATHLETE["mhr"] - ATHLETE["lthr"])))
    return JD_PCT["T"][1] + above * (1 - JD_PCT["T"][1]) / 2


def _calibrated_on() -> str:
    """Date of the last race or test, "" when athlete.json has none (or still the template text)."""
    try:
        return date.fromisoformat(str(ATHLETE.get("vdot_calibration_date"))).isoformat()
    except ValueError:
        return ""


def implied_vdot(pace_s: float | None, hr: float | None, rep_min: float | None, day: date) -> float | None:
    """VDOT these reps point to, or None when they prove nothing (too short, heart below threshold)."""
    if not pace_s or not hr or not rep_min or rep_min < _R["min_rep_min"] or hr < ATHLETE["lthr"]:
        return None
    from climate import ely_penalty_fraction, morning_temp_c_for
    speed = 60000 / pace_s * (1 + ely_penalty_fraction(morning_temp_c_for(day)))      # m/min, as on a cool day
    return round(oxygen_cost(speed) / effort_share(hr), 1)


def too_fast(vdot: float | None) -> bool:
    return vdot is not None and vdot <= ATHLETE["vdot"] - _R["min_gap"]


def verdict(today: date | None = None, rows: list | None = None) -> dict | None:
    """{"sessions", "vdot", "file"} when enough recent sessions agree, else None.
    Sessions before the last race/test say nothing about the VDOT that came from it."""
    today = today or date.today()
    if rows is None:
        from session_logger import load_quality_log
        rows = load_quality_log()
    since = max((today - timedelta(days=_R["window_days"])).isoformat(), _calibrated_on())
    recent = sorted((r for r in rows if r.get("work_vdot") and since < str(r.get("date")) <= today.isoformat()),
                    key=lambda r: r["date"])[-_R["min_sessions"]:]
    if len(recent) < _R["min_sessions"] or not all(too_fast(r["work_vdot"]) for r in recent):
        return None
    values = sorted(r["work_vdot"] for r in recent)
    return {"sessions": len(recent), "vdot": values[len(values) // 2], "file": ATHLETE["vdot"]}


def message(v: dict) -> str:
    return tr(f"🚩 Your paces look too fast for you now: in the last {v['sessions']} hard sessions your heart was at threshold or above "
              f"but the pace fits VDOT {v['vdot']:g}, not {v['file']:g}. Run a 30-min test or a 5K soon and update VDOT from it. "
              f"Until then run hard days by heart rate (threshold {ATHLETE['lthr']} bpm, about {fmt_pace(jd_paces(v['vdot'])['T'][1])}/km)",
              f"🚩 pace ซ้อมน่าจะเร็วเกินตัวจริงตอนนี้: ซ้อมหนัก {v['sessions']} ครั้งล่าสุดหัวใจถึง threshold หรือเกิน "
              f"แต่ pace เทียบได้ VDOT {v['vdot']:g} ไม่ใช่ {v['file']:g} ควรวิ่งทดสอบ 30 นาทีหรือ 5K เร็วๆ นี้แล้วอัปเดต VDOT จากผลนั้น "
              f"ระหว่างนี้คุมวันหนักด้วยหัวใจ (threshold {ATHLETE['lthr']} bpm ราว {fmt_pace(jd_paces(v['vdot'])['T'][1])}/km)")
