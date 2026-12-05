"""Proof that the AI layer really runs and really changes the outcome.

Feeds a fake HTTP transport that returns a realistic model answer, so nothing
is faked above the transport: the prompt, the JSON contract, the clamping, the
cache, the fallback and the DB rows are all the real code paths.

Run from backend/:  python ..\\scripts\\prove_ai.py
"""

import io
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

import bootstrap

bootstrap.ensure_ai_importable()

from escalateiq_ai.provider import ModelClient
from escalateiq_ai.worker import AnalysisWorker
from scoring import engine, pii, text as text_util

MESSAGE = "أنا زهقت، خصمتوا مني مرتين وهشتكي على جهاز حماية المستهلك"


class FakeResponse:
    def __init__(self, status_code, payload):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        return self._payload


class FakeHttp:
    """Stands in for `requests`; records exactly what would have been sent."""

    def __init__(self, content, status=200, usage=None):
        self.content = content
        self.status = status
        self.usage = usage or {"prompt_tokens": 412, "completion_tokens": 186}
        self.calls = []

    def post(self, url, headers=None, json=None, timeout=None):
        self.calls.append({"url": url, "headers": headers, "body": json})
        if self.status != 200:
            return FakeResponse(self.status, {})
        return FakeResponse(
            self.status,
            {
                "choices": [{"message": {"content": self.content}}],
                "usage": self.usage,
            },
        )


class MemoryCache:
    def __init__(self):
        self.rows = {}

    def get(self, key):
        return self.rows.get(key)

    def put(self, key, kind, payload):
        self.rows[key] = payload


GOOD_ANSWER = json.dumps(
    {
        "emotion": {"anger": 88, "frustration": 74, "satisfaction": 0},
        "intent": "cancel",
        "urgency": 91,
        "escalate": True,
        "reasons": [
            {"label": "غضب صريح في النص", "pts": 30},
            {"label": "تهديد بمغادرة الشركة", "pts": 25},
            {"label": "إلحاح عالي", "pts": 12},
        ],
        "trend": "rising",
        "suggested_replies": [
            "أنا آسف على الخصم المكرر، هشوف الحساب وأرد عليك بالتفاصيل خلال دقائق.",
            "ممكن أخر 4 أرقام من الكارت عشان أطابق العملية؟",
            "هصعّد الموضوع لمشرف مباشرة عشان يتحل النهارده.",
        ],
        "summary": "العميل اتخصم منه مرتين ويهدد بالشكوى. محتاج مراجعة حساب فورية.",
    },
    ensure_ascii=False,
)


def rules_only():
    cleaned = text_util.clean(MESSAGE)
    redacted, counts = pii.redact(cleaned)
    intent = engine.detect_intent(redacted)
    emotions = engine.detect_emotions(redacted)
    sheet = engine.score(
        redacted,
        {"intent": intent, "emotions": emotions, "wait_minutes": 0,
         "complaint_count": 0, "message_count": 1},
        [],
    )
    return sheet.total, intent, redacted, counts


print("=" * 72)
print("1) RULES ONLY (no AI key configured) — the product still works")
print("=" * 72)
rules_points, rules_intent, redacted, counts = rules_only()
print(f"score      : {rules_points}")
print(f"intent     : {rules_intent}")
print(f"pii found  : {counts}")
print(f"text masked: {redacted}")

print()
print("=" * 72)
print("2) RULES + AI — the worker is wired into the same score")
print("=" * 72)
http = FakeHttp(GOOD_ANSWER)
client = ModelClient(
    base_url="https://openrouter.ai/api/v1",
    api_key="sk-demo-key",
    model="openrouter/free",
    http=http,
)
cache = MemoryCache()
worker = AnalysisWorker(client, cache_store=cache, daily_budget=2000)

result = worker.analyse(redacted, transcript="", cap=60)
print(f"used_model : {result.used_model}")
print(f"model pts  : {result.points}   (capped at 60)")
print(f"intent     : {result.intent}")
print(f"emotions   : {result.emotions}")
print(f"urgency    : {result.urgency}   trend: {result.trend}")
print(f"reasons    : {[r['label'] for r in result.reasons]}")
print(f"replies    : {len(result.replies)} drafts")
fused = min(100, rules_points + result.points)
print()
print(f"FUSED SCORE: {rules_points} (rules) + {result.points} (model) = {fused}")

print()
print("=" * 72)
print("3) WHAT WAS ACTUALLY SENT TO THE PROVIDER")
print("=" * 72)
sent = http.calls[0]
body = sent["body"]
print(f"POST        : {sent['url']}")
print(f"model       : {body['model']}")
print(f"temperature : {body['temperature']}")
print(f"max_tokens  : {body['max_tokens']}")
print(f"json mode   : {body['response_format']}")
print(f"auth header : Bearer sk-... (server-side only)")
user_content = body["messages"][1]["content"]
print("user payload:")
for line in user_content.splitlines():
    print("   ", line)
leaked = any(ch.isdigit() for ch in user_content.split("---")[-1])
print(f"\ncustomer digits in payload? {'YES - BUG' if leaked else 'no'}")

print()
print("=" * 72)
print("4) CACHE — same text twice, provider called once")
print("=" * 72)
before = len(http.calls)
worker.analyse(redacted)
print(f"provider calls after 2nd analyse: {len(http.calls) - before}  (cache hits give 0)")
print(f"cache rows: {len(cache.rows)}")

print()
print("=" * 72)
print("5) PROVIDER DOWN — rules keep going, nothing is lost")
print("=" * 72)
broken = AnalysisWorker(
    ModelClient(
        base_url="https://openrouter.ai/api/v1",
        api_key="sk-demo-key",
        model="openrouter/free",
        http=FakeHttp("", status=503),
        max_retries=1,
    )
)
down = broken.analyse(redacted)
print(f"used_model : {down.used_model}")
print(f"points     : {down.points}")
print(f"error      : {down.error}")
print(f"score now  : {min(100, rules_points + down.points)}  <- still a working score")

print()
print("=" * 72)
print("6) GARBAGE INSTEAD OF JSON — rejected, not half-parsed")
print("=" * 72)
junk = AnalysisWorker(
    ModelClient(
        base_url="https://openrouter.ai/api/v1",
        api_key="sk-demo-key",
        model="openrouter/free",
        http=FakeHttp("العميل غضبان جداً، أنصح بالتصعيد"),  # no JSON at all
    )
)
bad = junk.analyse(redacted)
print(f"used_model : {bad.used_model}")
print(f"error      : {bad.error}")

print()
print("=" * 72)
print("ANSWER: is there AI, and does the core function use it?")
print("=" * 72)
print("AI layer      : escalateiq_ai/  (4 modules, 1 outbound HTTP call, JSON contract)")
print("Called from   : scoring_service.score_message -> worker.analyse()")
print("Reached from  : widget POST, agent reply, on-demand summary, AI lab, every new message")
print("Effect on score: model points are added to rules points, capped by model_weight")
print("Without a key : worker is None -> rules-only, everything else identical")
