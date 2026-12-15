# EscalateIQ — escalation-risk scoring for Arabic support teams

> **New here?** Start with [START-HERE.md](START-HERE.md) (3 minutes),
> [EXPLAINER.md](EXPLAINER.md) (the full walkthrough, including a deep dive on
> the AI layer: the prompt, the exact request body, the response contract, and
> what happens when the provider is down), then
> [EXPERIMENTS.md](EXPERIMENTS.md) (every experiment, with numbers) and
> [notebooks/escalateiq_data.ipynb](notebooks/escalateiq_data.ipynb) (the data
> notebook: where the 1403 real reviews came from and what they showed).

A support message arrives in Egyptian Arabic. The system answers one question
fast: **how close is this customer to leaving, and why?** Every message gets a
score from 0 to 100, a list of point-weighted reasons in plain Arabic, the
detected intent and emotions, three reply drafts, and — for supervisors — a
short summary. A human always sends the reply. Nothing is auto-sent.

## How it is put together

```
frontend/         templates + css + js (server-rendered, no build step)
backend/          Flask app, routes, services, models, rules engine
escalateiq_ai/    the model layer, importable on its own
notes/            decisions and trade-offs, written while building
scripts/          data collection, evaluation and smoke tests
notebooks/        the data notebook
data/             real reviews, labelled samples, splits, mined words
```

The pipeline for one inbound message:

```
clean -> redact PII -> rules (lexicon + tenant rules) -> model (optional)
      -> score = min(100, rules_points + model_points) -> store + show
```

Rules always run. The model is an *addition* worth at most 60 points, behind a
20-second timeout, one retry, a daily budget and a cache. If it fails, the
message is still stored and still scored — just from rules alone.

## Run it

```bash
cd backend
python -m venv .venv
.venv\Scripts\activate          # Windows
pip install -r requirements.txt

copy .env.example .env          # optional; defaults work
python -m flask --app app:wsgi_app init-db
python -m flask --app app:wsgi_app seed      # demo data + logins
python app.py                                # http://127.0.0.1:5055
```

CLI commands worth knowing:

| command | what it does |
| --- | --- |
| `init-db` | create the tables |
| `seed` | demo workspaces, conversations, plans, logins |
| `reset-demo` | delete seeded conversations, keep users and settings |
| `purge-old-data` | apply every workspace's `retention_days` for real |
| `audit-tail --limit 20` | print the newest audit rows |
| `rotate-channel-keys` | invalidate every widget key |

Demo accounts created by `seed`:

| email | password | what you see |
| --- | --- | --- |
| `demo@escalateiq.dev` | `Demo12345` | full workspace, admin role |
| `supervisor@noor-telecom.test` | `Passw0rd!` | escalations, rules, analytics |
| `agent@noor-telecom.test` | `Passw0rd!` | the desk only |
| `owner@escalateiq.dev` | `Admin12345` | platform back-office `/admin` |

No `AI_API_KEY`? That is a supported mode: the badge in the model lab says
"rules only" and everything else works.

## Where things live

| question | file |
| --- | --- |
| how is Arabic normalised | `backend/scoring/text.py` |
| what gets masked | `backend/scoring/pii.py` |
| the lexicons and their points | `backend/scoring/lexicon.py` |
| how a score is assembled | `backend/scoring/engine.py` |
| what the model is asked | `escalateiq_ai/prompts.py` |
| what the model must return | `escalateiq_ai/contract.py` |
| retries, cache key, call log | `escalateiq_ai/provider.py` |
| budget + fallbacks | `escalateiq_ai/worker.py` |
| one score, one transaction | `backend/services/scoring_service.py` |
| conversation lifecycle | `backend/services/conversation_service.py` |

## Endpoints worth clicking

- `/` marketing page, `/pricing`, `/simulator` (stateless, rules only)
- `/map` every route in one page, `/tour` a six-screen walkthrough
- `/how-ai-works` the full pipeline, including the JSON contract
- `/demo-site` a fake customer site with the real widget installed
- `/app/` agent desk, `/app/conversation/<id>` reasons + drafts
- `/app/rules` rule builder, `/app/rules` replay, `/app/simulator` test box
- `/app/analytics` top reasons, intents, daily volume, CSV export
- `/app/ai-lab` real call, latency/tokens, prompt versions, feedback review
- `/w/<public_key>` the widget, `/embed.js` the loader
- `/admin/*` tenants, leads, revenue, support, model ops

## Security and privacy, concretely

- PII (card, phone, email, national ID, IBAN) is replaced before the text is
  stored and before it is sent to a model. Only counts are kept.
- The model call log stores latency, tokens and errors — never message text.
- Sessions use HttpOnly + SameSite cookies and are cleared on login, so a
  pre-auth cookie cannot be reused.
- `/login`, `/forgot` and the widget have sliding-window rate limits.
- Admin actions that touch customer data write an `AuditLog` row: login, failed
  login, role changes, channel key rotation, rule and settings changes, support
  impersonation, retention purges. `/admin/audit` shows them.
- Support access to a customer workspace is a CSRF-protected POST with a reason
  field, and it is recorded.
- `retention_days` is enforced by `flask purge-old-data`, not just displayed.

## Before you deploy this anywhere

This repository is a demo. Three things must change first:

1. `SECRET_KEY` — the default is a placeholder, and the session and visitor
   tokens are signed with it.
2. The seeded demo passwords (`Demo12345`, `Admin12345`, `Passw0rd!`) — delete
   the seed users or change them.
3. `EXPOSE_RESET_LINK` — set it to `0` and wire a real mailer into
   `auth_service.request_password_reset`.

Still missing on purpose: email verification, two-factor auth, a real payment
provider, and a shared rate limiter/store for multi-worker deployments.

## Tests

```bash
cd backend
python -m pytest
```

92 tests, no network, no real provider calls. They cover the text pipeline, the
JSON contract, rule conditions, tenancy isolation, roles, the widget round trip,
billing, audit writes, password reset, rate limits, retention and background
analysis.

## Deliberate limits

- **One SQLite file.** Right for a demo and for a few workspaces; the models use
  no SQLite-specific SQL, so moving to Postgres is a connection string.
- **Payments are mocked.** `checkout` writes a subscription and an invoice and
  charges nothing.
- **No background queue.** Analysis runs inline; the worker is an object passed
  in, so moving it behind a queue later touches one call site.
- **The model never sees raw text.** PII is replaced before the call, and the
  call log stores latency, tokens and errors — never the message.
