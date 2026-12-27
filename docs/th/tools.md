# รายการ tools

ไม่ต้องจำชื่อพวกนี้ agent เลือก tool จากสิ่งที่พูดให้เอง หน้านี้สำหรับคนที่อยากรู้และนักพัฒนา

## 4 คำที่ควรรู้ก่อน

Tool ด้านล่างมีศัพท์เทคนิคเยอะ — 4 คำนี้เข้าใจไว้ก่อนจะช่วยให้อ่านง่ายขึ้นมาก:

| คำ | ความหมายแบบง่าย |
|---|---|
| **VDOT** | ตัวเลขเดียวที่บอก "ฟิตแค่ไหน" — ยิ่งสูงยิ่งวิ่งเร็ว/ไกลได้มากขึ้น ยืนยันได้จากผลแข่งจริงหรือ Time Trial เท่านั้น (ไม่ใช่เดาจากความรู้สึก) |
| **Training Zones (E/M/T/I/R)** | ความหนักในการวิ่ง 5 ระดับ จาก Easy (ชิลๆ คุยได้) ไปถึง Repetition (เร็วสุด) — คำนวณจาก VDOT ของคุณเอง |
| **CTL / ATL / TSB** | "ฟิตเนส" (สะสมนานๆ) / "ความเหนื่อยล่าสุด" / "ความสด" — ใช้เช็คว่าตอนนี้ควรซ้อมหนักหรือพัก |
| **Body Battery** | ศัพท์ของ Garmin เอง — พลังงานร่างกายที่เหลือในแต่ละวัน (0-100) คล้ายเปอร์เซ็นต์แบตมือถือ |

ไม่ต้องท่องจำ — agent จะอธิบายตัวเลขพวกนี้ให้ทุกครั้งที่ตอบ แค่รู้คร่าวๆ ว่ามันคืออะไรก็พอ

## Daily Coaching

**`daily_brief.py`** — Morning dashboard ก่อนวิ่ง

| พูดว่า | ได้ |
|---|---|
| "สรุปเช้านี้ให้หน่อย" | Body Battery, HRV, sleep score, วันนี้ควรวิ่งอะไร, เหลือกี่วันถึงแข่ง |
| "สรุปเช้านี้ ไม่ต่อ internet" | เหมือนกันแต่ใช้ข้อมูล cache (ไม่ดึง Garmin live) |
| "สรุปเช้านี้ ขาซ้ายปวดนิดหน่อย" | ปรับ prescription ลดความหนักตาม pain level |

---

**`session_prescriber.py`** — แผนวิ่งรายสัปดาห์

| พูดว่า | ได้ |
|---|---|
| "วันนี้ควรวิ่งอะไร?" | แผน 7 วัน: ประเภท session (E/T/I/R/Long), ระยะ, pace target, HR ceiling |
| "วาง week นี้ให้หน่อย BB ผม 70" | แผนโดยใช้ Body Battery 70 เป็น readiness input |
| "BB ผมแค่ 35 ปวดขาเล็กน้อย วันนี้วิ่งได้ไหม?" | ลด intensity อัตโนมัติ → Easy แทน Quality |

---

**`post_session_analyzer.py`** — วิเคราะห์วิ่งเสร็จแล้ว

| พูดว่า | ได้ |
|---|---|
| "วิเคราะห์วิ่งเมื่อกี้หน่อย" | zone breakdown, cardiac decoupling %, JD verdict (session ผ่านหรือเปล่า) |
| "วิเคราะห์ activity 12345678901" | วิเคราะห์ activity ตาม ID ที่ระบุ |
| "วิเคราะห์แล้วบันทึกลง log ด้วย" | วิเคราะห์ + save ลง sessions_master.json |

---

**`weekly_load_report.py`** — รายงาน load สัปดาห์

| พูดว่า | ได้ |
|---|---|
| "สัปดาห์นี้วิ่งไปเท่าไหร่แล้ว?" | total km, zone distribution, Easy/Quality ratio, เทียบ target |
| "ดู 4 สัปดาห์ย้อนหลัง" | trend 4 สัปดาห์: volume, intensity, consistency |

---

**`coach.py`** — ทางเข้าเดียว: หนึ่งคำถาม = หนึ่งเส้นทาง

| พูดว่า | ได้ |
|---|---|
| "daily brief" / "post run analyze" / "ตารางซ้อม" | sync ครั้งเดียว แล้วรันเฉพาะ tool ที่จำเป็น (รันเปล่าๆ เพื่อดูเมนู) |

---

## Training Load & Planning

**`training_load.py`** — PMC (ATL/CTL/TSB)

| พูดว่า | ได้ |
|---|---|
| "ฟิตเนสตอนนี้เป็นยังไง?" | ATL (fatigue), CTL (fitness), TSB (form) 42 วันล่าสุด + กราฟ |
| "CTL ต้องถึงเท่าไหร่ก่อนแข่ง?" | target CTL path ถึง A-race พร้อม weekly km guide |
| "เหนื่อยสะสมมากไหม?" | ACWR ratio + overreaching risk |

---

**`training_planner.py`** — แผน season เต็ม

| พูดว่า | ได้ |
|---|---|
| "วางแผนทั้ง season ให้หน่อย" | phase ทุกสัปดาห์จนถึงแข่ง: Base/Quality/Race-Specific/Taper + km target |
| "แผน 8 สัปดาห์สุดท้ายก่อนแข่ง" | race-specific block: long run schedule, quality types, weekly volume |

---

**`weekly_load_report.py` / `training_load.py`** — รวม sessions ในวันเดียว (ทุก tool รวมหลาย session ต่อวันอยู่แล้วผ่าน activity_loader — daily_aggregator ลบใน v1.7)

| พูดว่า | ได้ |
|---|---|
| "วันนี้วิ่ง 2 รอบ รวมกันเท่าไหร่?" | daily + weekly total จาก multi-session, ไม่นับซ้ำ |

---

**`season_summary.py`** — ภาพรวม season

| พูดว่า | ได้ |
|---|---|
| "ตอนนี้อยู่ phase อะไร พร้อมแข่งไหม?" | phase ปัจจุบัน, CTL vs target, quality sessions ล่าสุด, readiness summary |

---

## VDOT & Performance

**`race_predictor.py`** — ประเมิน VDOT จาก training (training estimate + breakthrough sessions — รวม vdot_estimator เข้ามาแล้วตั้งแต่ v1.7)

| พูดว่า | ได้ |
|---|---|
| "VDOT ผมตอนนี้เท่าไหร่?" | training estimate ตัวเดียว (HR-vs-T-zone) + รายการ breakthrough session + disclaimer ว่าต้องยืนยันจากแข่งจริง |
| "พัฒนาขึ้นไหม 3 เดือนที่ผ่านมา?" | VDOT trend + session HR drift ตลอด 3 เดือน |

---

**`race_predictor.py`** — พยากรณ์เวลาแข่ง

| พูดว่า | ได้ |
|---|---|
| "ถ้าแข่ง HM วันนี้ได้กี่โมง?" | predicted HM + FM time จาก training fitness + gap ถึง goal |
| "ต้องการ VDOT เท่าไหร่ถึง Sub 4 FM?" | VDOT required + กี่ point ต้องพัฒนาอีก |

---

**`post_race_updater.py`** — อัป VDOT หลังแข่ง

| พูดว่า | ได้ |
|---|---|
| "เพิ่ง HM มา 1:52:30 อัป VDOT ให้หน่อย" | คำนวณ VDOT ใหม่ → อัป athlete.json → recalculate zones/paces ทุก tool |
| "FM 3:58 อากาศร้อน 27°C ควร adjust ไหม?" | heat-adjusted VDOT + คำแนะนำว่าควร apply หรือรอ TT ยืนยัน |

---

**`energy_efficiency_scorer.py`** — ประสิทธิภาพ gel/electrolyte

| พูดว่า | ได้ |
|---|---|
| "gel ที่กินอยู่มันได้ผลไหม?" | efficiency score จาก HR response หลัง intake ใน 6 sessions ล่าสุด |

---

## Race Preparation

**`race_pace_planner.py`** — pace strategy รายกม.

| พูดว่า | ได้ |
|---|---|
| "วาง pace plan แข่ง FM ให้หน่อย" | pace target ทุก 5km, HR ceiling แต่ละช่วง, negative split strategy |
| "ถ้าจะ Sub 4 FM ควรวิ่ง pace อะไร?" | breakdown pace/km + HR zone ตาม VDOT ปัจจุบัน |

---

**`weather_adjuster.py`** — ปรับ pace ตามอากาศ

| พูดว่า | ได้ |
|---|---|
| "แข่งวันนี้อากาศ 27°C ความชื้น 80% ควรลด pace เท่าไหร่?" | heat-adjusted pace + HR ceiling + เวลาที่คาดว่าจะช้ากว่า goal กี่นาที |
| "ดึงพยากรณ์อากาศวันแข่ง Bangsaen เลย" | ดึง weather forecast วันแข่ง → คำนวณ adjustment อัตโนมัติ |

---

**`taper_monitor.py`** — monitor taper ก่อนแข่ง

| พูดว่า | ได้ |
|---|---|
| "Taper ผมไปถึงไหนแล้ว?" | mileage reduction %, BB trend, freshness score, readiness verdict |
| "BB ผม 65 สัปดาห์ก่อนแข่ง ดีพอไหม?" | เทียบ target taper metrics + คำแนะนำ |

---

**`nutrition_calculator.py`** — plan nutrition แข่ง

| พูดว่า | ได้ |
|---|---|
| "nutrition plan แข่ง FM อากาศ 27°C ให้หน่อย" | ตารางกินตามกฎของคุณเอง (`race_day_nutrition.in_race_schedule` ใน athlete.json เช่น Prevo ทุก 4 km เจลทุก 6 km ทีละ 1) + Na รวม/% ACSM + คาร์บ g/hr — ไม่มีกฎ → แบ่งตามจุดน้ำ (`--mode stations`) |
| "ชั่งก่อน-หลังวิ่ง: 71.6→70.1kg ดื่ม 500ml/h คำนวณ sweat rate ให้หน่อย" | sweat rate L/hr + calibrated Na replacement สำหรับ race plan |

---

**`race_pace_planner.py --elevation course.csv`** — pace strategy สนามเนิน (CSV: distance_km, elevation_m)

| พูดว่า | ได้ |
|---|---|
| "แข่ง FM สนามมีเนิน elevation 900m วาง pace ให้หน่อย" | grade-adjusted pace ทุก segment ตาม elevation profile |

---

## Health & Recovery

**`hrv_trend.py`** — HRV trend + overtraining warning

| พูดว่า | ได้ |
|---|---|
| "HRV ผม 2 เดือนที่ผ่านมาเป็นยังไง?" | HRV baseline, weekly trend, deviation จาก personal norm |
| "เสี่ยง overtraining ไหม?" | overtraining score + รายการ warning signs ถ้ามี |

---

**`sleep_correlator.py`** — sleep → performance correlation

| พูดว่า | ได้ |
|---|---|
| "นอนน้อยมีผลกับการวิ่งไหม?" | correlation: sleep score vs HR drift ใน session วันถัดไป |
| "insight เรื่องนอนให้หน่อย" | สรุป pattern: นอนต่ำกว่า X ชม. → HR สูงขึ้นกี่ bpm ใน quality session |

---

**`injury_risk_detector.py`** — ประเมินความเสี่ยง injury

| พูดว่า | ได้ |
|---|---|
| "เสี่ยง injury ไหมตอนนี้?" | ACWR ratio (ATL/CTL), risk level (LOW/MODERATE/HIGH), สาเหตุถ้าเสี่ยง |
| "load 3 สัปดาห์ที่ผ่านมา spike ไหม?" | EWMA ATL trend + spike detection |

---

**`heat_acclimation.py`** — heat training load

| พูดว่า | ได้ |
|---|---|
| "ร่างกายชินกับอากาศร้อนแล้วหรือยัง?" | heat-adjusted TRIMP, acclimation score, กี่สัปดาห์ถึงจะชิน |
| "plan เตรียมตัวสำหรับแข่งเมืองร้อน" | แผนปรับตัว: อากาศที่ซ้อม → อากาศวันแข่ง |

---

## Form & Testing

**`form_tracker.py`** — cadence/form trend

| พูดว่า | ได้ |
|---|---|
| "cadence ผมพัฒนาไหม 3 เดือนที่ผ่านมา?" | cadence trend, vertical ratio, HR correlation ที่ pace เดิม |

---

**`lt2_analyzer.py`** — LTHR field test analyzer

| พูดว่า | ได้ |
|---|---|
| "วิ่ง TT 30 นาทีเสร็จแล้ว วิเคราะห์ LTHR ให้หน่อย" | avg HR ช่วง 10 นาทีสุดท้าย = LTHR estimate, confidence level |

---

## Session Logging

**`session_logger.py`** — บันทึก session log

| พูดว่า | ได้ |
|---|---|
| "บันทึก session วันนี้ลง log" | interactive: ถามประเภท session, pace, HR, note → save ลง sessions_master.json |
| "import easy runs ทั้งหมด 3 เดือนที่ผ่านมา" | batch import easy sessions โดยไม่ต้องกรอกทีละอัน |

---

**`skill_sync.py`** — sync coach skill file

| พูดว่า | ได้ |
|---|---|
| "อัป coach skill ให้ตรงกับ session log ล่าสุด" | skill_sync.py → อัปตาราง quality ส่วนตัวใน `GarminRawData/session_table.md` (gitignored) |

---

## Infrastructure (agent ใช้เบื้องหลัง ไม่ต้องเรียกตรงๆ)

| Tool | หน้าที่ |
|---|---|
| `garmin_client.py` | Garmin Connect client + health cache (2h TTL) |
| `activity_loader.py` | โหลด activity จาก file history + live overlay |
| `race_registry.py` | อ่าน races.json → single source สำหรับทุก tool |
| `coach_rules.json` + `coach_gate.py` | เกณฑ์ตัดสินใจทั้งหมด + สถานะเจ็บ/โหลดของสัปดาห์ (ที่เดียว) |
| `race_scoreboard.py` | เป้าแข่ง, checkpoint, แผนเทียบจริง |
| `run_notes.py` | คะแนนเจ็บ / ความเร็วลู่ / เจล ต่อวัน (gitignored) |
| `vdot_math.py` | Jack Daniels VDOT formulas — ทุก tool import จากนี้ |
| `treadmill_pace_model.py` | HR→pace interpolation สำหรับ treadmill |
| `climate.py` | อากาศปกติของเมืองที่ซ้อม ในชั่วโมงที่วิ่ง และสูตรความร้อน |
| `units.py` | แสดงไมล์, mph, °F, lb เมื่อ `units` เป็น `imperial` |
| `garmin_workout_pusher.py` | push workout plan ขึ้น Garmin Connect device |

[Read in English](../tools.md)
