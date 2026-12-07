import io
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

import bootstrap

bootstrap.ensure_ai_importable()

from scoring import engine, pii, text as text_util
from services import scoring_service

CASES = [
    "هالغي الاشتراك",
    "عايز ألغي الخدمة نهائياً",
    "هشتكي على جهاز حماية المستهلك",
    "هقدم شكوى في جهاز حماية المستهلك النهارده",
    "لو ما اتحلش الموضوع هبص في بدائل",
    "محتاج تعويض عن أيام الانقطاع",
    "مشكلة متكررة ومحدش حل، تعبت",
]

for body in CASES:
    result = scoring_service.score_only(body)
    print(f"{result['points']:>3} pts -> level {result['level']}   {body}")
    for reason in result["reasons"]:
        print(f"          +{reason['pts']:<3} {reason['label']}")
    if not result["reasons"]:
        # show what the detectors saw
        cleaned = text_util.clean(body)
        redacted, _ = pii.redact(cleaned)
        sheet = engine.score_lexicon(
            redacted,
            {"intent": engine.detect_intent(redacted),
             "emotions": engine.detect_emotions(redacted),
             "wait_minutes": 0, "complaint_count": 0, "message_count": 1},
        )
        print(f"          detected intent : {engine.detect_intent(redacted)}")
        print(f"          hits            : {[(h.key, h.points) for h in sheet]}")
    print()
