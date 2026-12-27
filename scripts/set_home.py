#!/usr/bin/env python3
"""Tell the coach where you run, so heat advice fits your weather.

    python scripts/set_home.py "London, GB"
    python scripts/set_home.py "Portland, US" --hour 18

Looks the city up on Open-Meteo (free, no key), averages three years of weather
at your running hour, and saves it in athlete.json. Only the city name is sent.
Weather data: Open-Meteo.com (CC BY 4.0).
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from datetime import date
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "GarminRawData"
ATHLETE = DATA / "athlete.json"
YEARS = 3
DEFAULT_HOUR = 6
FIELDS = ("temperature_2m", "relative_humidity_2m", "dew_point_2m", "wind_speed_10m")


def get(url: str, **params) -> dict:
    import requests
    r = requests.get(url, params=params, timeout=60)
    r.raise_for_status()
    return r.json()


def find_city(text: str) -> dict | None:
    """Best match for 'City' or 'City, XX' (two-letter country code)."""
    name, _, country = (p.strip() for p in text.partition(","))
    found = get("https://geocoding-api.open-meteo.com/v1/search", name=name, count=20).get("results") or []
    if country:
        found = [c for c in found if country.upper() == c.get("country_code") or country.lower() == c.get("country", "").lower()]
    return found[0] if found else None


def usual_hour() -> int:
    """Median start hour of your outdoor runs, else 6."""
    try:
        runs = json.loads((DATA / "running_activities_all.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return DEFAULT_HOUR
    hours = [int(r["startTimeLocal"][11:13]) for r in runs if r.get("startTimeLocal") and r.get("startLatitude")]
    return round(statistics.median(hours)) if hours else DEFAULT_HOUR


def monthly(hourly: dict, hour: int) -> dict:
    """{month: [temp, humidity, dew point, wind]} averaged over one hour of the day."""
    rows: dict = {m: [] for m in range(1, 13)}
    for i, t in enumerate(hourly["time"]):
        values = [hourly[f][i] for f in FIELDS]
        if int(t[11:13]) == hour and None not in values:
            rows[int(t[5:7])].append(values)
    return {str(m): [round(statistics.fmean(col), 1) for col in zip(*r)] for m, r in rows.items() if r}


def main() -> int:
    p = argparse.ArgumentParser(description="Set the city you train in")
    p.add_argument("city", help='for example "London, GB"')
    p.add_argument("--hour", type=int, choices=range(24), metavar="0-23", help="hour you usually run (default: from your history, else 6)")
    a = p.parse_args()
    if not ATHLETE.exists():
        print("❌ GarminRawData/athlete.json does not exist yet: do step 3 of docs/setup.md first")
        return 1
    athlete = json.loads(ATHLETE.read_text(encoding="utf-8"))
    hour = usual_hour() if a.hour is None else a.hour
    try:
        city = find_city(a.city)
        if not city:
            print(f'❌ No city found for "{a.city}". Try "City, XX" with a two-letter country code')
            return 1
        last = date.today().year - 1
        weather = get("https://archive-api.open-meteo.com/v1/archive", latitude=city["latitude"], longitude=city["longitude"],
                      start_date=f"{last - YEARS + 1}-01-01", end_date=f"{last}-12-31",
                      hourly=",".join(FIELDS), wind_speed_unit="ms", timezone="auto")
    except Exception as e:
        print(f"❌ Could not get the weather: {type(e).__name__}. Check your connection and try again")
        return 1
    name = f"{city['name']}, {city.get('country_code', '')}".rstrip(", ")
    athlete["home"] = {"name": name, "hour": hour, "climate": monthly(weather["hourly"], hour)}
    tmp = ATHLETE.with_suffix(".tmp")
    tmp.write_text(json.dumps(athlete, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(ATHLETE)
    place = ", ".join(x for x in (city["name"], city.get("admin1"), city.get("country")) if x)
    temps = {int(m): v[0] for m, v in athlete["home"]["climate"].items()}
    print(f"✅ {place}, around {hour:02d}:00")
    print(f"   Coldest month {min(temps.values()):.0f}°C, warmest month {max(temps.values()):.0f}°C")
    print('   Wrong place? Run it again with a country code, for example "London, CA"')
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")     # Windows consoles default to a legacy code page
    sys.exit(main())
