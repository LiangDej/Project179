#!/usr/bin/env python3
"""
coach.py — the one way in. One question = one route (coach_rules.json → routes).

    python3 coach.py                     # menu
    python3 coach.py brief               # before running
    python3 coach.py post --belt 8.0 --pain 1   # after any run: classed once, then only the needed steps
    python3 coach.py week --week next    # other flags go to the route's first tool
    python3 coach.py note --pain 0
    python3 coach.py <route> --dry-run   # show the steps, run nothing

It syncs Garmin once per route (reusing a fresh sync), runs the listed tools in
order and stops there. It holds no thresholds and makes no coaching decision.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from datetime import date
from pathlib import Path
from i18n import tr

from coach_rules import RULES
from run_notes import save_note
from units import speed_kmh

TOOLS_DIR = Path(__file__).resolve().parent
ROUTES = {k: v for k, v in RULES["routes"].items() if not k.startswith("_")}
STAMP = Path.home() / ".config" / "garmin-coach" / "last_sync"
STEP_TIMEOUT_S = 180


def sync_needed(mode, age_s: float | None) -> bool:
    if mode == "always" or not mode:
        return bool(mode)
    return age_s is None or age_s > RULES["sync"]["ttl_minutes"] * 60


def _run(cmd: list, **kw) -> subprocess.CompletedProcess:
    sys.stdout.flush()
    try:
        return subprocess.run([sys.executable, *cmd], cwd=TOOLS_DIR, stdin=subprocess.DEVNULL, encoding="utf-8" if kw.pop("text", False) else None,
                              timeout=STEP_TIMEOUT_S, **kw)
    except subprocess.TimeoutExpired:
        print(tr(f"⚠️  {Path(cmd[0]).name} did not finish in {STEP_TIMEOUT_S} seconds",
                 f"⚠️  {Path(cmd[0]).name} ไม่ตอบใน {STEP_TIMEOUT_S} วินาที"))
        return subprocess.CompletedProcess(cmd, 124, "", "")


def sync() -> bool:
    jobs = [["../fetch_incremental.py", "--lookback-days", str(RULES["sync"]["lookback_days"])], ["../fetch_wellness.py"]]
    ok = True
    for j in jobs:
        r = _run(j, capture_output=True, text=True)
        if r.returncode:
            ok = False
            lines = (r.stderr or r.stdout or "").strip().splitlines()
            tail = [next((x for x in reversed(lines) if "❌" in x), lines[-1]).split("❌")[-1].strip()] if lines else [tr("unknown reason",
                                                                                 "ไม่ทราบสาเหตุ")]
            print(tr(f"⚠️  sync {Path(j[0]).stem} failed: {tail[0]} — the numbers below may be old",
                     f"⚠️  sync {Path(j[0]).stem} ไม่สำเร็จ: {tail[0]} — ตัวเลขด้านล่างอาจเก่า"))
    if ok:
        STAMP.parent.mkdir(parents=True, exist_ok=True)
        STAMP.touch()
    return ok


def pick(steps: list, tags: list) -> list:
    """Steps after classification: unconditional ones and those matching a tag."""
    return [s for s in steps if not s.get("when") or s["when"] in tags]


def run_route(name: str, extra: list, dry: bool = False) -> int:
    route = ROUTES[name]
    if dry:
        print(f"{name}: sync={route['sync']}")
        for s in route["steps"]:
            print(f"   {s['tool']} {' '.join(s.get('args', []))}" + (tr(f"   (only for {s['when']})",
                                                                        f"   (เฉพาะ {s['when']})") if s.get("when") else ""))
        return 0
    age = time.time() - STAMP.stat().st_mtime if STAMP.exists() else None
    if sync_needed(route["sync"], age):
        sync()
    steps, worst = list(route["steps"]), 0
    if steps[0].get("classify"):
        first = steps.pop(0)
        r = _run([first["tool"], *first.get("args", []), *extra], stdout=subprocess.PIPE, text=True)
        if r.returncode:
            print(tr(f"❌ {first['tool']} failed — stopping here", f"❌ {first['tool']} ไม่สำเร็จ — หยุดตรงนี้"))
            return 1
        result = json.loads(r.stdout)
        tags, extra = result.get("tags", []), []
        print(tr(f"\n📌 Type: {' + '.join(tags) or ('cross-training' if 'cross_training' in result else 'easy')}",
                 f"\n📌 ประเภท: {' + '.join(tags) or ('cross-training' if 'cross_training' in result else 'easy')}"))
        if "cross_training" in result:
            print(json.dumps(result["cross_training"], ensure_ascii=False, indent=1))
        steps = pick(steps, tags)
    for i, s in enumerate(steps):
        r = _run([s["tool"], *s.get("args", []), *(extra if i == 0 else [])])
        if r.returncode:
            print(tr(f"❌ {s['tool']} failed (exit {r.returncode})",
                     f"❌ {s['tool']} ไม่สำเร็จ (exit {r.returncode})"))
            worst = 1
    return worst


def main() -> int:
    p = argparse.ArgumentParser(description="Project 179 coach — one question, one route",
                                epilog="  ".join(f"{k} = {tr(v['help'], v['help_th'])}" for k, v in ROUTES.items()))
    p.add_argument("route", nargs="?", choices=list(ROUTES))
    p.add_argument("--dry-run", action="store_true")
    a, extra = p.parse_known_args()
    if not a.route:
        for k, v in ROUTES.items():
            print(f"   {k:<8} {tr(v['help'], v['help_th'])}  —  {' / '.join(tr(v['ask'], v['ask_th']))}")
        return 0
    if a.route == "post":
        n = argparse.ArgumentParser(prog="coach.py post")
        n.add_argument("--id")
        n.add_argument("--date", default=date.today().isoformat(), help=tr("date of the note", "วันที่ของบันทึก"))
        n.add_argument("--pain", "--knee", type=float, dest="pain")
        for flag, kind in (("--belt", speed_kmh), ("--gels", float)):
            n.add_argument(flag, type=kind)
        n.add_argument("--note")
        opt, extra = n.parse_known_args(extra)
        note = {"pain": opt.pain, "belt_kmh": opt.belt, "gels": opt.gels, "note": opt.note}
        if any(v is not None for v in note.values()) and not a.dry_run:
            try:
                save_note(opt.date, **note)
            except ValueError as e:
                n.error(str(e))
        extra = (["--id", opt.id] if opt.id else ["--latest"]) + (["--belt-kmh", f"{opt.belt}kmh"] if opt.belt else []) + extra
    return run_route(a.route, extra, a.dry_run)


if __name__ == "__main__":
    sys.exit(main())
