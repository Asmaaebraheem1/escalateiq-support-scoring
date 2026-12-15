"""Pick a stratified sample of real reviews so they can be labelled by hand.

The stars tell us «happy / unhappy». They do not tell us «will this customer
leave». So a slice of the real data is labelled with the same four-level
rubric as before, and that slice is the real 4-class test set.
"""

from __future__ import annotations

import csv
import io
import random
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = Path(__file__).resolve().parent.parent
source = ROOT / "data" / "play_reviews.csv"
target = ROOT / "data" / "real_to_label.csv"

rows = list(csv.DictReader(source.open(encoding="utf-8-sig")))

PLAN = {1: 40, 2: 20, 3: 20, 4: 20, 5: 20}

random.seed(21)
picked: list[dict] = []
for star, wanted in PLAN.items():
    pool = [row for row in rows if int(row["stars"]) == star]
    random.shuffle(pool)
    picked.extend(pool[:wanted])

random.shuffle(picked)

with target.open("w", encoding="utf-8-sig", newline="") as handle:
    writer = csv.DictWriter(handle, fieldnames=["id", "text", "stars", "expected", "note"])
    writer.writeheader()
    for index, row in enumerate(picked, start=1):
        writer.writerow(
            {
                "id": index,
                "text": row["text"],
                "stars": row["stars"],
                "expected": "",
                "note": "",
            }
        )

print(f"sample file: {target.relative_to(ROOT)}  ({len(picked)} rows)")
print()
for index, row in enumerate(picked, start=1):
    text = row["text"].replace("\n", " ")[:150]
    print(f"{index:>3} [{row['stars']}] {text}")
