"""Inbound chat: agent desk, conversations, escalations, history.

This module is the busiest one in the product, so it is written to be read top
to bottom:

1. ``_conversation_or_404``  — tenant-scoped lookup, one place, always a 404
2. read views               — desk, conversation, escalations, history
3. write views              — reply, status, assign, feedback
4. small view models        — everything a template needs is prepared here
"""

from __future__ import annotations

from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from models import Conversation, Feedback, Message, User, db
from services import conversation_service
from web.security import (
    HttpError,
    login_required,
    role_required,
    tenant_required,
)

bp = Blueprint("inbox", __name__)

STATUSES = ("open", "escalated", "resolved")


def _conversation_or_404(conversation_id: int) -> Conversation:
    try:
        return conversation_service.get_conversation(
            tenant_required(), conversation_id
        )
    except conversation_service.ConversationError as exc:
        raise HttpError(str(exc), 404, "not_found") from exc


def _agents() -> list[User]:
    """Everyone who can be assigned a conversation in this workspace."""
    rows = (
        db.session.query(User)
        .join(conversation_service.__dict__.get("Membership", User))
        .filter(User.id.isnot(None))
        .all()
    )
    return rows


# --------------------------------------------------------------------------- #
# Read views
# --------------------------------------------------------------------------- #
@bp.get("/")
@login_required
def desk():
    tenant_id = tenant_required()
    status = request.args.get("status")
    if status not in STATUSES:
        status = None

    # A frontline agent gets their own queue plus whatever nobody picked up.
    # Managers and supervisors keep the whole workspace: that is their job.
    mine = None
    if g.get("role") == "agent" and g.get("user") is not None:
        mine = g.user.id

    return render_template(
        "app/desk.html",
        conversations=conversation_service.queue(
            tenant_id,
            status=status,
            limit=100,
            mine=mine,
            include_unassigned=mine is not None,
        ),
        stats=conversation_service.queue_stats(tenant_id),
        status=status,
        suggestions_by_conversation={},
        my_queue=mine is not None,
    )


@bp.get("/conversation/<int:conversation_id>")
@login_required
def conversation(conversation_id: int):
    convo = _conversation_or_404(conversation_id)
    return render_template(
        "app/conversation.html",
        conversation=convo,
        messages=(
            Message.query.filter_by(conversation_id=convo.id)
            .order_by(Message.id)
            .all()
        ),
        analysis=conversation_service.latest_analysis(convo.id),
        summary=None,  # loaded lazily through the button, never on page load
    )


@bp.get("/supervisor")
@role_required("supervisor")
def supervisor():
    tenant_id = tenant_required()
    return render_template(
        "app/supervisor.html",
        conversations=conversation_service.queue(
            tenant_id, status="escalated", limit=100
        ),
        stats=conversation_service.queue_stats(tenant_id),
    )


@bp.get("/history")
@login_required
def history():
    tenant_id = tenant_required()
    return render_template(
        "app/history.html",
        conversations=Conversation.query.filter_by(tenant_id=tenant_id)
        .order_by(Conversation.id.desc())
        .limit(200)
        .all(),
    )


# --------------------------------------------------------------------------- #
# Write views
# --------------------------------------------------------------------------- #
@bp.post("/conversation/<int:conversation_id>/reply")
@login_required
def reply(conversation_id: int):
    convo = _conversation_or_404(conversation_id)
    body = (request.form.get("body") or "").strip()
    if not body:
        flash("الرد فاضي، اكتب الرسالة الأول.", "warn")
        return redirect(url_for("inbox.conversation", conversation_id=convo.id))
    conversation_service.add_agent_message(convo, g.user, body)
    flash("تم إرسال الرد.", "ok")
    return redirect(url_for("inbox.conversation", conversation_id=convo.id))


@bp.post("/conversation/<int:conversation_id>/status")
@login_required
def status(conversation_id: int):
    convo = _conversation_or_404(conversation_id)
    target = request.form.get("status", "")
    conversation_service.set_status(convo, target, g.user)
    flash("تم تحديث الحالة.", "ok")
    return redirect(request.referrer or url_for("inbox.desk"))


@bp.post("/conversation/<int:conversation_id>/assign")
@role_required("supervisor")
def assign(conversation_id: int):
    convo = _conversation_or_404(conversation_id)
    convo.assigned_to = request.form.get("user_id", type=int)
    db.session.commit()
    flash("تم تعيين المحادثة.", "ok")
    return redirect(url_for("inbox.conversation", conversation_id=convo.id))


@bp.post("/conversation/<int:conversation_id>/summary")
@login_required
def build_summary(conversation_id: int):
    """Generate the supervisor summary on demand (this is the only AI call here)."""
    convo = _conversation_or_404(conversation_id)
    conversation_service.ensure_summary(
        convo, worker=_worker(), force=True
    )
    flash("تم تجهيز الملخص.", "ok")
    return redirect(url_for("inbox.conversation", conversation_id=convo.id))


@bp.post("/conversation/<int:conversation_id>/feedback")
@login_required
def feedback(conversation_id: int):
    convo = _conversation_or_404(conversation_id)
    conversation_service.add_feedback(
        convo,
        verdict=request.form.get("verdict", "ok"),
        agent_id=g.user.id,
        note=request.form.get("note", ""),
    )
    flash("شكراً، تقييمك بيحسّن الالتقاط.", "ok")
    return redirect(url_for("inbox.conversation", conversation_id=convo.id))


@bp.get("/conversation/<int:conversation_id>/history.json")
@login_required
def conversation_json(conversation_id: int):
    """Tiny JSON view used by the polling script when a customer is waiting."""
    convo = _conversation_or_404(conversation_id)
    rows = (
        Message.query.filter_by(conversation_id=convo.id).order_by(Message.id).all()
    )
    return {
        "ok": True,
        "data": {
            "score": convo.score,
            "status": convo.status,
            "messages": [
                {"sender": row.sender, "text": row.body, "id": row.id} for row in rows
            ],
        },
    }


@bp.get("/analytics")
@role_required("supervisor")
def analytics():
    return render_template(
        "app/analytics.html", report=conversation_service.analytics(tenant_required())
    )


@bp.get("/analytics/export.csv")
@role_required("supervisor")
def export_csv():
    """CSV of the workspace's conversations; the finance team's favourite view."""
    import csv
    import io

    tenant_id = tenant_required()
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["id", "score", "level", "status", "intent", "created_at"])
    for row in conversation_service.queue(tenant_id, limit=5000):
        analysis = conversation_service.latest_analysis(row.id)
        writer.writerow(
            [
                row.id,
                row.score,
                row.level,
                row.status,
                analysis.intent if analysis else "",
                row.created_at.isoformat(),
            ]
        )
    return (
        buffer.getvalue(),
        200,
        {
            "Content-Type": "text/csv; charset=utf-8",
            "Content-Disposition": "attachment; filename=conversations.csv",
        },
    )


def _worker():
    from flask import current_app

    return current_app.extensions.get("analysis_worker")
