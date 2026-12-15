"""Evaluate the scoring engine on real Egyptian customer reviews.

The ground truth here is not something the team wrote: it is the star rating
the customer chose. That is an independent label, which is exactly what the
hand-written set could not provide.

Three questions are answered:

1. Does the score move the right way as the stars go down? (Spearman)
2. Can the score separate unhappy (1-2 stars) from happy (4-5 stars)? (AUC)
3. At the escalation threshold, what is precision and recall?

Run:  python scripts/evaluate_real.py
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
DATA = ROOT / "data" / "play_reviews.csv"

BANNED_WORDS = ["مش", "زفت", "سيء", "سئ", "شكوى", "اشتكي", "الغي", "تعبان", "غلط", "نصب"]


def load() -> list[dict]:
    with DATA.open(encoding="utf-8-sig") as handle:
        return list(csv.DictReader(handle))


def keyword_baseline(text: str) -> int:
    """The naive counter the engine replaced: number of negative words."""
    return sum(1 for word in BANNED_WORDS if word in text)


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
    """Mann-Whitney AUC: chance a real complaint outscores a happy customer."""
    pos = [s for s, p in zip(scores, positive) if p]
    neg = [s for s, p in zip(scores, positive) if not p]
    if not pos or not neg:
        return 0.0
    wins = 0.0
    for p in pos:
        for q in neg:
            wins += 1.0 if p > q else (0.5 if p == q else 0.0)
    return wins / (len(pos) * len(neg))


def main() -> None:
    rows = load()
    print("=" * 74)
    print("REAL DATA — google play reviews, Egyptian telecom apps")
    print("=" * 74)
    print(f"reviews      : {len(rows)}")
    apps: dict[str, int] = {}
    for row in rows:
        apps[row["app"]] = apps.get(row["app"], 0) + 1
    for name, count in sorted(apps.items(), key=lambda pair: -pair[1]):
        print(f"  {name:<18} {count}")
    print()

    scored = []
    for row in rows:
        result = scoring_service.score_only(row["text"])
        scored.append(
            {
                "text": row["text"],
                "stars": int(row["stars"]),
                "score": result["points"],
                "level": result["level"],
                "baseline": keyword_baseline(row["text"]),
            }
        )

    print("=" * 74)
    print("1. DOES THE SCORE MOVE WITH THE STARS?")
    print("=" * 74)
    print(f"{'stars':>6}{'count':>8}{'avg score':>12}{'avg baseline':>15}{'% escalated':>14}")
    print("-" * 74)
    for star in range(5, 0, -1):
        bucket = [item for item in scored if item["stars"] == star]
        if not bucket:
            continue
        avg = sum(item["score"] for item in bucket) / len(bucket)
        avg_base = sum(item["baseline"] for item in bucket) / len(bucket)
        escalated = sum(1 for item in bucket if item["level"] == 3) / len(bucket)
        print(
            f"{star:>6}{len(bucket):>8}{avg:>12.1f}{avg_base:>15.2f}"
            f"{escalated:>13.1%}"
        )

    rho = spearman([item["score"] for item in scored], [item["stars"] for item in scored])
    rho_base = spearman(
        [item["baseline"] for item in scored], [item["stars"] for item in scored]
    )
    print()
    print(f"Spearman rho (score vs stars)     : {rho:+.3f}   (negative = higher risk, fewer stars)")
    print(f"Spearman rho (keyword baseline)   : {rho_base:+.3f}")

    print()
    print("=" * 74)
    print("2. SEPARATING UNHAPPY (1-2★) FROM HAPPY (4-5★)")
    print("=" * 74)
    usable = [item for item in scored if item["stars"] in (1, 2, 4, 5)]
    positive = [item["stars"] <= 2 for item in usable]
    print(f"reviews used : {len(usable)}  (3★ dropped, they are genuinely mixed)")
    print(f"unhappy      : {sum(positive)}   happy: {len(positive) - sum(positive)}")
    print()
    print(f"AUC (engine score)      : {auc([i['score'] for i in usable], positive):.3f}")
    print(f"AUC (keyword counter)   : {auc([i['baseline'] for i in usable], positive):.3f}")
    print("  AUC 0.5 = coin flip, 1.0 = perfect separation")

    print()
    print("=" * 74)
    print("3. AT THE SHIPPED THRESHOLDS")
    print("=" * 74)
    print(f"{'threshold':>10}{'precision':>12}{'recall':>10}{'flagged':>10}")
    print("-" * 74)
    for threshold in (20, 40, 70):
        flagged = [i for i in usable if i["score"] >= threshold]
        if not flagged:
            continue
        hits = sum(1 for i in flagged if i["stars"] <= 2)
        precision = hits / len(flagged)
        recall = hits / sum(positive)
        print(f"{threshold:>10}{precision:>11.1%}{recall:>10.1%}{len(flagged):>10}")

    print()
    print("=" * 74)
    print("4. WHERE IT GOES WRONG")
    print("=" * 74)
    print("Angry (1★) reviews the engine scored low:")
    misses = [
        item
        for item in scored
        if item["stars"] == 1 and item["score"] < 20
    ]
    misses.sort(key=lambda item: item["score"])
    print(f"  count: {len(misses)} of {sum(1 for i in scored if i['stars'] == 1)} one-star reviews")
    for item in misses[:6]:
        print(f"  ({item['score']:>3}) {item['text'][:100]}")

    print()
    print("Happy (5★) reviews the engine scored high:")
    false_alarms = [item for item in scored if item["stars"] == 5 and item["score"] >= 40]
    print(f"  count: {len(false_alarms)} of {sum(1 for i in scored if i['stars'] == 5)} five-star reviews")
    for item in false_alarms[:6]:
        print(f"  ({item['score']:>3}) {item['text'][:100]}")


if __name__ == "__main__":
    main()
