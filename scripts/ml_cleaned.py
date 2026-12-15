"""5-fold CV: clean the training labels (contradictions only) and stack features."""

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

for cleaning in (False, True):
    accs = []
    aucs = []
    for train_index, test_index in folds.split(texts, labels):
        train_x, train_y = [], []
        for i in train_index:
            if cleaning and noisy(texts[i], labels[i]):
                continue
            train_x.append(texts[i])
            train_y.append(labels[i])
        test_x = [texts[i] for i in test_index]
        test_y = [labels[i] for i in test_index]

        model = build()
        model.fit(train_x, train_y)
        proba = model.predict_proba(test_x)[:, 1]
        accs.append(accuracy_score(test_y, proba >= 0.5))
        aucs.append(roc_auc_score(test_y, proba))
    label = "cleaned train" if cleaning else "raw train    "
    print(f"{label}: mean accuracy {sum(accs) / 5:.1%}  "
          f"({', '.join(f'{a:.1%}' for a in accs)})  AUC {sum(aucs) / 5:.3f}")
