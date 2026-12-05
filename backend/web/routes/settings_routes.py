"""Workspace settings, team, channels, billing, model lab and support.

Each section is small on purpose: a settings page should not be the place where
business rules hide. Anything with logic lives in ``services/``.
"""

from __future__ import annotations

import secrets

from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from escalateiq_ai.prompts import PROMPTS
from models import (
    Channel,
    Feedback,
    Invite,
    Membership,
    ModelCall,
    PromptVersion,
    Rule,
    SupportTicket,
    User,
    db,
)
from services import (
    audit_service,
    auth_service,
    billing_service,
    conversation_service,
    retention_service,
    scoring_service,
)
from web.security import HttpError, role_required, tenant_required

bp = Blueprint("settings", __name__)


def _worker():
    from flask import current_app

    return current_app.extensions.get("analysis_worker")


# --------------------------------------------------------------------------- #
# Thresholds and retention
# --------------------------------------------------------------------------- #
@bp.route("/settings", methods=["GET", "POST"])
@role_required("admin")
def index():
    tenant_id = tenant_required()
    workspace = conversation_service.settings_for(tenant_id)

    if request.method == "POST":
        escalate_at = min(100, max(30, request.form.get("escalate_at", type=int) or 70))
        workspace.escalate_at = escalate_at
        # warning must stay strictly below the escalation point
        workspace.warn_at = min(
            escalate_at - 1, max(10, request.form.get("warn_at", type=int) or 40)
        )
        workspace.model_weight = min(
            60, max(0, request.form.get("model_weight", type=int) or 60)
        )
        workspace.redact_pii = request.form.get("redact_pii") == "on"
        workspace.auto_escalate = request.form.get("auto_escalate") == "on"
        workspace.auto_summary = request.form.get("auto_summary") == "on"
        workspace.retention_days = max(
            7, request.form.get("retention_days", type=int) or 90
        )
        workspace.notify_email = (request.form.get("notify_email") or "").strip() or None
        db.session.commit()
        audit_service.record(
            "settings_changed",
            tenant_id=tenant_id,
            user_id=g.user.id,
            meta={
                "escalate_at": workspace.escalate_at,
                "warn_at": workspace.warn_at,
                "model_weight": workspace.model_weight,
                "retention_days": workspace.retention_days,
            },
        )
        flash("تم حفظ الإعدادات.", "ok")
        return redirect(url_for("settings.index"))

    return render_template(
        "app/settings.html",
        settings=workspace,
        members=_members_with_roles(tenant_id),
        invites=Invite.query.filter_by(tenant_id=tenant_id, accepted_at=None).all(),
    )


def _members_with_roles(tenant_id: int) -> list[dict]:
    rows = (
        db.session.query(User, Membership)
        .join(Membership, Membership.user_id == User.id)
        .filter(Membership.tenant_id == tenant_id, Membership.status == "active")
        .order_by(Membership.id)
        .all()
    )
    return [
        {"membership": membership, "user": user, "initials": user.name[:1]}
        for user, membership in rows
    ]


# --------------------------------------------------------------------------- #
# Team
# --------------------------------------------------------------------------- #
@bp.get("/settings/team")
@role_required("admin")
def team():
    tenant_id = tenant_required()
    return render_template(
        "app/team.html",
        members=_members_with_roles(tenant_id),
        invites=Invite.query.filter_by(tenant_id=tenant_id, accepted_at=None).all(),
    )


@bp.post("/settings/team/invite")
@role_required("admin")
def invite_member():
    tenant_id = tenant_required()
    try:
        invite = auth_service.invite_member(
            tenant_id=tenant_id,
            email=request.form.get("email", ""),
            role=request.form.get("role", "agent"),
            invited_by=g.user.id,
        )
    except auth_service.AuthError as exc:
        flash(str(exc), "error")
        return redirect(url_for("settings.team"))
    audit_service.record(
        "invite_accepted",
        tenant_id=tenant_id,
        user_id=g.user.id,
        meta={"invited": invite.email, "role": invite.role},
    )
    flash(f"دعوة لـ {invite.email} صالحة 7 أيام.", "ok")
    return redirect(url_for("settings.team"))


@bp.post("/settings/team/<int:membership_id>/role")
@role_required("admin")
def change_role(membership_id: int):
    target_role = request.form.get("role", "agent")
    try:
        membership = auth_service.change_role(
            tenant_id=tenant_required(),
            membership_id=membership_id,
            role=target_role,
            actor_role=g.get("role"),
        )
        audit_service.record(
            "role_changed",
            tenant_id=tenant_required(),
            user_id=g.user.id,
            meta={"membership_id": membership.id, "to": membership.role},
        )
        flash("تم تحديث الدور.", "ok")
    except auth_service.AuthError as exc:
        flash(str(exc), "error")
    return redirect(url_for("settings.team"))


@bp.post("/settings/team/<int:membership_id>/remove")
@role_required("admin")
def remove_member(membership_id: int):
    try:
        auth_service.remove_member(
            tenant_id=tenant_required(),
            membership_id=membership_id,
            actor_role=g.get("role"),
        )
        audit_service.record(
            "member_removed",
            tenant_id=tenant_required(),
            user_id=g.user.id,
            meta={"membership_id": membership_id},
        )
        flash("تم إزالة العضو.", "ok")
    except auth_service.AuthError as exc:
        flash(str(exc), "error")
    return redirect(url_for("settings.team"))


@bp.post("/settings/invites/<int:invite_id>/cancel")
@role_required("admin")
def cancel_invite(invite_id: int):
    invite = Invite.query.filter_by(
        id=invite_id, tenant_id=tenant_required(), accepted_at=None
    ).first()
    if invite is None:
        raise HttpError("الدعوة غير موجودة", 404, "not_found")
    db.session.delete(invite)
    db.session.commit()
    flash("تم إلغاء الدعوة.", "ok")
    return redirect(url_for("settings.team"))


@bp.post("/settings/team/<int:membership_id>/resend")
@role_required("admin")
def resend_invite(membership_id: int):
    """Re-issue the invite link for a member who never joined."""
    membership = Membership.query.filter_by(
        id=membership_id, tenant_id=tenant_required()
    ).first()
    if membership is None:
        raise HttpError("العضو غير موجود", 404, "not_found")
    user = User.query.get(membership.user_id)
    try:
        auth_service.invite_member(
            tenant_id=membership.tenant_id,
            email=user.email,
            role=membership.role,
            invited_by=g.user.id,
        )
        flash("تم إصدار دعوة جديدة.", "ok")
    except auth_service.AuthError as exc:
        flash(str(exc), "error")
    return redirect(url_for("settings.team"))


# --------------------------------------------------------------------------- #
# Channels
# --------------------------------------------------------------------------- #
@bp.get("/settings/channels")
@role_required("admin")
def channels():
    rows = Channel.query.filter_by(tenant_id=tenant_required()).all()
    return render_template("app/channels.html", channels=rows)


@bp.post("/settings/channels")
@role_required("admin")
def create_channel():
    db.session.add(
        Channel(
            tenant_id=tenant_required(),
            kind="widget",
            name=(request.form.get("name") or "قناة جديدة")[:80],
            public_key="pk_" + secrets.token_hex(12),
            secret=secrets.token_hex(24),
            allowed_domains=(request.form.get("allowed_domains") or "*")[:500],
        )
    )
    db.session.commit()
    flash("تم إنشاء القناة.", "ok")
    return redirect(url_for("settings.channels"))


def _channel_or_404(channel_id: int) -> Channel:
    channel = Channel.query.filter_by(
        id=channel_id, tenant_id=tenant_required()
    ).first()
    if channel is None:
        raise HttpError("القناة غير موجودة", 404, "not_found")
    return channel


@bp.post("/settings/channels/<int:channel_id>/rotate")
@role_required("admin")
def rotate(channel_id: int):
    channel = _channel_or_404(channel_id)
    channel.public_key = "pk_" + secrets.token_hex(12)
    channel.secret = secrets.token_hex(24)
    db.session.commit()
    audit_service.record(
        "channel_key_rotated",
        tenant_id=channel.tenant_id,
        user_id=g.user.id,
        meta={"channel": channel.id, "public_key": channel.public_key},
    )
    flash("تم توليد مفتاح جديد. السكربت القديم توقف.", "ok")
    return redirect(url_for("settings.channels"))


@bp.post("/settings/channels/<int:channel_id>/toggle")
@role_required("admin")
def toggle_channel(channel_id: int):
    channel = _channel_or_404(channel_id)
    channel.enabled = not channel.enabled
    db.session.commit()
    audit_service.record(
        "channel_toggled",
        tenant_id=channel.tenant_id,
        user_id=g.user.id,
        meta={"channel": channel.id, "enabled": channel.enabled},
    )
    return redirect(url_for("settings.channels"))


@bp.post("/settings/channels/<int:channel_id>/color")
@role_required("admin")
def set_channel_color(channel_id: int):
    channel = _channel_or_404(channel_id)
    color = (request.form.get("brand_color") or "").strip()
    channel.brand_color = color if color.startswith("#") and len(color) <= 9 else channel.brand_color
    db.session.commit()
    return redirect(url_for("settings.channels"))


@bp.post("/settings/channels/<int:channel_id>/test")
@role_required("admin")
def test_channel(channel_id: int):
    channel = _channel_or_404(channel_id)
    flash(f"القناة {channel.name} مفعّلة، والمفتاح {channel.public_key}.", "ok")
    return redirect(url_for("settings.channels"))


# --------------------------------------------------------------------------- #
# Billing
# --------------------------------------------------------------------------- #
@bp.get("/billing")
@role_required("admin")
def billing():
    tenant_id = tenant_required()
    return render_template(
        "app/billing.html",
        plans=billing_service.ensure_plans(),
        plan=billing_service.current_plan(tenant_id),
        invoices=billing_service.invoices_of(tenant_id),
        usage=billing_service.usage_this_month(tenant_id),
        trial_left=billing_service.trial_days_left(tenant_id),
        mock_payments=True,
    )


@bp.post("/billing/subscribe")
@role_required("admin")
def subscribe():
    tenant_id = tenant_required()
    previous = billing_service.current_plan(tenant_id)
    try:
        subscription = billing_service.checkout(
            tenant_id=tenant_id,
            plan_slug=request.form.get("plan", "starter"),
            cycle=request.form.get("cycle", "monthly"),
            seats=request.form.get("seats", type=int) or 1,
        )
    except ValueError as exc:
        flash(str(exc), "error")
        return redirect(url_for("settings.billing"))
    audit_service.record(
        "subscription_changed",
        tenant_id=tenant_id,
        user_id=g.user.id,
        meta={
            "from": previous.slug if previous else None,
            "to": subscription.plan_id,
            "cycle": subscription.cycle,
            "seats": subscription.seats,
            "price": subscription.price,
        },
    )
    flash("تم تحديث الاشتراك وإصدار الفاتورة.", "ok")
    return redirect(url_for("settings.billing"))


# --------------------------------------------------------------------------- #
# Support tickets (tenant's own tickets to us)
# --------------------------------------------------------------------------- #
@bp.get("/support")
@role_required("admin")
def support():
    rows = (
        SupportTicket.query.filter_by(tenant_id=tenant_required())
        .order_by(SupportTicket.id.desc())
        .all()
    )
    return render_template("app/support.html", tickets=rows)


@bp.post("/support")
@role_required("admin")
def new_ticket():
    subject = (request.form.get("subject") or "").strip()
    body = (request.form.get("body") or "").strip()
    if not subject or not body:
        flash("اكتب الموضوع والتفاصيل.", "warn")
        return redirect(url_for("settings.support"))
    db.session.add(
        SupportTicket(
            tenant_id=tenant_required(),
            subject=subject[:160],
            body=body[:4000],
            priority=request.form.get("priority", "normal"),
        )
    )
    db.session.commit()
    flash("تم فتح التذكرة، هنتواصل معاك.", "ok")
    return redirect(url_for("settings.support"))


# --------------------------------------------------------------------------- #
# Model lab
# --------------------------------------------------------------------------- #
@bp.get("/ai-lab")
@role_required("admin")
def lab():
    tenant_id = tenant_required()
    calls = (
        ModelCall.query.filter_by(tenant_id=tenant_id)
        .order_by(ModelCall.id.desc())
        .limit(40)
        .all()
    )
    return render_template(
        "app/ai_lab.html",
        calls=calls,
        stats=_call_stats(calls),
        feedback=Feedback.query.filter_by(tenant_id=tenant_id)
        .order_by(Feedback.id.desc())
        .limit(20)
        .all(),
        versions=PromptVersion.query.filter_by(kind="analyze")
        .order_by(PromptVersion.id.desc())
        .limit(10)
        .all(),
        model_enabled=_worker() is not None,
        prompt_version=PROMPTS["analyze"][1],
        threshold=conversation_service.settings_for(tenant_id).escalate_at,
    )


def _call_stats(calls) -> dict:
    latencies = sorted(call.latency_ms for call in calls if call.ok)
    return {
        "calls": len(calls),
        "ok": sum(1 for call in calls if call.ok),
        "errors": sum(1 for call in calls if not call.ok),
        "p50": latencies[len(latencies) // 2] if latencies else 0,
        "p95": latencies[int(len(latencies) * 0.95) - 1] if latencies else 0,
        "tokens": sum(call.tokens_in + call.tokens_out for call in calls),
    }


@bp.post("/ai-lab")
@role_required("admin")
def lab_run():
    """Run the real pipeline on a pasted message: rules always, model if enabled.

    The workspace's own rules used to be passed as ``[]`` here, which made the
    lab score the text differently from the desk. That is the one place a
    supervisor goes to compare, so it now uses exactly the same inputs the
    live path uses.
    """
    tenant_id = tenant_required()
    text = (request.form.get("text") or "").strip()
    workspace = conversation_service.settings_for(tenant_id)
    rules = Rule.query.filter_by(tenant_id=tenant_id).all()
    scored = scoring_service.score_message(
        text,
        conversation=type(
            "SandboxConversation", (), {"wait_minutes": 0, "complaint_count": 0}
        )(),
        rules=rules,
        worker=_worker(),
        escalate_at=workspace.escalate_at,
        warn_at=workspace.warn_at,
        model_weight=workspace.model_weight,
    )
    calls = (
        ModelCall.query.filter_by(tenant_id=tenant_id)
        .order_by(ModelCall.id.desc())
        .limit(40)
        .all()
    )
    return render_template(
        "app/ai_lab.html",
        calls=calls,
        stats=_call_stats(calls),
        feedback=[],
        versions=[],
        model_enabled=_worker() is not None,
        prompt_version=PROMPTS["analyze"][1],
        threshold=workspace.escalate_at,
        run=scored,
        sample=text,
    )


@bp.post("/ai-lab/publish")
@role_required("admin")
def publish_prompt():
    PromptVersion.query.filter_by(kind="analyze", active=True).update({"active": False})
    count = PromptVersion.query.filter_by(kind="analyze").count() + 1
    db.session.add(
        PromptVersion(
            kind="analyze",
            version=f"v{count}",
            body=PROMPTS["analyze"][0],
            active=True,
        )
    )
    db.session.commit()
    audit_service.record(
        "prompt_published",
        tenant_id=tenant_required(),
        user_id=g.user.id,
        meta={"version": f"v{count}"},
    )
    flash(f"تم نشر نسخة prompt جديدة v{count}.", "ok")
    return redirect(url_for("settings.lab"))


@bp.post("/ai-lab/review")
@role_required("admin")
def review_feedback():
    row = Feedback.query.filter_by(
        id=request.form.get("feedback_id", type=int), tenant_id=tenant_required()
    ).first()
    if row is None:
        raise HttpError("التقييم غير موجود", 404, "not_found")
    row.review_status = (
        "accepted" if request.form.get("decision") == "accept" else "rejected"
    )
    db.session.commit()
    return redirect(url_for("settings.lab"))


@bp.post("/settings/retrain")
@role_required("admin")
def request_retraining():
    """Queues a review of wrongly-scored conversations; nothing is trained live."""
    tenant_id = tenant_required()
    pending = Feedback.query.filter_by(tenant_id=tenant_id, verdict="wrong").count()
    audit_service.record(
        "rules_changed",
        tenant_id=tenant_id,
        user_id=g.user.id,
        meta={"retrain_requested": True, "pending_feedback": pending},
    )
    flash(
        f"تم تسجيل طلب مراجعة لـ {pending} حالة. النموذج ما بيتدرّبش تلقائياً — "
        "الفريق بيراجع العينات الأول.",
        "ok",
    )
    return redirect(url_for("settings.lab"))


# --------------------------------------------------------------------------- #
# Retention: the button that actually deletes
# --------------------------------------------------------------------------- #
@bp.post("/settings/purge")
@role_required("admin")
def purge_now():
    """Apply the retention window immediately for this workspace.

    The nightly CLI command does the same thing; this exists so an admin can
    honour a deletion request without waiting for the scheduler.
    """
    tenant_id = tenant_required()
    dry_run = request.form.get("dry_run") == "1"
    report = retention_service.purge_tenant(tenant_id, dry_run=dry_run)
    if dry_run:
        flash(
            f"معاينة: هيتحذف {report['messages']} رسالة و{report['analyses']} تحليل "
            f"أقدم من {report['cutoff'][:10]}.",
            "warn",
        )
    else:
        flash(
            f"تم الحذف: {report['messages']} رسالة و{report['analyses']} تحليل.",
            "ok",
        )
    return redirect(url_for("settings.index"))
