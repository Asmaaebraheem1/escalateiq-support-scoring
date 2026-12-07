"""Scoring engine: lexicon + the tenant's own rules -> points and reasons.

Design notes
------------
* Every branch returns reasons a supervisor can argue about. A score without
  reasons is a black box and support teams reject black boxes.
* Tenant rules are data, not code: they are stored as JSON conditions and are
  evaluated here so a rule change never requires a deploy.
* The engine never exceeds 100, that keeps every downstream chart sane.
"""

from __future__ import annotations

from .lexicon import (
    BASE_SIGNALS,
    EMOTION_WORDS,
    INTENT_LABELS,
    INTENT_POINTS,
    INTENTS,
    URGENCY_WORDS,
    ScoreSheet,
    SignalHit,
)
from .text import hits_in, match_form


# --------------------------------------------------------------------------- #
# Small detectors
# --------------------------------------------------------------------------- #
def detect_intent(text: str) -> str:
    """First matching intent wins; order encodes priority."""
    for intent in ("cancel", "refund", "complaint", "thanks", "inquiry"):
        if hits_in(text, INTENTS[intent]):
            return intent
    return "inquiry"


def detect_emotions(text: str) -> dict[str, int]:
    """Share of emotional words per family, 0-100 each."""
    counts = {
        name: len(hits_in(text, words)) for name, words in EMOTION_WORDS.items()
    }
    counts["urgency"] = len(hits_in(text, URGENCY_WORDS))
    total = max(1, sum(counts.values()))
    return {name: min(100, round(value * 100 / total)) for name, value in counts.items()}


def level_for(score: int, threshold: int = 70, warning: int = 40) -> int:
    """Map a score to a UI level: 0 normal, 1 watch, 2 risk, 3 critical.

    ``warning`` is the start of the risk band and ``threshold`` is the start of
    the critical band. Both callers and tests pass these explicitly, so they are
    honoured as given: an earlier version compared against
    ``max(warning, threshold - 20)``, which silently moved the risk band to 50
    for the default 70/40 pair and left a dead zone at 40-49 where a genuine
    cancellation notice scored as «watch».
    """
    if score >= threshold:
        return 3
    if score >= warning:
        return 2
    if score >= 20:
        return 1
    return 0


LEVEL_NAMES = {0: "normal", 1: "watch", 2: "risk", 3: "critical"}


def clamp(value, low: int = 0, high: int = 100) -> int:
    try:
        return max(low, min(high, int(round(float(value)))))
    except (TypeError, ValueError):
        return low


# --------------------------------------------------------------------------- #
# Lexicon pass
# --------------------------------------------------------------------------- #
def score_lexicon(text: str, context: dict) -> list[SignalHit]:
    prepared = match_form(text)
    found: list[SignalHit] = []

    for signal in BASE_SIGNALS:
        matched = hits_in(prepared, list(signal.keywords))
        if not matched:
            continue
        points = signal.points
        if signal.boost_per_repeat and context.get("complaint_count", 0) >= 1:
            points += signal.boost_per_repeat
        found.append(
            SignalHit(
                key=signal.key,
                title_ar=signal.title_ar,
                title_en=signal.title_en,
                points=points,
                reason_ar=f"{signal.reason_ar}: {matched[0]}",
                reason_en=f"{signal.reason_en}: {matched[0]}",
                matched=matched,
            )
        )

    intent = context.get("intent") or detect_intent(prepared)
    present = {hit.key for hit in found}
    if intent in INTENT_LABELS and "cancellation" not in present:
        title_ar, title_en = INTENT_LABELS[intent]
        found.append(
            SignalHit(
                key=f"intent_{intent}",
                title_ar=title_ar,
                title_en=title_en,
                points=INTENT_POINTS.get(intent, 0),
                reason_ar="تصنيف النية من نص الرسالة",
                reason_en="Intent classified from the message",
                source="intent",
            )
        )
    return found


# --------------------------------------------------------------------------- #
# Tenant rule pass
# --------------------------------------------------------------------------- #
def _condition_matches(condition: dict, text: str, context: dict) -> bool:
    kind = condition.get("type")
    value = condition.get("value")

    if kind == "keywords_any":
        return bool(hits_in(text, value or []))
    if kind == "keywords_all":
        return all(hits_in(text, [word]) for word in (value or []))
    if kind == "keywords_not":
        return not hits_in(text, value or [])
    if kind == "intent_in":
        intents = value or []
        if (context.get("intent") or "inquiry") in intents:
            return True
        # "fraud" is not an intent we classify, but tenants write it as one.
        if "fraud" in intents:
            return bool(hits_in(text, ["احتيال", "نصب", "اتسحب", "خدعه", "مش انا"]))
        return False
    if kind in {"emotion_gte", "emotion_gt", "emotion_lt"}:
        emotions = context.get("emotions") or {}
        compare = {
            "emotion_gte": lambda a, b: a >= b,
            "emotion_gt": lambda a, b: a > b,
            "emotion_lt": lambda a, b: a < b,
        }[kind]
        return all(compare(int(emotions.get(k, 0)), int(v)) for k, v in (value or {}).items())
    if kind == "wait_minutes_gte":
        return int(context.get("wait_minutes", 0)) >= int(value or 0)
    if kind == "complaints_gte":
        return int(context.get("complaint_count", 0)) >= int(value or 0)
    if kind == "messages_gte":
        return int(context.get("message_count", 0)) >= int(value or 0)
    return False


def score_tenant_rules(rules: list, text: str, context: dict) -> list[SignalHit]:
    prepared = match_form(text)
    hits: list[SignalHit] = []
    for rule in rules or []:
        if not getattr(rule, "enabled", True):
            continue
        conditions = list(rule.conditions or [])
        if not conditions:
            continue
        results = [_condition_matches(c, prepared, context) for c in conditions]
        matched = all(results) if (rule.join_mode or "and") == "and" else any(results)
        if not matched:
            continue
        points = sum(
            int(action.get("value", 0))
            for action in (rule.actions or [])
            if action.get("type") == "points"
        )
        hits.append(
            SignalHit(
                key=f"rule_{rule.id}",
                title_ar=rule.title_ar,
                title_en=rule.title_en,
                points=points or 10,  # a rule that matched is never worth zero
                reason_ar=rule.title_ar,
                reason_en=rule.title_en,
                source="tenant",
                rule_id=rule.id,
            )
        )
    return hits


# --------------------------------------------------------------------------- #
# Entry point
# --------------------------------------------------------------------------- #
def score(text: str, context: dict | None = None, rules: list | None = None) -> ScoreSheet:
    """Score one already-cleaned, already-redacted message."""
    context = context or {}
    hits = score_lexicon(text, context)
    hits += score_tenant_rules(rules, text, context)
    total = min(100, sum(max(0, hit.points) for hit in hits))
    return ScoreSheet(total=total, hits=hits)
