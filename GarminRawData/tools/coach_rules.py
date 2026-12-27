"""
coach_rules.py — loads GarminRawData/coach_rules.json, the ONE place for
decision thresholds and routes. Before this, the 1.3 ACWR limit, the pain rule
and the readiness cut-offs were typed separately in several tools and drifted.
"""
import json
from pathlib import Path

RULES_FILE = Path(__file__).resolve().parent.parent / "coach_rules.json"
RULES: dict = json.loads(RULES_FILE.read_text(encoding="utf-8"))
