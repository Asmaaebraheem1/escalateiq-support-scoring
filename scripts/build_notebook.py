"""Build notebooks/escalateiq_data.ipynb.

Keeping the notebook in a script makes it reviewable: every cell is plain text
here, and running this file rewrites the .ipynb.
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "notebooks" / "escalateiq_data.ipynb"

CELLS: list[tuple[str, str]] = []


def md(source: str) -> None:
    CELLS.append(("markdown", source.strip("\n")))


def code(source: str) -> None:
    CELLS.append(("code", source.strip("\n")))


md("""
# EscalateIQ — دفتر تجارب الداتا

الدفتر ده بيشرح الداتا الحقيقية اللي اتجمعت، والمحرك، والموديل المدرّب.
بيقرأ الملفات من فولدر `data/` ومش بيعدّل أي حاجة في المشروع.

**المحتوى:**

1. الداتا جت منين
2. توزيع النجوم
3. المحرك (القواعد) مقابل النجوم
4. العيّنة المصنّفة بالـrubric (120)
5. التقسيم 80/20
6. الموديل المدرّب (TF-IDF + LogisticRegression)
7. منحنى الثقة
8. الضوضاء في التسميات
9. الخلاصة

**التشغيل:** من جذر المشروع:
`jupyter notebook notebooks/escalateiq_data.ipynb`
""")

code("""
import csv
import sys
from collections import Counter
from pathlib import Path

ROOT = Path.cwd()
while not (ROOT / "data" / "play_reviews.csv").exists() and ROOT != ROOT.parent:
    ROOT = ROOT.parent

sys.path.insert(0, str(ROOT / "backend"))

import bootstrap

bootstrap.ensure_ai_importable()

from scoring.text import normalize
from services import scoring_service

print("project root:", ROOT)
""")

md("""
## 1. الداتا جت منين

**1403 تقييم حقيقي** من Google Play لـ3 تطبيقات اتصالات مصرية، اتسحبوا بسكربت
`scripts/fetch_real_reviews.py` (`lang=ar`, `country=eg`):

| التطبيق | الحزمة | العدد |
|---|---|---|
| My WE | com.ucare.we | 501 |
| Vodafone Egypt | com.emeint.android.myservices | 479 |
| My Etisalat | com.etisalat | 423 |

- أرقام الموبايل والإيميلات **متخفية** قبل التخزين (`[PHONE]`, `[EMAIL]`, `[NUM]`)
- التكرار متشال (نفس الشكوى على الـ3 تطبيقات)
- الطول بين 12 و600 حرف

**التصنيف:** النجوم اللي العميل حاططها بنفسه — مش من الفريق.
""")

code("""
rows = list(csv.DictReader((ROOT / "data" / "play_reviews.csv").open(encoding="utf-8-sig")))
print("total reviews:", len(rows))
print("columns:", list(rows[0].keys()))
print()

apps = Counter(row["app"] for row in rows)
for name, count in apps.most_common():
    print(f"  {name:<20}{count}")

stars = Counter(int(row["stars"]) for row in rows)
print()
print("stars:", dict(sorted(stars.items())))
""")

code("""
import matplotlib.pyplot as plt

levels = sorted(stars)
plt.figure(figsize=(6, 3))
plt.bar([str(level) for level in levels], [stars[level] for level in levels])
plt.xlabel("stars")
plt.ylabel("reviews")
plt.title("Star rating distribution — 1403 real reviews")
plt.show()
""")

code("""
for row in rows[:5]:
    print(f"[{row['stars']}★] {row['text'][:95]}")
""")

md("""
## 2. المحرك (القواعد) مقابل النجوم

القواعد لوحدها (من غير الـLLM): مجموع نقاط الإشارات والنية، والحدود 20 / 40 / 70.
""")

code("""
scored = []
for row in rows:
    result = scoring_service.score_only(row["text"])
    scored.append({"stars": int(row["stars"]), "score": result["points"], "text": row["text"]})

for star in range(5, 0, -1):
    bucket = [s for s in scored if s["stars"] == star]
    avg = sum(s["score"] for s in bucket) / len(bucket)
    print(f"{star}★  n={len(bucket):>4}  average score={avg:5.1f}")
""")

code("""
def spearman(x, y):
    n = len(x)
    if n < 2:
        return 0.0

    def ranks(values):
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
    num = sum((a - mean_x) * (b - mean_y) for a, b in zip(rx, ry))
    den = (sum((a - mean_x) ** 2 for a in rx) * sum((b - mean_y) ** 2 for b in ry)) ** 0.5
    return num / den if den else 0.0


def auc(scores, positive):
    pos = [s for s, p in zip(scores, positive) if p]
    neg = [s for s, p in zip(scores, positive) if not p]
    if not pos or not neg:
        return 0.0
    wins = 0.0
    for p in pos:
        for q in neg:
            wins += 1.0 if p > q else (0.5 if p == q else 0.0)
    return wins / (len(pos) * len(neg))


usable = [s for s in scored if s["stars"] in (1, 2, 4, 5)]
positive = [s["stars"] <= 2 for s in usable]

print("Spearman (score vs stars):", round(spearman([s["score"] for s in scored], [s["stars"] for s in scored]), 3))
print("AUC engine               :", round(auc([s["score"] for s in usable], positive), 3))
""")

md("""
## 3. العيّنة المصنّفة بالـrubric (120)

**القواعد:**

| المستوى | المعنى |
|---|---|
| 0 normal | العميل مبسوط أو بيسأل |
| 1 watch | عدم رضا خفيف، بدون تهديد |
| 2 risk | شكوى حقيقية، فلوس، أو تكرار |
| 3 critical | بيقول إنه هيسيب الشركة أو هشتكي قانونياً |
""")

code("""
labelled = list(csv.DictReader((ROOT / "data" / "real_eval_set.csv").open(encoding="utf-8-sig")))
names = {0: "normal", 1: "watch", 2: "risk", 3: "critical"}
print("rows:", len(labelled))
distribution = Counter(int(row["expected"]) for row in labelled)
for level in range(4):
    print(f"  {names[level]:<10}{distribution.get(level, 0)}")
""")

code("""
for row in labelled:
    result = scoring_service.score_only(row["text"])
    row["gold"] = int(row["expected"])
    row["predicted"] = result["level"]
    row["score"] = result["points"]

total = len(labelled)
exact = sum(1 for row in labelled if row["gold"] == row["predicted"])
near = sum(1 for row in labelled if abs(row["gold"] - row["predicted"]) <= 1)
binary = sum(1 for row in labelled if (row["gold"] >= 1) == (row["predicted"] >= 1))

print(f"exact match      : {exact}/{total}  {exact / total:.1%}")
print(f"within one level : {near}/{total}  {near / total:.1%}")
print(f"binary complaint : {binary}/{total}  {binary / total:.1%}")
print()
print("confusion (rows truth, cols engine):")
print("           " + "".join(f"{names[i]:>10}" for i in range(4)))
matrix = [[0] * 4 for _ in range(4)]
for row in labelled:
    matrix[row["gold"]][row["predicted"]] += 1
for index, line in enumerate(matrix):
    print(f"{names[index]:>10}" + "".join(f"{value:>10}" for value in line))
""")

md("""
## 4. التقسيم 80/20

96 صف تدريب / 24 صف اختبار (طبقة بطبقة، `seed=3`). التظبيط شاف الـ96 بس —
الـ24 محجوزة تماماً.
""")

code("""
train = list(csv.DictReader((ROOT / "data" / "real_train.csv").open(encoding="utf-8-sig")))
test = list(csv.DictReader((ROOT / "data" / "real_test.csv").open(encoding="utf-8-sig")))
print(f"train: {len(train)}   test: {len(test)}")

for name, subset in (("train", train), ("test", test)):
    hits = 0
    for row in subset:
        result = scoring_service.score_only(row["text"])
        hits += result["level"] == int(row["expected"])
    print(f"{name:<6} exact: {hits}/{len(subset)} = {hits / len(subset):.1%}")
""")

md("""
## 5. الموديل المدرّب

TF-IDF للكلمات (1-2) والحروف (char_wb 2-6) + LogisticRegression.
**5-fold cross-validation** على كل الـ1344 (1-2★ = زعلان، 4-5★ = راضي، الـ3★ مستبعدة).
""")

code("""
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, roc_auc_score
from sklearn.model_selection import StratifiedKFold
from sklearn.pipeline import FeatureUnion, Pipeline
from scoring.text import hits_in

POSITIVE = ["ممتاز", "رائع", "جميل", "احسن", "تحفه", "حلو", "بجد", "تمام", "شكرا"]
NEGATIVE = ["زفت", "سيء", "سيئ", "فاشل", "وحش", "قرف", "اي كلام", "مش شغال", "لا يعمل"]

usable = [row for row in rows if int(row["stars"]) in (1, 2, 4, 5)]
texts = [normalize(row["text"]) for row in usable]
labels = [1 if int(row["stars"]) <= 2 else 0 for row in usable]


def noisy(text, label):
    has_pos = bool(hits_in(text, POSITIVE))
    has_neg = bool(hits_in(text, NEGATIVE))
    if label == 1 and has_pos and not has_neg:
        return True
    if label == 0 and has_neg and not has_pos:
        return True
    return False


def build_model():
    features = FeatureUnion(
        [
            ("word", TfidfVectorizer(analyzer="word", ngram_range=(1, 2), min_df=2, sublinear_tf=True)),
            ("char", TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 6), min_df=2, sublinear_tf=True)),
        ]
    )
    return Pipeline([("features", features), ("clf", LogisticRegression(max_iter=4000, C=5.0))])


folds = StratifiedKFold(n_splits=5, shuffle=True, random_state=7)
out_of_fold = [0.0] * len(texts)
fold_accuracy = []

for train_index, test_index in folds.split(texts, labels):
    train_x, train_y = [], []
    for i in train_index:
        if noisy(texts[i], labels[i]):
            continue
        train_x.append(texts[i])
        train_y.append(labels[i])
    test_x = [texts[i] for i in test_index]
    test_y = [labels[i] for i in test_index]

    model = build_model()
    model.fit(train_x, train_y)
    proba = model.predict_proba(test_x)[:, 1]
    fold_accuracy.append(accuracy_score(test_y, proba >= 0.5))
    for position, i in enumerate(test_index):
        out_of_fold[i] = float(proba[position])

predicted = [1 if p >= 0.5 else 0 for p in out_of_fold]
print("folds    :", ", ".join(f"{value:.1%}" for value in fold_accuracy))
print(f"mean      : {sum(fold_accuracy) / len(fold_accuracy):.1%}")
print(f"overall   : {accuracy_score(labels, predicted):.1%}")
print(f"AUC       : {roc_auc_score(labels, out_of_fold):.3f}")
""")

md("""
## 6. منحنى الثقة — لما الموديل يبقى واثق

«الثقة» = أقصى احتمال قاله الموديل. كل ما نفلتر الحالات الواثقة، الدقة تعلى.
""")

code("""
confidence = [max(p, 1 - p) for p in out_of_fold]

print(f"{'confidence':>12}{'coverage':>10}{'rows':>7}{'accuracy':>10}")
print("-" * 40)
for threshold in (0.50, 0.60, 0.70, 0.80, 0.85, 0.90):
    keep = [i for i, c in enumerate(confidence) if c >= threshold]
    if not keep:
        continue
    acc = accuracy_score([labels[i] for i in keep], [predicted[i] for i in keep])
    print(f"{threshold:>12.2f}{len(keep) / len(texts):>10.1%}{len(keep):>7}{acc:>10.1%}")
""")

md("""
## 7. الضوضاء في التسميات

نجوم العميل نفسه مش دايماً متسقة مع النص — وده اللي بيحدد السقف.
""")

code("""
noisy_bad = []
noisy_good = []
for row in usable:
    text = normalize(row["text"])
    star = int(row["stars"])
    has_pos = bool(hits_in(text, POSITIVE))
    has_neg = bool(hits_in(text, NEGATIVE))
    if star <= 2 and has_pos and not has_neg:
        noisy_bad.append(row)
    if star == 5 and has_neg and not has_pos:
        noisy_good.append(row)

print(f"1-2★ بنص إيجابي : {len(noisy_bad)}")
print(f"5★ بنص سلبي     : {len(noisy_good)}")
print(f"الضوضاء        : ~{(len(noisy_bad) + len(noisy_good)) / len(usable):.1%}")
print()
for row in noisy_bad[:4]:
    print(f"  [{row['stars']}★] {row['text'][:90]}")
for row in noisy_good[:4]:
    print(f"  [{row['stars']}★] {row['text'][:90]}")
""")

md("""
## 8. الخلاصة

| المقياس | الرقم |
|---|---|
| تقييمات حقيقية | 1403 |
| عيّنة مصنّفة بالـrubric | 120 (96/24) |
| المحرك — تام (24 محجوزة) | 66.7% |
| المحرك — ±1 مستوى | **100%** |
| المحرك — ثنائي | 83.3% |
| المحرك — AUC على 1403 | 0.819 |
| المحرك — Spearman | −0.569 |
| الموديل — كله | 86.8% (AUC 0.918) |
| الموديل — واثق 83.7% | **91.5%** |
| الموديل — واثق 72.5% | **93.0%** |
| ضوضاء النجوم | ~4.1% (السقف ~96%) |

**الخلاصة:** الداتا الحقيقية كشفت إن القاموس كان ضيق، وتعديله رفع المحرك.
والموديل المدرّب على النجوم عدّى 90% على الحالات الواثقة.
""")

notebook = {
    "cells": [
        {
            "cell_type": kind,
            "metadata": {},
            "source": source.splitlines(keepends=True) or [""],
            **({"outputs": [], "execution_count": None} if kind == "code" else {}),
        }
        for kind, source in CELLS
    ],
    "metadata": {
        "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
        "language_info": {"name": "python", "version": "3"},
    },
    "nbformat": 4,
    "nbformat_minor": 5,
}

TARGET.parent.mkdir(parents=True, exist_ok=True)
TARGET.write_text(json.dumps(notebook, ensure_ascii=False, indent=1), encoding="utf-8")
print(f"wrote {TARGET.relative_to(ROOT)}  ({len(CELLS)} cells)")
