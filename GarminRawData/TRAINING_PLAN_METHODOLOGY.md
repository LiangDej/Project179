# Training Plan Methodology

How the planner builds a periodized plan from a race date, an agreed season plan and the
athlete's own training history — no hardcoded numbers, no placeholder athlete required.
(Updated for v1.8.2.)

**Two layers.** The *agreed season plan* (`training_plan.json`: phases, weekly km, workout
specs) is the source of truth for the live plan. The *history-based dynamic volume* (sections
2–3) is the fallback when a date is not covered by the plan file, and what sizes a new plan
before it is written down. Both are bounded by the same Jack Daniels limits (section 5) and
the same readiness rules (section 6).

This describes the **approach**. For an actual athlete's live plan (VDOT, race targets,
current CTL, etc.), see `athlete.json` / `races.json` (gitignored, personal) — never commit
real numbers to this file.

---

## 1. Inputs (single sources of truth)

| Input | Source | Notes |
|---|---|---|
| VDOT, LTHR, RHR, max HR, weight, HR-zone %, nutrition, form baselines | `athlete.json` | VDOT race/TT-confirmed only; HR zones and **paces are derived** from these (paces via `vdot_math.jd_paces`) |
| Race date, distance, goal tiers, taper tier, course | `races.json` | multiple races supported, one "active" (`race_registry.py`) |
| Season phases (dates, weekly km, `long_rule`) + workout specs | `training_plan.json` | `config.py` loads it; `week_plan()` renders it |
| Where to train (treadmill / outdoor), injury watch-list | `athlete.json` | `training_venue`, `injury_watch` |
| Recent training load | `running_activities_all.json` + cardio cross-training cache | synced from Garmin, not hand-edited; `activity_loader` merges runs and cross-training for load (CTL/ATL/ACWR) |
| Training days/week, rest days, strength day | `athlete.json` | how many days you actually run |

Nothing about volume, phase length, or session count is hardcoded per-athlete. Every number
below is derived from these inputs at runtime. A test-suite AST scan fails the build if a
literal HR / pace / race / product / date value reappears in tool code.

---

## 2. Dynamic volume targets (fallback / sizing)

Used when `training_plan.json` has no phase for a date. With a plan file, weekly volume is
`weekly_km: [first, last]` of the phase, interpolated linearly across it (every 4th week of
a non-taper, non-recovery phase = deload).

### 2.1 Current load
`_current_weekly_km()` — average of the last 4 **complete** weeks from
`running_activities_all.json`. This is "where the athlete actually is," not an assumption.

### 2.2 Historical peak
`_historical_peak_km()` — the single highest completed week in the last 52 weeks. This is
the athlete's own proof of capacity: a runner who has hit 60km/week before gets a different
peak target than one whose best week ever was 35km.

### 2.3 Target peak
```
baseline  = max(historical_peak, current_weekly, floor)
peak_km   = round_to_5( max(baseline × 1.13, current_weekly + 5) )
```
The `1.13` stretch factor is a "realistic overreach" — enough to force adaptation without
asking for a peak the athlete has never demonstrated they can approach. It never returns a
target *lower* than current load + one progression step, so an athlete mid-buildup is never
handed a plan that looks like a step backward.

### 2.4 Phase peaks
Base / Quality / Race-Specific peaks are proportional slices of `peak_km`, not independent
numbers:

```
base_max          = peak_km × 0.886
quality_max       = peak_km × 0.929
race_specific_max = peak_km × 1.0
```

These ratios preserve a progressive-overload shape (each phase incrementally harder than the
last) regardless of what `peak_km` actually is for a given athlete.

### 2.5 Taper
Taper volume is a **percentage of peak_km**, not a fixed absolute number:

| Weeks to race | % of peak |
|---|---|
| 4 (taper wk1) | 75% |
| 3 (taper wk2) | 55% |
| 2 (taper wk3) | 35% |
| 1 (race week) | 15% |
| 0 (race day)  | 0% |

This is a generic taper curve (Mujika & Padilla-style progressive volume reduction), applied
to whatever peak the athlete actually reached — a 45km/week runner and a 70km/week runner
taper by the same *shape*, not the same absolute km.

---

## 3. Phase boundaries

With a plan file, the phase for a date comes from `training_plan.json` (name, dates, kind:
base / quality / race_specific / taper / recovery, optional `long_rule`). Only for dates the
plan does not cover, phase falls back to weeks-to-race:

```
weeks_to_race < 5   → taper
weeks_to_race < 8   → race_specific
weeks_to_race < 14  → quality
else                → base
```

Deload happens every 4th week at 80% of that week's volume, independent of phase.

---

## 4. Session distribution — driven by training days/week

Instead of a fixed 7-day template, the weekly schedule is built from three athlete.json
fields:

- `training_days_per_week` — how many days/week the athlete **runs** (strength and full-rest
  days don't count)
- `rest_days` — days with zero training (no run, no lift)
- `strength_day` — a non-running training day, if the athlete lifts

Given those, `_build_session_schedule()` assigns:

1. **Long run** → Sunday if available, else the last active day of the week
2. **Quality session(s)** → 1 or 2 days depending on the phase's `quality_max`, spaced apart
   from the long run
3. **Strides day** → the easy day immediately before the long run
4. **Remaining active days** → easy runs

A 4-day/week runner gets 1 quality day and fewer easy days; a 6-day/week runner keeps 2
quality days with easy runs filling the gaps. Nobody gets a plan assuming a training
frequency they don't have.

---

## 5. Jack Daniels limits (`jd_rules.py`) — enforced in planning AND warned after the fact

One module owns the limits every planner must respect, and renders workout specs into the
text the athlete sees with paces/HR taken from config at call time:

| Rule | Limit |
|---|---|
| E (easy) | HR ceiling 79 % of max HR (E = 65–79 % HRmax) |
| M | per session ≤ lesser of 20 % of weekly volume or 29 km |
| T | per session ≤ 10 % of weekly volume (a 20-min steady tempo is always allowed) |
| I | per session ≤ lesser of 8 % of weekly volume or 10 km |
| R | per session ≤ lesser of 5 % of weekly volume or 8 km |
| Long run | ≤ 25 % of weekly volume (30 % below ~64 km/wk, made monotonic) and ≤ 150 min |
| Marathon build / race-specific phases (`long_rule: "marathon"`) | ≤ 150 min only, no %-of-week cap |

Consequences worth knowing:
- Rep counts above a cap are reduced in the rendered workout, and the capped spec is what is
  pushed to the watch.
- 150 minutes at E pace is the binding long-run limit for marathon training. For a mid-pace
  runner that is well under the 30+ km long runs some other methods use; the plan instead
  adds **M-pace volume at the end of the long run** (≤ half the run and within the M cap).
- T/I/R are prescribed by **pace / belt speed**; HR is shown only as a ceiling (HR lags in
  short reps and wrist HR can lock onto cadence).

## 6. Readiness, taper and post-race recovery (`readiness.py`)

One engine decides whether today's prescription is kept, downgraded or replaced by rest.
Inputs: last night's HRV vs the athlete's own balanced range (not the 7-day status, which
lags), resting HR vs a rolling 28-day median baseline, Body Battery, pain status, strength-day
rules, days to race, and days since the last real race.

- **Taper tiers (A/B/C)** from `races.json`: an A-race keeps quality until a few days out,
  then easy-only, with volume cut 40 % early and 60 % in race week (Bosquet 2007; Mujika &
  Padilla). Lower tiers taper later and shorter. Intensity is kept, volume is cut.
- **Post-race recovery:** JD's rule of ~1 easy day per 3 km raced. Only races actually raced
  count — archived/inactive races and races marked `"recovery": false` (e.g. paced as
  training) do not trigger it.
- **Planning vs today:** for future days the engine uses `planning=True`, so today's
  BB/HRV/RHR only affect today, never next week's plan.
- **Load:** ACWR is EWMA 7/28 and a soft warning only; PMC includes cardio cross-training.

## 7. Where to train

`athlete.json → training_venue` labels each session 🏠 treadmill or 🌳 outdoor in the plan:
easy and E-only long runs on the treadmill (HR control), M-pace long runs and T/I quality
outdoors. On the treadmill, prescribe by belt speed, not by watch pace.

## 8. What stays fixed (deliberately, not laziness)

- **Deload factor (80%)** and **stretch factor (1.13)** are sports-science constants, not
  athlete data — they don't belong in `athlete.json` any more than "10% rule" would.
- **JD limits** (section 5) and **taper profiles / readiness thresholds** are methodology
  constants in code. What a *specific athlete* does in a phase (which T workout, how many
  km) lives in `training_plan.json`, not in code.

---

## 9. Extending this

To adapt the planner for a different sport or goal structure, the surface area is:

- `training_plan.json` — phases, weekly km, `long_rule`, workout specs (data only)
- `races.json` — race tier and taper overrides

- `PHASE_PEAK_RATIO` — change the relative shape of base/quality/race-specific
- `TAPER_PCT` — change the taper curve
- `STRETCH_FACTOR` — more or less aggressive peak-week targeting
- `_build_session_schedule()` — different day-assignment logic (e.g. 2 long runs/week for
  ultra training)

None of these require touching an athlete's actual data files.
