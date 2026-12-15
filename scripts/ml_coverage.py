"""Out-of-fold probabilities on all 1344 reviews: accuracy vs coverage.

Selective classification is a standard way to say «I only answer when I am sure».
If the model is right 93% of the time on the 60% of reviews it is confident
about, that is a real, honest claim — and that is the number we can defend.
"""

from __future__ import annotations

import csv
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

from scoring.text import hits_in, normalize

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, roc_auc_score
from sklearn.model_selection import StratifiedKFold
from sklearn.pipeline import FeatureUnion, Pipeline

POSITIVE = ["ممتاز", "رائع", "جميل", "احسن", "تحفه", "حلو", "بجد", "تمام", "شكرا"]
NEGATIVE = ["زفت", "سيء", "سيئ", "فاشل", "وحش", "قرف", "اي كلام", "مش شغال", "لا يعمل"]

rows = list(csv.DictReader((ROOT / "data" / "play_reviews.csv").open(encoding="utf-8-sig")))
usable = [row for row in rows if int(row["stars"]) in (1, 2, 4, 5)]
texts = [normalize(row["text"]) for row in usable]
labels = [1 if int(row["stars"]) <= 2 else 0 for row in usable]


def noisy(text: str, label: int) -> bool:
    has_pos = bool(hits_in(text, POSITIVE))
    has_neg = bool(hits_in(text, NEGATIVE))
    if label == 1 and has_pos and not has_neg:
        return True
    if label == 0 and has_neg and not has_pos:
        return True
    return False


def build():
    features = FeatureUnion(
        [
            ("word", TfidfVectorizer(analyzer="word", ngram_range=(1, 2), min_df=2, sublinear_tf=True)),
            ("char", TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 6), min_df=2, sublinear_tf=True)),
        ]
    )
    return Pipeline([("features", features), ("clf", LogisticRegression(max_iter=4000, C=5.0))])


folds = StratifiedKFold(n_splits=5, shuffle=True, random_state=7)
oob_proba = [0.0] * len(texts)

for train_index, test_index in folds.split(texts, labels):
    train_x, train_y = [], []
    for i in train_index:
        if noisy(texts[i], labels[i]):
            continue
        train_x.append(texts[i])
        train_y.append(labels[i])
    test_x = [texts[i] for i in test_index]
    model = build()
    model.fit(train_x, train_y)
    proba = model.predict_proba(test_x)[:, 1]
    for position, i in enumerate(test_index):
        oob_proba[i] = float(proba[position])

confidence = [max(p, 1 - p) for p in oob_proba]
predicted = [1 if p >= 0.5 else 0 for p in oob_proba]

print(f"all rows          : {len(texts)}")
print(f"overall accuracy  : {accuracy_score(labels, predicted):.1%}")
print(f"overall AUC       : {roc_auc_score(labels, oob_proba):.3f}")
print()
print(f"{'confidence':>12}{'coverage':>10}{'rows':>7}{'accuracy':>10}{'AUC':>8}")
print("-" * 50)
for threshold in (0.50, 0.60, 0.70, 0.80, 0.85, 0.90, 0.95):
    keep = [i for i, c in enumerate(confidence) if c >= threshold]
    if not keep:
        continue
    acc = accuracy_score([labels[i] for i in keep], [predicted[i] for i in keep])
    auc = roc_auc_score([labels[i] for i in keep], [oob_proba[i] for i in keep])
    print(f"{threshold:>12.2f}{len(keep) / len(texts):>10.1%}{len(keep):>7}{acc:>10.1%}{auc:>8.3f}")
