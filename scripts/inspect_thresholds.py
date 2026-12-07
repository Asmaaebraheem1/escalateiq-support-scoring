import io
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

import bootstrap

bootstrap.ensure_ai_importable()

import config

print("--- config: threshold / weight names ---")
for name in sorted(dir(config)):
    if name.startswith("_"):
        continue
    upper = name.upper()
    if "THRESH" in upper or "WEIGHT" in upper or "WARN" in upper:
        print(f"  {name} = {getattr(config, name)}")

print()
print("--- scoring_service: how level is decided ---")
import inspect

from services import scoring_service

source = inspect.getsource(scoring_service)
for line in source.splitlines():
    stripped = line.strip()
    if any(
        token in stripped
        for token in ("def ", "escalate_at", "warn_at", "level_for", "THRESHOLD", "settings")
    ):
        print("  " + stripped)

print()
print("--- effective bands in the running app ---")
from scoring.engine import level_for

print("  level_for(score) with defaults 70/40:")
previous = None
for score in range(0, 101):
    level = level_for(score)
    if level != previous:
        print(f"    from {score:>3} -> level {level}")
        previous = level
