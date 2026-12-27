# Setup

About 15 minutes, most of it waiting for the history download.

**You need:** a Garmin watch with a Garmin Connect account, Python 3.12 or newer, and an AI agent that can run
commands on your computer (Claude Code, Cursor, GitHub Copilot, Codex, Gemini CLI).

> ChatGPT and the Gemini app cannot run this: they have no way to reach Garmin from their sandbox.

## 1. Install

```bash
git clone https://github.com/LiangDej/Project179.git
cd Project179
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python scripts/demo.py
```

The last line shows a morning brief for a made-up runner. If it prints, the install works.

**Windows:** use `.venv\Scripts\python.exe` wherever this page says `.venv/bin/python`. The demo is
tested on Windows; the `.sh` helper scripts need WSL or Git Bash.

## 2. Garmin login

Your login stays on your computer, outside the project folder.

```bash
mkdir -p ~/.config/garmin-coach
cp skills/garmin_coach_mcp/.env.example ~/.config/garmin-coach/.env
chmod 600 ~/.config/garmin-coach/.env
```

Open `~/.config/garmin-coach/.env` in an editor and fill in `GARMIN_USERNAME` (your email) and `GARMIN_PASSWORD`.
Type them yourself; do not paste a password into an AI chat. Account registered in mainland China? Also set `GARMIN_REGION=cn`.

**Two-factor sign-in on?** Do the first login yourself, once:

```bash
cd GarminRawData/tools && ../../.venv/bin/python garmin_client.py --mfa 123456
```

## 3. Your profile

Open the project folder in your agent and paste this. It asks you one question at a time and writes your files.

```
I just cloned Project 179 — Garmin JD Running Coach.
Please set me up as a new athlete. Ask me the following one by one:

1. Personal bests for each distance you have (5K / 10K / Half Marathon / Full Marathon) — only distances you've actually raced
2. LTHR (Lactate Threshold HR) — if you've done a field test before (e.g. a Friel 30-min TT), give the value.
   If not, say "none": store null. The coach then uses 90% of max HR and says that it is an estimate.
3. Resting HR (morning, before getting out of bed) and Max HR you've actually recorded (from a hard interval or hill sprint)
   — this matters a lot: using someone else's default could prescribe HR zones beyond what your body can safely do.
4. Body weight and age (and sex, optional) — used for nutrition and load calculations, and age as a rough MHR fallback (208 − 0.7 × age) only if you have no real MHR.
5. How many days/week do you actually run? Which day(s) are full rest (no training at all)? Do you lift — which day? Which day suits your long run?
6. Any current injury or area you need to be careful with? (Say "none" if not — do not copy any example injury text.)
7. Main goal race (A-race): distance, event name, date, goal time
8. Do you have a B-race (tune-up)? If so: distance, date
9. Do you primarily run on a treadmill or outdoors?
10. Do you use an electrolyte or gel product during training/racing? If so, name the brand + Na/carb per unit from
    the label (check the label if you don't know). If you don't use anything, say "none" clearly — do not leave the
    example file's placeholder text in place.

11. Which city do you train in, and at what time of day? Do you prefer km or miles?

From the PBs provided, estimate an initial VDOT and check whether it's consistent across all distances.
(e.g. 5K implies VDOT 44 but FM implies VDOT 38 → not consistent → which distance should we trust?)
Then recommend the first Time Trial to run (distance + target pace) to confirm VDOT before locking training zones.

Once all info is collected, copy athlete.example.json → athlete.json, races.example.json → races.json, then
**overwrite every relevant field with my real answers — leave no default/placeholder from the example file in
place, not even one field**
(do not write training_plan.json: a script builds it in the next step) (including pain_status, training_days_per_week, rest_days, strength_day, and
quality_nutrition/race_day_nutrition/long_run_nutrition — write real answers or "none"/"not used" over all of them).
Set "language" in athlete.json to "en" or "th", the language I write in.
Set "units" to "metric" or "imperial". Store every value in metric (kg, km, seconds per km): convert mine if needed.
Then run scripts/set_home.py "City, XX" --hour H for my city, and the test suite to verify.
```

Your answers go into `athlete.json` and `races.json`. Git ignores both.

## 4. Your history and your plan

```bash
.venv/bin/python GarminRawData/fetch_incremental.py --lookback-days 90
```

Fitness is a 42-day average, so with less history the first briefs will say that they are not reliable yet.

```bash
.venv/bin/python scripts/make_plan.py
```

This shows a season plan built from your race and the distance you really run. Happy with it? Run it again with `--write`.
New to Garmin and nothing to sync yet? Add `--weekly-km 20km` (or `12mi`) with what you run now.

## 5. Check

```bash
.venv/bin/python scripts/doctor.py --login
```

When it says **Ready**, ask your agent: *"What should I run today?"*

## Troubleshooting

| Problem | Fix |
|---|---|
| `No matching distribution found for garminconnect` | Python is older than 3.12. On a Mac: `brew install python@3.13`, delete `.venv`, then use `python3.13 -m venv .venv` |
| Login fails but the password is right | Garmin often blocks cloud servers (AWS, Colab, Replit). Run it at home |
| Login hangs or asks for a code | Two-factor sign-in: see step 2 |
| `429 Too Many Requests` | Garmin's rate limit. Wait an hour; repeated logins make it worse |
| "Not enough data yet" | Run step 4 |
| No live weather forecast | It needs a free `OPENWEATHER_API_KEY` in the same `.env`; without it the tools use the race's `expected_temp_c`, or your home city's monthly average |
| Wrong city or changed your running time | `.venv/bin/python scripts/set_home.py "Portland, US" --hour 18` |
| Claude Cowork (Linux sandbox) | Run `bash setup_cowork_venv.sh` once |

[อ่านภาษาไทย](th/setup.md)
