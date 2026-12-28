#!/usr/bin/env bash
# check_before_push.sh — run before every `git push` on this repo.
#
# Verifies:
#   1. Test suite passes (see GarminRawData/tests/test_suite.py for current check count)
#   2. No sensitive file is staged/tracked that should be gitignored
#      (personal athlete data, credentials, VME lab secrets, wellness data)
#
# Exit 0 = safe to push. Exit 1 = fix something first.
set -uo pipefail

TOOLS_DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT_DIR="$(cd "$TOOLS_DIR/../.." && pwd)"
cd "$ROOT_DIR"

FAIL=0

echo ""
echo "════════════════════════════════════════"
echo "🔒 PRE-PUSH CHECK — $(date '+%Y-%m-%d %H:%M')"
echo "════════════════════════════════════════"

# ── 1. Test suite ───────────────────────────────────────────────────────────
echo ""
echo "▶ Step 1 — Test suite"
if "$(bash "$TOOLS_DIR/get_python.sh")" GarminRawData/tests/test_suite.py; then
  echo "  ✅ Test suite passed"
else
  echo "  ❌ Test suite FAILED — fix before pushing"
  FAIL=1
fi
if (cd GarminRawData/tools && "$(bash "$TOOLS_DIR/get_python.sh")" -m unittest tests.test_tools >/dev/null 2>&1); then
  echo "  ✅ Unit tests passed"
else
  echo "  ❌ Unit tests FAILED (cd GarminRawData/tools && python -m unittest tests.test_tools)"
  FAIL=1
fi

if "$(bash "$TOOLS_DIR/get_python.sh")" GarminRawData/tests/simulate_runners.py --n 100 >/dev/null 2>&1; then
  echo "  ✅ 100 made-up runners passed (same ones as CI)"
else
  echo "  ❌ A made-up runner FAILED (python GarminRawData/tests/simulate_runners.py --n 100)"
  FAIL=1
fi

# ── 1b. Same suite the way CI sees it: tracked files + example data only ────
# v1.9 and v1.9.1 passed here and failed on GitHub: one test only worked with
# the personal training plan.
CLEAN="$(mktemp -d)"
git ls-files -co --exclude-standard -z | while IFS= read -r -d '' f; do
  [ -f "$f" ] && mkdir -p "$CLEAN/$(dirname "$f")" && cp "$f" "$CLEAN/$f"
done
"$(bash "$TOOLS_DIR/get_python.sh")" "$CLEAN/GarminRawData/tests/make_fixtures.py" >/dev/null
mkdir -p "$CLEAN/.venv/bin"
printf '#!/bin/bash\nexec "%s" "$@"\n' "$(bash "$TOOLS_DIR/get_python.sh")" > "$CLEAN/.venv/bin/python3.13"
chmod +x "$CLEAN/.venv/bin/python3.13"
if (cd "$CLEAN" && .venv/bin/python3.13 GarminRawData/tests/test_suite.py > "$CLEAN/out.txt" 2>&1); then
  echo "  ✅ Clean copy (example data, like CI) passed"
else
  echo "  ❌ Clean copy (like CI) FAILED:"
  grep -E "RESULT|     - |Error" "$CLEAN/out.txt" | head
  FAIL=1
fi
rm -rf "$CLEAN"

# ── 2. Sensitive files must never be tracked ────────────────────────────────
# Add new personal/secret paths here as the project grows — this list is the
# single source for "what must stay out of git history."
SENSITIVE_PATHS=(
  "GarminRawData/athlete.json"
  "GarminRawData/run_notes.json"
  "GarminRawData/races.json"
  "GarminRawData/training_plan.json"
  "GarminRawData/cross_training_all.json"
  "GarminRawData/wellness_partner"
  "GarminRawData/session_table.md"
  "GarminRawData/wellness"
  "GarminRawData/lab_envs.py"
  "GarminRawData/deploy_vm.py"
  "GarminRawData/VME-Training-Lab-Runbook.md"
  "GarminRawData/MASTER_PLAN_2026.md"
  "GarminRawData/QualitySessionLog"
  "GarminRawData/SessionCache"
  ".env"
  "PalatinoseLab"
  "skills/investment-coach.md"
)

echo ""
echo "▶ Step 2 — Sensitive file check"
FOUND_TRACKED=0
for p in "${SENSITIVE_PATHS[@]}"; do
  if git ls-files --error-unmatch "$p" >/dev/null 2>&1; then
    echo "  ❌ TRACKED (should be gitignored): $p"
    FOUND_TRACKED=1
  fi
done
# Also catch anything currently staged (added/modified — NOT deleted; a
# staged deletion is how we fix a past leak, not a new one) that matches
# known secret patterns, even if not yet committed.
STAGED_HITS="$(git diff --cached --name-status | grep -v '^D' | cut -f2- | grep -E 'lab_envs\.py|deploy_vm\.py|athlete\.json|run_notes\.json|races\.json|training_plan\.json|cross_training_all\.json|session_table\.md|\.env$|wellness/|wellness_partner/|VME-Training-Lab-Runbook\.md|PalatinoseLab/|investment-coach\.md' || true)"
if [ -n "$STAGED_HITS" ]; then
  echo "  ❌ STAGED (about to be committed) — sensitive files:"
  echo "$STAGED_HITS" | sed 's/^/       /'
  FOUND_TRACKED=1
fi

if [ "$FOUND_TRACKED" -eq 0 ]; then
  echo "  ✅ No sensitive files tracked or staged"
else
  echo "  → run: git rm --cached <file>   (keeps it locally, removes from git)"
  FAIL=1
fi

# ── 3. Verify ha_failover_report_*.md glob pattern too (dated filenames) ────
DATED_REPORTS="$(git ls-files 'GarminRawData/ha_failover_report_*.md' 2>/dev/null || true)"
if [ -n "$DATED_REPORTS" ]; then
  echo "  ❌ TRACKED (should be gitignored): $DATED_REPORTS"
  FAIL=1
fi

echo ""
echo "════════════════════════════════════════"
if [ "$FAIL" -eq 0 ]; then
  echo "✅ Safe to push"
else
  echo "❌ NOT safe to push — fix the items above first"
fi
echo "════════════════════════════════════════"

exit "$FAIL"
