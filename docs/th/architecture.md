# Architecture — PROJECT 179

โค้ชวิ่งที่อ่านข้อมูล Garmin แล้วตอบตามหลัก Jack Daniels
**หลักเดียวที่ต้องจำ: โค้ดคิดและตัดสินใจ, AI อธิบาย** (*code decides, the agent explains*)

## 1. ภาพรวม

```mermaid
flowchart TD
    Q["คุณถาม"] --> A["AI agent เลือกเส้นทาง"]
    A --> C["coach.py ดึง Garmin ครั้งเดียว"]
    C --> T["Tools ใช้กฎคำนวณ"]
    D[("ข้อมูล Garmin")] --> T
    S[("โปรไฟล์ งานแข่ง แผน กฎ บันทึก")] --> T
    T --> R["ตัวเลขและคำตัดสินเดียว"]
    R --> E["AI agent อธิบาย"]
```

## 2. การตัดสินใจมีเส้นเดียว

ทุก tool ที่บอกว่า "วันนี้ควรวิ่งอะไร" ใช้เส้นนี้ จึงขัดกันเองไม่ได้

```mermaid
flowchart TD
    N["run_notes<br/>pain score"] --> GATE["coach_gate<br/>pain today, km left this week"]
    V["volume_history<br/>weekly km, ACWR"] --> GATE
    P["training_planner<br/>planned week, JD limits"] --> SP
    GATE --> R["readiness<br/>strictest rule wins"]
    H["Body Battery, HRV, resting HR<br/>taper, race recovery"] --> R
    R --> SP["session_prescriber<br/>writes the workout"]
    SP --> O["brief / week plan"]
```

`REST > MODIFY > CAUTION > GO` — กฎทุกข้อโหวต แล้วข้อที่เข้มที่สุดชนะ
ข้อมูลร่างกายของวันนี้มีผลกับวันนี้เท่านั้น วันอื่นในสัปดาห์ใช้แค่แผน, อาการเจ็บ, taper และการฟื้นหลังแข่ง

## 3. เส้นทางของ `coach.py`

| Route | ใช้เมื่อ | Tool ที่รัน |
|---|---|---|
| `brief` | ก่อนวิ่ง | `daily_brief` |
| `post` | หลังวิ่งทุกแบบ | `post_session_analyzer` จำแนกประเภทครั้งเดียว แล้วเพิ่ม `energy_efficiency_scorer` (long) หรือ `race_predictor` + `skill_sync` (quality) |
| `week` | ตารางสัปดาห์ | `session_prescriber` |
| `load` | ระยะรวม + ACWR | `weekly_load_report`, `volume_history` |
| `form` | ฟอร์มการวิ่ง | `form_tracker` |
| `risk` | ความเสี่ยงเจ็บ | `injury_risk_detector` |
| `race` | เป้าแข่งยังไปได้ไหม | `race_scoreboard` |
| `season` | แผนทั้งฤดู | `training_planner` |
| `note` | บันทึกคะแนนเจ็บ / ลู่ / เจล | `run_notes` |

เส้นทางเก็บเป็นข้อมูลใน `coach_rules.json` → `routes` ไม่ได้เขียนอยู่ในโค้ด

## 4. ค่าแต่ละอย่างอยู่ที่ไหน

| ไฟล์ใน `GarminRawData/` | เก็บอะไร | อยู่บน GitHub |
|---|---|---|
| `athlete.json` | VDOT, LTHR, HR, โภชนาการ, รองเท้า, วันซ้อม | ไม่ (มี `.example`) |
| `races.json` | วันแข่ง, เป้า, checkpoints | ไม่ (มี `.example`) |
| `training_plan.json` | phases, km ต่อสัปดาห์, workout | ไม่ (มี `.example`) |
| `coach_rules.json` | เกณฑ์ตัดสินใจ + เส้นทาง | ใช่ |
| `run_notes.json` | คะแนนเจ็บ, ความเร็วลู่, เจล รายวัน | ไม่ |
| `running_activities_all.json`, `cross_training_all.json`, `wellness/` | ข้อมูลที่ sync จาก Garmin | ไม่ |
| `QualitySessionLog/sessions_master.json` | บันทึกผลวิเคราะห์ทุก session | ไม่ |
| `SessionCache/` | รายละเอียดวินาทีต่อวินาที (โหลดใหม่ได้) | ไม่ |

Pace และ HR zone ไม่ได้เก็บไว้ที่ไหน `skills/garmin_coach_mcp/config.py` คำนวณจาก `athlete.json` ทุกครั้ง

## 5. หน้าที่ของแต่ละไฟล์ใน `GarminRawData/tools/`

| ชั้น | ไฟล์ |
|---|---|
| **ทางเข้า** | `coach.py` · `run_morning.sh` · `run_post_run.sh` · `run_post_race.sh` |
| **ตัดสินใจ** | `coach_rules.py` · `coach_gate.py` · `readiness.py` · `session_prescriber.py` |
| **แผน** | `training_planner.py` · `jd_rules.py` · `taper_monitor.py` · `garmin_workout_pusher.py` |
| **หลังวิ่ง** | `post_session_analyzer.py` · `form_analysis.py` · `session_logger.py` · `skill_sync.py` · `energy_efficiency_scorer.py` · `lt2_analyzer.py` |
| **แนวโน้ม** | `daily_brief.py` · `training_load.py` · `volume_history.py` · `weekly_load_report.py` · `form_tracker.py` · `injury_risk_detector.py` · `hrv_trend.py` · `sleep_correlator.py` · `heat_acclimation.py` · `season_summary.py` |
| **แข่ง** | `race_scoreboard.py` · `race_predictor.py` · `race_pace_planner.py` · `weather_adjuster.py` · `nutrition_calculator.py` · `post_race_updater.py` |
| **ข้อมูล** | `garmin_client.py` · `user_files.py` · `activity_loader.py` · `race_registry.py` · `run_notes.py` |
| **สูตรกลาง** | `vdot_math.py` · `fitness_check.py` · `treadmill_pace_model.py` · `climate.py` |
| **ตัวช่วย** | `i18n.py` (ผลลัพธ์อังกฤษ/ไทย) · `units.py` (ไมล์ และ °F) · `get_python.sh` · `check_before_push.sh` |

**นอก `tools/`:** `scripts/demo.py` ลองเล่นด้วยข้อมูลสมมติ, `scripts/doctor.py` ตรวจการติดตั้ง, `scripts/set_home.py` เก็บอากาศของเมืองที่ซ้อม, `scripts/make_plan.py` สร้างแผนทั้งฤดู, `tests/simulate_runners.py` ทดสอบกับนักวิ่งสมมติ 100 คน, `tests/simulate_season.py` ให้ 8 คนใช้โค้ชทุกวันจนหลังแข่ง, `tests/simulate_mess.py` ลองทำพังทีละอย่าง (ข้อมูลเพี้ยน, Garmin ล่ม, กรอกไฟล์ผิด), `fetch_incremental.py` และ `fetch_wellness.py` คือตัว sync ที่ `coach.py` เรียก, `fetch_partner_wellness.py` ดึงบัญชีที่สองแบบแยกขาดจากกัน

## 6. อยากแก้ตรงไหน

| อยากทำ | แก้ที่ |
|---|---|
| อัป VDOT, เป้าแข่ง, แผนซ้อม | ไฟล์ข้อมูลในข้อ 4 ไม่ต้องแก้โค้ด |
| ปรับเกณฑ์ เช่น เพดาน ACWR | `coach_rules.json` |
| เพิ่มคำถามแบบใหม่ | เพิ่ม route ใน `coach_rules.json` |
| เพิ่มกฎความพร้อม | เพิ่มโหวตใน `readiness.py` **ห้ามสร้างตัวตัดสินใจตัวที่สอง** |
| เพิ่ม tool | ดูก่อนว่ามีตัวที่ตอบคำถามนี้แล้วไหม ถ้าไม่มีให้เพิ่ม แล้วใส่ชื่อในข้อ 5 |
| AI ตอบผิด | เขียนเทสต์ที่ fail ก่อน แล้วค่อยแก้ |

## 7. ทำไมออกแบบแบบนี้

- **Agent ตัวเดียว ไม่แยกหลายตัว:** ผู้ใช้คนเดียว งานเป็นลำดับชัดเจน แบบง่ายเพียงพอและตรวจสอบง่ายกว่า
- **กฎอยู่ในโค้ด ไม่ใช่ใน prompt:** AI ลืมหรือตีความ prompt ได้ แต่ข้ามกฎในโค้ดไม่ได้
- **ข้างในเป็นเมตริก ข้างนอกเป็นหน่วยของผู้ใช้:** ไฟล์ สูตร และการตัดสินใจใช้ กม. กับ °C เสมอ `units.py` แปลงครั้งเดียวตอนแสดงผล
- **ไม่รู้ก็ไม่เดา:** ยังไม่ตั้งเมือง ก็ไม่มีคำแนะนำเรื่องความร้อน แทนที่จะใช้อากาศเมืองอื่น
- **ความจำอยู่ในไฟล์ ไม่ใช่ในแชต:** เปลี่ยนแชตหรือเปลี่ยน AI แล้วคำตอบไม่เปลี่ยน
- **ข้อมูลส่วนตัวไม่ขึ้น GitHub:** `check_before_push.sh` ตรวจก่อน push และรันเทสต์ซ้ำด้วยข้อมูลตัวอย่างแบบเดียวกับ CI

วิธีสร้างแผนอยู่ใน [TRAINING_PLAN_METHODOLOGY.md](../../GarminRawData/TRAINING_PLAN_METHODOLOGY.md) · กฎสำหรับ AI อยู่ใน [CLAUDE.md](../../CLAUDE.md) · ประวัติการแก้อยู่ใน [CHANGELOG.md](../../CHANGELOG.md)

[Read in English](../../ARCHITECTURE.md)
