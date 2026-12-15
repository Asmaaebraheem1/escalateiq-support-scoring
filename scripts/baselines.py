"""What does 36.7% actually mean? Compare it with the trivial baselines."""

from __future__ import annotations

import csv
import io
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

import bootstrap

bootstrap.ensure_ai_importable()

from services import scoring_service

ROOT = Path(__file__).resolve().parent.parent

BANNED = ["مش", "زفت", "سيء", "سئ", "شكوى", "اشتكي", "الغي", "تعبان", "غلط", "نصب"]


def keyword_level(text: str) -> int:
    count = sum(1 for word in BANNED if word in text)
    return {0: 0, 1: 1, 2: 2}.get(count, 3)


def report(path: Path, name: str) -> None:
    rows = list(csv.DictReader(path.open(encoding="utf-8-sig")))
    for row in rows:
        row["gold"] = int(row["expected"])
        result = scoring_service.score_only(row["text"])
        row["predicted"] = result["level"]

    total = len(rows)
    gold_counts = Counter(row["gold"] for row in rows)
    majority, majority_n = gold_counts.most_common(1)[0]

    engine = sum(1 for row in rows if row["predicted"] == row["gold"]) / total
    always_majority = majority_n / total
    always_zero = gold_counts.get(0, 0) / total
    keyword = (
        sum(1 for row in rows if keyword_level(row["text"]) == row["gold"]) / total
    )

    print("=" * 68)
    print(name)
    print("=" * 68)
    print(f"rows            : {total}")
    print(f"class counts    : {dict(sorted(gold_counts.items()))}")
    print()
    print(f"{'system':<34}{'accuracy':>12}")
    print("-" * 68)
    print(f"{'the engine (rules)':<34}{engine:>11.1%}")
    print(f"{'always «' + str(majority) + '» (do nothing)':<34}{always_majority:>11.1%}")
    print(f"{'always «0 normal»':<34}{always_zero:>11.1%}")
    print(f"{'keyword counter':<34}{keyword:>11.1%}")
    print()
    print(f"engine vs do-nothing : {engine - always_majority:+.1%}")
    print()


report(ROOT / "data" / "real_eval_set.csv", "REAL REVIEWS (120, rubric-labelled)")
report(ROOT / "data" / "eval_set.csv", "HAND-WRITTEN SET (105, rubric-labelled)")
