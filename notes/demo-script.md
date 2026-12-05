# Demo script (8 minutes)

Open two windows: the agent desk on the left, the demo site on the right.

## 1. The problem, in 20 seconds

> "Support teams find out a customer was about to leave in the monthly report.
> By then the cancellation already happened."

## 2. The simulator (1 minute)

Go to `/simulator`, paste:

> «أنا زهقت، خصمتوا مني مرتين وهشتكي على جهاز حماية المستهلك»

Point at the reasons, not the number: threat of public complaint (+25),
complaint intent (+20). Say: "this runs with no model, no key, no cost."

## 3. The widget (1.5 minutes)

On `/demo-site`, open the chat, send the same message. Switch to `/app/`.
The conversation is at the top with a score, and the score is higher than the
simulator because the model added its points.

Open the conversation: three reply drafts on the right. Click one — it lands in
the box. **Do not send it.** Say: "the model never sends. A human sends."

## 4. Why (1 minute)

On the same page, the "why this score" card: each reason with its points, and
the split between rules and model. Mention the fallback: pull the API key and
the page still works, with a smaller score and the words "rules only".

## 5. Rules (1.5 minutes)

Go to `/app/rules`. Add a rule: any message with "مدير" or "بنك" gets +20, save
it. Then run replay: the last 25 conversations get re-scored and the diff is
shown. Say: "you can see the impact before you turn it on for real."

## 6. Analytics (1 minute)

`/app/analytics`: top reasons, intents, daily volume, CSV button. One line:
"this is the slide the head of support takes to the weekly meeting."

## 7. The commercial part (1.5 minutes)

`/pricing`: Starter 4,500 / Professional 13,500 / Enterprise on request, per
month in EGP, 14-day trial with no card.

Then the honest differentiator:

- Arabic-first lexicons, Egyptian dialect included — not translated English.
- Explainable by construction: every point has a sentence.
- Privacy: PII masked before storage and before any model call.
- Rules-only mode is a supported deployment, not a degraded one.
- Free model provider by default, so the AI cost does not decide the deal.

## 8. Close

> "Start with one channel and 70 as the threshold. In a week you will know
> whether your team is missing escalations — and you will have the numbers to
> prove it."

## Questions to expect

| question | answer |
| --- | --- |
| "Does it reply to customers automatically?" | No. It drafts; an agent sends. That is a design decision, not a gap. |
| "What if the AI provider goes down?" | The score falls back to rules and the message is still stored. |
| "Where is the model?" | OpenRouter, free tier by default, server-side key, JSON contract, 20s timeout. |
| "Can we self-host?" | Yes — one Flask process, one SQLite file, plus a Postgres connection string for scale. |
| "Do you train on our data?" | No. Feedback rows stay in your database; a retraining request only queues a review. |
| "Batch or real time?" | Real time today; the same scoring function can run over a CSV export. |
