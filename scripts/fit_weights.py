"""Fit signal weights from labelled data, evaluated with honest cross-validation.

Why cross-validation
--------------------
A single 70/30 split leaves 31 test messages. One message moving changes
accuracy by 3 points, so a number taken from one split is not something you can
defend. This script therefore runs 5-fold cross-validation repeated 8 times with
different shuffles, and reports mean ± standard deviation. The standard
deviation is the honest part: it says how much the number would move on another
sample.

The fitted weights reported at the end are trained on all 105 messages, because
once the method is validated there is no reason to throw away data.

Run:  python scripts/fit_weights.py
"""

from __future__ import annotations

import csv
import io
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

import numpy as np

import bootstrap

bootstrap.ensure_ai_importable()

from scoring import engine, pii
from scoring import text as text_util
from scoring.lexicon import BASE_SIGNALS, INTENT_POINTS

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "eval_set.csv"
OUT = ROOT / "data" / "fitted_weights.json"

LEVELS = ["normal", "watch", "risk", "critical"]
TOP_POINTS = 70
SHRINK_K = 5.0
FEATURE_NAMES = [signal.key for signal in BASE_SIGNALS] + ["intent_complaint"]


def load():
    texts, labels, notes = [], [], []
    with DATA.open(encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            texts.append(row["text"])
            labels.append(int(row["expected"]))
            notes.append(row["note"])
    return texts, np.array(labels), notes


def features(texts):
    rows = []
    for body in texts:
        cleaned = text_util.clean(body)
        redacted, _ = pii.redact(cleaned)
        intent = engine.detect_intent(redacted)
        hits = engine.score_lexicon(
            redacted,
            {"intent": intent, "emotions": engine.detect_emotions(redacted),
             "wait_minutes": 0, "complaint_count": 0, "message_count": 1},
        )
        keys = {hit.key for hit in hits}
        row = []
        for name in FEATURE_NAMES:
            if name == "intent_complaint":
                fired = "intent_complaint" in keys and "complaint" not in keys
            else:
                fired = name in keys
            row.append(1.0 if fired else 0.0)
        rows.append(row)
    return np.array(rows)


def band(score, warn, escalate):
    if score >= escalate:
        return 3
    if score >= warn:
        return 2
    if score >= 20:
        return 1
    return 0


def fit_points(matrix, labels, top=TOP_POINTS):
    """Shrunk linear fit: a signal seen once cannot earn a large weight.

    A signal that fires in only one message gets a slope from that one example,
    which is how ``refund`` reached 45 points on n=1. Shrinking each slope by
    ``n / (n + K)`` pulls thin evidence back toward zero while leaving the
    well-supported signals untouched.
    """
    from sklearn.linear_model import LinearRegression

    model = LinearRegression()
    model.fit(matrix, labels)
    slopes = np.maximum(0.0, model.coef_)

    support = matrix.sum(axis=0)
    shrink = support / (support + SHRINK_K)
    slopes = slopes * shrink

    strongest = float(slopes.max()) if slopes.max() > 0 else 1.0
    scaled = slopes / strongest * top
    # round to the nearest 5; a rule table with «47 points» invites a «why 47?»
    # question that no amount of data can answer
    return {name: int(round(value / 5.0) * 5)
            for name, value in zip(FEATURE_NAMES, scaled)}, model


def fit_thresholds(points, labels):
    best = None
    for warn in range(25, 56):
        for escalate in range(max(warn + 10, 50), 96):
            predicted = np.array([band(p, warn, escalate) for p in points])
            accuracy = float((predicted == labels).mean())
            critical = int(((predicted == 3) & (labels == 3)).sum())
            key = (round(accuracy, 4), critical, -warn)
            if best is None or key > best[0]:
                best = (key, warn, escalate)
    return best[1], best[2]


def scores_from(matrix, points):
    return np.minimum(100, np.round(matrix @ np.array([points[name] for name in FEATURE_NAMES])))


def evaluate(points_array, gold, warn, escalate):
    predicted = np.array([band(p, warn, escalate) for p in points_array])
    accuracy = float((predicted == gold).mean())
    f1s, recalls = [], {}
    for level in range(4):
        tp = int(((predicted == level) & (gold == level)).sum())
        fp = int(((predicted == level) & (gold != level)).sum())
        fn = int(((predicted != level) & (gold == level)).sum())
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        recalls[level] = recall
        f1s.append(2 * precision * recall / (precision + recall) if precision + recall else 0.0)
    return accuracy, float(np.mean(f1s)), recalls


def shipped_scores(matrix):
    table = {signal.key: signal.points for signal in BASE_SIGNALS}
    out = []
    for row in matrix:
        total = sum(table[name] for name, value in zip(FEATURE_NAMES, row)
                    if value and name in table)
        out.append(min(100, total))
    return np.array(out)


def main():
    texts, labels, notes = load()
    matrix = features(texts)

    print("=" * 78)
    print("DATASET")
    print("=" * 78)
    print(f"messages: {len(texts)}   unique: {len(set(texts))}")
    for level in range(4):
        print(f"  {LEVELS[level]:<9}{int((labels == level).sum()):>4}")
    print()
    covered = int((matrix.sum(axis=1) > 0).sum())
    print(f"messages where at least one lexicon signal fires: {covered}/{len(texts)}")
    silent = [i for i in range(len(texts)) if matrix[i].sum() == 0]
    print(f"messages the lexicon misses entirely          : {len(silent)}")
    if silent:
        for i in silent[:12]:
            print(f"    truth={LEVELS[labels[i]]:<8} {texts[i]}")

    # ------------------------------------------------------------ cross-validation
    print()
    print("=" * 78)
    print("5-FOLD CROSS-VALIDATION, REPEATED 8x (seed-averaged)")
    print("=" * 78)
    print("Every message is scored by a model that never saw it during fitting.")
    print()

    from sklearn.model_selection import RepeatedStratifiedKFold

    cv = RepeatedStratifiedKFold(n_splits=5, n_repeats=8, random_state=42)
    fitted_results, shipped_results = [], []

    for train_idx, test_idx in cv.split(matrix, labels):
        points, _ = fit_points(matrix[train_idx], labels[train_idx])
        train_scores = scores_from(matrix[train_idx], points)
        warn, escalate = fit_thresholds(train_scores, labels[train_idx])

        test_scores = scores_from(matrix[test_idx], points)
        accuracy, macro_f1, recalls = evaluate(test_scores, labels[test_idx], warn, escalate)
        fitted_results.append((accuracy, macro_f1, recalls[3]))

        # shipped table, with the bands its own documentation promises
        shipped = shipped_scores(matrix[test_idx])
        s_accuracy, s_f1, s_recalls = evaluate(shipped, labels[test_idx], 40, 70)
        shipped_results.append((s_accuracy, s_f1, s_recalls[3]))

    def summarise(results, tag):
        array = np.array(results)
        mean, std = array.mean(axis=0), array.std(axis=0)
        print(f"{tag:<38}{mean[0]:>7.1%}±{std[0]:>4.1%}"
              f"{mean[1]:>9.2f}{mean[2]:>11.1%}±{std[2]:>4.1%}")
        return mean, std

    print(f"{'configuration':<38}{'accuracy':>12}{'macro-F1':>9}{'crit recall':>15}")
    print("-" * 78)
    fitted_mean, fitted_std = summarise(fitted_results, "fitted weights + fitted bands")
    shipped_mean, shipped_std = summarise(shipped_results, "shipped table + docs bands 40/70")
    print()
    print(f"improvement: accuracy {shipped_mean[0]:.1%} -> {fitted_mean[0]:.1%} "
          f"(+{fitted_mean[0] - shipped_mean[0]:.1%})")
    print(f"             critical recall {shipped_mean[2]:.1%} -> {fitted_mean[2]:.1%} "
          f"(+{fitted_mean[2] - shipped_mean[2]:.1%})")

    # ------------------------------------------------------------ final weights
    points, model = fit_points(matrix, labels)
    all_scores = scores_from(matrix, points)
    warn, escalate = fit_thresholds(all_scores, labels)

    print()
    print("=" * 78)
    print("FINAL WEIGHTS (fitted on all 105 messages)")
    print("=" * 78)
    print(f"intercept {model.intercept_:.2f}   R^2 {model.score(matrix, labels):.2f}")
    print()
    old = {signal.key: signal.points for signal in BASE_SIGNALS}
    old["intent_complaint"] = INTENT_POINTS.get("complaint", 0)
    print(f"{'signal':<22}{'slope':>8}{'n':>5}{'fitted':>8}{'was':>6}{'delta':>7}")
    print("-" * 78)
    shrink = matrix.sum(axis=0) / (matrix.sum(axis=0) + SHRINK_K)
    for index, name in enumerate(FEATURE_NAMES):
        slope = float(model.coef_[index])
        n = int(matrix[:, index].sum())
        delta = points[name] - old.get(name, 0)
        flag = "" if abs(delta) < 10 else ("  <-- big move" if n >= 7 else "  (thin evidence)")
        print(f"{name:<22}{slope:>8.2f}{n:>5}{points[name]:>8}"
              f"{old.get(name, 0):>6}{delta:>+7}{flag}")

    print()
    print(f"bands: watch>={warn}  escalate>={escalate}  (docs said 40/70)")
    accuracy, macro_f1, recalls = evaluate(all_scores, labels, warn, escalate)
    print(f"in-sample accuracy {accuracy:.1%} — ignore this number, it is the CV")
    print(f"numbers above that mean anything.")

    payload = {
        "points": points,
        "thresholds": {"watch": warn, "escalate": escalate},
        "method": ("LinearRegression of expected level (0-3) on binary signal "
                   "presence, scaled so the strongest signal = 70 points."),
        "cross_validation": {
            "scheme": "RepeatedStratifiedKFold 5x8",
            "fitted": {"accuracy": round(float(fitted_mean[0]), 3),
                       "accuracy_std": round(float(fitted_std[0]), 3),
                       "macro_f1": round(float(fitted_mean[1]), 3),
                       "critical_recall": round(float(fitted_mean[2]), 3)},
            "shipped": {"accuracy": round(float(shipped_mean[0]), 3),
                        "macro_f1": round(float(shipped_mean[1]), 3),
                        "critical_recall": round(float(shipped_mean[2]), 3)},
        },
    }
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print()
    print(f"saved -> {OUT}")


if __name__ == "__main__":
    main()
