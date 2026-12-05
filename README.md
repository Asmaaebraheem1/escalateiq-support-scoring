# EscalateIQ — escalation-risk scoring for Arabic support teams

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
scripts/          throwaway utilities (smoke tests, demo checks)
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
- `/how-ai-works` the full pipeline, including the JSON contract
- `/app/` agent desk, `/app/conversation/<id>` reasons + drafts
- `/app/rules` rule builder, `/app/rules` replay, `/app/simulator` test box
- `/app/analytics` top reasons, intents, daily volume, CSV export
- `/app/ai-lab` real call, latency/tokens, prompt versions, feedback review
- `/w/<public_key>` the widget, `/embed.js` the loader
- `/admin/*` tenants, leads, revenue, support, model ops

## Tests

```bash
cd backend
python -m pytest
```

74 tests, no network, no real provider calls. They cover the text pipeline, the
JSON contract, rule conditions, tenancy isolation, roles, the widget round trip
and the billing flow.

## Deliberate limits

- **One SQLite file.** Right for a demo and for a few workspaces; the models use
  no SQLite-specific SQL, so moving to Postgres is a connection string.
- **Payments are mocked.** `checkout` writes a subscription and an invoice and
  charges nothing.
- **No background queue.** Analysis runs inline; the worker is an object passed
  in, so moving it behind a queue later touches one call site.
- **The model never sees raw text.** PII is replaced before the call, and the
  call log stores latency, tokens and errors — never the message.
