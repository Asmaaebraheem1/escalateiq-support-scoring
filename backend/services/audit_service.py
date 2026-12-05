"""Audit log: the record of who did what inside somebody else's workspace.

This exists because the product makes a promise on screen. The platform
overview says every workspace opened by support is recorded, so it has to be
true. A promise in a template and a table nobody writes to is the worst kind of
bug: it looks fine until an auditor asks for the rows.

Design: append-only, best effort, never blocking. Losing an audit row must not
fail the action that produced it, but every write is committed immediately so a
later rollback in the same request cannot swallow it.
"""

from __future__ import annotations

import logging

from flask import has_request_context, request
from sqlalchemy.exc import SQLAlchemyError

from models import AuditLog, db

log = logging.getLogger(__name__)

# Action names are strings, not enums, because they appear in the UI as-is and
# adding one must not need a migration.
ACTIONS = {
    "login": "تسجيل دخول",
    "logout": "تسجيل خروج",
    "signup": "إنشاء مساحة",
    "login_failed": "محاولة دخول فاشلة",
    "password_changed": "تغيير كلمة المرور",
    "password_reset_requested": "طلب استعادة كلمة المرور",
    "invite_accepted": "قبول دعوة",
    "role_changed": "تغيير دور عضو",
    "member_removed": "إزالة عضو",
    "channel_key_rotated": "توليد مفتاح قناة",
    "channel_toggled": "تشغيل/إيقاف قناة",
    "rules_changed": "تعديل قاعدة",
    "settings_changed": "تعديل إعدادات",
    "subscription_changed": "تغيير الاشتراك",
    "prompt_published": "نشر نسخة prompt",
    "admin_impersonated": "دخول دعم لمساحة عميل",
    "tenant_status_changed": "تغيير حالة مساحة",
    "retention_purged": "حذف بيانات قديمة",
    "widget_session": "جلسة زائر",
}


def record(
    action: str,
    *,
    tenant_id: int | None = None,
    user_id: int | None = None,
    meta: dict | None = None,
    commit_now: bool = True,
) -> AuditLog | None:
    """Append one audit row. Never raises.

    ``meta`` must never contain message text or personal data — it is for
    identifiers and small decisions (``{"from": "agent", "to": "admin"}``).
    """
    if not has_request_context():
        ip, agent = None, None
    else:
        ip = request.headers.get("X-Forwarded-For", request.remote_addr or "")
        ip = ip.split(",")[0].strip()[:60] or None
        agent = (request.user_agent.string or "")[:200] or None

    try:
        row = AuditLog(
            action=action[:80],
            tenant_id=tenant_id,
            user_id=user_id,
            meta=(meta or {}),
        )
        # ip/ua live inside meta so the table stays one shape everywhere
        if ip or agent:
            row.meta = dict(row.meta, ip=ip, ua=agent)
        db.session.add(row)
        if commit_now:
            db.session.commit()
        else:
            db.session.flush()
        return row
    except SQLAlchemyError:  # pragma: no cover - logging must not break a request
        log.exception("audit write failed for action=%s", action)
        db.session.rollback()
        return None


def label(action: str) -> str:
    return ACTIONS.get(action, action)


def recent(*, tenant_id: int | None = None, limit: int = 50) -> list[AuditLog]:
    query = AuditLog.query
    if tenant_id is not None:
        query = query.filter(AuditLog.tenant_id == tenant_id)
    return query.order_by(AuditLog.id.desc()).limit(limit).all()


def count(*, tenant_id: int | None = None, action: str | None = None) -> int:
    query = AuditLog.query
    if tenant_id is not None:
        query = query.filter(AuditLog.tenant_id == tenant_id)
    if action is not None:
        query = query.filter(AuditLog.action == action)
    return query.count()
