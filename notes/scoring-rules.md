# Scoring rules, in one page

## The score

```
score = min(100, rules_points + model_points)
```

- `rules_points` — from the lexicons and the workspace's own rules. No cap
  besides 100.
- `model_points` — from the model layer, capped at `model_weight` (default 60,
  settable per workspace).

## Bands

| score | level | label | what the team does |
| --- | --- | --- | --- |
| 0–19 | 0 | طبيعي | nothing |
| 20–39 | 1 | تحت المراقبة | read it today |
| 40–69 | 2 | مخاطر | raise priority |
| 70–100 | 3 | تصعيد | supervisor moves now |

The 40 and 70 edges come from `warn_at` and `escalate_at` on the workspace
settings, so a cautious team can move both down.

## The five intents

| intent | points | typical words |
| --- | --- | --- |
| cancel | 35 | هالغي، فسخ العقد، هسيبكم، اقفل الخط |
| refund | 12 | استرداد، ارجعولي فلوسي، دفعت مرتين |
| complaint | 20 | شكوى، هشتكي، محدش رد، نصب |
| inquiry | 0 | كام، ازاي، امتى |
| thanks | 0 | شكراً، تسلم |

Intent is decided by the first intent whose keyword list matches, checked in the
order above — cancel before refund before complaint — because a message that
contains both "هالغي" and "فلوسي" is a cancellation, not a refund question.

## Baseline signals (always on)

| signal | points | why |
| --- | --- | --- |
| تهديد تصعيد خارجي (جهاز حماية المستهلك، محامي، بوست) | 25 | these customers escalate in public |
| نية إلغاء صريحة | 35 | the clearest churn signal there is |
| ادعاء احتيال أو خصم خاطئ | 30 | money plus trust, always urgent |
| شكوى متكررة | 15 (+5 if the conversation already had one) | repetition is the real frustration |
| طلب استرداد | 8 | resolvable, but a complaint in disguise |

## Workspace rules

A rule is data, not code:

```json
{
  "title_ar": "عميل VIP بيشتغل في بنك",
  "join_mode": "and",
  "conditions": [
    {"type": "keywords_any", "value": ["مدير", "بنك"]},
    {"type": "emotion_gte", "value": {"anger": 60}}
  ],
  "actions": [{"type": "points", "value": 20}]
}
```

Available condition types:

| type | value shape | meaning |
| --- | --- | --- |
| `keywords_any` | `["a", "b"]` | at least one word appears |
| `keywords_all` | `["a", "b"]` | all words appear |
| `keywords_not` | `["a"]` | none of the words appear |
| `intent_in` | `["cancel"]` | detected intent is in the list |
| `emotion_gte` | `{"anger": 60}` | that emotion is at least 60 |
| `wait_minutes_gte` | `12` | the customer has waited 12+ minutes |
| `complaints_gte` | `1` | this is not the first complaint |
| `messages_gte` | `4` | long thread |

`join_mode` decides how the conditions combine: `and` (all) or `or` (any).

Saving a rule bumps `version`, so the old behaviour of a rule can be identified
in past analyses.

## Emotion detection

Word counts per emotion, turned into a percentage of all emotion words found:

```
anger = 100 * anger_hits / (anger_hits + frustration_hits + satisfaction_hits)
```

Crude on purpose. It is a signal for the model and for the rule `emotion_gte`,
not a claim about the customer's inner state.

## A worked example

> «أنا زهقت، خصمتوا مني مرتين وهشتكي على جهاز حماية المستهلك»

| step | result |
| --- | --- |
| normalise | `انا زهقت خصمتوا مني مرتين وهشتكي علي جهاز حمايه المستهلك` |
| intent | `complaint` (هشتكي) → +20 |
| baseline | تهديد تصعيد خارجي → +25 |
| rules total | 45 |
| model | adds anger/urgency points if the key is configured |
| score | 45 without a model, up to 100 with one |

That is why the same message scores differently in the public simulator (rules
only) and in the agent desk (rules + model). The desk shows both numbers
separately so the difference is never hidden.
