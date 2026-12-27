# Architecture

One idea explains most of this repository: **code decides, the agent explains.**
[ภาษาไทย](docs/th/architecture.md)

## 1. Overview

```mermaid
flowchart TD
    Q["Runner asks a question"] --> A["AI agent picks one route"]
    A --> C["coach.py syncs Garmin once"]
    C --> T["Tools apply the rules"]
    D[("Garmin data")] --> T
    S[("Profile, races, plan, rules, notes")] --> T
    T --> R["Numbers and one decision"]
    R --> E["AI agent explains it"]
```

## 2. One decision path

Every tool that says what to run today uses this path, so two tools cannot give opposite advice.

```mermaid
flowchart TD
    N["run_notes<br/>pain score"] --> G["coach_gate<br/>pain today, km left this week"]
    V["volume_history<br/>weekly km, ACWR"] --> G
    G --> R["readiness<br/>strictest rule wins"]
    H["Body Battery, HRV, resting HR,<br/>taper, race recovery"] --> R
    R --> P["session_prescriber<br/>writes the workout"]
    W["training_planner<br/>planned week, Daniels limits"] --> P
    P --> O["Daily brief and week plan"]
```

`REST > MODIFY > CAUTION > GO`: every rule votes and the strictest one wins. Today's body data affects today only.
Later days use the plan, pain, taper and race recovery.

ACWR is this week's load divided by the recent weekly average. High values mean a load spike.

## 3. Routes in `coach.py`

| Route | When | Tools it runs |
|---|---|---|
| `brief` | Before a run | `daily_brief` |
| `post` | After any run | `post_session_analyzer` classifies the run once, then adds `energy_efficiency_scorer` (long) or `race_predictor` + `skill_sync` (quality) |
| `week` | Week plan | `session_prescriber` |
| `load` | Distance and ACWR | `weekly_load_report`, `volume_history` |
| `form` | Running form | `form_tracker` |
| `risk` | Injury risk | `injury_risk_detector` |
| `race` | Is the race goal realistic? | `race_scoreboard` |
| `season` | Whole season | `training_planner` |
| `note` | Save pain, treadmill speed, gels | `run_notes` |

Routes are data: `coach_rules.json` → `routes`.

## 4. Where each value lives

| File in `GarminRawData/` | Holds | On GitHub |
|---|---|---|
| `athlete.json` | VDOT, heart rates, nutrition, shoes, training days, home city, language, units | No (`.example` is) |
| `races.json` | Race dates, goals, checkpoints | No (`.example` is) |
| `training_plan.json` | Phases, weekly km, workouts | No (`.example` is) |
| `coach_rules.json` | Decision thresholds and routes | Yes |
| `run_notes.json` | Daily pain, treadmill speed, gels | No |
| `running_activities_all.json`, `cross_training_all.json`, `wellness/` | Data synced from Garmin | No |
| `QualitySessionLog/sessions_master.json` | Analysis of every session | No |
| `SessionCache/` | Second-by-second detail, can be downloaded again | No |

Paces and heart-rate zones are stored nowhere. `skills/garmin_coach_mcp/config.py` calculates them from `athlete.json`.

## 5. What each file in `GarminRawData/tools/` does

| Role | Files |
|---|---|
| **Entry** | `coach.py` · `run_morning.sh` · `run_post_run.sh` · `run_post_race.sh` |
| **Decide** | `coach_rules.py` · `coach_gate.py` · `readiness.py` · `session_prescriber.py` |
| **Plan** | `training_planner.py` · `jd_rules.py` · `taper_monitor.py` · `garmin_workout_pusher.py` |
| **After a run** | `post_session_analyzer.py` · `form_analysis.py` · `session_logger.py` · `skill_sync.py` · `energy_efficiency_scorer.py` · `lt2_analyzer.py` |
| **Trends** | `daily_brief.py` · `training_load.py` · `volume_history.py` · `weekly_load_report.py` · `form_tracker.py` · `injury_risk_detector.py` · `hrv_trend.py` · `sleep_correlator.py` · `heat_acclimation.py` · `season_summary.py` |
| **Race** | `race_scoreboard.py` · `race_predictor.py` · `race_pace_planner.py` · `weather_adjuster.py` · `nutrition_calculator.py` · `post_race_updater.py` |
| **Data** | `garmin_client.py` · `user_files.py` · `activity_loader.py` · `race_registry.py` · `run_notes.py` |
| **Formulas** | `vdot_math.py` · `fitness_check.py` · `treadmill_pace_model.py` · `climate.py` |
| **Helpers** | `i18n.py` (English/Thai output) · `units.py` (miles and °F) · `get_python.sh` · `check_before_push.sh` |

**Outside `tools/`:** `fetch_incremental.py` and `fetch_wellness.py` are the sync steps that `coach.py` calls.
`fetch_partner_wellness.py` reads a second account and keeps it separate. `scripts/demo.py` runs the coach on made-up
data, `scripts/doctor.py` checks a setup, `scripts/set_home.py` stores the weather of your city and `scripts/make_plan.py`
builds the season plan. `tests/simulate_runners.py` checks one morning of 100 made-up runners;
`tests/simulate_season.py` lets eight people use the coach every day until after their race, and `tests/simulate_mess.py` breaks one thing at a time (odd recordings, Garmin down, typing mistakes).

## 6. Where to make a change

| You want to | Change |
|---|---|
| Update VDOT, a race goal or the plan | The data files in section 4, no code |
| Adjust a limit, such as the ACWR cap | `coach_rules.json` |
| Answer a new kind of question | Add a route in `coach_rules.json` |
| Add a readiness rule | Add a vote in `readiness.py`. **Never add a second decision engine** |
| Add or change a message | Write it in both languages with `tr()` from `i18n.py` |
| Add a tool | First check that no tool answers it already, then list the new one in section 5 |
| Fix a wrong answer | Write a failing test first, then fix it |

## 7. Why it is built this way

- **One agent, not many.** There is one user and the steps are fixed, so a simple design is enough and easier to check.
- **Rules in code, not in a prompt.** A model can forget or reinterpret a prompt. It cannot skip a rule in code.
- **Metric inside, your units outside.** Files, formulas and decisions use km and °C. `units.py` converts text once, as it is printed.
- **Unknown is not guessed.** Without a home city there is no heat advice, rather than another city's weather.
- **Memory in files, not in chat.** A new chat or a different model gives the same decision.
- **Personal data stays local.** `check_before_push.sh` checks before a push and reruns the tests on example data, as CI does.
- **Documentation is tested.** The suite fails when sections 3 and 5 no longer match the code.

See also: [how plans are built](GarminRawData/TRAINING_PLAN_METHODOLOGY.md) · [rules for AI agents](CLAUDE.md) · [changelog](CHANGELOG.md)
