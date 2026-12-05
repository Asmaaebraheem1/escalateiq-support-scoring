"""Rules builder, simulator and replay.

A rule is *data*: JSON conditions + JSON actions. This module only translates
between that JSON and the form, and calls the scoring core to preview impact.
"""

from __future__ import annotations

from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from models import Conversation, Message, Rule, db
from services import audit_service, scoring_service, workspace_service
from web.security import HttpError, role_required, tenant_required

bp = Blueprint("rules", __name__)

CONDITION_TYPES = [
    {"value": "keywords_any", "ar": "أي كلمة من", "en": "any of", "hint": "كلمات مفصولة بفاصلة"},
    {"value": "keywords_all", "ar": "كل الكلمات", "en": "all of", "hint": "لازم كلهم"},
    {"value": "keywords_not", "ar": "بدون كلمة", "en": "without", "hint": "ممنوعة"},
    {"value": "intent_in", "ar": "النية", "en": "intent is", "hint": "cancel,refund,complaint"},
    {"value": "emotion_gte", "ar": "غضب ≥", "en": "anger >=", "hint": "anger:60"},
    {"value": "wait_minutes_gte", "ar": "انتظار ≥", "en": "wait >=", "hint": "دقائق"},
    {"value": "complaints_gte", "ar": "شكاوى ≥", "en": "complaints >=", "hint": "عدد"},
    {"value": "messages_gte", "ar": "رسائل ≥", "en": "messages >=", "hint": "عدد"},
]

NUMERIC = {"wait_minutes_gte", "complaints_gte", "messages_gte"}


# --------------------------------------------------------------------------- #
# Form <-> JSON
# --------------------------------------------------------------------------- #
def conditions_from_form(form) -> list[dict]:
    """Read the repeatable condition rows a supervisor added."""
    kinds = form.getlist("condition_type")
    values = form.getlist("condition_value")
    conditions: list[dict] = []

    for kind, raw in zip(kinds, values):
        raw = (raw or "").strip()
        if not kind or not raw:
            continue
        if kind in NUMERIC:
            try:
                conditions.append({"type": kind, "value": int(raw)})
            except ValueError:
                continue
        elif kind == "emotion_gte":
            name, _, threshold = raw.partition(":")
            try:
                conditions.append(
                    {
                        "type": kind,
                        "value": {name.strip() or "anger": int(threshold or 60)},
                    }
                )
            except ValueError:
                continue
        else:
            words = [word.strip() for word in raw.replace("،", ",").split(",") if word.strip()]
            if words:
                conditions.append({"type": kind, "value": words})
    return conditions


def actions_from_form(form) -> list[dict]:
    actions: list[dict] = []
    points = form.get("points", type=int)
    if points:
        actions.append({"type": "points", "value": points})
    route = (form.get("route") or "").strip()
    if route:
        actions.append({"type": "route", "value": route})
    return actions or [{"type": "points", "value": 10}]


def conditions_as_rows(rule: Rule | None) -> list[dict]:
    """Flatten a rule back into editable rows for the form."""
    if rule is None:
        return [{"type": "keywords_any", "value": ""}]
    rows = []
    for condition in rule.conditions or []:
        value = condition.get("value")
        if isinstance(value, dict):
            # {"anger": 60} -> "anger:60"
            value = ", ".join(f"{key}:{amount}" for key, amount in value.items())
        elif isinstance(value, list):
            value = ", ".join(value)
        rows.append({"type": condition.get("type"), "value": str(value)})
    return rows or [{"type": "keywords_any", "value": ""}]


# --------------------------------------------------------------------------- #
# Views
# --------------------------------------------------------------------------- #
@bp.get("/rules")
@role_required("supervisor")
def index():
    tenant_id = tenant_required()
    rules = Rule.query.filter_by(tenant_id=tenant_id).order_by(Rule.id.desc()).all()
    editing = None
    if request.args.get("edit"):
        editing = Rule.query.filter_by(
            id=request.args.get("edit", type=int), tenant_id=tenant_id
        ).first()
    return render_template(
        "app/rules.html",
        rules=rules,
        condition_types=CONDITION_TYPES,
        editing=editing,
        edit_rows=conditions_as_rows(editing),
    )


@bp.post("/rules/save")
@role_required("supervisor")
def save():
    tenant_id = tenant_required()
    rule_id = request.form.get("rule_id", type=int)
    is_new = not rule_id
    rule = (
        Rule.query.filter_by(id=rule_id, tenant_id=tenant_id).first()
        if rule_id
        else Rule(tenant_id=tenant_id)
    )
    if rule is None:
        raise HttpError("القاعدة غير موجودة", 404, "not_found")

    conditions = conditions_from_form(request.form)
    if not conditions:
        flash("لازم شرط واحد على الأقل بفيمة صحيحة.", "warn")
        return redirect(url_for("rules.index"))

    rule.title_ar = (request.form.get("title_ar") or "قاعدة بدون اسم")[:160]
    rule.title_en = (request.form.get("title_en") or rule.title_ar)[:160]
    rule.join_mode = "or" if request.form.get("join_mode") == "or" else "and"
    rule.conditions = conditions
    rule.actions = actions_from_form(request.form)
    # A checkbox that is missing from the payload is an unticked box, but a
    # brand-new rule should not be born disabled — so only honour the field
    # when the browser actually sent the form (the templates add a marker).
    if "enabled" in request.form or "enabled_field" in request.form:
        rule.enabled = request.form.get("enabled") == "on"
    elif is_new:
        rule.enabled = True
    rule.version = (rule.version or 0) + 1
    db.session.add(rule)
    db.session.commit()
    audit_service.record(
        "rules_changed",
        tenant_id=tenant_id,
        user_id=g.user.id if g.get("user") else None,
        meta={
            "rule": rule.id,
            "action": "created" if is_new else "updated",
            "version": rule.version,
            "enabled": rule.enabled,
        },
    )
    flash("تم حفظ القاعدة.", "ok")
    return redirect(url_for("rules.index"))


@bp.post("/rules/<int:rule_id>/toggle")
@role_required("supervisor")
def toggle(rule_id: int):
    rule = Rule.query.filter_by(
        id=rule_id, tenant_id=tenant_required()
    ).first()
    if rule is None:
        raise HttpError("القاعدة غير موجودة", 404, "not_found")
    rule.enabled = not rule.enabled
    db.session.commit()
    audit_service.record(
        "rules_changed",
        tenant_id=rule.tenant_id,
        meta={"rule": rule.id, "enabled": rule.enabled},
    )
    return redirect(url_for("rules.index"))


@bp.post("/rules/<int:rule_id>/delete")
@role_required("admin")
def delete(rule_id: int):
    rule = Rule.query.filter_by(
        id=rule_id, tenant_id=tenant_required()
    ).first()
    if rule is None:
        raise HttpError("القاعدة غير موجودة", 404, "not_found")
    db.session.delete(rule)
    db.session.commit()
    audit_service.record(
        "rules_changed",
        tenant_id=rule.tenant_id,
        meta={"rule": rule.id, "action": "deleted", "title": rule.title_ar},
    )
    flash("تم حذف القاعدة.", "ok")
    return redirect(url_for("rules.index"))


@bp.route("/simulator", methods=["GET", "POST"])
@role_required("supervisor")
def simulator():
    tenant_id = tenant_required()
    sample = request.form.get("text") or request.args.get("text") or ""
    result = None
    if sample.strip():
        result = scoring_service.score_only(
            sample, rules=Rule.query.filter_by(tenant_id=tenant_id).all()
        )
    return render_template(
        "app/simulator.html", result=result, sample=sample, rules=Rule.query.filter_by(tenant_id=tenant_id).all()
    )


@bp.post("/rules/replay")
@role_required("supervisor")
def replay():
    """Re-score the last 25 conversations with today's rules and diff the scores."""
    tenant_id = tenant_required()
    rules = Rule.query.filter_by(tenant_id=tenant_id, enabled=True).all()
    rows = []
    for convo in (
        Conversation.query.filter_by(tenant_id=tenant_id)
        .order_by(Conversation.id.desc())
        .limit(25)
        .all()
    ):
        first = (
            Message.query.filter_by(conversation_id=convo.id, sender="visitor")
            .order_by(Message.id)
            .first()
        )
        if first is None:
            continue
        rescored = scoring_service.score_only(first.body, rules=rules)
        rows.append(
            {
                "conversation": convo.id,
                "old": convo.score,
                "new": rescored["points"],
                "delta": rescored["points"] - convo.score,
                "top_reason": rescored["reasons"][0]["label"]
                if rescored["reasons"]
                else "—",
            }
        )
    return render_template("app/replay.html", rows=rows)


@bp.post("/rules/test")
@role_required("supervisor")
def test_rule():
    tenant_id = tenant_required()
    text = (request.form.get("text") or "").strip()
    candidate = Rule(
        tenant_id=tenant_id,
        title_ar=request.form.get("title_ar") or "قاعدة تجريبية",
        title_en=request.form.get("title_en") or "draft",
        join_mode="or" if request.form.get("join_mode") == "or" else "and",
        conditions=conditions_from_form(request.form) or [],
        actions=actions_from_form(request.form),
    )
    candidate.id = 0
    result = scoring_service.score_only(text, rules=[candidate])
    return render_template(
        "app/rules.html",
        rules=Rule.query.filter_by(tenant_id=tenant_id).all(),
        condition_types=CONDITION_TYPES,
        editing=None,
        edit_rows=[{"type": "keywords_any", "value": ""}],
        test_result=result,
        test_text=text,
        draft={
            "title_ar": candidate.title_ar,
            "title_en": candidate.title_en,
            "conditions": candidate.conditions,
            "actions": candidate.actions,
        },
    )


@bp.get("/rules/export.json")
@role_required("admin")
def export():
    """Rules as portable JSON so a customer can version them in git."""
    return {
        "rules": [
            {
                "title_ar": rule.title_ar,
                "title_en": rule.title_en,
                "join_mode": rule.join_mode,
                "enabled": rule.enabled,
                "conditions": rule.conditions,
                "actions": rule.actions,
                "version": rule.version,
            }
            for rule in Rule.query.filter_by(tenant_id=tenant_required()).all()
        ]
    }
