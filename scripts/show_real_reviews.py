"""Show a sample of the real Google Play reviews."""

import csv
import io
import random
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = Path(__file__).resolve().parent.parent
rows = list(csv.DictReader((ROOT / "data" / "play_reviews.csv").open(encoding="utf-8-sig")))

print("total:", len(rows))
print()
random.seed(3)
print("== random sample ==")
for row in random.sample(rows, 12):
    print(f"  [{row['stars']}] {row['text'][:120]}")

print()
print("== one-star, longest 5 ==")
one_stars = [row for row in rows if row["stars"] == "1"]
for row in sorted(one_stars, key=lambda r: -len(r["text"]))[:5]:
    print(f"  [{row['stars']}] {row['text'][:200]}")

print()
print("== five-star sample ==")
five = [row for row in rows if row["stars"] == "5"]
for row in random.sample(five, 5):
    print(f"  [{row['stars']}] {row['text'][:120]}")
