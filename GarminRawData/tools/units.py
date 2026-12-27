"""
units.py — miles and °F for readers who want them. Set "units": "imperial" in athlete.json.

Every file, formula and decision is metric. Conversion happens once, on the way
to the screen: a number is rewritten only together with its unit, so text this
module does not recognise stays metric and still says so. --json is never converted.

Typed values carry their unit: 5mph, 80F, 8kmh, 27C. A bare number is metric,
except that imperial users must write the unit (is "5" mph or km/h?).
"""
import os
import re
import sys

KM_PER_MILE = 1.609344
_N = r"\d+(?:\.\d+)?"
_SEP = r"\s?(?:–|-|→)\s?"
_PACE = r"\d{1,2}:[0-5]\d"
_NOT_IN_WORD = r"(?<![\w.:/])"


def _load_units() -> str:
    from climate import athlete_file_value
    typed = str(os.environ.get("P179_UNITS") or athlete_file_value("units") or "").strip().lower()
    return "imperial" if typed in ("imperial", "miles", "mile", "mi", "us") else "metric"


def _pace(m) -> str:
    mins, secs = m.group().split(":")
    s = round((int(mins) * 60 + int(secs)) * KM_PER_MILE)
    return f"{s // 60}:{s % 60:02d}"


def _numbers(text: str, fn, digits: int = 1) -> str:
    return re.sub(_N, lambda m: f"{fn(float(m.group())):.{digits}f}".removesuffix(".0"), text)


def _rule(pattern: str, unit: str, fn, digits: int = 1):
    return re.compile(pattern), lambda m: _numbers(m.group(1), fn, digits) + unit


RACE_MILES = {42: 26.2, 21: 13.1}     # "42 km" is a marathon, not 26.1 miles


def _to_miles(x):
    return RACE_MILES.get(x, x / KM_PER_MILE)


_RULES = [
    (re.compile(rf"({_PACE}(?:(?:/km)?{_SEP}{_PACE})*)(\s?)(?:min)?/km"),
     lambda m: re.sub(_PACE, _pace, m.group(1).replace("/km", "")) + m.group(2) + "/mi"),
    _rule(rf"{_NOT_IN_WORD}({_N})(?: s| sec|s)/km", " sec/mi", lambda x: x * KM_PER_MILE, 0),
    _rule(rf"{_NOT_IN_WORD}({_N}(?:{_SEP}{_N})*)\s?km/h", " mph", _to_miles),
    # "5×1 km" is a rep length, set in metres on the watch and the track: left alone
    _rule(rf"(?<![\w.:/×])(?<!× )({_N}(?:{_SEP}{_N}|/{_N}(?= ?km))*)\s?km(?!\w|/h)", " mi", _to_miles),
    (re.compile(rf"(?<![-\w])km ({_N}(?:{_SEP}{_N})?)"), lambda m: "mile " + _numbers(m.group(1), _to_miles)),
    # a temperature difference has a sign or "per"; it scales but does not shift
    _rule(rf"([+±]{_N})\s?°C", "°F", lambda x: x * 1.8),
    _rule(rf"((?<![\w.])-?{_N}(?:{_SEP}{_N})?)\s?°C", "°F", lambda x: x * 1.8 + 32, 0),
    _rule(rf"{_NOT_IN_WORD}({_N})\s?m/s", " mph", lambda x: x * 3.6 / KM_PER_MILE),
    _rule(rf"{_NOT_IN_WORD}({_N})\s?kg\b", " lb", lambda x: x * 2.20462, 0),
]


def to_imperial(text: str) -> str:
    for pattern, replace in _RULES:
        text = pattern.sub(replace, text)
    return text


class _ImperialOut:
    """stdout that converts what is printed. Everything else passes through."""

    def __init__(self, stream):
        self._stream = stream

    def write(self, text):
        self._stream.write(to_imperial(text))
        return len(text)

    def __getattr__(self, name):
        return getattr(self._stream, name)


UNITS = _load_units()


def install() -> None:
    """Called once by i18n, which every tool imports."""
    if UNITS == "imperial" and "--json" not in sys.argv and not isinstance(sys.stdout, _ImperialOut):
        sys.stdout = _ImperialOut(sys.stdout)


# ── Typed values → metric (argparse types) ──
def _typed(text: str, metric: tuple, imperial: tuple, convert) -> float:
    m = re.fullmatch(r"\s*(-?\d+(?:\.\d+)?)\s*°?\s*([a-z/]*)\s*", str(text).lower())
    if not m or m.group(2) not in ("", *metric, *imperial):
        raise ValueError(f"not understood: {text}")
    value, unit = float(m.group(1)), m.group(2)
    if not unit and UNITS == "imperial":
        import argparse
        raise argparse.ArgumentTypeError(f"write the unit: {text}{imperial[0]} or {text}{metric[0]}")
    return round(convert(value), 2) if unit in imperial else value


def speed_kmh(text: str) -> float:
    return _typed(text, ("kmh", "km/h", "kph"), ("mph",), lambda x: x * KM_PER_MILE)


def distance_km(text: str) -> float:
    return _typed(text, ("km",), ("mi", "miles"), lambda x: x * KM_PER_MILE)


def temp_c(text: str) -> float:
    return _typed(text, ("c",), ("f",), lambda x: (x - 32) / 1.8)
