#!/usr/bin/env python3
"""Example data → test data, for CI and the pre-push clean copy.

The example plan has fixed dates. Once its race had passed, "next week" was
outside every phase and the suite failed on GitHub. This copies the examples
with all dates moved by whole weeks so that today is in week 3 of the plan.
Existing personal files are never touched."""
import json
import re
from datetime import date, timedelta
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent
FAR = 2090          # placeholder dates ("no race set") stay where they are


def main():
    start = date.fromisoformat(json.loads((DATA / "training_plan.example.json").read_text(encoding="utf-8"))["phases"][0]["start"])
    monday = date.today() - timedelta(days=date.today().weekday())
    shift = monday - timedelta(weeks=2) - start

    def move(m):
        d = date.fromisoformat(m.group())
        return m.group() if d.year >= FAR else (d + shift).isoformat()

    for name in ("athlete", "races", "training_plan"):
        target = DATA / f"{name}.json"
        if not target.exists():
            text = (DATA / f"{name}.example.json").read_text(encoding="utf-8")
            target.write_text(text if name == "athlete" else re.sub(r"\d{4}-\d{2}-\d{2}", move, text), encoding="utf-8")
            print(f"fixture: {target.name}")


if __name__ == "__main__":
    main()
