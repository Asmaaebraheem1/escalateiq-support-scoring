"""Show the training-half errors so the next rule is chosen from training only."""

from __future__ import annotations

import csv
import io
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

import bootstrap

bootstrap.ensure_ai_importable()

from services import scoring_service

LEVELS = {0: "normal", 1: "watch", 2: "risk", 3: "critical"}


def main() -> None:
    rows = list(csv.DictReader((ROOT / "data" / "real_train.csv").open(encoding="utf-8-sig")))
    errors = []
    for row in rows:
        result = scoring_service.score_only(row["text"])
        row["gold"] = int(row["expected"])
        row["predicted"] = result["level"]
        row["score"] = result["points"]
        if row["gold"] != row["predicted"]:
            errors.append(row)

    print(f"training rows: {len(rows)}  errors: {len(errors)}  "
          f"accuracy: {(len(rows) - len(errors)) / len(rows):.1%}")

    transitions = Counter((row["gold"], row["predicted"]) for row in errors)
    print("\nerror types (gold -> predicted, count):")
    for (gold, pred), count in transitions.most_common():
        print(f"  {LEVELS[gold]:<9} -> {LEVELS[pred]:<9} {count}")

    print("\nall training errors:")
    for row in errors:
        print(f"  gold={LEVELS[row['gold']]:<9} got={LEVELS[row['predicted']]:<9} "
              f"score={row['score']:>3} | {row['text'][:95]}")


if __name__ == "__main__":
    main()
