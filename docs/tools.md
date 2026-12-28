# Tool reference

You never need these names: your agent picks the tool from what you say. This page is for the curious and for developers.

## Four terms first

The tool list below uses a lot of technical terms — knowing these 4 first makes everything much easier to follow:

| Term | Plain-language meaning |
|---|---|
| **VDOT** | A single number for "how fit are you" — higher means you can run faster/farther. Only confirmed from an actual race result or Time Trial (never guessed from how you feel) |
| **Training Zones (E/M/T/I/R)** | 5 levels of running intensity, from Easy (conversational pace) to Repetition (fastest) — calculated from your VDOT |
| **CTL / ATL / TSB** | "Long-term fitness" / "recent fatigue" / "freshness" — used to decide whether today should be a hard day or a rest day |
| **Body Battery** | A Garmin-specific term — your remaining daily energy reserve (0-100), similar to a phone's battery percentage |

No need to memorize these — the agent explains them every time it uses them. Just knowing roughly what they mean is enough.

## Daily Coaching

**`daily_brief.py`** — Morning dashboard before your run

| Say | You get |
|---|---|
| "Give me my morning summary" | Body Battery, HRV, sleep score, today's recommended session, days to race |
| "Does my watch match the plan?" | The brief lists the days left this week where the workout on your watch differs from the plan (nothing is changed) |
| "Morning summary, no internet" | Same but uses cached data (no live Garmin fetch) |
| "Morning summary, left leg a bit sore" | Adjusted prescription based on pain level |

---

**`session_prescriber.py`** — Weekly training plan

| Say | You get |
|---|---|
| "What should I run today?" | 7-day plan: session type (E/T/I/R/Long), distance, pace target, HR ceiling |
| "Plan this week, my BB is 70" | Plan using Body Battery 70 as readiness input |
| "BB only 35, slight leg pain, can I run?" | Auto-reduce intensity → Easy instead of Quality |

---

**`post_session_analyzer.py`** — Post-run analysis

| Say | You get |
|---|---|
| "Analyze my run just now" | Zone breakdown, cardiac decoupling %, JD verdict (session pass/fail) |
| "Analyze activity 12345678901" | Analysis for specified activity ID |
| "Analyze and save to log" | Analysis + save to sessions_master.json |

---

**`weekly_load_report.py`** — Weekly load report

| Say | You get |
|---|---|
| "How many km have I run this week?" | Total km, zone distribution, Easy/Quality ratio, vs target |
| "Show last 4 weeks" | 4-week trend: volume, intensity, consistency |

---

**`coach.py`** — One way in: one question = one route

| Say | You get |
|---|---|
| "daily brief" / "post run analyze" / "this week's plan" | One sync, then only the tools that question needs (run without arguments for the menu) |

---

## Training Load & Planning

**`training_load.py`** — PMC (ATL/CTL/TSB)

| Say | You get |
|---|---|
| "How's my fitness right now?" | ATL (fatigue), CTL (fitness), TSB (form) for last 42 days + chart |
| "What CTL do I need before race day?" | Target CTL path to A-race with weekly km guidance |
| "Am I accumulating too much fatigue?" | ACWR ratio + overreaching risk |

---

**`training_planner.py`** — Full season plan

| Say | You get |
|---|---|
| "Plan my whole season" | Phase-by-phase breakdown to race day: Base/Quality/Race-Specific/Taper + km targets |
| "Is any week too hard?" | Weeks above the ACWR cap, and weeks that you made too hard yourself, are marked. The rest is adjusted for you |
| "Put a 5K time trial in the week of 9 February" | Your agent adds it under `quality_weeks` in `training_plan.json`: test pace from VDOT, no second hard day |
| "Plan my last 8 weeks before the race" | Race-specific block: long run schedule, quality types, weekly volume |

---

**`weekly_load_report.py` / `training_load.py`** — Merge multiple sessions in one day (all tools already sum multi-session days via activity_loader)

| Say | You get |
|---|---|
| "I ran twice today, what's my total?" | Daily + weekly total from multi-session, no double counting |

---

**`season_summary.py`** — Season overview

| Say | You get |
|---|---|
| "What phase am I in, am I ready to race?" | Current phase, CTL vs target, recent quality sessions, readiness summary |

---

## VDOT & Performance

**`race_predictor.py`** — Estimate VDOT from training (one training estimate + breakthrough sessions)

| Say | You get |
|---|---|
| "What's my VDOT right now?" | A single training estimate (HR vs T-zone) + breakthrough sessions + disclaimer that race confirmation is needed |
| "Have I improved over the last 3 months?" | VDOT trend + session HR drift over 3 months |

---

**`race_predictor.py`** — Predict race time

| Say | You get |
|---|---|
| "If I raced a HM today, what would I run?" | Predicted HM + FM finish time from your confirmed VDOT (same number as `coach.py race`) + gap to goal |
| "What VDOT do I need for Sub-4 FM?" | VDOT required + how many points still needed |

---

**`post_race_updater.py`** — Update VDOT after a race

| Say | You get |
|---|---|
| "Just ran HM in 1:52:30, update my VDOT" | Calculates new VDOT → updates athlete.json → recalculates zones/paces for all tools |
| "FM 3:58 in 27°C heat, should I adjust?" | Heat-adjusted VDOT + recommendation on whether to apply or wait for TT confirmation |

---

**`energy_efficiency_scorer.py`** — Gel/electrolyte efficiency

| Say | You get |
|---|---|
| "Are my gels actually working?" | Efficiency score from HR response after intake in last 6 sessions |

---

## Race Preparation

**`race_pace_planner.py`** — Per-km pace strategy

| Say | You get |
|---|---|
| "Give me a FM race pace plan" | Pace target every 5km, HR ceiling per segment, negative split strategy |
| "What pace do I need to run Sub-4 FM?" | Per-km breakdown + HR zone based on current VDOT |

---

**`weather_adjuster.py`** — Adjust pace for race day weather

| Say | You get |
|---|---|
| "Race day is 27°C 80% humidity, how much should I slow down?" | Heat-adjusted pace + HR ceiling + estimated time penalty vs goal |
| "Pull the weather forecast for race day" | Fetches forecast → calculates adjustment automatically |

---

**`taper_monitor.py`** — Monitor pre-race taper

| Say | You get |
|---|---|
| "How is my taper going?" | Mileage reduction %, BB trend, freshness score, readiness verdict |
| "My BB is 65 one week out, is that enough?" | Compare against target taper metrics + recommendations |

---

**`nutrition_calculator.py`** — Race nutrition plan

| Say | You get |
|---|---|
| "Plan my FM race nutrition for 27°C" | Dosing table from your own rule (`race_day_nutrition.in_race_schedule` in athlete.json, e.g. 1 cap every 4 km, 1 gel every 6 km) + total Na / % ACSM + carbs g/hr — no rule → split across water stations (`--mode stations`) |
| "Pre-run 72kg post-run 70.5kg, drank 500ml — calculate my sweat rate" | Sweat rate L/hr + calibrated Na replacement for race plan |

---

**`race_pace_planner.py --elevation course.csv`** — Hilly course pace strategy (CSV: distance_km, elevation_m)

| Say | You get |
|---|---|
| "Race has 900m elevation gain, build a pace plan" | Grade-adjusted pace per segment based on elevation profile |

---

## Health & Recovery

**`hrv_trend.py`** — HRV trend + overtraining warning

| Say | You get |
|---|---|
| "How has my HRV been the last 2 months?" | HRV baseline, weekly trend, deviation from personal norm |
| "Am I at risk of overtraining?" | Overtraining score + list of warning signs if present |

---

**`sleep_correlator.py`** — Sleep → performance correlation

| Say | You get |
|---|---|
| "Does poor sleep affect my running?" | Correlation: sleep score vs HR drift in next-day sessions |
| "Give me a sleep insight" | Summary pattern: sleeping under X hours → HR elevated by Y bpm in quality sessions |

---

**`injury_risk_detector.py`** — Injury risk assessment

| Say | You get |
|---|---|
| "Am I at risk of injury right now?" | ACWR ratio (ATL/CTL), risk level (LOW/MODERATE/HIGH), cause if elevated |
| "Did my load spike in the last 3 weeks?" | EWMA ATL trend + spike detection |

---

**`heat_acclimation.py`** — Heat training load

| Say | You get |
|---|---|
| "Has my body adapted to the heat yet?" | Heat-adjusted TRIMP, acclimation score, weeks until fully adapted |
| "Plan my heat prep for a hot-weather race" | Transition plan: current conditions → race day conditions |

---

## Form & Testing

**`form_tracker.py`** — Cadence/form trend

| Say | You get |
|---|---|
| "Has my cadence improved over the last 3 months?" | Cadence trend, vertical ratio, HR correlation at same pace |

---

**`lt2_analyzer.py`** — LTHR field test analyzer

| Say | You get |
|---|---|
| "Just finished a 30-min TT, analyze my LTHR" | Avg HR in final 10 minutes = LTHR estimate + confidence level |

---

## Session Logging

**`session_logger.py`** — Session log

| Say | You get |
|---|---|
| "Log today's session" | Interactive: asks session type, pace, HR, notes → saves to sessions_master.json |
| "Import all easy runs from the last 3 months" | Batch import easy sessions without manual entry |

---

**`skill_sync.py`** — Sync coach skill file

| Say | You get |
|---|---|
| "Update the coach skill to reflect my latest sessions" | skill_sync.py → updates your personal quality table in `GarminRawData/session_table.md` (gitignored) |

---

## Infrastructure (used by the agent in the background)

| Tool | Role |
|---|---|
| `garmin_client.py` | Garmin Connect client + health cache (2h TTL) |
| `activity_loader.py` | Load activities from file history + live overlay |
| `race_registry.py` | Read races.json → single source of truth for all tools |
| `coach_rules.json` + `coach_gate.py` | Every decision threshold + this week's pain/load state (one place) |
| `user_files.py` | Reads the settings files; stops at a typing mistake and names the line |
| `fitness_check.py` | Notices when VDOT is too high for what you run now (never changes it) |
| `race_scoreboard.py` | Race goals, checkpoints, plan vs actual |
| `run_notes.py` | Daily pain score / belt speed / gels (gitignored) |
| `vdot_math.py` | Jack Daniels VDOT formulas — imported by every tool |
| `treadmill_pace_model.py` | HR→pace interpolation for treadmill sessions |
| `climate.py` | Typical weather of your home city at your running hour, and the heat model |
| `units.py` | Prints miles, mph, °F and lb when `units` is `imperial` |
| `garmin_workout_pusher.py` | Push workout plan to Garmin Connect device |

[อ่านภาษาไทย](th/tools.md)
