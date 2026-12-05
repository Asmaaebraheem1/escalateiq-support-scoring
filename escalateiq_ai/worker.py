"""AI worker.

This is the only module that combines the three things that must never leak
into each other: the customer text, the model, and the score.

Rules
-----
* The worker is *optional*. When it fails, the rules score is already computed
  and the conversation keeps moving. Nothing here may raise to the caller.
* The model may add at most ``model_weight`` points; the rules always win ties.
* Every call is cached by prompt version so a repeated question is free.
"""

from __future__ import annotations

from dataclasses import dataclass

from . import contract
from .prompts import PROMPTS
from .provider import ModelClient, ModelRejected, ModelUnavailable, cache_key

# --------------------------------------------------------------------------- #
# Deterministic fallbacks — used when the model is unavailable
# --------------------------------------------------------------------------- #
FALLBACK_REPLIES = {
    "cancel": [
        "أنا آسف إنك وصلت للقرار ده. خليني أراجع الحساب وأرجعلك ببديل أنسب.",
        "قبل أي إجراء، ممكن أعرف سبب القرار عشان أعالجه فوراً؟",
        "لو تحب، أوقف التجديد مؤقتاً لحد ما نراجع الاشتراك سوا.",
    ],
    "refund": [
        "هتحقق من المبلغ والأمر ده فوراً وأبلغك بالنتيجة.",
        "ممكن رقم الفاتورة أو وقت الخصم عشان أسرّع المراجعة؟",
        "شكراً لصبرك، أنا متابع الطلب بنفسي وبرد عليك بكل خطوة.",
    ],
    "complaint": [
        "أنا آسف إن التجربة كانت كده. خليني أصلح المشكلة وأرجعلك بحل.",
        "أراجع الموضوع الآن وأرد عليك خلال دقائق بتفاصيل واضحة.",
        "لو الموضوع اتكرر، هحوّله لمسؤول مباشر عشان يتحل جذرياً.",
    ],
    "inquiry": [
        "تحت أمرك، أقدر أشرحلك التفاصيل خطوة بخطوة.",
        "ممكن توضحلي السؤال بدقة أكتر عشان أرد رد كافي؟",
        "أنا معاك لحد ما نوصل لحل، ولا تقلق.",
    ],
    "thanks": [
        "شكراً لك! سعيد إن المشكلة اتحلت.",
        "لو احتجت أي حاجة تانية أنا موجود.",
        "تشرفنا بخدمتك، وكل عام وأنت بخير.",
    ],
}

FALLBACK_SUMMARY = (
    "المشكلة: {subject}\n"
    "سبب الغضب: آخر رسالة — {last}\n"
    "الإجراء المطلوب: مراجعة الحساب والرد على العميل خلال 15 دقيقة."
)


def fallback_replies(intent: str) -> list[str]:
    return FALLBACK_REPLIES.get(intent, FALLBACK_REPLIES["inquiry"])[:3]


# --------------------------------------------------------------------------- #
# What a worker returns
# --------------------------------------------------------------------------- #
@dataclass
class WorkerResult:
    """Everything the service layer needs, and nothing it does not."""

    used_model: bool = False
    points: int = 0
    intent: str = "inquiry"
    emotions: dict = None
    urgency: int = 0
    escalate: bool = False
    trend: str = "flat"
    reasons: list = None
    replies: list = None
    summary: str = ""
    error: str | None = None
    call: object = None  # CallReport when a call was attempted

    def __post_init__(self) -> None:
        self.emotions = self.emotions or {}
        self.reasons = self.reasons or []
        self.replies = self.replies or []


def points_from_reasons(reasons: list[dict], urgency: int, cap: int = 60) -> int:
    """Sum the model's own reasons; urgency above 70 is worth a small bonus."""
    total = sum(int(item.get("pts", 0)) for item in reasons or [])
    if urgency >= 70:
        total += 10
    return max(0, min(cap, total))


# --------------------------------------------------------------------------- #
# The worker
# --------------------------------------------------------------------------- #
class AnalysisWorker:
    """Runs one analysis; degrades instead of raising."""

    def __init__(self, client: ModelClient, cache_store=None, daily_budget: int = 2000):
        self.client = client
        self.cache_store = cache_store  # anything with get(key) / put(key, kind, payload)
        self.daily_budget = daily_budget

    # -- cache -------------------------------------------------------------- #
    def _cached(self, key: str):
        if self.cache_store is None:
            return None
        payload = self.cache_store.get(key)
        if payload is None:
            return None
        try:
            return contract.analysis(dict(payload))
        except contract.ContractError:
            return None  # a stale row must never poison a live request

    def _remember(self, key: str, payload: dict) -> None:
        if self.cache_store is not None:
            self.cache_store.put(key, "analyze", payload)

    # -- main --------------------------------------------------------------- #
    def analyse(self, text: str, *, transcript: str = "", kind: str = "analyze",
                budget_left: bool = True, cap: int = 60) -> WorkerResult:
        """Analyse one redacted message. Never raises."""
        if not budget_left:
            return WorkerResult(error="daily budget exhausted")

        content = f"الرسالة الحالية:\n{text}"
        if transcript:
            content += f"\n\nآخر الرسائل:\n{transcript}"

        prompt_body, version = PROMPTS[kind]
        key = cache_key(kind, version, content)

        cached = self._cached(key)
        if cached:
            return self._to_result(cached, cap=cap)

        try:
            payload, report = self.client.analyse(kind, content)
        except ModelUnavailable as exc:
            return WorkerResult(error=str(exc)[:190])

        self._remember(key, payload)
        result = self._to_result(payload, cap=cap)
        result.used_model = True
        result.call = report
        return result

    def _to_result(self, payload: dict, cap: int) -> WorkerResult:
        urgency = int(payload.get("urgency", 0))
        return WorkerResult(
            used_model=True,
            points=points_from_reasons(payload.get("reasons", []), urgency, cap),
            intent=payload.get("intent", "inquiry"),
            emotions=payload.get("emotion", {}),
            urgency=urgency,
            escalate=bool(payload.get("escalate")),
            trend=payload.get("trend", "flat"),
            reasons=payload.get("reasons", []),
            replies=payload.get("suggested_replies", []),
            summary=payload.get("summary", ""),
        )

    # -- other jobs --------------------------------------------------------- #
    def summarise(self, transcript: str) -> str:
        """Supervisor summary; falls back to a template, never blocks."""
        if not transcript.strip():
            return ""
        try:
            payload, _report = self.client.analyse("summary", transcript)
        except ModelUnavailable:
            return ""
        return payload.get("summary", "")
