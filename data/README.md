# data/ — test data

Three sets, in increasing order of "real":

| file | rows | text | label | what it is for |
|---|---|---|---|---|
| `eval_set.csv` | 105 | written by the team | rubric, 4 levels | sanity check of the scoring logic |
| `play_reviews.csv` | 1403 | **real customers** | the star they gave | independent check of the score |
| `real_eval_set.csv` | 120 | **real customers** | rubric, 4 levels | the real 4-class test |

`fitted_weights.json` holds the weights derived from the training half of
`eval_set.csv` (see `scripts/evaluate_rules.py`).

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

## Known limits

- One annotator (single person). No inter-annotator agreement yet.
- The reviews are about *apps*, not about leaving the company — 1 star is not
  the same thing as "I am cancelling". Treat the level labels as "how serious
  is this complaint", not as predicted churn.
- 120 rows is small: 35 normal, 50 watch, 33 risk, 2 critical. The critical
  class is too thin to report a reliable recall.
