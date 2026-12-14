"""Conversation lifecycle: opening, messages, replies, feedback, summaries.

The service owns the transaction. Routes decide *who* may call it; this module
decides *what* happens and in which order.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import func, or_

from escalateiq_ai.worker import AnalysisWorker
from models import (
    Analysis,
    Channel,
    Conversation,
    Feedback,
    Message,
    Rule,
    RuleHit,
    Summary,
    TenantSettings,
    UsageCounter,
    db,
)
from services import scoring_service


class ConversationError(Exception):
    """Business rule violated (not a 404, not a 500)."""


# --------------------------------------------------------------------------- #
# Small helpers
# --------------------------------------------------------------------------- #
def channel_by_key(public_key: str) -> Channel:
    channel = Channel.query.filter_by(public_key=public_key, enabled=True).first()
    if channel is None:
        raise ConversationError("channel not found")
    return channel


def settings_for(tenant_id: int) -> TenantSettings:
    row = TenantSettings.query.get(tenant_id)
    if row is None:
        row = TenantSettings(tenant_id=tenant_id)
        db.session.add(row)
        db.session.flush()
    return row


def bump_usage(tenant_id: int, field: str, amount: int = 1) -> None:
    month = datetime.now(timezone.utc).strftime("%Y-%m")
    counter = UsageCounter.query.filter_by(tenant_id=tenant_id, month=month).first()
    if counter is None:
        counter = UsageCounter(tenant_id=tenant_id, month=month)
        db.session.add(counter)
        db.session.flush()
    setattr(counter, field, (getattr(counter, field) or 0) + amount)


def transcript_of(conversation_id: int, limit: int = 6) -> str:
    rows = (
        Message.query.filter_by(conversation_id=conversation_id)
        .order_by(Message.id.desc())
        .limit(limit)
        .all()
    )
    return "\n".join(f"{row.sender}: {row.body_redacted}" for row in reversed(rows))


def latest_analysis(conversation_id: int) -> Analysis | None:
    return (
        Analysis.query.filter_by(conversation_id=conversation_id)
        .order_by(Analysis.id.desc())
        .first()
    )


def get_conversation(tenant_id: int, conversation_id: int) -> Conversation:
    conversation = Conversation.query.filter_by(
        id=conversation_id, tenant_id=tenant_id
    ).first()
    if conversation is None:
        raise ConversationError("conversation not found")
    return conversation


# --------------------------------------------------------------------------- #
# Opening + messaging
# --------------------------------------------------------------------------- #
def open_conversation(
    *, channel: Channel, visitor_ref: str, visitor_name: str | None = None
) -> Conversation:
    conversation = Conversation(
        tenant_id=channel.tenant_id,
        channel_id=channel.id,
        visitor_ref=visitor_ref,
        visitor_name=visitor_name,
        status="open",
    )
    db.session.add(conversation)
    bump_usage(channel.tenant_id, "conversations")
    db.session.commit()
    return conversation


def add_visitor_message(
    conversation: Conversation,
    body: str,
    *,
    worker: AnalysisWorker | None = None,
    analyzer=None,
) -> Message:
    """Store the message, then score it. Scoring failure never loses a message.

    Three paths, in order of preference:

    * ``analyzer`` given -> the message is stored now and scored later, so a
      slow model provider never makes the customer wait;
    * ``worker`` given  -> scored inline (tests, single-box demos);
    * neither           -> rules only, exactly as before.
    """
    if not body.strip():
        raise ConversationError("empty message")

    message = store_visitor_message(conversation, body)

    if analyzer is not None:
        conversation.score = conversation.score or 0
        db.session.commit()
        analyzer.submit(conversation.id, conversation.tenant_id, body.strip())
        return message

    analyze_existing_message(conversation, message, worker=worker)
    return message


def store_visitor_message(conversation: Conversation, body: str) -> Message:
    """Clean, redact and persist one inbound message. No scoring here."""
    cleaned, redacted, pii_counts = scoring_service.prepare(body)
    message = Message(
        tenant_id=conversation.tenant_id,
        conversation_id=conversation.id,
        sender="visitor",
        body=body.strip(),
        body_clean=cleaned,
        body_redacted=redacted,
        meta={"pii": pii_counts},
    )
    db.session.add(message)
    conversation.last_visitor_at = datetime.now(timezone.utc)
    bump_usage(conversation.tenant_id, "messages")
    db.session.flush()
    return message


def analyze_existing_message(
    conversation: Conversation,
    message: Message,
    *,
    worker: AnalysisWorker | None = None,
) -> Analysis:
    """Score a message that is already in the database.

    Called inline by ``add_visitor_message`` and from the background worker, so
    both paths produce identical rows.
    """
    body = message.body
    settings = settings_for(conversation.tenant_id)
    rules = Rule.query.filter_by(tenant_id=conversation.tenant_id).all()
    previous = latest_analysis(conversation.id)
    message_count = Message.query.filter_by(conversation_id=conversation.id).count()

    scored = scoring_service.score_message(
        body,
        conversation=conversation,
        rules=rules,
        worker=worker,
        transcript=transcript_of(conversation.id),
        previous=previous,
        message_count=message_count,
        escalate_at=settings.escalate_at,
        warn_at=settings.warn_at,
        model_weight=settings.model_weight,
    )

    analysis = Analysis(
        tenant_id=conversation.tenant_id,
        conversation_id=conversation.id,
        message_id=message.id,
        emotions=scored.emotions,
        intent=scored.intent,
        urgency=float(scored.urgency or (50 if scored.score >= 40 else 25)),
        trend=scored.trend,
        reasons=scored.reasons,
        suggestions=scored.suggestions,
        model_points=scored.model_points,
        rules_points=scored.rules_points,
        score=scored.score,
        level=scored.level,
        model=None,
        prompt_version="v1" if scored.used_model else None,
        used_model=scored.used_model,
    )
    db.session.add(analysis)
    db.session.flush()

    for reason in scored.reasons:
        if reason.get("source") != "tenant":
            continue
        for rule in rules:
            if rule.title_ar == reason.get("label"):
                db.session.add(
                    RuleHit(
                        tenant_id=conversation.tenant_id,
                        rule_id=rule.id,
                        conversation_id=conversation.id,
                        analysis_id=analysis.id,
                        points=reason["pts"],
                    )
                )

    conversation.score = scored.score
    conversation.level = scored.level
    conversation.last_visitor_at = datetime.now(timezone.utc)
    if scored.intent == "complaint":
        conversation.complaint_count += 1
    if (
        settings.auto_escalate
        and scored.score >= settings.escalate_at
        and conversation.status != "resolved"
    ):
        conversation.status = "escalated"

    message.meta = dict(
        message.meta or {},
        pii=(message.meta or {}).get("pii", {}),
        ai_error=scored.model_error,
        used_model=scored.used_model,
    )
    if scored.used_model:
        bump_usage(conversation.tenant_id, "model_calls")

    db.session.commit()
    return analysis


def add_agent_message(conversation: Conversation, agent, body: str) -> Message:
    if not body.strip():
        raise ConversationError("empty reply")
    message = Message(
        tenant_id=conversation.tenant_id,
        conversation_id=conversation.id,
        sender="agent",
        body=body.strip(),
        body_clean=body.strip(),
        body_redacted=body.strip(),
    )
    db.session.add(message)
    conversation.assigned_to = conversation.assigned_to or agent.id
    db.session.commit()
    return message


# --------------------------------------------------------------------------- #
# Queue and reporting
# --------------------------------------------------------------------------- #
def queue(
    tenant_id: int,
    *,
    status: str | None = None,
    limit: int = 50,
    mine: int | None = None,
    include_unassigned: bool = False,
) -> list[Conversation]:
    """The inbox, ordered by risk.

    ``mine`` narrows the list to one agent's own conversations plus, optionally,
    the ones nobody has taken yet. Managers and supervisors call it without
    those arguments and see the whole workspace.
    """
    query = Conversation.query.filter(Conversation.tenant_id == tenant_id)
    if status:
        query = query.filter(Conversation.status == status)
    if mine is not None:
        if include_unassigned:
            query = query.filter(
                or_(
                    Conversation.assigned_to == mine,
                    Conversation.assigned_to.is_(None),
                )
            )
        else:
            query = query.filter(Conversation.assigned_to == mine)
    return (
        query.order_by(Conversation.score.desc(), Conversation.id.desc())
        .limit(limit)
        .all()
    )


def queue_stats(tenant_id: int) -> dict:
    rows = Conversation.query.filter_by(tenant_id=tenant_id).all()
    return {
        "total": len(rows),
        "open": sum(1 for row in rows if row.status == "open"),
        "escalated": sum(1 for row in rows if row.status == "escalated"),
        "resolved": sum(1 for row in rows if row.status == "resolved"),
        "critical": sum(1 for row in rows if row.level >= 3),
        "avg_score": round(sum(row.score for row in rows) / len(rows)) if rows else 0,
        "messages": Message.query.filter_by(tenant_id=tenant_id).count(),
        "analyses": Analysis.query.filter_by(tenant_id=tenant_id).count(),
    }


def set_status(conversation: Conversation, status: str, agent=None) -> Conversation:
    if status not in {"open", "escalated", "resolved"}:
        raise ConversationError("unknown status")
    conversation.status = status
    if status == "resolved" and agent is not None:
        conversation.assigned_to = conversation.assigned_to or agent.id
    db.session.commit()
    return conversation


def add_feedback(
    conversation: Conversation, *, verdict: str, agent_id: int | None, note: str = ""
) -> Feedback:
    if verdict not in {"ok", "wrong"}:
        raise ConversationError("verdict must be ok or wrong")
    row = Feedback(
        tenant_id=conversation.tenant_id,
        conversation_id=conversation.id,
        agent_id=agent_id,
        verdict=verdict,
        note=note[:400] or None,
    )
    db.session.add(row)
    db.session.commit()
    return row


def ensure_summary(
    conversation: Conversation, *, worker: AnalysisWorker | None = None
) -> Summary:
    """One summary per conversation; regenerate only when asked explicitly."""
    existing = (
        Summary.query.filter_by(conversation_id=conversation.id)
        .order_by(Summary.id.desc())
        .first()
    )
    if existing is not None:
        return existing

    rows = (
        Message.query.filter_by(conversation_id=conversation.id)
        .order_by(Message.id)
        .limit(30)
        .all()
    )
    transcript = "\n".join(f"{row.sender}: {row.body_redacted}" for row in rows)
    body = worker.summarise(transcript) if worker is not None else ""
    if not body:
        from escalateiq_ai.worker import FALLBACK_SUMMARY

        last = rows[-1].body_redacted[:200] if rows else ""
        body = FALLBACK_SUMMARY.format(
            subject=conversation.subject or "شكوى عميل", last=last
        )

    summary = Summary(
        tenant_id=conversation.tenant_id,
        conversation_id=conversation.id,
        body=body,
        prompt_version="v1",
    )
    db.session.add(summary)
    db.session.commit()
    return summary


def analytics(tenant_id: int) -> dict:
    """Everything the analytics page and the CSV export need."""
    conversations = Conversation.query.filter_by(tenant_id=tenant_id).all()
    analyses = (
        Analysis.query.filter_by(tenant_id=tenant_id)
        .order_by(Analysis.id.desc())
        .limit(500)
        .all()
    )
    feedback = Feedback.query.filter_by(tenant_id=tenant_id).all()

    reason_counter: dict[str, int] = {}
    for row in analyses:
        for reason in row.reasons or []:
            label = reason.get("label", "—")
            reason_counter[label] = reason_counter.get(label, 0) + 1

    intent_counter: dict[str, int] = {}
    for row in analyses:
        intent_counter[row.intent] = intent_counter.get(row.intent, 0) + 1

    per_day: dict[str, int] = {}
    for row in conversations:
        key = row.created_at.strftime("%d/%m")
        per_day[key] = per_day.get(key, 0) + 1

    return {
        "kpis": {
            "total": len(conversations),
            "escalated": sum(1 for row in conversations if row.status == "escalated"),
            "resolved": sum(1 for row in conversations if row.status == "resolved"),
            "avg_score": round(
                sum(row.score for row in conversations) / len(conversations)
            )
            if conversations
            else 0,
            "model_share": round(100 * sum(1 for row in analyses if row.used_model) / len(analyses))
            if analyses
            else 0,
            "accuracy": round(
                100 * sum(1 for row in feedback if row.verdict == "ok") / len(feedback)
            )
            if feedback
            else None,
        },
        "reasons": sorted(
            ({"label": k, "count": v} for k, v in reason_counter.items()),
            key=lambda item: item["count"],
            reverse=True,
        )[:8],
        "intents": intent_counter,
        "per_day": per_day,
    }


def message_count(conversation_id: int) -> int:
    return Message.query.filter_by(conversation_id=conversation_id).count()


def unread_guard(conversation: Conversation, tenant_id: int) -> Conversation:
    """Raise unless the conversation belongs to the tenant (404 semantics)."""
    return get_conversation(tenant_id, conversation.id)


def average_response_score(tenant_id: int) -> int:
    value = (
        db.session.query(func.avg(Conversation.score))
        .filter(Conversation.tenant_id == tenant_id)
        .scalar()
    )
    return int(value or 0)
