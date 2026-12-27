# PROJECT 179 — Cowork & Claude Code Instructions

> **Note for human contributors:** the section below is written for *AI coding
> assistants* (Claude Code, Cowork, etc.) reading this file during a live
> coaching session — it tells the assistant to ask before touching tool code,
> so a chat request like "fix my pace" can't accidentally rewrite `daily_brief.py`.
> It is **not** a rule against human pull requests. If you're a person wanting
> to fix a bug or add a tool, go ahead and open a PR normally — this file just
> keeps an AI assistant from doing it unsupervised mid-conversation.

## ⚠️ FILE PROTECTION — READ BEFORE ANY ACTION (applies to AI assistants)

**ALL Python files in `GarminRawData/tools/` are PROTECTED**, plus the MCP server/config. These are **managed by the system architect** and must **NEVER be modified, overwritten, or recreated** during coaching sessions — including any *new* tool added to the directory in the future.

```
GarminRawData/tools/**/*.py     ← EVERY tool in this directory (current + future)
skills/garmin_coach_mcp/config.py
skills/garmin_coach_mcp/db_helper.py
```

This covers every `*.py` there, current and future (no list to maintain).

## 📌 SINGLE SOURCES OF TRUTH — แก้ค่าที่ data file (ไม่ใช่ protected Python)

| ค่าที่เปลี่ยนได้ | แก้ที่ (data, NOT protected) | tools อ่านผ่าน |
|---|---|---|
| **VDOT, LTHR, RHR, MHR, weight, HR-zone %, nutrition products + protocol, form baselines, LT2 treadmill anchors, sweat Na, strength routine** | `GarminRawData/athlete.json` | `config.py` (derives zones; **paces derived from VDOT** via `vdot_math.jd_paces`) |
| **Race targets (date/dist/goal tiers/stations/course lat-lon/expected weather)** | `GarminRawData/races.json` | `race_registry.py` |
| **Season plan: phases (dates, weekly_km, long_rule) + workout SPECS per phase** | `GarminRawData/training_plan.json` | `config.py` → `training_planner.week_plan` (JD-capped by `jd_rules`) |
| **เกณฑ์ตัดสินใจ (ACWR, pain, readiness, strides, form, heat) + เส้นทางคำสั่ง** | `GarminRawData/coach_rules.json` (tracked, ไม่มีข้อมูลส่วนตัว) | `coach_rules.py` → `coach_gate` → `readiness` → `session_prescriber` |
| **คะแนนเจ็บ / ความเร็วลู่ / เจล รายวัน** | `GarminRawData/run_notes.json` (gitignored; เขียนผ่าน `coach.py note`) | `coach_gate.pain_now`, analyzer, scorer |
| **ภาษาผลลัพธ์ของ tools (`en`/`th`)** | `GarminRawData/athlete.json` → `language` | `i18n.py` (`tr(en, th)` ทุกข้อความต้องมีคู่) |
| **Where to train (treadmill/outdoor), injury watch-list** | `GarminRawData/athlete.json` → `training_venue`, `injury_watch` | `session_prescriber` (🏠/🌳 label), injury tools |

No literal HR/pace/race/product/date values in tool code — `test_suite.py` has an AST scan that fails if one comes back.

หลัง TT/แข่งใหม่ → แก้ `athlete.json` ที่เดียว (หรือรัน `post_race_updater.py`) → ทุก tool ตามทันที ไม่ต้อง review โค้ด.
`python3 race_registry.py --set-active <key>` สลับ A-race.

**If asked to run, test, or analyze output from any of these tools → run them via bash, do NOT edit the source.**

**If you believe one of the protected files above (any tool, `config.py`, or `db_helper.py`) needs updating → STOP and tell the user what change you'd like to make, then wait for explicit approval.**

**⚠️ This approval requirement applies ONLY to the protected files listed above. It does NOT apply to `athlete.json`, `races.json`, or any other data file — those are meant to be edited freely, with no confirmation needed.** This matters most during first-time setup: when a user runs the onboarding flow (copying `athlete.example.json`/`races.example.json` to `athlete.json`/`races.json` and filling in their values), just write the files directly — do not ask for permission first, and do not treat this as "modifying a protected file." That's the entire point of the single-source-of-truth design: `athlete.json`/`races.json` are plain data, not code, and editing them is the *normal, expected, everyday* way this project is configured.

---

## Project Overview

ระบบต่อกันยังไง / ไฟล์ไหนทำอะไร → [ARCHITECTURE.md](ARCHITECTURE.md)

PROJECT 179 — Garmin-connected Jack Daniels running coach agent.

- **Athlete**: configured in `GarminRawData/athlete.json` (VDOT, LTHR, HR zones, paces, nutrition)
- **A-race**: configured in `GarminRawData/races.json` (see `races.example.json` for template)
- **Stack**: Python tools + FastMCP server + Garmin Connect API
- **Skill file**: `skills/garmin-coach-analyzer.md`
- **Config**: `config.py` derives paces/HR-zones from `athlete.json` and loads the season plan from `training_plan.json`. Edit the data files, not config.py.

## ✅ Test Suite — รันหลังแก้ tool/config/data ทุกครั้ง

```bash
.venv/bin/python3.13 GarminRawData/tests/test_suite.py   # 350 checks, exit 0 = ผ่าน
(cd GarminRawData/tools && ../../.venv/bin/python3.13 -m unittest tests.test_tools)   # 81 unit tests
```
ข้อสอบใหม่มาจากความผิดพลาดจริงเสมอ (eval): เจอคำตอบผิด → เขียนเคสที่ fail ก่อน แล้วค่อยแก้. CI ใช้ข้อมูลตัวอย่างจาก `tests/make_fixtures.py`.
4 ชั้น: **PLAUSIBILITY** (output ต้องสมเหตุสมผลทางสรีรวิทยา ไม่ใช่แค่สูตรตรงกัน) + **UNIT** (สูตรแต่ละ tool) + **CONSISTENCY** (single-source invariants — รวม STATIC source-scan ที่จับ stale literal ทุก branch เช่น HR<155/170–176/VDOT38) + **FUNCTIONAL** (รัน flow จริง เทียบ output กับ config). จับ regression class: race-pace≠vdot_math, nutrition>80%, _classify_speed, ACWR, Fuji leak, Easy-ceiling≠config. แก้ค่าใน athlete.json/races.json แล้วรัน suite ต้องเขียวก่อนถือว่าเสร็จ.

## ทางเข้าเดียว: `coach.py` — หนึ่งคำถาม = หนึ่งเส้นทาง

> ⚠️ **ใช้ `.venv/bin/python3.13` เสมอ — ห้าม system `python3`** (ไม่มี Garmin library → PMC/TSB เพี้ยน).
> ถ้าขึ้น "ดึง Garmin ไม่ได้" หรือ `[cache]` ทั้งที่ควร live = อย่าเชื่อตัวเลข รันใหม่ด้วย venv.

```bash
cd GarminRawData/tools
../../.venv/bin/python3.13 coach.py                              # เมนู + ประโยคที่ user มักพูด
../../.venv/bin/python3.13 coach.py brief                        # ก่อนวิ่ง
../../.venv/bin/python3.13 coach.py post --belt 8.0 --knee 1     # หลังวิ่งทุกแบบ (--id ID, --gels N)
../../.venv/bin/python3.13 coach.py week --week next
../../.venv/bin/python3.13 coach.py race --race berlin42
../../.venv/bin/python3.13 coach.py note --knee 0
```

- เส้นทาง sync Garmin ให้เอง แล้วรันเฉพาะ tool ที่ต้องใช้ — **อย่ารัน tool อื่นเพิ่มถ้าคำตอบมีอยู่แล้ว**
- เพิ่ม/เปลี่ยนเส้นทาง = แก้ `coach_rules.json → routes` ไม่ใช่เขียนสคริปต์ใหม่
- งานเฉพาะทางที่ไม่มีเส้นทาง (รันตรงได้, ดู `--help`): `race_pace_planner`, `weather_adjuster`, `nutrition_calculator`, `taper_monitor`, `race_predictor`, `hrv_trend`, `sleep_correlator`, `volume_history`, `garmin_workout_pusher`, `run_post_race.sh`

ลำดับการตัดสินใจมีชุดเดียว: `coach_gate` (เจ็บแค่ไหน / สัปดาห์นี้เหลือกี่ km) → `readiness` (กฎเข้มสุดชนะ) → `session_prescriber` (เขียน workout). ห้ามสร้าง decision engine ตัวที่สอง.

## Data Files

- `GarminRawData/athlete.json` — ⭐ SINGLE SOURCE: VDOT/LTHR/RHR/MHR/weight/HR-zone%/nutrition/form baselines (config.py reads this; paces are derived from VDOT)
- `GarminRawData/races.json` — ⭐ SINGLE SOURCE: race targets (race_registry.py reads this)
- `GarminRawData/training_plan.json` — ⭐ SINGLE SOURCE: season phases + workout specs (gitignored; template `training_plan.example.json`)
- `GarminRawData/cross_training_all.json` — cardio cross-training cache (elliptical/bike/swim) for PMC/ACWR (gitignored)
- `GarminRawData/running_activities_all.json` — synced activity history (all runs)
- `GarminRawData/QualitySessionLog/sessions.json` — **retired v1.7.1** (merged into sessions_master; tools read `session_logger.load_quality_log()`)
- `GarminRawData/QualitySessionLog/sessions_master.json` — ⭐ SINGLE session log: lap-level record + `analysis` block (grade/pace/form) per session; read via `session_logger.load_quality_log()`
- `~/.config/garmin-coach/health_cache/` — daily health cache (2h TTL)
- `~/.config/garmin-coach/lap_cache/` — lap data cache (7d TTL)
- `~/.config/garmin-coach/.env` — Garmin credentials (never in Google Drive)

## Coach Skill

Invoke via the `garmin-jd-coach` skill in Cowork. The skill uses Garmin MCP tools (server ฝั่ง Cowork plugin; local มีแค่ `skills/garmin_coach_mcp/config.py` + `db_helper.py`) to fetch live Garmin data, then runs analytics tools for context.

## 📦 Version Control & Changelog — ทำทุกครั้งที่ push การแก้บั๊ก/ฟีเจอร์ไป public repo

**ทุกครั้งที่แก้บั๊กหรือเพิ่มฟีเจอร์แล้วจะ push** (ไม่ใช่แค่แก้ athlete.json/races.json ของตัวเอง):
1. เขียนสรุปการเปลี่ยนแปลงเพิ่มใน [`CHANGELOG.md`](CHANGELOG.md) หัวข้อ `[Unreleased]` หรือเวอร์ชันใหม่ (รูปแบบ [Keep a Changelog](https://keepachangelog.com/)) — แยกหมวด `Fixed` / `Added` / `Changed` / `Docs` / `Prevention`
2. เมื่อสะสมงานพอเป็นก้อน (เช่น จบ 1 รอบ UAT หรือจบ session ที่แก้หลายจุด) → bump เลขเวอร์ชันใน `README.md`/`README.th.md` badge + สรุปหัวข้อ CHANGELOG นั้นเป็นเวอร์ชันจริง (เช่น `[1.4] — วันที่`)
3. สร้าง git tag คู่กับทุกเวอร์ชัน: `git tag v1.x && git push origin v1.x`
4. commit message ต้องอธิบาย **สาเหตุ (why)** ของบั๊ก ไม่ใช่แค่บอกว่าเปลี่ยนอะไร — ใช้เพื่อ trace ย้อนหลังได้ว่าทำไมโค้ดถึงเป็นแบบนี้

**อย่าข้ามขั้นตอนนี้แม้จะรีบ push** — ผู้ใช้ระบุไว้ชัดเจนว่าต้องการ version control และ changelog ที่ชัดเจนตลอดเวลา ไม่ใช่แค่ตอนที่นึกขึ้นได้
