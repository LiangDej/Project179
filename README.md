# Project 179

**A running coach for your AI agent. It reads your Garmin data and follows Jack Daniels' Running Formula.**

[![CI](https://github.com/LiangDej/Project179/actions/workflows/ci.yml/badge.svg)](https://github.com/LiangDej/Project179/actions/workflows/ci.yml)
![Version](https://img.shields.io/badge/version-2.5.1-blue)
![Python](https://img.shields.io/badge/python-3.12%2B-blue)
[![License](https://img.shields.io/badge/license-MIT-green)](LICENSE)

**English** · [ภาษาไทย](README.th.md)

![Same runner, same plan, two mornings: a 10 km long run after a good night, rest after a bad one](docs/img/two-mornings.svg)

Ask *"What should I run today?"* and get an answer from your own sleep, heart rate, training load and race plan.
The numbers and the decision come from tested code. The AI's job is to explain them.

## Try it now

No Garmin account needed. Requires Python 3.12+.

```bash
git clone https://github.com/LiangDej/Project179.git
cd Project179
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python scripts/demo.py
```

You get a morning brief for a made-up runner (shortened):

```text
🔋 Body Battery : 85 (morning peak)  🟢
💓 HRV last night: 56 ms  (normal range 44–60)  🟢  ← decides today
😴 Sleep Score  : 84/100  🟢
📈 TSB (Form)   : +1.0  🟢 Neutral — balanced, train as normal
📊 Done so far  : 23.0 km  (68% of target)
⚕️ INJURY RISK  : ✅ LOW

🎯 Long Run | 10km E 5:51–6:59/km (HR < 154)
   ✂️ Long 18→10 km (JD ≤30% of 34 km/week)
```

Now give the same runner a bad night, and watch the long run turn into rest:

```bash
.venv/bin/python scripts/demo.py --bad-night
```

Also try `demo.py week`, `load`, `race` and `season`.

> Prefer miles and °F? Set `"units": "imperial"` in `athlete.json`. Output can also be in Thai with `"language": "th"`.
> For the demo, use `P179_UNITS=imperial` or `P179_LANG=th`.

## Use it with your own data

1. **Connect Garmin and set up your profile:** follow [docs/setup.md](docs/setup.md), about 15 minutes. Your agent asks the questions and writes the files.
2. **Talk to your agent:**

| Say | You get |
|---|---|
| "What should I run today?" | Body status, today's workout, and why |
| "Analyze my run" | Zones, pace, form, and whether it did its job |
| "Plan next week" | Seven days sized to your load |
| "Am I on track for my race?" | Predicted time, checkpoints, plan vs actual |
| "Am I at risk of injury?" | Load spikes, pain and form changes |
| "My knee is 2/10 today" | Saved, and used in every later decision |

Built and used with Claude Code. Other agents that can run commands on your computer, such as Cursor, GitHub Copilot, Codex
and Gemini CLI, read the same instructions from [AGENTS.md](AGENTS.md).

## How it works

```mermaid
flowchart TD
    Q["You ask a question"] --> A["AI agent picks one route"]
    A --> C["coach.py syncs Garmin once"]
    C --> T["Tools apply the rules"]
    D[("Garmin data")] --> T
    S[("Your profile, races, plan")] --> T
    T --> R["Numbers and one decision"]
    R --> E["AI agent explains it"]
```

- **One decision path.** Pain, weekly load, recovery and taper all vote. The strictest rule wins.
- **Settings are data.** Your fitness, races and plan live in JSON files. Paces and zones are calculated from them.
- **Tested on runners who are not me.** Every change runs against 100 made-up runners, from 3 runs a week to 100 km, 5K to
  marathon, sick, injured or with missing data. None may get two hard days in a row or a hard day while sore.
  Eight more use the coach every day for two months: they skip runs, overdo it, catch the flu and go on holiday.
  Another test breaks one thing at a time: no heart rate, a run recorded twice, Garmin down, a typing mistake in the settings.
- **Rules are in one file:** [`coach_rules.json`](GarminRawData/coach_rules.json).

More: [ARCHITECTURE.md](ARCHITECTURE.md) · [Tool reference](docs/tools.md) · [How plans are built](GarminRawData/TRAINING_PLAN_METHODOLOGY.md)

## Privacy

Your Garmin login stays in `~/.config/garmin-coach/`, and your health and training data stay in files that git ignores.
There is no server and no tracking. Your AI agent does see the tool output, so its provider's privacy terms apply.
See [SECURITY.md](SECURITY.md).

## Contributing

Bug reports and pull requests are welcome: [CONTRIBUTING.md](CONTRIBUTING.md). Changes are listed in [CHANGELOG.md](CHANGELOG.md).

## Good to know

- **Works anywhere, in your weather.** Heat advice uses your own city (`scripts/set_home.py "London, GB"`). Weeks start on Monday.
- **Not medical advice.** Stop and see a professional if something hurts or feels wrong. Use your own heart-rate values, never the example ones.
- Not affiliated with Garmin or Jack Daniels. Garmin access uses the unofficial [`garminconnect`](https://github.com/cyberjunky/python-garminconnect) library and can break when Garmin changes its service.

[MIT License](LICENSE)
