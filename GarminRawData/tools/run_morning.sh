#!/usr/bin/env bash
# run_morning.sh — ทุกเช้าก่อนวิ่ง (= coach.py brief)
set -euo pipefail
cd "$(dirname "$0")"
exec "$(bash ./get_python.sh)" coach.py brief "$@"
