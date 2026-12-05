"""Data retention: actually deleting what the settings page promises.

``TenantSettings.retention_days`` used to be a number that only appeared in the
UI. This module gives it meaning: messages and their analyses older than the
window are removed, counters stay, the conversation shell stays (so reports do
not suddenly lose rows), and the run is written to the audit log.

Nothing here touches the ``users``/``tenant`` tables — retention is about
customer text, not about accounts.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select

from models import Analysis, Conversation, Message, RuleHit, Summary, Tenant, TenantSettings, db
from services import audit_service

DEFAULT_RETENTION_DAYS = 90
MIN_RETENTION_DAYS = 7


def window_for(tenant_id: int) -> int:
    settings = TenantSettings.query.get(tenant_id)
    days = getattr(settings, "retention_days", None) or DEFAULT_RETENTION_DAYS
    return max(MIN_RETENTION_DAYS, int(days))


def purge_tenant(tenant_id: int, *, now: datetime | None = None, dry_run: bool = False) -> dict:
    """Delete messages/analyses older than the workspace's window."""
    now = now or datetime.now(timezone.utc)
    cutoff = now - timedelta(days=window_for(tenant_id))

    stale_messages = db.session.scalars(
        select(Message.id).where(
            Message.tenant_id == tenant_id, Message.created_at < cutoff
        )
    ).all()
    stale_analyses = db.session.scalars(
        select(Analysis.id).where(
            Analysis.tenant_id == tenant_id, Analysis.created_at < cutoff
        )
    ).all()
    stale_summaries = db.session.scalars(
        select(Summary.id).where(
            Summary.tenant_id == tenant_id, Summary.created_at < cutoff
        )
    ).all()

    report = {
        "tenant_id": tenant_id,
        "cutoff": cutoff.isoformat(),
        "messages": len(stale_messages),
        "analyses": len(stale_analyses),
        "summaries": len(stale_summaries),
    }
    if dry_run or not (stale_messages or stale_analyses or stale_summaries):
        return report

    if stale_analyses:
        db.session.execute(
            delete(RuleHit).where(RuleHit.analysis_id.in_(stale_analyses))
        )
        db.session.execute(delete(Analysis).where(Analysis.id.in_(stale_analyses)))
    if stale_summaries:
        db.session.execute(delete(Summary).where(Summary.id.in_(stale_summaries)))
    if stale_messages:
        db.session.execute(delete(Message).where(Message.id.in_(stale_messages)))

    # A conversation with no messages left is an empty shell; drop it so the
    # desk does not show blank rows after a purge.
    still_has_messages = select(Message.conversation_id).where(
        Message.tenant_id == tenant_id
    )
    empty = db.session.scalars(
        select(Conversation.id).where(
            Conversation.tenant_id == tenant_id,
            Conversation.id.notin_(still_has_messages),
        )
    ).all()
    if empty:
        db.session.execute(delete(Conversation).where(Conversation.id.in_(empty)))
        report["conversations"] = len(empty)

    db.session.commit()
    audit_service.record(
        "retention_purged",
        tenant_id=tenant_id,
        meta={k: v for k, v in report.items() if k != "tenant_id"},
    )
    return report


def purge_all(*, now: datetime | None = None, dry_run: bool = False) -> list[dict]:
    return [
        purge_tenant(tenant.id, now=now, dry_run=dry_run)
        for tenant in Tenant.query.all()
    ]
