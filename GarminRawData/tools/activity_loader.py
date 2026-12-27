"""
activity_loader.py — Shared activity loader (file history + live Garmin overlay)

Single source for loading activities so that NO tool ever analyzes a stale
snapshot. Reads running_activities_all.json (full history) then overlays the
most recent activities pulled live from Garmin, deduped by activityId. If
Garmin is unreachable it falls back to the file silently.

Why this exists:
  ก่อนหน้านี้ tools อ่านไฟล์ตรงๆ ถ้าไฟล์ค้าง (ยังไม่ sync) → volume ขาด + ATL
  ต่ำเกิน → TSB สูงเกินจริง (เคยโชว์ TSB +24 ทั้งที่จริง ~0).

Two views (v1.8):
  load_activities_merged()  — RUNS only: volume, pace, form, VDOT, injury km.
  load_load_activities()    — runs + CARDIO cross-training (elliptical, bike,
      swim, row…): physiological load for PMC/ACWR. hrTSS is HR-based, so a
      50-min elliptical at HR 127 is real aerobic load; leaving it out made
      ATL/ACWR too low during the knee rehab block. Strength/walking excluded
      (HR-TSS misreads them). Cross-training history is cached to
      cross_training_all.json as it is seen live (the run file has none).
The live Garmin call is made once per process (memoized).
"""

import json
from datetime import datetime, timedelta
from pathlib import Path

BASE_DIR = Path(__file__).parent.parent
ACTS_FILE = BASE_DIR / "running_activities_all.json"
CROSS_FILE = BASE_DIR / "cross_training_all.json"
INDOOR_RUN_TYPES = {"treadmill_running", "indoor_running", "virtual_run"}   # no heat, pace from a belt
RUN_TYPES = INDOOR_RUN_TYPES | {"running", "street_running", "trail_running", "track_running", "ultra_run", "obstacle_run"}
CROSS_TYPES = {"elliptical", "indoor_cardio", "cycling", "indoor_cycling", "virtual_ride",
               "road_biking", "mountain_biking", "gravel_cycling", "lap_swimming", "open_water_swimming",
               "indoor_rowing", "rowing", "stair_climbing", "cross_country_skiing_ws", "skate_skiing_ws"}

_LIVE_CACHE: dict = {}


def _live(limit: int) -> list:
    """One Garmin call per process: a cached larger pull serves smaller limits."""
    have = max(_LIVE_CACHE) if _LIVE_CACHE else 0
    if have < limit:
        try:
            from garmin_client import get_client, garmin_get
            _LIVE_CACHE[limit] = garmin_get(get_client().get_activities, 0, limit) or []
        except Exception:
            _LIVE_CACHE[limit] = _LIVE_CACHE.get(have, [])   # Garmin unreachable → file-only
        have = limit
    return _LIVE_CACHE[have][:limit]


def _type(a: dict) -> str:
    return (a.get("activityType") or {}).get("typeKey", "")


def _read(path: Path) -> dict:
    out = {}
    if path.exists():
        try:
            for a in json.loads(path.read_text(encoding="utf-8")):
                if a.get("activityId") is not None:
                    out[a["activityId"]] = a
        except (OSError, ValueError) as e:
            import sys
            from i18n import tr
            print(tr(f"⚠️  {path.name} is damaged ({e}): weekly km and load are too low until the next sync",
                     f"⚠️  ไฟล์ {path.name} เสีย ({e}): ระยะรวมและภาระซ้อมจะต่ำกว่าจริงจนกว่าจะ sync ใหม่"), file=sys.stderr)
    return out


def _span(a: dict) -> tuple | None:
    try:
        start = datetime.fromisoformat(a["startTimeLocal"])
    except (KeyError, TypeError, ValueError):
        return None
    return start, start + timedelta(seconds=a.get("duration") or 0)


def drop_double_recordings(acts: list) -> list:
    """One run, two devices (watch + phone, watch + treadmill): counted once (v2.4).
    Nobody runs two runs at the same time, so of two that overlap for more than half
    of the shorter one the better record stays: with heart rate first, then the longer."""
    keep: list = []            # (activity, its time span)
    for a in sorted(acts, key=lambda a: (not a.get("averageHR"), -(a.get("distance") or 0))):
        s = _span(a)
        for _, t in keep if s else ():
            if t and (min(s[1], t[1]) - max(s[0], t[0])) > min(s[1] - s[0], t[1] - t[0]) / 2:
                break
        else:
            keep.append((a, s))
    ids = {id(a) for a, _ in keep}
    return [a for a in acts if id(a) in ids]


def load_activities_merged(limit: int = 80, allow_live: bool = True) -> list:
    """RUNNING activities = file history overlaid with live Garmin data."""
    acts = _read(ACTS_FILE)
    if allow_live:
        for a in _live(limit):
            if _type(a) in RUN_TYPES and a.get("activityId") is not None:
                acts[a["activityId"]] = a
    return drop_double_recordings(list(acts.values()))


def load_cross_training(limit: int = 80, allow_live: bool = True) -> list:
    """Cardio cross-training (cached file + live), persisted as it is seen."""
    cross = _read(CROSS_FILE)
    if allow_live:
        new = {a["activityId"]: a for a in _live(limit)
               if _type(a) in CROSS_TYPES and a.get("activityId") is not None}
        if any(k not in cross for k in new):
            cross.update(new)
            try:
                import os
                tmp = CROSS_FILE.with_suffix(".tmp")
                tmp.write_text(json.dumps(sorted(cross.values(), key=lambda a: a.get("startTimeLocal", "")),
                                          ensure_ascii=False))
                os.replace(tmp, CROSS_FILE)   # atomic
            except Exception:
                pass
        else:
            cross.update(new)
    return list(cross.values())


def load_load_activities(limit: int = 80, allow_live: bool = True) -> list:
    """Runs + cardio cross-training — for training LOAD (PMC/ACWR) only."""
    merged = {a["activityId"]: a for a in load_activities_merged(limit, allow_live)}
    for a in load_cross_training(limit, allow_live):
        merged.setdefault(a["activityId"], a)      # dedupe by activityId
    return list(merged.values())
