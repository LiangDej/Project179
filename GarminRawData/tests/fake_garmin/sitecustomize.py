"""Test only. Python loads this at start-up when the folder is on PYTHONPATH.
FAKE_NOW="2027-01-04 05:55:00" makes the whole process live at that moment."""
import datetime as dt
import os
import time

if os.environ.get("FAKE_NOW"):
    _start, _real, _date, _datetime = dt.datetime.fromisoformat(os.environ["FAKE_NOW"]), dt.datetime.now(), dt.date, dt.datetime

    class _AnyDate(type(_date)):
        def __instancecheck__(cls, x):
            return isinstance(x, _date)

    class _AnyDatetime(type(_datetime)):
        def __instancecheck__(cls, x):
            return isinstance(x, _datetime)

    class date(_date, metaclass=_AnyDate):
        @classmethod
        def today(cls):
            return cls(_start.year, _start.month, _start.day)

    class datetime(_datetime, metaclass=_AnyDatetime):
        @classmethod
        def now(cls, tz=None):
            x = _start + (_datetime.now() - _real)
            return x.astimezone(tz) if tz else cls(x.year, x.month, x.day, x.hour, x.minute, x.second, x.microsecond)

        @classmethod
        def today(cls):
            return cls.now()

    dt.date, dt.datetime = date, datetime
    time.sleep = lambda s: None
