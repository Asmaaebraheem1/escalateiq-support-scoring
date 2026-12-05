"""Where exactly is the AI? Print every place it touches the score.

Run from backend/:  python ..\\scripts\\where_is_the_ai.py
"""

import io
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

import bootstrap

bootstrap.ensure_ai_importable()

from escalateiq_ai.provider import ModelClient
from escalateiq_ai.worker import AnalysisWorker
from services import scoring_service

MESSAGE = "أنا زهقت، خصمتوا مني مرتين وهشتكي على جهاز حماية المستهلك"


class FakeHttp:
    """Stands in for requests. Records what would be sent, returns a model answer."""

    def __init__(self):
        self.calls = []

    def post(self, url, headers=None, json=None, timeout=None):
        self.calls.append(json)

        class R:
            status_code = 200

            def json(self):
                return {
                    "choices": [
                        {
                            "message": {
                                "content": """{
                                  "emotion": {"anger": 88, "frustration": 74, "satisfaction": 0},
                                  "intent": "cancel",
                                  "urgency": 91,
                                  "escalate": true,
                                  "reasons": [
                                    {"label": "نبرة يأس صريحة", "pts": 22},
                                    {"label": "تكرار خصم غير مبرر", "pts": 24}
                                  ],
                                  "trend": "rising",
                                  "suggested_replies": ["آسف جداً", "هشوف الحساب", "هصعّدها لمشرف"],
                                  "summary": "عميل غاضب، خصم مكرر، ينوي الإلغاء."
                                }"""
                            }
                        }
                    ],
                    "usage": {"prompt_tokens": 410, "completion_tokens": 180},
                }

        return R()


class Sandbox:
    wait_minutes = 0
    complaint_count = 0


print("=" * 74)
print("PART 1 — WITH AI (a provider key exists)")
print("=" * 74)

http = FakeHttp()
worker = AnalysisWorker(
    ModelClient(
        base_url="https://openrouter.ai/api/v1",
        api_key="sk-demo",
        model="openrouter/free",
        http=http,
    )
)

with_ai = scoring_service.score_message(
    MESSAGE, conversation=Sandbox(), rules=[], worker=worker
)

print(f"rules_points      : {with_ai.rules_points}")
print(f"model_points      : {with_ai.model_points}   <- added by the AI")
print(f"FINAL SCORE       : {with_ai.score}")
print(f"used_model        : {with_ai.used_model}")
print()
print("What the AI contributed:")
print(f"  emotions   : {with_ai.emotions}")
print(f"  urgency    : {with_ai.urgency}")
print(f"  trend      : {with_ai.trend}")
print(f"  summary    : {with_ai.summary}")
print(f"  replies    : {len(with_ai.suggestions)} drafts")
print("  extra reasons:")
for reason in with_ai.reasons:
    if reason.get("source") == "model":
        print(f"      +{reason['pts']:<3} {reason['label']}")

print()
print("=" * 74)
print("PART 2 — WITHOUT AI (no key, or provider down)")
print("=" * 74)

without_ai = scoring_service.score_message(
    MESSAGE, conversation=Sandbox(), rules=[], worker=None
)
print(f"rules_points      : {without_ai.rules_points}")
print(f"model_points      : {without_ai.model_points}")
print(f"FINAL SCORE       : {without_ai.score}")
print(f"used_model        : {without_ai.used_model}")
print(f"emotions (rules)  : {without_ai.emotions}")
print(f"replies (canned)  : {len(without_ai.suggestions)} drafts, from FALLBACK_REPLIES")

print()
print("=" * 74)
print("THE DIFFERENCE")
print("=" * 74)
print(f"score        : {without_ai.score}  ->  {with_ai.score}")
print(f"reasons      : {len(without_ai.reasons)}  ->  {len(with_ai.reasons)}")
print("emotions     : word counts  ->  model-read 0-100 per emotion")
print("replies      : 3 fixed templates  ->  3 written for this message")
print("summary      : template with the last message  ->  written summary")

print()
print("=" * 74)
print("WHAT WAS ACTUALLY SENT TO THE PROVIDER")
print("=" * 74)
sent = http.calls[0]
print("model       :", sent["model"])
print("temperature :", sent["temperature"])
print("json mode   :", sent["response_format"])
user_part = sent["messages"][1]["content"].split("---")[-1].strip()
print("payload     :", user_part)
print()
print("No digits from the customer were sent?",
      "yes" if "0101" not in user_part else "NO - BUG")
