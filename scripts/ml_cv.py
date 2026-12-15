"""5-fold cross-validation of the blend on all 1344 reviews.

A single 80/20 split can land on 89% or 91% by luck. Cross-validation reports
the mean over five different held-out folds, which is the number to defend.
"""

from __future__ import annotations

import csv
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

from scoring.text import normalize

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, roc_auc_score
from sklearn.model_selection import StratifiedKFold
from sklearn.naive_bayes import ComplementNB
from sklearn.pipeline import Pipeline

rows = list(csv.DictReader((ROOT / "data" / "play_reviews.csv").open(encoding="utf-8-sig")))
usable = [row for row in rows if int(row["stars"]) in (1, 2, 4, 5)]
texts = [normalize(row["text"]) for row in usable]
labels = [1 if int(row["stars"]) <= 2 else 0 for row in usable]

MODELS = {
    "char2-6": Pipeline(
        [
            ("tfidf", TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 6), min_df=2, sublinear_tf=True)),
            ("clf", LogisticRegression(max_iter=4000, C=5.0)),
        ]
    ),
    "char3-5": Pipeline(
        [
            ("tfidf", TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), min_df=2, sublinear_tf=True)),
            ("clf", LogisticRegression(max_iter=4000, C=5.0)),
        ]
    ),
    "word1-2": Pipeline(
        [
            ("tfidf", TfidfVectorizer(analyzer="word", ngram_range=(1, 2), min_df=2, sublinear_tf=True)),
            ("clf", LogisticRegression(max_iter=4000, C=5.0)),
        ]
    ),
    "word1-1": Pipeline(
        [
            ("tfidf", TfidfVectorizer(analyzer="word", ngram_range=(1, 1), min_df=2, sublinear_tf=True)),
            ("clf", LogisticRegression(max_iter=4000, C=5.0)),
        ]
    ),
    "char+word": Pipeline(
        [
            (
                "tfidf",
                TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 5), min_df=2, sublinear_tf=True),
            ),
            ("clf", LogisticRegression(max_iter=4000, C=5.0)),
        ]
    ),
}

folds = StratifiedKFold(n_splits=5, shuffle=True, random_state=7)

scores: dict[str, list[float]] = {name: [] for name in MODELS}
blend_scores: list[float] = []
blend_aucs: list[float] = []

for fold, (train_index, test_index) in enumerate(folds.split(texts, labels), start=1):
    train_x = [texts[i] for i in train_index]
    test_x = [texts[i] for i in test_index]
    train_y = [labels[i] for i in train_index]
    test_y = [labels[i] for i in test_index]

    fold_probas = []
    for name, model in MODELS.items():
        model.fit(train_x, train_y)
        proba = model.predict_proba(test_x)[:, 1]
        fold_probas.append(proba)
        scores[name].append(accuracy_score(test_y, proba >= 0.5))

    blend = sum(fold_probas) / len(fold_probas)
    # threshold 0.50 kept — nothing tuned on the fold
    blend_scores.append(accuracy_score(test_y, blend >= 0.5))
    blend_aucs.append(roc_auc_score(test_y, blend))

print("5-fold CV — single models (threshold 0.50):")
for name, values in scores.items():
    mean = sum(values) / len(values)
    spread = (max(values) - min(values)) / 2
    print(f"  {name:<12} mean accuracy {mean:>5.1%}  ±{spread:.1%}")

print()
mean = sum(blend_scores) / len(blend_scores)
print(f"blend of {len(MODELS)} models : {mean:.1%}  (folds: "
      + ", ".join(f"{value:.1%}" for value in blend_scores) + ")")
print(f"blend AUC           : {sum(blend_aucs) / len(blend_aucs):.3f}")
print(f"rows                : {len(texts)}")

# what the rules engine gets on the same folds
import bootstrap

bootstrap.ensure_ai_importable()
from services import scoring_service

engine_scores = []
for train_index, test_index in folds.split(texts, labels):
    test_y = [labels[i] for i in test_index]
    points = [scoring_service.score_only(texts[i])["points"] for i in test_index]
    engine_scores.append(accuracy_score(test_y, [p >= 20 for p in points]))
print(f"rules engine        : {sum(engine_scores) / len(engine_scores):.1%}")
