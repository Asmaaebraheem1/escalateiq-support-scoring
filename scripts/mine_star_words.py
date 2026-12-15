"""Mine complaint keywords from the 1283 reviews that have stars but no label.

Stars are not an escalation label, but they are a clean «angry / happy» signal
chosen by the customer. Words that show up in 1-star reviews and never in
5-star reviews are the complaint vocabulary of Egyptian customers.

The 120 hand-labelled reviews are excluded, so nothing leaks into the test 24.
"""

from __future__ import annotations

import csv
import io
import re
import sys
from collections import Counter
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = Path(__file__).resolve().parent.parent
REVIEWS = ROOT / "data" / "play_reviews.csv"
LABELLED = ROOT / "data" / "real_eval_set.csv"

STOP = {
    "في", "من", "على", "الى", "ان", "انه", "مع", "كل", "ده", "دي", "ال",
    "او", "لا", "ما", "هو", "هي", "انا", "هذا", "بس", "عشان", "مش", "ايه",
    "ليه", "فيه", "بعد", "قبل", "ياريت", "انتو", "احنا", "انت", "هما", "لما",
    "التي", "اللي", "عندي", "عند", "لازم", "كان", "كنت", "بقي", "بقى",
    "ولا", "سواء", "دا", "دي", "الي", "علي", "غير", "كده", "عندما", "هذ",
    "شركه", "التطبيق", "البرنامج", "تطبيق", "برنامج",
    "الله", "بجد", "صراحه", "بصراحه", "يعني", "شويه", "مره",
}

TOKEN = re.compile(r"[\u0621-\u064A]{3,}")


def tokens(text: str) -> list[str]:
    return [tok for tok in TOKEN.findall(text) if tok not in STOP]


def main() -> None:
    rows = list(csv.DictReader(REVIEWS.open(encoding="utf-8-sig")))
    labelled = {
        row["text"].strip()
        for row in csv.DictReader(LABELLED.open(encoding="utf-8-sig"))
    }
    rest = [row for row in rows if row["text"].strip() not in labelled]
    print(f"reviews total        : {len(rows)}")
    print(f"hand-labelled       : {len(labelled)}")
    print(f"free for mining     : {len(rest)}")

    bad = [row for row in rest if int(row["stars"]) <= 2]
    good = [row for row in rest if int(row["stars"]) == 5]
    print(f"  unhappy (1-2 stars): {len(bad)}")
    print(f"  happy   (5 stars)  : {len(good)}")

    bad_counts = Counter()
    for row in bad:
        for word in set(tokens(row["text"])):
            bad_counts[word] += 1
    good_counts = Counter()
    for row in good:
        for word in set(tokens(row["text"])):
            good_counts[word] += 1

    scored: list[tuple[float, str, int, int]] = []
    for word, bad_n in bad_counts.items():
        good_n = good_counts.get(word, 0)
        if bad_n < 8:
            continue
        bad_rate = bad_n / len(bad)
        good_rate = good_n / len(good)
        lift = bad_rate / (good_rate + 0.002)
        scored.append((lift, word, bad_n, good_n))

    scored.sort(reverse=True)
    print()
    print(f"{'word':<18}{'bad':>6}{'good':>6}{'lift':>8}")
    print("-" * 40)
    for lift, word, bad_n, good_n in scored[:45]:
        print(f"{word:<18}{bad_n:>6}{good_n:>6}{lift:>8.1f}")

    import json

    picked = [
        {"word": word, "bad": bad_n, "good": good_n, "lift": round(lift, 1)}
        for lift, word, bad_n, good_n in scored[:60]
        if good_n == 0
    ]
    out = ROOT / "data" / "star_mined_words.json"
    out.write_text(
        json.dumps(picked, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print()
    print(f"full list ({len(scored)} words >=8) -> data/star_mined_words.json")
    print(f"clean picks (never in a 5-star review): {len(picked)}")


if __name__ == "__main__":
    main()
