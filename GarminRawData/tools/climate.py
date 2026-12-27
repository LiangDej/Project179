"""
climate.py — typical weather at the hour you run, and the shared heat model.

Your home city lives in athlete.json → "home" (written by scripts/set_home.py):

    "home": {"name": "London, GB", "hour": 7,
             "climate": {"1": [temp °C, humidity %, dew point °C, wind m/s], … "12": […]}}

No home set = unknown. Every function then returns None and callers leave heat
out, instead of assuming a city. Until v2.3 everyone got Bangkok's weather.
"""
import json
from datetime import date
from pathlib import Path

ATHLETE_FILE = Path(__file__).resolve().parent.parent / "athlete.json"

# Ely et al. 2007: ~0.4% slower per °C above neutral; no penalty at/below it
ELY_NEUTRAL_C = 13.0
ELY_PCT_PER_C = 0.004


def athlete_file_value(key: str):
    """One value from athlete.json, None if there is no usable file.
    For modules that must work before config.py can load."""
    try:
        return json.loads(ATHLETE_FILE.read_text(encoding="utf-8-sig")).get(key)
    except (OSError, ValueError):
        return None


HOME = athlete_file_value("home") or {}


def home_name() -> str | None:
    return HOME.get("name")


def month_climate(month: int) -> tuple | None:
    """(temp °C, humidity %, dew point °C, wind m/s) at run time, or None."""
    row = (HOME.get("climate") or {}).get(str(int(month)))
    return tuple(row) if row else None


def morning_temp_c(month: int) -> float | None:
    row = month_climate(month)
    return row[0] if row else None


def morning_temp_c_for(d: date) -> float | None:
    return morning_temp_c(d.month)


def ely_penalty_fraction(temp_c: float | None) -> float:
    """Heat penalty as a fraction (0.064 = 6.4% slower). THE heat model:
    race_pace_planner and weather_adjuster build on it. Unknown temperature = 0."""
    return 0.0 if temp_c is None else max(0.0, (temp_c - ELY_NEUTRAL_C) * ELY_PCT_PER_C)


if __name__ == "__main__":
    print(f"Typical weather at run time: {home_name() or 'no home set (scripts/set_home.py)'}")
    for m in range(1, 13):
        if t := morning_temp_c(m):
            print(f"  month {m:>2}: {t:>5.1f}°C  → heat penalty +{ely_penalty_fraction(t)*100:.1f}%")
