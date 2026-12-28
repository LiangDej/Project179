# Project 179

**โค้ชวิ่งสำหรับ AI agent ของคุณ อ่านข้อมูล Garmin แล้วแนะนำตามหลัก Jack Daniels' Running Formula**

[![CI](https://github.com/LiangDej/Project179/actions/workflows/ci.yml/badge.svg)](https://github.com/LiangDej/Project179/actions/workflows/ci.yml)
![Version](https://img.shields.io/badge/version-2.5.1-blue)
![Python](https://img.shields.io/badge/python-3.12%2B-blue)
[![License](https://img.shields.io/badge/license-MIT-green)](LICENSE)

[English](README.md) · **ภาษาไทย**

ถามว่า *"วันนี้ซ้อมอะไรดี"* แล้วได้คำตอบจากการนอน หัวใจ ภาระการซ้อม และแผนแข่งของคุณเอง
ตัวเลขและการตัดสินใจมาจากโค้ดที่มีเทสต์ ส่วน AI มีหน้าที่อธิบาย

![นักวิ่งคนเดียวกัน แผนเดียวกัน คนละเช้า](docs/img/two-mornings.svg)

## ลองเล่นก่อน

ไม่ต้องมีบัญชี Garmin ใช้ Python 3.12 ขึ้นไป

```bash
git clone https://github.com/LiangDej/Project179.git
cd Project179
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
P179_LANG=th .venv/bin/python scripts/demo.py
```

จะได้สรุปเช้าของนักวิ่งสมมติ (ตัดมาบางส่วน):

```text
🔋 Body Battery : 85   💓 HRV เมื่อคืน : 56 ms (ช่วงปกติ 44–60)   ❤️ Resting HR : 46   😴 Sleep : 84/100
📈 CTL 24.7   ATL 23.7   TSB +1.0  🟢 สมดุล ซ้อมได้ตามปกติ
📊 สัปดาห์นี้ 23.0 จาก 34 km
⚕️ ความเสี่ยงเจ็บ : LOW
🎯 Long Run 10 km E 5:51–6:59/km (HR < 154)
   ✂️ ลดจาก 18 เหลือ 10 km เพราะ long run ไม่ควรเกิน 30% ของสัปดาห์
```

ลองให้นักวิ่งคนเดิมนอนแย่ด้วย `demo.py --bad-night` แล้วดู long run กลายเป็นวันพัก

ลองต่อได้ด้วย `demo.py week`, `load`, `race` และ `season`

> เลือกภาษาผลลัพธ์ได้ที่ `"language"` ใน `athlete.json` (`en` หรือ `th`)

## ใช้กับข้อมูลของตัวเอง

1. **เชื่อม Garmin และตั้งค่าโปรไฟล์:** ทำตาม [docs/th/setup.md](docs/th/setup.md) ราว 15 นาที agent จะถามทีละข้อและเขียนไฟล์ให้
2. **คุยกับ agent:**

| พูดว่า | ได้อะไร |
|---|---|
| "วันนี้ซ้อมอะไรดี" | สภาพร่างกาย workout วันนี้ และเหตุผล |
| "วิเคราะห์วิ่งเมื่อกี้หน่อย" | โซน เพซ ฟอร์ม และซ้อมได้ตามเป้าไหม |
| "ขอตารางสัปดาห์หน้า" | แผน 7 วันที่พอดีกับภาระการซ้อม |
| "เป้าแข่งยังไปได้ไหม" | เวลาที่คาด จุดเช็ค และแผนเทียบกับที่ทำจริง |
| "เสี่ยงเจ็บไหม" | ระยะที่เพิ่มเร็วไป อาการเจ็บ และฟอร์มที่เปลี่ยน |
| "วันนี้เข่า 2/10" | บันทึกไว้ใช้ตัดสินใจทุกครั้งหลังจากนี้ |

พัฒนาและใช้จริงกับ Claude Code ส่วน agent อื่นที่รันคำสั่งบนเครื่องได้ เช่น Cursor, GitHub Copilot, Codex, Gemini CLI อ่านคำสั่งชุดเดียวกันจาก [AGENTS.md](AGENTS.md)

## ทำงานยังไง

```mermaid
flowchart TD
    Q["คุณถาม"] --> A["AI agent เลือกเส้นทาง"]
    A --> C["coach.py ดึง Garmin ครั้งเดียว"]
    C --> T["Tools ใช้กฎคำนวณ"]
    D[("ข้อมูล Garmin")] --> T
    S[("โปรไฟล์ งานแข่ง แผน")] --> T
    T --> R["ตัวเลขและคำตัดสินเดียว"]
    R --> E["AI agent อธิบาย"]
```

- **เส้นทางตัดสินใจเดียว:** อาการเจ็บ ระยะสะสม การฟื้นตัว และ taper โหวตพร้อมกัน กฎที่เข้มที่สุดชนะ
- **ค่าของคุณเป็นข้อมูล ไม่ใช่โค้ด:** ความฟิต งานแข่ง และแผนอยู่ในไฟล์ JSON เพซกับโซนคำนวณจากไฟล์เหล่านี้
- **กฎอยู่ไฟล์เดียว:** [`coach_rules.json`](GarminRawData/coach_rules.json)

อ่านต่อ: [สถาปัตยกรรม](docs/th/architecture.md) · [รายการ tools](docs/th/tools.md) · [วิธีสร้างแผน (อังกฤษ)](GarminRawData/TRAINING_PLAN_METHODOLOGY.md)

## ความเป็นส่วนตัว

รหัส Garmin อยู่ใน `~/.config/garmin-coach/` ส่วนข้อมูลสุขภาพและการซ้อมอยู่ในไฟล์ที่ git ไม่เก็บ ไม่มี server และไม่มีการติดตาม
แต่ AI agent จะเห็นผลลัพธ์ของ tools จึงเป็นไปตามเงื่อนไขของผู้ให้บริการ AI ที่ใช้ ดู [SECURITY.md](SECURITY.md)

## ร่วมพัฒนา

แจ้งบั๊กหรือส่ง pull request ได้: [CONTRIBUTING.md](CONTRIBUTING.md) ประวัติการแก้อยู่ใน [CHANGELOG.md](CHANGELOG.md)

## ควรรู้

- **ใช้ได้ทุกเมือง** คำแนะนำเรื่องความร้อนใช้อากาศเมืองที่คุณซ้อม ตั้งครั้งเดียวด้วย `scripts/set_home.py "Bangkok, TH"`
- **ไม่ใช่คำแนะนำทางการแพทย์** ถ้าเจ็บหรือรู้สึกผิดปกติให้หยุดและพบผู้เชี่ยวชาญ ใช้ค่าหัวใจของตัวเองเสมอ ห้ามใช้ค่าตัวอย่าง
- ไม่เกี่ยวข้องกับ Garmin หรือ Jack Daniels การเชื่อมต่อใช้ library [`garminconnect`](https://github.com/cyberjunky/python-garminconnect) ซึ่งไม่ใช่ของทางการ อาจใช้ไม่ได้ถ้า Garmin เปลี่ยนระบบ

[MIT License](LICENSE)
