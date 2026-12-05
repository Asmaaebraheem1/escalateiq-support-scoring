# Decisions I made while building this

Short notes, one per topic, written as I went. They are here so the next person
(or the next version of me) does not undo something on purpose.

## 1. Rules first, model second

The temptation is to hand the message to a model and print its number. I did
the opposite: the lexicon/tenant rules produce the score, and the model may add
to it, capped at 60.

Why: the first question a supervisor asks is "why is this one 88?". A model
answer cannot be audited. A rule hit can — it has a keyword list, a point value
and a version number.

## 2. The model may fail; the message may not be lost

`add_visitor_message` writes the message, then scores it. If the scoring step
raises for any AI-related reason the worker catches it and returns
`used_model=False`. So the only way to lose a customer message is a database
failure, which is the correct risk to take.

## 3. PII is masked before storage *and* before the call

Two reasons. Legally, a support transcript with card numbers is a liability.
Practically, if the text is already masked when it is stored, no future feature
can accidentally leak the original.

The counts (`{"card": 1, "phone": 1}`) are kept on the message row so support can
still answer "was there a card number in this thread?" without the digits.

## 4. One Arabic normaliser, used everywhere

`scoring/text.py` does: unify أإآ→ا, ى→ي, ة→ه, strip tashkeel and tatweel,
Arabic-Indic digits→ASCII, collapse a letter repeated three or more times,
lowercase Latin.

Every keyword lookup runs on the normalised text, so `هالغي` and `هلغى` and
`هَلغى` are one keyword. Without this the lexicons double in size for no reason.

## 5. Points, not probabilities

The output is points, integers, summing to at most 100. No float probability.
Reason: 0.73 means nothing to an agent under pressure; "+35 نية إلغاء" does. It
also makes the score reproducible across runs, which a temperature-0 model still
is not guaranteed to be.

## 6. Why the JSON contract is strict

`contract.analysis` raises instead of patching. If the model returns
`"anger": "high"` we treat the whole answer as unusable. A half-parsed answer is
worse than no answer, because it produces a confident wrong score.

Clamping is the only tolerance: 140 becomes 100.

## 7. Caching key includes the prompt version

`sha256(kind:version:text)`. Bump the prompt and the cache silently stops being
used for new messages — no stale answers, no manual purge.

## 8. Budget in calls, not tokens

A free model means tokens are not the scarce resource; rate limits are. A daily
call counter is one integer and answers the real question ("will this stop
working this afternoon?").

## 9. The widget is an iframe

A script tag that injects styled markup fights the host page's CSS forever, and
a `<script>` that reads cookies is a security review. An iframe on our origin
sidesteps both, and the loader stays under 100 lines.

The cost is that the visitor's page cannot style the panel. Accepted.

## 10. Tenancy is enforced in the query, not in the template

Every conversation read goes through `get_conversation(tenant_id, id)` which
returns a 404 for a foreign id. Templates never receive a row they should not
see, because the row is fetched with the tenant filter already applied.

## 11. Sessions for the UI, tokens for the widget

Agents are humans on a browser: a signed session cookie plus CSRF is the right
tool. The widget is an anonymous iframe: it gets a short-lived signed visitor
token that encodes only the conversation id and the channel id, and it is CSRF
exempt because it has no session to forge.

## 12. Mock payments, honestly labelled

`checkout` prices the plan, clamps the seats to the plan limit, writes a
subscription and an invoice with status `due`. It charges nothing and the Billing
page says so. Wiring a real gateway means replacing one function body.

## 13. Things I would do next

1. Move `AnalysisWorker` behind a queue so the widget POST returns immediately.
2. Nightly job that applies `retention_days` for real (currently the setting is
   stored and displayed but nothing is deleted).
3. Replace the fixed lexicons with a small learned classifier trained on the
   `Feedback` rows, keeping the rules as the explainable baseline.
4. Postgres + a read replica for the analytics page.
