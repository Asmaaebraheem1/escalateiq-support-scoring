# escalateiq-ai

The model-facing layer of EscalateIQ, kept in its own package so the web app
never imports an HTTP client directly.

```
prompts.py    the Arabic prompts and their versions
contract.py   the JSON contract + clamping, the only place that trusts a model
provider.py   transport, retries, cache key, call report
worker.py     orchestration, budget, fallbacks  <- this is what the app calls
```

## The one entry point

```python
from escalateiq_ai import AnalysisWorker, ModelClient

client = ModelClient(
    base_url="https://openrouter.ai/api/v1",
    api_key=key,
    model="openrouter/free",
)
worker = AnalysisWorker(client, cache_store=my_cache, daily_budget=2000)

result = worker.analyse(redacted_text, transcript="", budget_left=True, cap=60)
if result.used_model:
    print(result.points, result.reasons, result.replies)
else:
    print("rules only:", result.error)
```

`analyse` never raises. A provider problem comes back as
`used_model=False`, `points=0`, and a short `error` string, so the caller keeps
working with the deterministic rules score.

## Contract

`contract.analysis` accepts exactly the documented shape and raises
`ContractError` for anything else — wrong types, unknown intent, replies that
are not strings, points over the cap. Nothing is "fixed up" silently except
clamping numbers into range.

## Fallbacks

`fallback_replies(intent)` returns three canned Arabic replies, and
`FALLBACK_SUMMARY` is the template used when no summary could be produced.
Both exist so the UI always has something honest to show.
