"""End-to-end proof through the web layer: a widget message arrives, the AI
worker runs, and the stored Analysis carries model points.

Run from backend/:  python ..\\scripts\\prove_ai_web.py
"""

import io
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

import bootstrap

bootstrap.ensure_ai_importable()

from app import create_app
from config import TestSettings
from escalateiq_ai.provider import CallReport
from escalateiq_ai.worker import AnalysisWorker
from models import Analysis, Channel, Conversation, Message, ModelCall, db


class FakeClient:
    """A model client with a fixed answer: no network, but the real worker."""

    def __init__(self):
        self.calls = 0

    def analyse(self, kind, text):
        self.calls += 1
        report = CallReport(
            kind=kind, model="openrouter/free", version="v1", latency_ms=840,
            tokens_in=390, tokens_out=170, ok=True,
        )
        payload = {
            "emotion": {"anger": 86, "frustration": 70, "satisfaction": 0},
            "intent": "cancel",
            "urgency": 90,
            "escalate": True,
            "reasons": [
                {"label": "نبرة غاضبة جداً", "pts": 28},
                {"label": "قرار إلغاء صريح", "pts": 22},
            ],
            "trend": "rising",
            "suggested_replies": ["آسف جداً", "هحل الموضوع حالاً", "هصعّدها لمشرف"],
            "summary": "عميل غاضب ينوي الإلغاء، محتاج تدخل سريع.",
        }
        return payload, report


class MemoryCache:
    def __init__(self):
        self.rows = {}

    def get(self, key):
        return self.rows.get(key)

    def put(self, key, kind, payload):
        self.rows[key] = payload


app = create_app(TestSettings)
fake = FakeClient()
app.extensions["analysis_worker"] = AnalysisWorker(fake, cache_store=MemoryCache())

with app.app_context():
    db.create_all()
    from services import auth_service

    auth_service.register_user("ai@test.dev", "Passw0rd!", "AI", "AI Co")
    key = Channel.query.first().public_key

client = app.test_client()

print("=" * 72)
print("WIDGET -> worker -> stored Analysis")
print("=" * 72)
token = client.post(f"/w/{key}/session", json={"visitor": "v-ai"}).get_json()["data"]["token"]
client.post(
    f"/w/{key}/messages",
    json={"token": token, "text": "أنا زهقت، خصمتوا مني مرتين وهشتكي على جهاز حماية المستهلك"},
)

with app.app_context():
    convo = Conversation.query.first()
    analysis = Analysis.query.first()
    message = Message.query.first()
    print(f"provider calls      : {fake.calls}")
    print(f"conversation score  : {convo.score}   level {convo.level}   status {convo.status}")
    print(f"rules_points        : {analysis.rules_points}")
    print(f"model_points        : {analysis.model_points}")
    print(f"used_model          : {analysis.used_model}")
    print(f"prompt_version      : {analysis.prompt_version}")
    print(f"intent              : {analysis.intent}")
    print(f"emotions            : {analysis.emotions}")
    print(f"reasons in DB       : {[r['label'] for r in analysis.reasons]}")
    print(f"suggested replies   : {len(analysis.suggestions)}")
    print(f"message meta        : {message.meta}")
    print(f"message text stored : {message.body_redacted}")

print()
print("=" * 72)
print("Then the same workspace with NO worker (rules-only deployment)")
print("=" * 72)
app2 = create_app(TestSettings)
app2.extensions["analysis_worker"] = None
with app2.app_context():
    db.create_all()
    from services import auth_service

    auth_service.register_user("ai2@test.dev", "Passw0rd!", "AI2", "AI2 Co")
    key2 = Channel.query.first().public_key

c2 = app2.test_client()
t2 = c2.post(f"/w/{key2}/session", json={"visitor": "v2"}).get_json()["data"]["token"]
c2.post(
    f"/w/{key2}/messages",
    json={"token": t2, "text": "أنا زهقت، خصمتوا مني مرتين وهشتكي على جهاز حماية المستهلك"},
)
with app2.app_context():
    a2 = Analysis.query.first()
    print(f"rules_points : {a2.rules_points}")
    print(f"model_points : {a2.model_points}")
    print(f"used_model   : {a2.used_model}")
    print(f"score        : {a2.score}")
    print(f"replies      : {a2.suggestions}")
