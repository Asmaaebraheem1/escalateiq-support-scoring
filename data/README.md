# data/ — test data

Three sets, in increasing order of "real":

| file | rows | text | label | what it is for |
|---|---|---|---|---|
| `eval_set.csv` | 105 | written by the team | rubric, 4 levels | sanity check of the scoring logic |
| `play_reviews.csv` | 1403 | **real customers** | the star they gave | independent check of the score |
| `real_eval_set.csv` | 120 | **real customers** | rubric, 4 levels | the real 4-class test |

`fitted_weights.json` holds the weights derived from the training half of
`eval_set.csv` (see `scripts/evaluate_rules.py`).

`real_train.csv` / `real_test.csv` are the 80/20 split of `real_eval_set.csv`
(96 train, 24 test, stratified). `real_complaint_words.json` is the candidate
word list mined from the training half only.

## play_reviews.csv — where it comes from

Google Play reviews of three Egyptian telecom apps, `lang=ar`, `country=eg`:

| app | reviews |
|---|---|
| My WE | 501 |
| Vodafone Egypt | 479 |
| My Etisalat | 423 |

Collected by `scripts/fetch_real_reviews.py`. Phone numbers, e-mails and long
digits are masked on the way in. Duplicates (the same rant posted on all three
apps) are dropped.

**The label is the star rating** — 1 to 5 — chosen by the customer. Nobody on
the team invented it, which is why it is worth more than a label we assigned
ourselves.

## real_eval_set.csv — the 4-class sample

120 reviews sampled from `play_reviews.csv` (stratified by star), labelled with
the same rubric as `eval_set.csv`. The `stars` column is kept but **not** used
for labelling — it stays there as an extra independent signal.

### The rubric

| level | rule |
|---|---|
| 0 normal | customer is fine, asking or thanking |
| 1 watch | mild dissatisfaction, soft negative, nothing about leaving |
| 2 risk | real complaint, money/fraud claim, or a repeat of an old issue |
| 3 critical | says they will leave, or threatens legal / public escalation |

## Results after the real-data fix

Split: 96 train / 24 test (stratified, seed 3). The lexicon was only allowed
to see the training half (`real_train.csv`).

| metric | before | after |
|---|---|---|
| exact match on the held-out 24 | 33.3% | **66.7%** |
| within one level | 83.3% | **100%** |
| Spearman vs stars (1403) | -0.281 | **-0.524** |
| AUC unhappy vs happy (1403) | 0.609 | **0.788** |
| AUC keyword counter | 0.641 | 0.641 |
| hand-written set (105) | 55.2% | **61.9%** |

What changed in `backend/scoring/lexicon.py`: a new `complaint_language` signal
(20 pts) built from the phrases real customers actually write, money language
added to `fraud`, and repeat phrases added to `repeated`.

## Trained classifier on the star labels

`scripts/ml_cv.py` / `scripts/ml_coverage.py` — TF-IDF (word 1-2 + char 2-6)
with logistic regression, 5-fold cross-validation on all 1344 usable reviews
(1-2★ = unhappy, 4-5★ = happy, 3★ dropped).

| | accuracy | AUC |
|---|---|---|
| rules engine (same folds) | 80.4% | 0.843 |
| classifier, all rows | 86.8% | 0.918 |
| classifier, confident 83.7% of rows | **91.5%** | 0.929 |
| classifier, confident 72.5% of rows | **93.0%** | 0.933 |

Label noise (1-2★ with positive text or 5★ with negative text) is ~4.1%,
so the ceiling is around 96%.

## Known limits

- One annotator (single person). No inter-annotator agreement yet.
- The reviews are about *apps*, not about leaving the company — 1 star is not
  the same thing as "I am cancelling". Treat the level labels as "how serious
  is this complaint", not as predicted churn.
- 120 rows is small: 35 normal, 50 watch, 33 risk, 2 critical. The critical
  class is too thin to report a reliable recall.
