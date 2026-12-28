"""Test only. A pretend Garmin Connect: same answers and shapes as the real library,
read from the JSON file in FAKE_CLOUD (written by simulate_season.py)."""
import datetime as dt
import json
import os
from pathlib import Path


class GarminConnectConnectionError(Exception):
    pass


class GarminConnectTooManyRequestsError(Exception):
    pass


class GarminConnectAuthenticationError(Exception):
    pass


class _Garth:
    def dump(self, path):
        pass


DETAIL_KEYS = ["directTimestamp", "sumDistance", "directSpeed", "directHeartRate", "directRunCadence", "directGroundContactTime",
               "directVerticalRatio", "directStrideLength", "sumElapsedDuration", "sumDuration"]


class Garmin:
    def __init__(self, *a, **k):
        self.garth = _Garth()
        self.cloud = json.loads(Path(os.environ["FAKE_CLOUD"]).read_text(encoding="utf-8"))

    def login(self, *a, **k):
        return True

    def connectapi(self, path, **k):
        if path.startswith("/calendar-service/"):
            return {"calendarItems": self.cloud.get("calendar", [])}
        raise GarminConnectConnectionError(f"not in the fake Garmin: {path}")

    # ---- activities
    def _runs(self):
        now = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        return sorted((a for a in self.cloud["runs"] if a["startTimeLocal"] <= now), key=lambda a: a["startTimeLocal"], reverse=True)

    def _run(self, activity_id):
        return next(a for a in self.cloud["runs"] if a["activityId"] == int(activity_id))

    def get_activities(self, start=0, limit=20, *a):
        return [{k: v for k, v in x.items() if k != "laps"} for x in self._runs()[start:start + limit]]

    def get_activities_by_date(self, start, end=None, kind=None, *a):
        if kind not in (None, "", "running"):
            return []
        return [x for x in self.get_activities(0, 10_000) if start <= x["startTimeLocal"][:10] <= (end or "9")]

    def get_activity(self, activity_id):
        a = self._run(activity_id)
        return {"activityId": a["activityId"], "activityName": a["activityName"], "activityTypeDTO": a["activityType"],
                "summaryDTO": {"startTimeLocal": a["startTimeLocal"].replace(" ", "T") + ".0", "distance": a["distance"],
                               "duration": a["duration"], "movingDuration": a["duration"], "averageSpeed": a["averageSpeed"],
                               "averageHR": a["averageHR"], "maxHR": a["maxHR"], "averageRunCadence": 170}}

    def get_activity_splits(self, activity_id):
        return {"activityId": int(activity_id), "eventDTOs": [], "lapDTOs": [
            {"lapIndex": i + 1, "distance": x["km"] * 1000, "duration": x["sec"], "movingDuration": x["sec"],
             "averageSpeed": x["km"] * 1000 / x["sec"], "averageHR": x["hr"], "maxHR": x["hr"] and x["hr"] + 4, "averageRunCadence": 170,
             "groundContactTime": 252, "strideLength": 100, "verticalRatio": 8.4, "intensityType": x["kind"]}
            for i, x in enumerate(self._run(activity_id)["laps"])]}

    def get_activity_details(self, activity_id, *a, **k):
        """One point every 5 s; the heart follows the pace with a delay and drifts up slowly."""
        run = self._run(activity_id)
        begin = dt.datetime.fromisoformat(run["startTimeLocal"]).timestamp()
        t = metres = 0
        beats = run["laps"][0]["hr"] is not None          # None = recorded without heart rate
        hr, points = (run["laps"][0]["hr"] or 100) - 25, []
        for lap in run["laps"]:
            speed = lap["km"] * 1000 / lap["sec"]
            for _ in range(max(1, int(lap["sec"] // 5))):
                t, metres = t + 5, metres + speed * 5
                goal = (lap["hr"] or 100) * (1 + .03 * (t / run["duration"] - .5)) if lap["kind"] == "ACTIVE" else lap["hr"] or 100
                hr += (goal - hr) * .12
                wobble = (t * 7) % 5 - 2
                points.append({"metrics": [(begin + t) * 1000, metres, speed * (1 + wobble * .006), round(hr + wobble * .4) if beats else None,
                                           85 + wobble * .3, 252 + wobble, 8.4, 100, t, t]})
        return {"activityId": int(activity_id), "activityDetailMetrics": points,
                "metricDescriptors": [{"metricsIndex": i, "key": key} for i, key in enumerate(DETAIL_KEYS)]}

    # ---- health: {} for a day the watch was not worn
    def _day(self, day):
        return self.cloud["days"].get(str(day)) or {}

    def get_stats(self, day):
        w = self._day(day)
        return {"restingHeartRate": w.get("rhr"), "averageStressLevel": w and 30 or None,
                "bodyBatteryHighestValue": w.get("bb"), "bodyBatteryLowestValue": w and 18 or None}

    get_user_summary = get_stats

    def get_body_battery(self, day, end=None):
        w, values = self._day(day), []
        midnight = dt.datetime.fromisoformat(str(day))
        for minute in range(330, 24 * 60, 15) if w else ():
            x = midnight + dt.timedelta(minutes=minute)
            if x <= dt.datetime.now():
                values.append([int(x.timestamp() * 1000), max(8, int(w["bb"] - (minute - 330) / 28))])
        return [{"bodyBatteryValuesArray": values}]

    def get_hrv_data(self, day):
        w = self._day(day)
        if not w:
            return None
        low, high = self.cloud["hrv_range"]
        return {"hrvSummary": {"status": "BALANCED" if w["hrv_week"] >= low else "UNBALANCED", "lastNightAvg": w["hrv"],
                               "weeklyAvg": w["hrv_week"], "baseline": {"balancedLow": low, "balancedUpper": high}}}

    def get_sleep_data(self, day):
        w = self._day(day)
        if not w:
            return None
        s = w["sleep_h"] * 3600
        return {"dailySleepDTO": {"sleepScores": {"overall": {"value": w["sleep"]}}, "deepSleepSeconds": s * .18,
                                  "remSleepSeconds": s * .21, "lightSleepSeconds": s * .58, "awakeSleepSeconds": s * .05}}

    def get_stress_data(self, day):
        return {}

    def get_workouts(self, *a):
        return []


# ---- FAKE_FAULT: what goes wrong today (simulate_mess.py)
def _raise(error):
    def call(self, *a, **k):
        with open(os.environ["FAKE_CLOUD"] + ".tries", "a", encoding="utf-8") as f:
            f.write("x")
        raise error
    return call


_FAULTS = {"limit": GarminConnectTooManyRequestsError("429 Too Many Requests"), "network": GarminConnectConnectionError("connection reset"),
           "password": GarminConnectAuthenticationError("401 Unauthorized")}
_fault = os.environ.get("FAKE_FAULT")
if _fault in _FAULTS:
    Garmin.login = _raise(_FAULTS[_fault])
elif _fault == "health":
    for _name in ("get_stats", "get_user_summary", "get_body_battery", "get_hrv_data", "get_sleep_data", "get_stress_data"):
        setattr(Garmin, _name, _raise(_FAULTS["network"]))
elif _fault == "details":
    Garmin.get_activity_details = _raise(_FAULTS["network"])
elif _fault == "processing":
    Garmin.get_activity_details = lambda self, i, *a, **k: {"activityId": int(i), "metricDescriptors": None, "activityDetailMetrics": None}
elif _fault == "no_laps":
    Garmin.get_activity_splits = lambda self, i: {"activityId": int(i), "lapDTOs": []}
