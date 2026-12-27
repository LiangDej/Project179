#!/usr/bin/env bash
# run_post_run.sh [activityId] — หลังวิ่งทุกแบบ (= coach.py post); ลู่: BELT_KMH=9.0
set -euo pipefail
cd "$(dirname "$0")"
exec "$(bash ./get_python.sh)" coach.py post ${1:+--id "$1"} ${BELT_KMH:+--belt "$BELT_KMH"}
