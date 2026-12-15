"""80/20 stratified split of the real labelled reviews + candidate word mining.

Nothing here is allowed to look at the test half. The candidates printed are
mined from the 96 training rows only, which is why the test score stays honest.
"""

from __future__ import annotations

import csv
import io
import random
import re
import sys
from collections import Counter
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "data" / "real_eval_set.csv"
TRAIN = ROOT / "data" / "real_train.csv"
TEST = ROOT / "data" / "real_test.csv"
WORDS = ROOT / "data" / "real_complaint_words.json"

STOP = {
    "في", "من", "على", "الى", "ان", "انه", "مع", "كل", "ده", "دي", "ال", "و",
    "او", "لا", "ما", "هو", "هي", "انا", "هذا", "بس", "عشان", "مش", "ايه",
    "ليه", "فيه", "بعد", "قبل", "ياريت", "انتو", "احنا", "انت", "هما", "لما",
    "التي", "اللي", "عندي", "عند", "لازم", "كان", "كنت", "بقي", "بقى",
}

TOKEN = re.compile(r"[\u0621-\u064A]{3,}")


def split(rows: list[dict]) -> tuple[list[dict], list[dict]]:
    buckets: dict[int, list[dict]] = {}
    for row in rows:
        buckets.setdefault(int(row["expected"]), []).append(row)

    random.seed(3)
    train: list[dict] = []
    test: list[dict] = []
    for level in sorted(buckets):
        bucket = buckets[level]
        random.shuffle(bucket)
        cut = max(1, round(len(bucket) * 0.8))
        if level in (0, 1, 2) and len(bucket) >= 5:
            cut = min(cut, len(bucket) - 1)
        test.extend(bucket[cut:])
        train.extend(bucket[:cut])

    random.shuffle(train)
    random.shuffle(test)
    return train, test


def write_csv(path: Path, rows: list[dict]) -> None:
    fields = ["id", "text", "stars", "expected", "note"]
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for index, row in enumerate(rows, start=1):
            writer.writerow(
                {
                    "id": index,
                    "text": row["text"],
                    "stars": row["stars"],
                    "expected": row["expected"],
                    "note": row["note"],
                }
            )


def tokens(text: str) -> list[str]:
    return [tok for tok in TOKEN.findall(text) if tok not in STOP]


def main() -> None:
    rows = list(csv.DictReader(SRC.open(encoding="utf-8-sig")))
    train, test = split(rows)
    write_csv(TRAIN, train)
    write_csv(TEST, test)

    print(f"train : {len(train)}  {Counter(r['expected'] for r in train)}")
    print(f"test  : {len(test)}   {Counter(r['expected'] for r in test)}")

    # --- candidates: only from the training half -----------------------------
    complaints = [r for r in train if int(r["expected"]) >= 1]
    normals = [r for r in train if int(r["expected"]) == 0]

    in_complaints = Counter()
    for row in complaints:
        for word in set(tokens(row["text"])):
            in_complaints[word] += 1
    in_normals = Counter()
    for row in normals:
        for word in set(tokens(row["text"])):
            in_normals[word] += 1

    print()
    print("candidate keywords from the training half only")
    print(f"{'word':<16}{'complaints':>12}{'normals':>10}")
    print("-" * 40)
    candidates = []
    for word, count in in_complaints.most_common(40):
        if count >= 2 and in_normals[word] == 0:
            candidates.append(word)
            print(f"{word:<16}{count:>12}{in_normals[word]:>10}")

    import json

    WORDS.write_text(
        json.dumps(candidates, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print()
    print(f"wrote {len(candidates)} candidates -> {WORDS.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
