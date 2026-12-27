# PROJECT 179 — Instructions for AI agents

> **Human contributors:** this file is for *AI coding assistants* (Claude Code, Cowork, etc.) during a live coaching
> session. It makes them ask before touching tool code, so that "fix my pace" in a chat cannot rewrite `daily_brief.py`.
> It is **not** a rule against pull requests. See [CONTRIBUTING.md](CONTRIBUTING.md).

**Answer in the language the user writes in.**

## ⚠️ File protection: read before any action

**Every Python file in `GarminRawData/tools/` is PROTECTED**, current and future, plus the shared config:

```
GarminRawData/tools/**/*.py
skills/garmin_coach_mcp/config.py
skills/garmin_coach_mcp/db_helper.py
```

Never modify, overwrite or recreate them during a coaching session.

- Asked to run, test or analyze their output → run them, do **not** edit the source.
- One of them needs a change → **STOP**, tell the user what you want to change, and wait for explicit approval.

**This applies only to the files above.** `athlete.json`, `races.json`, `training_plan.json` and every other data file are
meant to be edited freely, with no confirmation. During first-time setup (copying the `.example.json` files and filling
in the user's values) just write them.

## 📌 Single sources of truth: change the data file, not the Python

| Value | Edit here | Read through |
|---|---|---|
| VDOT, LTHR, RHR, MHR, weight, HR-zone %, nutrition products and protocol, form baselines, LT2 treadmill anchors, sweat sodium, strength routine | `GarminRawData/athlete.json` | `config.py` (derives zones; **paces come from VDOT** via `vdot_math.jd_paces`) |
| Race targets: date, distance, goal tiers, stations, location, expected weather | `GarminRawData/races.json` | `race_registry.py` |
| Season plan: phases (dates, `weekly_km`, `long_rule`) and workout specs | `GarminRawData/training_plan.json` (first version: `scripts/make_plan.py`) | `config.py` → `training_planner.week_plan` (capped by `jd_rules`) |
| Decision limits (ACWR, pain, readiness, strides, form, heat) and command routes | `GarminRawData/coach_rules.json` (tracked, nothing personal) | `coach_rules.py` → `coach_gate` → `readiness` → `session_prescriber` |
| Daily pain score, belt speed, gels | `GarminRawData/run_notes.json` (gitignored, written by `coach.py note`) | `coach_gate.pain_now`, analyzer, scorer |
| Output language (`en`/`th`) and units (`metric`/`imperial`) | `athlete.json` → `language`, `units` | `i18n.py` (`tr(en, th)`: every message needs both), `units.py` |
| Home city and running hour, for heat advice | `athlete.json` → `home`, written by `scripts/set_home.py "City, XX"` | `climate.py` |
| Where to train, injury watch-list | `athlete.json` → `training_venue`, `injury_watch` | `session_prescriber`, injury tools |

No literal HR, pace, race, product, city or date in tool code: `test_suite.py` fails if one comes back.
**Files, formulas and decisions are always metric.** Only the printed text is converted.

After a race or time trial, change `athlete.json` only (or run `post_race_updater.py`); every tool follows.
`race_registry.py --set-active <key>` switches the A race.

## Project overview

PROJECT 179 is a Jack Daniels running coach connected to Garmin: Python tools, shared config, Garmin Connect API.
How it fits together and what each file does: [ARCHITECTURE.md](ARCHITECTURE.md). Coaching rules: [skill file](skills/garmin-coach-analyzer.md).

## ✅ Tests: run after every change to a tool, config or data file

```bash
.venv/bin/python GarminRawData/tests/test_suite.py
(cd GarminRawData/tools && ../../.venv/bin/python -m unittest tests.test_tools)
```

`.venv/bin/python GarminRawData/tests/simulate_runners.py --seed N` checks the coach against 100 made-up runners; run it after a change to planning, zones or readiness.
`.venv/bin/python GarminRawData/tests/simulate_season.py` (about a minute) lets eight people use the coach every day until after their race; run it after a change to what a runner is told or how a run is graded.
`.venv/bin/python GarminRawData/tests/simulate_mess.py` (seconds) breaks one thing at a time: odd recordings, Garmin down, mistakes in settings files. Run it after a change to loading, syncing or `post`.

New tests come from real mistakes: found a wrong answer → write a test that fails, then fix it. CI uses the example data
from `tests/make_fixtures.py`. The suite checks plausibility (results make physiological sense), formulas, consistency
(single sources, a scan for typed-in values) and real command runs.

## One way in: `coach.py`. One question = one route

> ⚠️ **Always use the project's `.venv` Python**, never the system `python3` (no Garmin library there, so load numbers go wrong).
> Windows: `.venv\Scripts\python.exe`. Output that says "could not fetch Garmin" or `[cache]` when it should be live = do not trust the numbers; rerun.

```bash
cd GarminRawData/tools
../../.venv/bin/python coach.py                          # menu and what users usually say
../../.venv/bin/python coach.py brief                    # before a run
../../.venv/bin/python coach.py post --belt 8.0 --pain 1 # after any run (--id ID, --gels N, --belt 5mph)
../../.venv/bin/python coach.py week --week next
../../.venv/bin/python coach.py race --race my_marathon
../../.venv/bin/python coach.py note --pain 0
```

- A route syncs Garmin and runs only the tools it needs. **Do not run more tools when the answer is already there.**
- Add or change a route in `coach_rules.json` → `routes`, not with a new script.
- Special jobs without a route (run directly, see `--help`): `race_pace_planner`, `weather_adjuster`, `nutrition_calculator`, `taper_monitor`, `race_predictor`, `hrv_trend`, `sleep_correlator`, `volume_history`, `garmin_workout_pusher`, `run_post_race.sh`

There is one decision path: `coach_gate` (how sore, how much distance is left this week) → `readiness` (strictest rule
wins) → `session_prescriber` (writes the workout). Never build a second decision engine.

## Data files

- `GarminRawData/athlete.json`, `races.json`, `training_plan.json`: see the table above. Gitignored; templates are `*.example.json`
- `GarminRawData/running_activities_all.json`: every synced run
- `GarminRawData/cross_training_all.json`: elliptical, bike and swim, counted in the load numbers
- `GarminRawData/QualitySessionLog/sessions_master.json`: the one session log, read with `session_logger.load_quality_log()`
- `~/.config/garmin-coach/health_cache/` (2 h) and `lap_cache/` (7 days)
- `~/.config/garmin-coach/.env`: Garmin login. Never inside the project

## 📦 Versions and changelog: on every push of a fix or feature

1. Add the change to [`CHANGELOG.md`](CHANGELOG.md) under `[Unreleased]` or a new version ([Keep a Changelog](https://keepachangelog.com/)): `Fixed` / `Added` / `Changed` / `Docs` / `Prevention`
2. At the end of a block of work, set the version there and in the badges of `README.md` and `README.th.md`
3. Tag every version: `git tag v1.x && git push origin v1.x`
4. The commit message explains **why**, not only what

Never skip this, even in a hurry.
