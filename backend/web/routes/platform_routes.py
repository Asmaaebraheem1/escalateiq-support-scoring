"""Platform back-office: tenants, sales pipeline, revenue, support, model health.

Only users with ``is_platform_admin`` reach these routes. Unlike the tenant app
the guard is not a workspace role, it is a flag on the user row.
"""

from __future__ import annotations

import functools

from flask import Blueprint, flash, g, redirect, render_template, request, session, url_for

from web.security import HttpError
from models import (
    AuditLog,
    Invoice,
    Lead,
    ModelCall,
    Plan,
    SupportTicket,
    Subscription,
    Tenant,
    db,
)
from services import audit_service, auth_service, billing_service, conversation_service

bp = Blueprint("platform", __name__)


def owner_required(view):
    @functools.wraps(view)
    def wrapper(*args, **kwargs):
        if g.get("user") is None:
            return redirect(url_for("auth.login", next=request.path))
        if not g.get("is_platform_admin"):
            raise HttpError("هذه المنطقة لإدارة المنصة فقط", 403, "forbidden")
        return view(*args, **kwargs)

    return wrapper


@bp.get("/")
@owner_required
def overview():
    tenants = Tenant.query.all()
    subscriptions = Subscription.query.all()
    active = [sub for sub in subscriptions if sub.status == "active"]
    calls = (
        ModelCall.query.order_by(ModelCall.id.desc()).limit(120).all()
    )
    latencies = sorted(call.latency_ms for call in calls if call.ok)
    return render_template(
        "admin/overview.html",
        tenants=tenants,
        stats={
            "tenants": len(tenants),
            "trials": sum(1 for row in tenants if row.status == "trial"),
            "active": sum(1 for row in tenants if row.status == "active"),
            "paused": sum(1 for row in tenants if row.status in {"paused", "canceled"}),
            "mrr": billing_service.monthly_recurring_revenue(),
            "subs": len(active),
            "model_calls": len(calls),
            "model_errors": sum(1 for call in calls if not call.ok),
            "p50": latencies[len(latencies) // 2] if latencies else 0,
            "p95": latencies[int(len(latencies) * 0.95) - 1] if latencies else 0,
        },
        revenue=billing_service.revenue_by_month(6),
    )


@bp.get("/tenants")
@owner_required
def tenants():
    rows = Tenant.query.order_by(Tenant.id.desc()).all()
    return render_template(
        "admin/tenants.html",
        tenants=rows,
        plans=Plan.query.order_by(Plan.price_monthly).all(),
    )


@bp.post("/tenants/<int:tenant_id>/status")
@owner_required
def tenant_status(tenant_id: int):
    tenant = Tenant.query.get(tenant_id)
    if tenant is None:
        raise HttpError("المساحة غير موجودة", 404, "not_found")
    status = request.form.get("status", "")
    if status not in {"trial", "active", "paused", "canceled"}:
        raise HttpError("حالة غير معروفة", 422, "bad_status")
    tenant.status = status
    db.session.commit()
    audit_service.record(
        "tenant_status_changed",
        tenant_id=tenant.id,
        user_id=g.user.id,
        meta={"status": status},
    )
    flash("تم تحديث حالة العميل.", "ok")
    return redirect(url_for("platform.tenants"))


@bp.post("/tenants/<int:tenant_id>/open")
@owner_required
def impersonate(tenant_id: int):
    """Support access: open a customer workspace and leave a trail.

    Was a GET, which meant any ``<img src>`` on any page could drop a platform
    admin into a customer workspace. Now it is a POST (CSRF-protected) and it
    writes an audit row before redirecting, so «who looked at whose data» has
    an answer.
    """
    tenant = Tenant.query.get(tenant_id)
    if tenant is None:
        raise HttpError("المساحة غير موجودة", 404, "not_found")
    reason = (request.form.get("reason") or "").strip()[:200]
    session["tenant_id"] = tenant.id
    session["impersonating_from"] = True
    audit_service.record(
        "admin_impersonated",
        tenant_id=tenant.id,
        user_id=g.user.id,
        meta={"tenant": tenant.slug, "reason": reason or None},
    )
    flash(f"فتحت مساحة {tenant.name_ar}. الفتحة دي مسجلة.", "ok")
    return redirect(url_for("inbox.desk"))


@bp.post("/stop-impersonating")
@owner_required
def stop_impersonating(tenant_id: int | None = None):
    """Return to the platform area and forget the chosen workspace."""
    session.pop("tenant_id", None)
    session.pop("impersonating_from", None)
    flash("رجعت للوحة المنصة.", "ok")
    return redirect(url_for("platform.overview"))


@bp.get("/audit")
@owner_required
def audit():
    """Every recorded action, newest first, filterable by action."""
    action = (request.args.get("action") or "").strip() or None
    query = AuditLog.query
    if action:
        query = query.filter(AuditLog.action == action)
    rows = query.order_by(AuditLog.id.desc()).limit(200).all()
    return render_template(
        "admin/audit.html",
        rows=rows,
        action=action,
        actions=sorted(audit_service.ACTIONS.items()),
    )


@bp.get("/leads")
@owner_required
def leads():
    rows = Lead.query.order_by(Lead.id.desc()).all()
    stages = ["جديد", "تواصل", "عرض سعر", "تفاوض", "مغلق"]
    return render_template("admin/leads.html", leads=rows, stages=stages)


@bp.post("/leads/<int:lead_id>/stage")
@owner_required
def move_lead(lead_id: int):
    lead = Lead.query.get(lead_id)
    if lead is None:
        raise HttpError("الليد غير موجود", 404, "not_found")
    lead.stage = max(0, min(4, request.form.get("stage", type=int) or 0))
    db.session.commit()
    return redirect(url_for("platform.leads"))


@bp.post("/leads/<int:lead_id>/note")
@owner_required
def note_lead(lead_id: int):
    lead = Lead.query.get(lead_id)
    if lead is None:
        raise HttpError("الليد غير موجود", 404, "not_found")
    text = (request.form.get("note") or "").strip()
    if text:
        lead.notes = (lead.notes or []) + [text[:400]]
        db.session.commit()
    return redirect(url_for("platform.leads"))


@bp.get("/revenue")
@owner_required
def revenue():
    invoices = Invoice.query.order_by(Invoice.id.desc()).limit(60).all()
    return render_template(
        "admin/revenue.html",
        invoices=invoices,
        plans=billing_service.ensure_plans(),
        mrr=billing_service.monthly_recurring_revenue(),
        history=billing_service.revenue_by_month(6),
    )


@bp.post("/revenue/plans/<int:plan_id>")
@owner_required
def update_plan(plan_id: int):
    plan = Plan.query.get(plan_id)
    if plan is None:
        raise HttpError("الباقة غير موجودة", 404, "not_found")
    plan.price_monthly = max(0, request.form.get("price", type=int) or plan.price_monthly)
    plan.seat_limit = max(1, request.form.get("seats", type=int) or plan.seat_limit)
    db.session.commit()
    flash("تم تحديث الباقة.", "ok")
    return redirect(url_for("platform.revenue"))


@bp.get("/support")
@owner_required
def support():
    tickets = SupportTicket.query.order_by(SupportTicket.id.desc()).limit(80).all()
    return render_template("admin/support.html", tickets=tickets)


@bp.post("/support/<int:ticket_id>/status")
@owner_required
def ticket_status(ticket_id: int):
    ticket = SupportTicket.query.get(ticket_id)
    if ticket is None:
        raise HttpError("التذكرة غير موجودة", 404, "not_found")
    status = request.form.get("status", "")
    if status not in {"open", "waiting", "closed"}:
        raise HttpError("حالة غير معروفة", 422, "bad_status")
    ticket.status = status
    db.session.commit()
    return redirect(url_for("platform.support"))


@bp.get("/model-ops")
@owner_required
def model_ops():
    calls = ModelCall.query.order_by(ModelCall.id.desc()).limit(80).all()
    ok_calls = sorted(call.latency_ms for call in calls if call.ok)
    errors = [call for call in calls if not call.ok]
    error_counter: dict[str, int] = {}
    for call in errors:
        error_counter[call.error or "unknown"] = (
            error_counter.get(call.error or "unknown", 0) + 1
        )
    return render_template(
        "admin/model_ops.html",
        calls=calls,
        errors=sorted(error_counter.items(), key=lambda item: item[1], reverse=True),
        stats={
            "calls": len(calls),
            "ok": len(calls) - len(errors),
            "errors": len(errors),
            "p50": ok_calls[len(ok_calls) // 2] if ok_calls else 0,
            "p95": ok_calls[int(len(ok_calls) * 0.95) - 1] if ok_calls else 0,
            "tokens": sum(call.tokens_in + call.tokens_out for call in calls),
        },
    )


@bp.get("/plans")
@owner_required
def plans():
    return render_template("admin/plans.html", plans=billing_service.ensure_plans())


@bp.get("/health")
@owner_required
def health():
    return {
        "tenants": Tenant.query.count(),
        "conversations": conversation_service_queue_size(),
        "model_calls": ModelCall.query.count(),
    }


def conversation_service_queue_size() -> int:
    from models import Conversation

    return Conversation.query.count()
