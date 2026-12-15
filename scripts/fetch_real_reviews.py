"""Pull real Egyptian-Arabic customer complaints from Google Play reviews.

These are real people writing about real Egyptian telecom apps, with their own
star rating attached. That gives us two things the hand-written set could not:

* real text — typos, dialect, sarcasm, rants, one-liners;
* an *independent* label nobody on the team invented: the star the customer
  gave.

No invented labels, no model in the loop. Reviews are public data; every phone
number / e-mail / card written by a customer is masked on the way in.

Run:  python scripts/fetch_real_reviews.py
"""

from __future__ import annotations

import csv
import io
import json
import re
import sys
import time
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = Path(__file__).resolve().parent.parent
OUT_RAW = ROOT / "data" / "play_reviews_raw.json"
OUT_CSV = ROOT / "data" / "play_reviews.csv"

# Egyptian telecom apps on the ar-EG storefront.
APPS = [
    ("com.emeint.android.myservices", "Vodafone Egypt"),
    ("com.ucare.we", "My WE"),
    ("com.etisalat", "My Etisalat"),
]

TARGET = 400          # reviews per app
MIN_CHARS = 12        # shorter than this says nothing
MAX_CHARS = 600       # trim the tail of very long rants

EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]{2,}")
PHONE = re.compile(r"(?:\+?20|0)1[0125]\d{8}\b")
DIGITS = re.compile(r"\b\d{8,}\b")


def mask(text: str) -> str:
    text = EMAIL.sub("[EMAIL]", text)
    text = PHONE.sub("[PHONE]", text)
    text = DIGITS.sub("[NUM]", text)
    return re.sub(r"\s+", " ", text).strip()


def has_arabic(text: str) -> bool:
    return bool(re.search(r"[\u0600-\u06FF]", text))


def fetch() -> list[dict]:
    from google_play_scraper import Sort, reviews

    out: list[dict] = []
    for app_id, label in APPS:
        print(f"== {label} ({app_id}) ==")
        token = None
        collected = 0
        while collected < TARGET:
            try:
                batch, token = reviews(
                    app_id,
                    lang="ar",
                    country="eg",
                    sort=Sort.NEWEST,
                    count=200,
                    continuation_token=token,
                )
            except Exception as exc:  # noqa: BLE001
                print("   stop:", exc)
                break
            if not batch:
                print("   no more rows")
                break
            for item in batch:
                body = (item.get("content") or "").strip()
                if len(body) < MIN_CHARS:
                    continue
                if not has_arabic(body):
                    continue
                out.append(
                    {
                        "app": label,
                        "app_id": app_id,
                        "review_id": item.get("reviewId"),
                        "text": mask(body)[:MAX_CHARS],
                        "stars": int(item.get("score") or 0),
                        "thumbs_up": int(item.get("thumbsUpCount") or 0),
                        "at": str(item.get("at")),
                    }
                )
                collected += 1
            print(f"   collected {collected}")
            if token is None:
                break
            time.sleep(1.0)
        print()

    # one review per body: the same copy-pasted rant appears on all three apps
    seen: set[str] = set()
    unique: list[dict] = []
    for row in out:
        key = row["text"][:80]
        if key in seen:
            continue
        seen.add(key)
        unique.append(row)

    print(f"raw rows      : {len(out)}")
    print(f"after dedupe  : {len(unique)}")
    return unique


def main() -> None:
    rows = fetch()
    OUT_RAW.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")

    with OUT_CSV.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=["id", "app", "text", "stars", "thumbs_up", "at"],
        )
        writer.writeheader()
        for index, row in enumerate(rows, start=1):
            writer.writerow(
                {
                    "id": index,
                    "app": row["app"],
                    "text": row["text"],
                    "stars": row["stars"],
                    "thumbs_up": row["thumbs_up"],
                    "at": row["at"],
                }
            )

    stars: dict[int, int] = {}
    for row in rows:
        stars[row["stars"]] = stars.get(row["stars"], 0) + 1

    print()
    print(f"wrote {len(rows)} rows -> {OUT_CSV.relative_to(ROOT)}")
    print("by stars:", dict(sorted(stars.items())))
    print(f"average length: {sum(len(r['text']) for r in rows) / max(1, len(rows)):.0f} chars")


if __name__ == "__main__":
    main()
