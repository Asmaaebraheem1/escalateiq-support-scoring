"""Score the engine on the held-out 20% of the real reviews.

Run it once before touching the lexicon and once after, and everything you see
is measured on the same 24 rows the lexicon never got to see.

Run:  python scripts/evaluate_real_split.py
"""

from __future__ import annotations

import csv
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "scripts"))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

import bootstrap

bootstrap.ensure_ai_importable()

from services import scoring_service  # noqa: E402


def spearman(x: list[float], y: list[float]) -> float:
    n = len(x)
    if n < 2:
        return 0.0

    def ranks(values: list[float]) -> list[float]:
        order = sorted(range(n), key=lambda i: values[i])
        out = [0.0] * n
        position = 0
        while position < n:
            end = position
            while end + 1 < n and values[order[end + 1]] == values[order[position]]:
                end += 1
            average = (position + end) / 2 + 1
            for index in range(position, end + 1):
                out[order[index]] = average
            position = end + 1
        return out

    rx, ry = ranks(x), ranks(y)
    mean_x = sum(rx) / n
    mean_y = sum(ry) / n
    numerator = sum((a - mean_x) * (b - mean_y) for a, b in zip(rx, ry))
    denominator = (
        sum((a - mean_x) ** 2 for a in rx) * sum((b - mean_y) ** 2 for b in ry)
    ) ** 0.5
    return numerator / denominator if denominator else 0.0


def auc(scores: list[float], positive: list[bool]) -> float:
    pos = [s for s, p in zip(scores, positive) if p]
    neg = [s for s, p in zip(scores, positive) if not p]
    if not pos or not neg:
        return 0.0
    wins = 0.0
    for p in pos:
        for q in neg:
            wins += 1.0 if p > q else (0.5 if p == q else 0.0)
    return wins / (len(pos) * len(neg))

TEST = ROOT / "data" / "real_test.csv"
STARS = ROOT / "data" / "play_reviews.csv"
LEVELS = {0: "normal", 1: "watch", 2: "risk", 3: "critical"}
BANNED = ["مش", "زفت", "سيء", "سئ", "شكوى", "اشتكي", "الغي", "تعبان", "غلط", "نصب"]


def main() -> None:
    rows = list(csv.DictReader(TEST.open(encoding="utf-8-sig")))
    for row in rows:
        row["gold"] = int(row["expected"])
        result = scoring_service.score_only(row["text"])
        row["score"] = result["points"]
        row["predicted"] = result["level"]

    total = len(rows)
    exact = sum(1 for row in rows if row["gold"] == row["predicted"])
    near = sum(1 for row in rows if abs(row["gold"] - row["predicted"]) <= 1)
    baseline = sum(
        1 for row in rows if {0: 0, 1: 1, 2: 2}.get(sum(w in row["text"] for w in BANNED), 3) == row["gold"]
    )

    print("=" * 74)
    print("HELD-OUT 20% — 24 real reviews the lexicon never saw")
    print("=" * 74)
    print(f"exact match        : {exact}/{total}  {exact / total:.1%}")
    print(f"within one level   : {near}/{total}  {near / total:.1%}")
    print(f"keyword counter    : {baseline}/{total}  {baseline / total:.1%}")

    binary = sum(
        1
        for row in rows
        if (row["gold"] >= 1) == (row["predicted"] >= 1)
    )
    print()
    print("binary «شكوى ولا عادي» (the question a supervisor actually asks):")
    print(f"  accuracy         : {binary}/{total}  {binary / total:.1%}")
    print("  level 0 = normal, level 1-2-3 = complaint")
    print()

    print("confusion (rows truth, cols engine):")
    print("            " + "".join(f"{LEVELS[i]:>10}" for i in range(4)))
    matrix = [[0] * 4 for _ in range(4)]
    for row in rows:
        matrix[row["gold"]][row["predicted"]] += 1
    for index, line in enumerate(matrix):
        print(f"{LEVELS[index]:>10}" + "".join(f"{value:>10}" for value in line))
    print()

    print("recall per level:")
    for level in range(4):
        bucket = [row for row in rows if row["gold"] == level]
        if not bucket:
            continue
        hits = sum(1 for row in bucket if row["predicted"] == level)
        avg = sum(row["score"] for row in bucket) / len(bucket)
        print(f"  {LEVELS[level]:<10} n={len(bucket):<3} recall {hits / len(bucket):>5.0%}   avg score {avg:>5.1f}")

    # ---- the big real set: stars as independent ground truth ----------------
    stars = list(csv.DictReader(STARS.open(encoding="utf-8-sig")))
    scored = []
    for row in stars:
        result = scoring_service.score_only(row["text"])
        scored.append(
            {
                "stars": int(row["stars"]),
                "score": result["points"],
                "base": sum(1 for word in BANNED if word in row["text"]),
            }
        )
    usable = [item for item in scored if item["stars"] in (1, 2, 4, 5)]
    positive = [item["stars"] <= 2 for item in usable]
    rho = spearman([item["score"] for item in scored], [item["stars"] for item in scored])

    print()
    print("=" * 74)
    print("1403 REVIEWS — stars as the label")
    print("=" * 74)
    print(f"Spearman rho (score vs stars)   : {rho:+.3f}")
    print(f"AUC engine vs happy/unhappy     : {auc([i['score'] for i in usable], positive):.3f}")
    print(f"AUC keyword counter             : {auc([i['base'] for i in usable], positive):.3f}")
    print()
    flagged = [item for item in usable if item["score"] >= 20]
    if flagged:
        hit = sum(1 for item in flagged if item["stars"] <= 2)
        print(f"at 20 pts: precision {hit / len(flagged):.1%}  recall {hit / sum(positive):.1%}  flagged {len(flagged)}")


if __name__ == "__main__":
    main()
