"""How much of the star label is noise, and does cleaning the training rows help?"""

from __future__ import annotations

import csv
import io
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

from scoring.text import normalize
from scoring.text import hits_in

POSITIVE = ["ممتاز", "رائع", "جميل", "احسن", "تحفه", "حلو", "بجد", "تمام", "شكرا"]
NEGATIVE = ["زفت", "سيء", "سيئ", "فاشل", "وحش", "قرف", "اي كلام", "مش شغال", "لا يعمل"]

rows = list(csv.DictReader((ROOT / "data" / "play_reviews.csv").open(encoding="utf-8-sig")))
usable = [row for row in rows if int(row["stars"]) in (1, 2, 4, 5)]

noisy_bad = []
noisy_good = []
for row in usable:
    text = normalize(row["text"])
    star = int(row["stars"])
    has_pos = bool(hits_in(text, POSITIVE))
    has_neg = bool(hits_in(text, NEGATIVE))
    if star <= 2 and has_pos and not has_neg:
        noisy_bad.append(row)
    if star == 5 and has_neg and not has_pos:
        noisy_good.append(row)

print(f"usable rows            : {len(usable)}")
print(f"1-2 stars, positive text: {len(noisy_bad)}")
print(f"5 stars, negative text  : {len(noisy_good)}")
total_noisy = len(noisy_bad) + len(noisy_good)
print(f"label noise             : ~{total_noisy} ({total_noisy / len(usable):.1%})")
print()
print("examples 1-2 stars but positive text:")
for row in noisy_bad[:10]:
    print(f"  [{row['stars']}★] {row['text'][:95]}")
print()
print("examples 5 stars but negative text:")
for row in noisy_good[:10]:
    print(f"  [{row['stars']}★] {row['text'][:95]}")
