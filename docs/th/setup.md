# ติดตั้ง

ใช้เวลาราว 15 นาที ส่วนใหญ่คือรอโหลดประวัติการวิ่ง

**ต้องมี:** นาฬิกา Garmin กับบัญชี Garmin Connect, Python 3.12 ขึ้นไป และ AI agent ที่รันคำสั่งบนเครื่องได้
(Claude Code, Cursor, GitHub Copilot, Codex, Gemini CLI)

> ChatGPT และแอป Gemini ใช้ไม่ได้ เพราะเชื่อมต่อ Garmin จากในระบบของมันไม่ได้

## 1. ติดตั้ง

```bash
git clone https://github.com/LiangDej/Project179.git
cd Project179
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python scripts/demo.py
```

บรรทัดสุดท้ายแสดงสรุปเช้าของนักวิ่งสมมติ ถ้าขึ้นมาแปลว่าติดตั้งสำเร็จ

**Windows:** ใช้ `.venv\Scripts\python.exe` แทน `.venv/bin/python` ทุกที่ในหน้านี้ โหมดลองเล่นผ่านการทดสอบบน Windows แล้ว ส่วนสคริปต์ `.sh` ต้องใช้ WSL หรือ Git Bash

## 2. บัญชี Garmin

รหัสอยู่ในเครื่องของคุณ นอกโฟลเดอร์โปรเจกต์

```bash
mkdir -p ~/.config/garmin-coach
cp skills/garmin_coach_mcp/.env.example ~/.config/garmin-coach/.env
chmod 600 ~/.config/garmin-coach/.env
```

เปิด `~/.config/garmin-coach/.env` แล้วใส่ `GARMIN_USERNAME` (อีเมล) กับ `GARMIN_PASSWORD` พิมพ์เอง อย่าวางรหัสผ่านในแชต AI

**เปิดยืนยันตัวตนสองชั้นไว้?** login ครั้งแรกเองหนึ่งครั้ง:

```bash
cd GarminRawData/tools && ../../.venv/bin/python garmin_client.py --mfa 123456
```

## 3. ข้อมูลของคุณ

เปิดโฟลเดอร์โปรเจกต์ใน agent แล้ววางข้อความนี้ มันจะถามทีละข้อและเขียนไฟล์ให้

```
I just cloned Project 179 — Garmin JD Running Coach.
Please set me up as a new athlete. Ask me the following one by one:

1. PB ของแต่ละระยะที่มี (5K / 10K / Half Marathon / Full Marathon) — ใส่เฉพาะระยะที่เคยแข่งจริง
2. LTHR (Lactate Threshold HR) — ถ้าเคยทำ field test (เช่น Friel 30-min TT) มาก่อนบอกค่าได้เลย
   ถ้าไม่เคยทำ บอกว่า "ไม่มี" แล้วเก็บเป็น null โค้ชจะใช้ 90% ของ Max HR และบอกว่าเป็นค่าประเมิน
3. Resting HR (ตอนเช้าก่อนลุกจากเตียง) และ Max HR ที่เคยวัดได้จริง (จาก interval หนักๆ หรือ hill sprint)
   — จำเป็นมาก ถ้าใช้ default ของคนอื่นอาจสั่ง HR zone ที่เกินตัวจริงและอันตราย
4. น้ำหนักตัว (kg) และอายุ — ใช้คำนวณ nutrition และเป็น fallback ประเมิน MHR คร่าวๆถ้าไม่มีค่าจริง
5. ซ้อมกี่วัน/สัปดาห์? วันไหนพักเต็มวัน (ไม่ซ้อมอะไรเลย)? มีวันเวท/strength ไหม วันไหน? อยากวิ่งยาววันไหน?
6. มีอาการบาดเจ็บหรือจุดที่ต้องระวังตอนนี้ไหม? (ถ้าไม่มี บอกว่า "none" — ห้ามคัดลอกจุดเจ็บจากตัวอย่างใดๆ มาใส่)
7. เป้าหมายแข่งหลัก (A-race): ระยะ, ชื่องาน, วันที่, เวลาเป้าหมาย
8. มี B-race (tune-up) ไหม? ถ้ามี: ระยะ, วันที่
9. วิ่ง treadmill หรือ outdoor เป็นหลัก?
10. ระหว่างซ้อม/แข่งกินเกลือแร่หรือเจลไหม? ถ้ามี บอกยี่ห้อ + Na/carb ต่อหน่วยจากฉลาก (ถ้าไม่รู้ตัวเลขให้เช็คฉลากมาก่อน)
    ถ้าไม่กินอะไรเลย บอกว่า "ไม่มี" ชัดเจน — ห้ามปล่อย placeholder text จากไฟล์ตัวอย่างค้างไว้

11. ซ้อมที่เมืองไหน ช่วงกี่โมง? ใช้หน่วยกิโลเมตรหรือไมล์?

จาก PB ที่ได้ ให้ประเมิน VDOT เบื้องต้น แล้วบอกว่า VDOT นี้สมเหตุสมผลกับ PB ทุกระยะไหม
(เช่น 5K บอก VDOT 44 แต่ FM บอก VDOT 38 → ไม่ consistent → ควรเชื่อระยะไหน)
จากนั้นแนะนำ TT แรกที่ควรวิ่ง (ระยะ + เป้า) เพื่อยืนยัน VDOT ก่อน lock training zones

เมื่อได้ข้อมูลครบ ให้ copy athlete.example.json → athlete.json, races.example.json → races.json (ไม่ต้องเขียน training_plan.json มีสคริปต์สร้างให้ในขั้นถัดไป)
แล้ว **overwrite ทุก field ที่เกี่ยวข้องด้วยคำตอบจริงของฉัน — ไม่เหลือ default/placeholder จากไฟล์ตัวอย่างค้างไว้แม้แต่ field เดียว**
(รวมถึง pain_status, training_days_per_week, rest_days, strength_day,
quality_nutrition/race_day_nutrition/long_run_nutrition — เขียนคำตอบจริงหรือ "none"/"not used" ทับให้หมด)
ตั้ง "language" ใน athlete.json เป็น "th" หรือ "en" ตามภาษาที่ผมพิมพ์
ตั้ง "units" เป็น "metric" หรือ "imperial" แต่เก็บทุกค่าในไฟล์เป็นเมตริกเสมอ
จากนั้นรัน scripts/set_home.py "City, XX" --hour H ตามเมืองของผม แล้วรัน test suite ยืนยัน
```

คำตอบจะอยู่ใน `athlete.json` และ `races.json` ซึ่ง git ไม่เก็บทั้งสองไฟล์

## 4. ประวัติการวิ่งและแผนซ้อม

```bash
.venv/bin/python GarminRawData/fetch_incremental.py --lookback-days 90
```

ค่าความฟิตเป็นค่าเฉลี่ย 42 วัน ถ้าประวัติน้อยกว่านี้ สรุปช่วงแรกจะเตือนว่ายังเชื่อไม่ได้

```bash
.venv/bin/python scripts/make_plan.py
```

จะแสดงแผนทั้งฤดูที่คำนวณจากงานแข่งและระยะที่วิ่งจริง ถ้าโอเคให้รันอีกครั้งพร้อม `--write`
ยังไม่มีข้อมูลให้ sync? เติม `--weekly-km 20km` ตามระยะที่วิ่งอยู่ตอนนี้

## 5. ตรวจสอบ

```bash
.venv/bin/python scripts/doctor.py --login
```

ขึ้นว่า **Ready** แล้วถาม agent ได้เลย: *"วันนี้ซ้อมอะไรดี"*

## แก้ปัญหา

| อาการ | วิธีแก้ |
|---|---|
| `No matching distribution found for garminconnect` | Python ต่ำกว่า 3.12 บน Mac ใช้ `brew install python@3.13` ลบ `.venv` แล้วใช้ `python3.13 -m venv .venv` |
| รหัสถูกแต่ login ไม่ได้ | Garmin มักบล็อก cloud server (AWS, Colab, Replit) ให้รันที่บ้าน |
| login ค้างหรือถามรหัส | เปิดยืนยันสองชั้นไว้ ดูข้อ 2 |
| `429 Too Many Requests` | Garmin จำกัดจำนวนครั้ง รอหนึ่งชั่วโมง ยิ่ง login ซ้ำยิ่งนาน |
| ขึ้นว่าข้อมูลน้อยเกินไป | ทำข้อ 4 |
| อยากได้พยากรณ์อากาศสด | ใส่ `OPENWEATHER_API_KEY` (ฟรี) ใน `.env` เดียวกัน ถ้าไม่ใส่จะใช้ `expected_temp_c` ของงานแข่ง หรือค่าเฉลี่ยรายเดือนของเมืองที่ซ้อม |
| ใช้ Claude Cowork (Linux sandbox) | รัน `bash setup_cowork_venv.sh` หนึ่งครั้ง |

[Read in English](../setup.md)
