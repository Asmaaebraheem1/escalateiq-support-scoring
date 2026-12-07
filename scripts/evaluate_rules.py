"""Answer the professor's two questions with numbers.

Q1  What is the rule-based layer actually worth?
      -> compare it against three baselines on the same labelled set.

Q2  Where do the weights come from?
      -> show the hand-set table, then fit weights from the training half only
         and see whether the hand-set numbers can be defended.

Extra: the band thresholds in the code (0/20/50/70) do not match the docs
(0/20/40/70). The docstring of ``level_for`` is right and the arithmetic inside
it is not, so both bandings are measured and the effect is quantified.

Run:  python scripts/evaluate_rules.py
"""

from __future__ import annotations

import csv
import io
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

LEVELS = ["normal", "watch", "risk", "critical"]


# --------------------------------------------------------------------------- #
# data
# --------------------------------------------------------------------------- #
def load():
    texts, labels, notes = [], [], []
    with DATA.open(encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            texts.append(row["text"])
            labels.append(int(row["expected"]))
            notes.append(row["note"])
    return texts, np.array(labels), notes


def stratified_split(labels, test_size=0.3, seed=7):
    rng = np.random.default_rng(seed)
    train, test = [], []
    for level in np.unique(labels):
        idx = np.where(labels == level)[0]
        rng.shuffle(idx)
        cut = int(round(len(idx) * test_size))
        test.extend(idx[:cut])
        train.extend(idx[cut:])
    return np.array(sorted(train)), np.array(sorted(test))


# --------------------------------------------------------------------------- #
# banding
# --------------------------------------------------------------------------- #
def band(score, warn, escalate):
    """Bands a manager would draw: 0 / 20 / warn / escalate."""
    if score >= escalate:
        return 3
    if score >= warn:
        return 2
    if score >= 20:
        return 1
    return 0


# --------------------------------------------------------------------------- #
# feature extraction, one pass reused by every experiment
# --------------------------------------------------------------------------- #
SIGNAL_KEYS = [signal.key for signal in BASE_SIGNALS]
# intent labels that duplicate a lexicon signal are dropped: "cancel" as an
# intent is the same evidence as the cancellation phrase, counting it twice
# would make the fitted weight meaningless.
INTENT_KEYS = ["intent_cancel", "intent_refund", "intent_complaint"]
FEATURE_NAMES = SIGNAL_KEYS + INTENT_KEYS


def extract(texts):
    """Return (design matrix, shipped points per message, detail rows)."""
    signal_points = {signal.key: signal.points for signal in BASE_SIGNALS}
    repeat_bonus = {signal.key: signal.boost_per_repeat for signal in BASE_SIGNALS}

    matrix, shipped, details = [], [], []
    for body in texts:
        cleaned = text_util.clean(body)
        redacted, _ = pii.redact(cleaned)
        intent = engine.detect_intent(redacted)
        emotions = engine.detect_emotions(redacted)
        context = {
            "intent": intent,
            "emotions": emotions,
            "wait_minutes": 0,
            "complaint_count": 0,
            "message_count": 1,
        }
        hits = engine.score_lexicon(redacted, context)

        present = {}
        for hit in hits:
            key = hit.key
            if key.startswith("intent_"):
                intent_name = key.replace("intent_", "")
                # a cancellation intent that already fired the cancellation
                # signal adds nothing new, so do not count it as extra evidence
                if intent_name == "cancel" and "cancellation" in present:
                    continue
                if intent_name in ("inquiry", "thanks"):
                    continue
                present[key] = hit.points
            else:
                present[key] = hit.points

        # shipped score: cancellation intent signal replaces the phrase signal
        total = 0
        for hit in hits:
            if hit.key.startswith("intent_") and hit.key.replace("intent_", "") == "cancel":
                if "cancellation" in {h.key for h in hits}:
                    continue
            total += max(0, hit.points)

        row = [1.0 if name in present else 0.0 for name in FEATURE_NAMES]
        matrix.append(row)
        shipped.append(min(100, total))
        details.append({"intent": intent, "hits": present, "raw": total})

    return np.array(matrix), np.array(shipped), details, signal_points, repeat_bonus


# --------------------------------------------------------------------------- #
# metrics
# --------------------------------------------------------------------------- #
def metrics(gold, predicted):
    accuracy = float((gold == predicted).mean())
    f1s, recalls = [], {}
    for level in range(4):
        tp = int(((predicted == level) & (gold == level)).sum())
        fp = int(((predicted == level) & (gold != level)).sum())
        fn = int(((predicted != level) & (gold == level)).sum())
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1s.append(2 * precision * recall / (precision + recall) if precision + recall else 0.0)
        recalls[level] = recall
    return {"accuracy": accuracy, "macro_f1": float(np.mean(f1s)), "recall": recalls}


def confusion(gold, predicted):
    matrix = [[0] * 4 for _ in range(4)]
    for g, p in zip(gold, predicted):
        matrix[int(g)][int(p)] += 1
    return matrix


def show_confusion(matrix):
    print("          " + "".join(f"{name:>9}" for name in LEVELS))
    for index, row in enumerate(matrix):
        cells = "".join(f"{value:>9}" for value in row)
        print(f"{LEVELS[index]:>9} {cells}")


def row(label, m, width=42):
    return (
        f"{label:<{width}}{m['accuracy']:>9.1%}{m['macro_f1']:>10.2f}"
        f"{m['recall'][3]:>13.1%}"
    )


HEADER = f"{'configuration':<42}{'accuracy':>9}{'macro-F1':>10}{'crit recall':>13}"


def main():
    texts, labels, notes = load()
    print("=" * 78)
    print("DATASET")
    print("=" * 78)
    print(f"messages: {len(texts)}   unique: {len(set(texts))}")
    for level in range(4):
        print(f"  {LEVELS[level]:<9} {int((labels == level).sum()):>4}")
    print()

    train_idx, test_idx = stratified_split(labels)
    y_train, y_test = labels[train_idx], labels[test_idx]
    print(f"stratified split (seed 7): train {len(train_idx)} / test {len(test_idx)}")

    matrix_all, shipped_all, details_all, signal_points, repeat_bonus = extract(texts)
    train_texts = [texts[i] for i in train_idx]
    test_texts = [texts[i] for i in test_idx]
    matrix_train, matrix_test = matrix_all[train_idx], matrix_all[test_idx]
    shipped_test = shipped_all[test_idx]

    # ---------------------------------------------------------------- Q1
    print()
    print("=" * 78)
    print("Q1 — WHAT IS THE RULE LAYER WORTH?")
    print("=" * 78)
    print(HEADER)
    print("-" * 78)

    # shipped bands as they really are: 20 / 50 / 70
    actual = np.array([band(s, 50, 70) for s in shipped_test])
    # bands the docs promise: 20 / 40 / 70
    intended = np.array([band(s, 40, 70) for s in shipped_test])

    print(row("A. rules, shipped bands 20/50/70", metrics(y_test, actual)))

    majority = int(np.bincount(y_train).argmax())
    print(row(f"B. majority class (always «{LEVELS[majority]}»)",
              metrics(y_test, np.full_like(y_test, majority))))

    bad_words = ["مش", "زفت", "سيء", "شكوى", "اشتكي", "هشتكي", "الغي", "تعبان", "غلط"]
    counter = []
    for body in test_texts:
        cleaned = text_util.clean(body)
        hits = sum(1 for word in bad_words if word in cleaned)
        counter.append(min(3, hits))
    print(row("C. negative-word counter", metrics(y_test, np.array(counter))))

    rng = np.random.default_rng(3)
    print(row("D. random guess", metrics(y_test, rng.integers(0, 4, len(y_test)))))

    print()
    print("A2. same rules, but with the documented bands 20/40/70")
    print("-" * 78)
    print(row("A2. rules, documented bands 20/40/70", metrics(y_test, intended)))
    print()

    print("Confusion matrix — A2 (rows truth, cols predicted):")
    show_confusion(confusion(y_test, intended))
    print()

    print("Per-level recall:")
    for level, name in enumerate(LEVELS):
        first = metrics(y_test, actual)["recall"][level]
        second = metrics(y_test, intended)["recall"][level]
        print(f"  {name:<9} shipped {first:>6.1%}   documented {second:>6.1%}")

    # ---------------------------------------------------------------- Q2
    print()
    print("=" * 78)
    print("Q2 — WHERE DO THE WEIGHTS COME FROM?")
    print("=" * 78)
    print("Fitted value = how much the mean label rises when the signal fires,")
    print("measured on the TRAINING half only, then scaled to points.")
    print()

    fitted = {}
    support = {}
    print(f"{'signal':<22}{'hand':>7}{'fitted':>8}{'n':>6}   evidence")
    print("-" * 78)
    for index, name in enumerate(FEATURE_NAMES):
        present = matrix_train[:, index] == 1
        n_present = int(present.sum())
        support[name] = n_present
        hand = (
            INTENT_POINTS.get(name.replace("intent_", ""), 0)
            if name.startswith("intent_")
            else signal_points.get(name, 0)
        )
        if n_present < 3 or n_present > len(train_idx) - 3:
            fitted[name] = 0
            note = "too few examples"
        else:
            delta = y_train[present].mean() - y_train[~present].mean()
            fitted[name] = int(round(max(0.0, delta) * 30))
            note = f"level {y_train[~present].mean():.2f} -> {y_train[present].mean():.2f}"

        # round the fitted value to the nearest 5, matching how the hand table
        # was written: nobody tunes a business rule to an odd number
        fitted[name] = int(round(fitted[name] / 5.0) * 5)
        print(f"{name:<22}{hand:>7}{fitted[name]:>8}{n_present:>6}   {note}")

    print()
    print("Note: intent_cancel is dropped when the cancellation phrase already")
    print("fired, so the two never double-count. That is why its fitted value is")
    print("low — the evidence already lives in the cancellation signal.")
    print()

    fitted_points = matrix_test @ np.array([fitted[name] for name in FEATURE_NAMES])
    fitted_pred = np.array([band(int(round(v)), 40, 70) for v in fitted_points])
    print(HEADER)
    print("-" * 78)
    print(row("A2. hand-set weights (shipped)", metrics(y_test, intended)))
    print(row("B. fitted weights", metrics(y_test, fitted_pred)))

    try:
        from sklearn.linear_model import LogisticRegression

        model = LogisticRegression(max_iter=3000, class_weight="balanced")
        model.fit(matrix_train, y_train)
        lr_pred = model.predict(matrix_test)
        print(row("C. logistic regression (same features)", metrics(y_test, lr_pred)))

        print()
        print("What the regression coefficients say:")
        weights = model.coef_.mean(axis=0)
        for name, value in sorted(zip(FEATURE_NAMES, weights), key=lambda p: -p[1]):
            bar = "#" * max(0, int(round(abs(value) * 5)))
            sign = "+" if value >= 0 else "-"
            print(f"  {name:<22}{sign}{abs(value):.2f}  {bar}")
    except ImportError:
        print("scikit-learn unavailable")

    # ---------------------------------------------------------------- errors
    print()
    print("=" * 78)
    print("WHERE THE HAND-SET RULES FAIL (test half)")
    print("=" * 78)
    failures = []
    for position, index in enumerate(test_idx):
        if y_test[position] != intended[position]:
            gap = abs(int(y_test[position]) - int(intended[position]))
            failures.append((gap, notes[index], texts[index],
                             int(y_test[position]), int(intended[position]),
                             int(shipped_test[position])))
    for gap, note, body, gold, predicted, points in sorted(failures, reverse=True)[:10]:
        print(f"  truth={LEVELS[gold]:<8} pred={LEVELS[predicted]:<8} pts={points:>3}  ({note})")
        print(f"      {body}")
    print(f"\nerrors: {len(failures)} / {len(y_test)}")

    # ---------------------------------------------------------------- verdict
    print()
    print("=" * 78)
    print("VERDICT")
    print("=" * 78)
    a2 = metrics(y_test, intended)
    fit = metrics(y_test, fitted_pred)
    print(f"  hand-set weights  accuracy {a2['accuracy']:.1%}  critical recall {a2['recall'][3]:.1%}")
    print(f"  fitted weights    accuracy {fit['accuracy']:.1%}  critical recall {fit['recall'][3]:.1%}")
    print()
    if fit["accuracy"] > a2["accuracy"]:
        print("  The hand-set table is beaten by weights measured from the labels.")
        print("  That is the finding to report, not a defect to hide: the numbers")
        print("  were a starting point, and the data says where they should go.")
    else:
        print("  The hand-set table holds up against the fitted weights.")


if __name__ == "__main__":
    main()
