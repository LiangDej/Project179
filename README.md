# Project 179 — Garmin JD Running Coach Agent

An AI running coach that connects to your Garmin data and coaches you using Jack Daniels' Running Formula. Talk to any AI agent — it reads your data, runs the analytics tools, and coaches you with real numbers.

![CI](https://github.com/LiangDej/Project179/actions/workflows/ci.yml/badge.svg)
![Version](https://img.shields.io/badge/version-2.0-blue)
![License](https://img.shields.io/badge/license-MIT-green)

---

## Compatible AI Agents

| Agent | Live Garmin data? | วิธีเชื่อม |
|---|---|---|
| **Custom agent (recommended)** | ✅ ครบ | clone repo, รัน tools ผ่าน bash โดยตรง (ไม่ต้องตั้ง `PYTHONPATH` เอง — tools resolve path ให้อัตโนมัติแล้ว) — self-contained ที่สุด ไม่ต้องพึ่งอะไรนอก repo นี้ |
| **Claude Code / Cowork** | ✅ ครบ | เปิด project folder — agent รัน tools ผ่าน bash เหมือน custom agent ได้ทันที (ไม่ต้องมี MCP server) |
| **Gemini ผ่าน Google Colab** | ✅ ครบ | Colab มี internet + pip install ได้จริง — `!git clone`, ตั้ง credentials, ดึง Garmin สดได้เหมือน custom agent |
| **Cursor / GitHub Copilot** | ✅ ครบ | เปิด repo ใน IDE (รันบนเครื่องจริง มี internet ปกติ) — agent อ่าน README เป็น context |
| **ChatGPT** (Code Interpreter) | ❌ **ไม่ได้** | sandbox ของ Code Interpreter **ไม่มี internet เลย** — เรียก Garmin Connect API / OpenWeather ไม่ได้ ดังนั้น `daily_brief.py`, `post_session_analyzer.py`, `hrv_trend.py` และ feature ที่ต้องดึงข้อมูลสดใช้ไม่ได้ |
| **Gemini app เฉยๆ** (ไม่ผ่าน Colab) | ❌ **ไม่ได้** | เหตุผลเดียวกับ ChatGPT — ไม่มี code execution ที่ออก internet ได้ |

> **ChatGPT/Gemini-app ยังพอใช้แบบจำกัดได้:** upload ไฟล์ `.py` ของ tool ที่เป็น pure calculator (ไม่ง้อ live data) เช่น `nutrition_calculator.py`, `race_pace_planner.py`, `training_planner.py`, `vdot_math.py` พร้อม `athlete.json`/`races.json` แล้วพิมพ์ input เอง (เช่น `--temp 27 --humidity 82`) — คำนวณได้ปกติ แต่จะไม่มีทาง "ดึงข้อมูล Garmin จริงมาวิเคราะห์" ได้เลยบน 2 platform นี้
>
> **หมายเหตุเรื่อง MCP:** `skills/garmin_coach_mcp/` ใน repo นี้มีแค่ `config.py`/`db_helper.py` (โค้ดคำนวณ zones/paces ที่ tools ทุกตัวใช้ร่วมกัน) — **ไม่ใช่** FastMCP server ตัวเต็ม (server จริงรันแยกอยู่คนละ repo ส่วนตัว, ยังไม่ public) ถ้า agent ของคุณรองรับแค่ MCP tools โดยเฉพาะ ให้ใช้เส้นทาง "รัน tools ผ่าน bash" แทน — เป็นเส้นทางที่ทำได้ครบทุกอย่างและเป็น path หลักที่ repo นี้ทดสอบไว้

---

## Setup (ทำครั้งเดียว)

### 1 · Install (3 คำสั่ง)

```bash
git clone https://github.com/LiangDej/Project179.git
cd Project179
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
```

> ต้องการ **Python 3.10 ขึ้นไป** (แนะนำ 3.13) — ถ้าเครื่องมีหลายเวอร์ชัน ใช้ `python3.13 -m venv .venv` (หรือ 3.11/3.12) แทน `python3` เพื่อระบุเวอร์ชันชัดเจน
>
> **⚠️ Mac:** `python3` เริ่มต้นของ macOS (จาก Xcode Command Line Tools) มักเป็น **3.9** ซึ่งเก่าเกินไป (`pip install` จะ error หา `anyio==4.13.0` ไม่เจอทันที) เช็คก่อนด้วย `python3 --version` — ถ้าต่ำกว่า 3.10 ให้ติดตั้งเวอร์ชันใหม่ก่อน เช่น `brew install python@3.13` แล้วใช้ `python3.13 -m venv .venv` แทน
>
> **Windows:** venv/interpreter path ต่างจาก Mac/Linux — ใช้ `.venv\Scripts\python.exe` แทน `.venv/bin/python3` ทุกที่ที่เห็นในเอกสารนี้ (เช่น `.venv\Scripts\python.exe -m venv .venv`, `.venv\Scripts\pip install -r requirements.txt`)
>
> **⚠️ Garmin login อาจ fail บน Cloud VM/VPS** (AWS EC2, DigitalOcean, GitHub Actions runner, Replit, **รวมถึง Google Colab**) — Garmin Connect มักบล็อก IP ของ datacenter ผ่าน Cloudflare WAF (login จะ fail ทั้งที่ credential ถูก) นี่เป็นปัญหาที่พบบ่อยกับ unofficial Garmin API library ทั่วไป แต่**ยังไม่ได้ทดสอบยืนยัน 100% ว่าเกิดกับทุก provider** (รวม Colab ด้วย แม้ตารางด้านบนจะระบุว่า Colab ใช้ได้เต็มรูปแบบ — ถ้าเจอ login fail บน cloud provider ไหนก็ตาม ให้สงสัยเรื่องนี้ก่อน) ปลอดภัยสุดคือรันจาก residential IP ที่บ้าน (Mac/PC/WSL ในเครื่องจริง)

### 2 · Garmin credentials

```bash
mkdir -p ~/.config/garmin-coach
echo 'GARMIN_USERNAME=your@email.com' >> ~/.config/garmin-coach/.env
echo 'GARMIN_PASSWORD=yourpassword'   >> ~/.config/garmin-coach/.env
```

(ตัวแปรชื่อ `GARMIN_USERNAME` แม้ค่าจะเป็น email ก็ตาม — ดู [`.env.example`](.env.example))

> **ถ้าบัญชี Garmin เปิด 2FA (OTP ทางอีเมล):** login ครั้งแรกต้องกรอก OTP แบบ interactive — รันเองครั้งเดียวก่อน (ไม่ใช่ผ่าน AI agent ซึ่งรันแบบ non-interactive กรอก OTP ไม่ได้):
> ```bash
> cd GarminRawData/tools && ../../.venv/bin/python3 garmin_client.py --mfa <รหัส 6 หลักจากอีเมล>
> ```
> หลังจากนั้นระบบจะ cache session token ไว้ ไม่ต้องกรอก OTP ซ้ำอีกในการรันครั้งถัดๆ ไป (จนกว่า token จะหมดอายุ)

### 3 · ดึงประวัติย้อนหลัง (สำคัญ — ข้ามได้แต่ไม่แนะนำ)

Default ดึงย้อนหลังแค่ 7 วัน ซึ่ง**ไม่พอ**ให้ CTL/TSB (42-day EWMA) น่าเชื่อถือ — ถ้าข้ามขั้นนี้ไป daily brief แรกๆ จะเตือน "ข้อมูลน้อยเกินไป ยังเชื่อ CTL/TSB ไม่ได้" (ตั้งใจให้เตือนแบบนี้ ดีกว่าโชว์เลขมั่วๆ):

```bash
.venv/bin/python3 GarminRawData/fetch_incremental.py --lookback-days 90
```

ดึงประมาณ **90 วัน** พอให้เริ่มเชื่อถือได้ (จะยิ่งแม่นขึ้นเรื่อยๆ เมื่อซ้อมต่อไปเรื่อยๆ จนครบ ~42 วันจริง) — ใช้เวลาสักครู่ (มี rate-limit 1 วินาที/call ในตัวอยู่แล้ว ไม่ต้องกังวลเรื่อง spam บัญชี Garmin) ไม่ต้องขออนุญาตอะไรเพิ่มจาก Garmin — เป็นแค่การเรียก API เดิมซ้ำๆ ย้อนหลังตามช่วงวันที่ที่กำหนด

### 4 · Paste prompt นี้ให้ AI agent (แค่นี้พอ)

```
I just cloned Project 179 — Garmin JD Running Coach.
Please set me up as a new athlete. Ask me the following one by one:

1. PB ของแต่ละระยะที่มี (5K / 10K / Half Marathon / Full Marathon) — ใส่เฉพาะระยะที่เคยแข่งจริง
2. LTHR (Lactate Threshold HR) — ถ้าเคยทำ field test (เช่น Friel 30-min TT) มาก่อนบอกค่าได้เลย
   ถ้าไม่เคยทำ บอกว่า "ไม่มี" — ห้ามเดาหรือปล่อยเป็นค่า default จากไฟล์ตัวอย่าง
3. Resting HR (ตอนเช้าก่อนลุกจากเตียง) และ Max HR ที่เคยวัดได้จริง (จาก interval หนักๆ หรือ hill sprint)
   — จำเป็นมาก ถ้าใช้ default ของคนอื่นอาจสั่ง HR zone ที่เกินตัวจริงและอันตราย
4. น้ำหนักตัว (kg) และอายุ — ใช้คำนวณ nutrition และเป็น fallback ประเมิน MHR คร่าวๆถ้าไม่มีค่าจริง
5. ซ้อมกี่วัน/สัปดาห์? วันไหนพักเต็มวัน (ไม่ซ้อมอะไรเลย)? มีวันเวท/strength ไหม วันไหน?
6. มีอาการบาดเจ็บหรือจุดที่ต้องระวังตอนนี้ไหม? (ถ้าไม่มี บอกว่า "none" — ห้ามคัดลอกจุดเจ็บจากตัวอย่างใดๆ มาใส่)
7. เป้าหมายแข่งหลัก (A-race): ระยะ, ชื่องาน, วันที่, เวลาเป้าหมาย
8. มี B-race (tune-up) ไหม? ถ้ามี: ระยะ, วันที่
9. วิ่ง treadmill หรือ outdoor เป็นหลัก?
10. ระหว่างซ้อม/แข่งกินเกลือแร่หรือเจลไหม? ถ้ามี บอกยี่ห้อ + Na/carb ต่อหน่วยจากฉลาก (ถ้าไม่รู้ตัวเลขให้เช็คฉลากมาก่อน)
    ถ้าไม่กินอะไรเลย บอกว่า "ไม่มี" ชัดเจน — ห้ามปล่อย placeholder text จากไฟล์ตัวอย่างค้างไว้

จาก PB ที่ได้ ให้ประเมิน VDOT เบื้องต้น แล้วบอกว่า VDOT นี้สมเหตุสมผลกับ PB ทุกระยะไหม
(เช่น 5K บอก VDOT 44 แต่ FM บอก VDOT 38 → ไม่ consistent → ควรเชื่อระยะไหน)
จากนั้นแนะนำ TT แรกที่ควรวิ่ง (ระยะ + เป้า) เพื่อยืนยัน VDOT ก่อน lock training zones

เมื่อได้ข้อมูลครบ ให้ copy athlete.example.json → athlete.json, races.example.json → races.json และ training_plan.example.json → training_plan.json
แล้ว **overwrite ทุก field ที่เกี่ยวข้องด้วยคำตอบจริงของฉัน — ไม่เหลือ default/placeholder จากไฟล์ตัวอย่างค้างไว้แม้แต่ field เดียว**
(รวมถึง pain_status, training_days_per_week, rest_days, strength_day,
quality_nutrition/race_day_nutrition/long_run_nutrition — เขียนคำตอบจริงหรือ "none"/"not used" ทับให้หมด)
จากนั้นรัน test suite ยืนยัน
```

agent จะถามทีละข้อ → เขียนไฟล์ให้ครบทุก field (ไม่ทิ้งค่า default ของคนอื่นไว้เลย) → รัน test suite → แจ้งผล — **คุณไม่ต้องแตะไฟล์เลย**

---

## หลัง Setup — แค่คุยกับ agent

ไม่มี command ให้จำ ไม่มี flag ให้พิมพ์ — พูดกับ agent เป็นภาษาปกติเหมือนคุยกับโค้ชจริงๆ ได้เลย เช่น:

- "สรุปเช้านี้ให้หน่อย"
- "วิ่งเมื่อกี้เป็นไงบ้าง"
- "สัปดาห์นี้วิ่งไปเท่าไหร่แล้ว"

agent จะเลือก tool ที่เหมาะสมเอง ดึงข้อมูล Garmin ของคุณ แล้วตอบเป็นคำแนะนำพร้อมตัวเลขจริง — ดู [Tool Reference](#tool-reference) ด้านล่างสำหรับตัวอย่างประโยคเพิ่มเติม

**ยังไม่รู้จะเริ่มพูดอะไรก่อน?** ลอง 3 คำถามนี้ก่อนเลย:
1. **"สรุปเช้านี้ให้หน่อย"** → ภาพรวมร่างกาย + ควรวิ่งอะไรวันนี้
2. **"วิเคราะห์วิ่งเมื่อกี้หน่อย"** → หลังวิ่งเสร็จทุกครั้ง
3. **"สัปดาห์นี้วิ่งไปเท่าไหร่แล้ว"** → เช็คว่าซ้อมตามแผนไหม

---

> 🏗️ ระบบทำงานยังไง ไฟล์ไหนทำอะไร: [ARCHITECTURE.md](ARCHITECTURE.md)

## แนวคิดเบื้องหลัง (อ่าน 1 นาทีก่อนไปต่อ)

Tool ด้านล่างมีศัพท์เทคนิคเยอะ — 4 คำนี้เข้าใจไว้ก่อนจะช่วยให้อ่านง่ายขึ้นมาก:

| คำ | ความหมายแบบง่าย |
|---|---|
| **VDOT** | ตัวเลขเดียวที่บอก "ฟิตแค่ไหน" — ยิ่งสูงยิ่งวิ่งเร็ว/ไกลได้มากขึ้น ยืนยันได้จากผลแข่งจริงหรือ Time Trial เท่านั้น (ไม่ใช่เดาจากความรู้สึก) |
| **Training Zones (E/M/T/I/R)** | ความหนักในการวิ่ง 5 ระดับ จาก Easy (ชิลๆ คุยได้) ไปถึง Repetition (เร็วสุด) — คำนวณจาก VDOT ของคุณเอง |
| **CTL / ATL / TSB** | "ฟิตเนส" (สะสมนานๆ) / "ความเหนื่อยล่าสุด" / "ความสด" — ใช้เช็คว่าตอนนี้ควรซ้อมหนักหรือพัก |
| **Body Battery** | ศัพท์ของ Garmin เอง — พลังงานร่างกายที่เหลือในแต่ละวัน (0-100) คล้ายเปอร์เซ็นต์แบตมือถือ |

ไม่ต้องท่องจำ — agent จะอธิบายตัวเลขพวกนี้ให้ทุกครั้งที่ตอบ แค่รู้คร่าวๆ ว่ามันคืออะไรก็พอ

---

## Tool Reference

> agent ที่ clone repo นี้จะใช้ tools เหล่านี้อัตโนมัติตาม prompt ที่คุณพูด

---

### Daily Coaching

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
| "วิเคราะห์ activity 22826276241" | วิเคราะห์ activity ตาม ID ที่ระบุ |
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

### Training Load & Planning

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

### VDOT & Performance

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

### Race Preparation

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
| "nutrition plan แข่ง FM Bangsaen อากาศ 27°C ให้หน่อย" | ตารางกินตามกฎของคุณเอง (`race_day_nutrition.in_race_schedule` ใน athlete.json เช่น Prevo ทุก 4 km เจลทุก 6 km ทีละ 1) + Na รวม/% ACSM + คาร์บ g/hr — ไม่มีกฎ → แบ่งตามจุดน้ำ (`--mode stations`) |
| "ชั่งก่อน-หลังวิ่ง: 71.6→70.1kg ดื่ม 500ml/h คำนวณ sweat rate ให้หน่อย" | sweat rate L/hr + calibrated Na replacement สำหรับ race plan |

---

**`race_pace_planner.py --elevation course.csv`** — pace strategy สนามเนิน (CSV: distance_km, elevation_m)

| พูดว่า | ได้ |
|---|---|
| "แข่ง FM สนามมีเนิน elevation 900m วาง pace ให้หน่อย" | grade-adjusted pace ทุก segment ตาม elevation profile |

---

### Health & Recovery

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
| "plan เตรียมตัวสำหรับแข่งเมืองร้อน" | transition plan: Bangkok summer → race day conditions |

---

### Form & Testing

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

### Session Logging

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

### Infrastructure (agent ใช้เบื้องหลัง ไม่ต้องเรียกตรงๆ)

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
| `bangkok_climate.py` | อุณหภูมิเช้ากรุงเทพแยกตามเดือน |
| `garmin_workout_pusher.py` | push workout plan ขึ้น Garmin Connect device |

---

## For Developers

```bash
# Run after any change to tools, config.py, athlete.json, or races.json
.venv/bin/python3 GarminRawData/tests/test_suite.py
# UNIT + CONSISTENCY + FUNCTIONAL checks — exit 0 = all green
```

**Protected files** (convention for AI coding assistants during a live coaching session — see [CLAUDE.md](CLAUDE.md) — human contributors should open a PR as normal):
- `GarminRawData/tools/*.py` (every tool)
- `skills/garmin_coach_mcp/config.py` + `db_helper.py`

CI runs automatically on every push via GitHub Actions.

Two `requirements.txt` files exist: the **root one is authoritative** (full set, used by CI + setup step 1); `GarminRawData/tools/requirements.txt` is a lighter subset for the tools-only path.

---

## Methodology

- **Jack Daniels' Running Formula** — VDOT system, 5 pace zones (E/M/T/I/R)
- **Karvonen HR zones** — derived from LTHR (Friel 30-min TT)
- **ACWR via EWMA** — injury risk from ATL/CTL ratio
- **ACSM Sawka 2007** — sweat-rate calibrated Na replacement
- Paces and zones update automatically when athlete.json changes — no code edits needed

รายละเอียดสูตรคำนวณทั้งหมด (baseline, stretch factor, phase ratios, taper curve) อยู่ที่ [`GarminRawData/TRAINING_PLAN_METHODOLOGY.md`](GarminRawData/TRAINING_PLAN_METHODOLOGY.md)

---

## ⚠️ ข้อควรรู้

Project นี้เป็น **เครื่องมือช่วยวางแผนซ้อม** อิงหลักการที่มีงานวิจัยรองรับ (Jack Daniels, ACSM, EWMA) แต่**ไม่ใช่คำแนะนำทางการแพทย์**

- ถ้ามีอาการเจ็บ ปวด หรือผิดปกติระหว่างซ้อม ให้หยุดและปรึกษาแพทย์/นักกายภาพก่อนเสมอ
- ตัวเลข VDOT/HR zones ควรยืนยันจากผลแข่งหรือ Time Trial จริง ไม่ใช่ใช้ค่าประเมินไปตัดสินใจเรื่องสุขภาพ
- ผู้ใช้เป็นผู้รับผิดชอบการตัดสินใจซ้อม/แข่งขันของตัวเองทั้งหมด

---

## Changelog

ดูรายการเปลี่ยนแปลงทุกเวอร์ชันที่ [`CHANGELOG.md`](CHANGELOG.md)

## License

[MIT](LICENSE) — free to use, modify, and redistribute, with attribution.

*[Read this in English →](README_EN.md)*
