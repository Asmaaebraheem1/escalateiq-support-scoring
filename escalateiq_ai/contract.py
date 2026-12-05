"""The JSON contract between the model and the rest of the system.

Models drift. A free router can return a different model on every call, so the
contract is enforced in code, not in the prompt:

* unknown intents become ``inquiry`` instead of crashing a queue
* numbers are clamped into range instead of being trusted
* extra fields are dropped, so nothing unexpected reaches a template
* a payload without the minimum required content raises ``ContractError``
"""

from __future__ import annotations

VALID_INTENTS = {"cancel", "refund", "complaint", "inquiry", "thanks"}
VALID_TRENDS = {"rising", "flat", "falling"}

MAX_REASONS = 4
MAX_REASON_POINTS = 40
MAX_REPLY_CHARS = 200
MAX_SUMMARY_CHARS = 600


class ContractError(ValueError):
    """The model answered but the payload does not honour the contract."""


def _bounded_int(value, low: int = 0, high: int = 100) -> int:
    try:
        return max(low, min(high, int(round(float(value)))))
    except (TypeError, ValueError):
        return low


def _reasons(raw) -> list[dict]:
    cleaned: list[dict] = []
    for item in (raw or [])[:MAX_REASONS]:
        if not isinstance(item, dict):
            continue
        label = str(item.get("label", "")).strip()[:80]
        if not label:
            continue
        cleaned.append(
            {"label": label, "pts": _bounded_int(item.get("pts"), 0, MAX_REASON_POINTS)}
        )
    return cleaned


def _replies(raw) -> list[str]:
    replies = [str(item).strip()[:MAX_REPLY_CHARS] for item in (raw or [])]
    return [reply for reply in replies if reply][:3]


def analysis(payload: dict, *, require_replies: bool = False) -> dict:
    """Normalise an ``analyze`` / ``conversation`` payload."""
    if not isinstance(payload, dict):
        raise ContractError("payload must be an object")

    emotion = payload.get("emotion") or {}
    if not isinstance(emotion, dict):
        emotion = {}

    reasons = _reasons(payload.get("reasons"))
    replies = _replies(payload.get("suggested_replies"))
    if not reasons and not replies and not str(payload.get("summary", "")).strip():
        raise ContractError("payload has no usable content")
    if require_replies and not replies:
        raise ContractError("payload has no suggested replies")

    intent = str(payload.get("intent", "inquiry")).lower()
    trend = str(payload.get("trend", "flat")).lower()

    return {
        "emotion": {
            "anger": _bounded_int(emotion.get("anger")),
            "frustration": _bounded_int(emotion.get("frustration")),
            "satisfaction": _bounded_int(emotion.get("satisfaction")),
        },
        "intent": intent if intent in VALID_INTENTS else "inquiry",
        "urgency": _bounded_int(payload.get("urgency")),
        "escalate": bool(payload.get("escalate")),
        "reasons": reasons,
        "trend": trend if trend in VALID_TRENDS else "flat",
        "summary": str(payload.get("summary", "")).strip()[:MAX_SUMMARY_CHARS],
        "suggested_replies": replies,
    }


def replies(payload: dict) -> dict:
    """Normalise a replies-only payload."""
    cleaned = _replies(payload.get("suggested_replies"))
    if not cleaned:
        raise ContractError("payload has no suggested replies")
    return {"suggested_replies": cleaned}


def summary(payload: dict) -> dict:
    """Normalise a summary payload."""
    body = str(payload.get("summary", "")).strip()[:MAX_SUMMARY_CHARS]
    if not body:
        raise ContractError("empty summary")
    return {"summary": body}
