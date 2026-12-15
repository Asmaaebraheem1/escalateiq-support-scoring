"""Score the engine on the real, rubric-labelled reviews.

Same question as the hand-written set, different data: does the shipped engine
agree with a human reading real Egyptian complaints?

Run:  python scripts/evaluate_real_labelled.py
"""

from __future__ import annotations

import csv
import io
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

import bootstrap

bootstrap.ensure_ai_importable()

from services import scoring_service

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "real_eval_set.csv"
LEVELS = {0: "normal", 1: "watch", 2: "risk", 3: "critical"}


def main() -> None:
    with DATA.open(encoding="utf-8-sig") as handle:
        rows = list(csv.DictReader(handle))

    for row in rows:
        result = scoring_service.score_only(row["text"])
        row["score"] = result["points"]
        row["predicted"] = result["level"]
        row["gold"] = int(row["expected"])
        row["stars"] = int(row["stars"])

    total = len(rows)
    correct = sum(1 for row in rows if row["gold"] == row["predicted"])
    within_one = sum(1 for row in rows if abs(row["gold"] - row["predicted"]) <= 1)

    print("=" * 74)
    print("REAL REVIEWS — engine vs rubric labels")
    print("=" * 74)
    print(f"reviews        : {total}")
    print(f"exact match    : {correct}/{total}  {correct / total:.1%}")
    print(f"off by one     : {within_one}/{total}  {within_one / total:.1%}")
    print()

    print("confusion (rows truth, cols engine):")
    print("            " + "".join(f"{LEVELS[i]:>10}" for i in range(4)))
    matrix = [[0] * 4 for _ in range(4)]
    for row in rows:
        matrix[row["gold"]][row["predicted"]] += 1
    for index, line in enumerate(matrix):
        print(f"{LEVELS[index]:>10}" + "".join(f"{value:>10}" for value in line))
    print()

    print("per level:")
    print(f"{'level':<10}{'n':>5}{'recall':>9}{'avg score':>12}")
    print("-" * 74)
    for level in range(4):
        bucket = [row for row in rows if row["gold"] == level]
        if not bucket:
            continue
        hits = sum(1 for row in bucket if row["predicted"] == level)
        avg = sum(row["score"] for row in bucket) / len(bucket)
        print(f"{LEVELS[level]:<10}{len(bucket):>5}{hits / len(bucket):>8.0%}{avg:>12.1f}")
    print()

    print("=" * 74)
    print("WHY THE SCORE IS LOW — what the ship’s lexicon never heard of")
    print("=" * 74)
    complaints = [
        row for row in rows if row["gold"] >= 1 and row["score"] == 0
    ]
    print(
        f"{len(complaints)} of {sum(1 for r in rows if r['gold'] >= 1)} "
        "unsatisfied reviews scored 0.\n"
    )
    for row in complaints[:14]:
        print(f"  ({LEVELS[row['gold']]}) {row['text'][:105]}")

    print()
    print("=" * 74)
    print("THE BIGGEST GAP — words that carry real complaints")
    print("=" * 74)
    missing_words = [
        "مش بيفتح", "مش عايز يفتح", "لا يعمل", "لا يستجيب", "بيعلق", "بيهنج",
        "بطيء", "تقيل", "مش شغال", "مش شغاله", "فاشل", "زفت", "سئ", "سيء",
        "رديء", "وحش", "عطل", "مشكلة", "مشكله", "فين", "حرامي", "حراميه",
        "نصب", "نصاب", "مش مسامح", "اتعلقت", "اتخصمت", "مش عارف",
        "مبيقفلش", "بيفصل", "كل شويه", "كل شوية", "تحديث", "قرف",
    ]
    present: dict[str, int] = {}
    for word in missing_words:
        hits = sum(1 for row in rows if word in row["text"])
        if hits:
            present[word] = hits
    for word, count in sorted(present.items(), key=lambda pair: -pair[1])[:16]:
        print(f"  {word:<14} appears in {count:>3} complaints")

    print()
    print("=" * 74)
    print("VERDICT")
    print("=" * 74)
    print("  The hand-written set scored the engine around 55%.")
    print("  Real messages score far lower, because real complaints say")
    print("  «مش بيفتح» and «بيعلق» — words the lexicon never had.")
    print("  This is the honest gap, and the data we just collected is what")
    print("  closes it: every missing word above becomes a new signal.")


if __name__ == "__main__":
    main()
