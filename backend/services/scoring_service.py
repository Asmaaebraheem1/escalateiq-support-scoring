"""Scoring service — the one place that turns text into a stored score.

Pipeline (every step is visible in the printed trace on purpose):

    body --clean--> clean --redact--> redacted --rules--> rules_points
                                             \\--model--> model_points
                          score = min(100, rules_points + model_points)

The model step is allowed to fail. The rules step is not.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from escalateiq_ai.worker import AnalysisWorker, fallback_replies
from scoring import engine, pii, text as text_util


@dataclass
class ScoredMessage:
    """Plain data, no ORM objects — easy to test and easy to log."""

    body: str
    clean: str
    redacted: str
    pii: dict = field(default_factory=dict)
    rules_points: int = 0
    model_points: int = 0
    score: int = 0
    level: int = 0
    intent: str = "inquiry"
    emotions: dict = field(default_factory=dict)
    urgency: int = 0
    trend: str = "flat"
    reasons: list = field(default_factory=list)
    suggestions: list = field(default_factory=list)
    summary: str = ""
    used_model: bool = False
    model_error: str | None = None
    prompt_version: str | None = None
    call: object = None


def prepare(body: str) -> tuple[str, str, dict]:
    """Clean + redact one incoming message."""
    cleaned = text_util.clean(body)
    redacted, counts = pii.redact(cleaned)
    return cleaned, redacted, counts


def level_of(score: int, escalate_at: int = 70, warn_at: int = 40) -> int:
    return engine.level_for(score, escalate_at, warn_at)


def _context(
    *, intent: str, emotions: dict, conversation, message_count: int
) -> dict:
    return {
        "intent": intent,
        "emotions": emotions,
        "wait_minutes": getattr(conversation, "wait_minutes", 0),
        "complaint_count": getattr(conversation, "complaint_count", 0),
        "message_count": message_count,
    }


def _previous_score(previous) -> int | None:
    if previous is None:
        return None
    return getattr(previous, "score", None)


def _trend(score: int, previous) -> str:
    before = _previous_score(previous)
    if before is None:
        return "rising" if score >= 40 else "flat"
    delta = score - before
    if delta >= 8:
        return "rising"
    if delta <= -8:
        return "falling"
    return "flat"


def score_message(
    body: str,
    *,
    conversation,
    rules: list | None = None,
    worker: AnalysisWorker | None = None,
    transcript: str = "",
    previous=None,
    message_count: int = 1,
    escalate_at: int = 70,
    warn_at: int = 40,
    model_weight: int = 60,
    budget_left: bool = True,
) -> ScoredMessage:
    """Score one inbound message end to end. Never raises for AI reasons."""
    cleaned, redacted, counts = prepare(body)

    # 1. rules first: this result exists even if everything after it dies
    intent = engine.detect_intent(redacted)
    emotions = engine.detect_emotions(redacted)
    rules_sheet = engine.score(
        redacted,
        _context(
            intent=intent,
            emotions=emotions,
            conversation=conversation,
            message_count=message_count,
        ),
        rules or [],
    )

    outcome = ScoredMessage(
        body=body,
        clean=cleaned,
        redacted=redacted,
        pii=counts,
        rules_points=rules_sheet.total,
        intent=intent,
        emotions=emotions,
        reasons=[
            {
                "label": hit.title_ar,
                "label_en": hit.title_en,
                "pts": hit.points,
                "source": hit.source,
            }
            for hit in rules_sheet.hits
        ],
    )

    # 2. the model, if we are allowed to use it
    if worker is not None:
        result = worker.analyse(
            redacted,
            transcript=transcript,
            budget_left=budget_left,
            cap=max(0, min(60, model_weight)),
        )
        outcome.used_model = result.used_model
        outcome.model_error = result.error
        outcome.model_points = result.points
        outcome.call = result.call
        if result.used_model:
            if result.emotions:
                outcome.emotions = result.emotions
            if result.intent:
                outcome.intent = result.intent
            outcome.urgency = result.urgency
            outcome.summary = result.summary
            outcome.suggestions = list(result.replies)
            for item in result.reasons:
                outcome.reasons.append(
                    {
                        "label": item.get("label", ""),
                        "label_en": item.get("label", ""),
                        "pts": item.get("pts", 0),
                        "source": "model",
                    }
                )

    # 3. fuse, then explain
    outcome.score = min(100, rules_sheet.total + outcome.model_points)
    outcome.level = level_of(outcome.score, escalate_at, warn_at)
    outcome.reasons.sort(key=lambda item: item["pts"], reverse=True)
    outcome.trend = _trend(outcome.score, previous)
    if not outcome.suggestions:
        outcome.suggestions = fallback_replies(outcome.intent)
    return outcome


def score_only(
    body: str,
    *,
    rules: list | None = None,
    escalate_at: int = 70,
    warn_at: int = 40,
    context: dict | None = None,
) -> dict:
    """Stateless scoring for the public simulator and the rules builder.

    Nothing is persisted; the caller gets a dict it can render directly.
    """
    cleaned, redacted, counts = prepare(body)
    intent = (context or {}).get("intent") or engine.detect_intent(redacted)
    emotions = (context or {}).get("emotions") or engine.detect_emotions(redacted)
    ctx = {
        "intent": intent,
        "emotions": emotions,
        "wait_minutes": (context or {}).get("wait_minutes", 0),
        "complaint_count": (context or {}).get("complaint_count", 0),
        "message_count": (context or {}).get("message_count", 1),
    }
    sheet = engine.score(redacted, ctx, rules or [])
    return {
        "clean": cleaned,
        "redacted": redacted,
        "masked": redacted,  # the templates call it "masked"
        "pii": counts,
        "points": sheet.total,
        "rules_points": sheet.total,
        "model_points": 0,
        "intent": intent,
        "emotions": emotions,
        "level": level_of(sheet.total, escalate_at, warn_at),
        "reasons": [
            {
                "label": hit.title_ar,
                "label_en": hit.title_en,
                "pts": hit.points,
                "source": hit.source,
            }
            for hit in sheet.hits
        ],
    }
