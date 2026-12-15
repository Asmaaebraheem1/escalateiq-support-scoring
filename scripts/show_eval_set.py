"""Print a short summary of the labelled evaluation set."""

import collections
import csv
import io
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = Path(__file__).resolve().parent.parent
rows = list(csv.DictReader((ROOT / "data" / "eval_set.csv").open(encoding="utf-8-sig")))

names = {"0": "normal", "1": "watch", "2": "risk", "3": "critical"}
counts = collections.Counter(row["expected"] for row in rows)

print(f"messages : {len(rows)}")
print(f"columns  : {list(rows[0].keys())}")
print()
print("class distribution:")
for key in "0123":
    print(f"  {names[key]:<9} {counts[key]:>3}")

print()
print("sample rows:")
for row in rows[:6]:
    print(f"  [{names[row['expected']]:<8}] {row['text']}")
    print(f"             note: {row['note']}")
