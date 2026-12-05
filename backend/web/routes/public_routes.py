"""Public marketing site + the stateless simulator.

No login, no stored conversation, no model call: the simulator scores what the
visitor pastes with the rules engine so the demo can never cost money or leak a
customer message.
"""

from __future__ import annotations

from flask import Blueprint, flash, redirect, render_template, request, url_for

from models import Channel, Lead, db
from services import billing_service, scoring_service

bp = Blueprint("public", __name__)


@bp.get("/")
def landing():
    plans = billing_service.ensure_plans()
    return render_template(
        "public/landing.html",
        plans=plans,
        plan_prices={plan.slug: plan.price_monthly for plan in plans},
        plan_seats={plan.slug: plan.seat_limit for plan in plans},
    )


@bp.get("/pricing")
def pricing():
    plans = billing_service.ensure_plans()
    return render_template(
        "public/pricing.html",
        plans=plans,
        plan_prices={plan.slug: plan.price_monthly for plan in plans},
        plan_seats={plan.slug: plan.seat_limit for plan in plans},
    )


@bp.get("/journey")
def journey():
    return render_template("public/journey.html")


@bp.get("/map")
def site_map():
    """One page that says what every other page does."""
    return render_template("public/site_map.html")


@bp.get("/tour")
def tour():
    """Six screens in the order a support team actually walks them."""
    return render_template("public/tour.html")


@bp.get("/how-ai-works")
def how_it_works():
    return render_template("public/how_ai_works.html")


@bp.route("/simulator", methods=["GET", "POST"])
def simulator():
    """Stateless demo: nothing is stored, nothing is sent to a model provider."""
    sample = request.form.get("text", "")
    result = scoring_service.score_only(sample) if sample.strip() else None
    return render_template(
        "public/simulator.html",
        result=result,
        sample=sample,
        history=[],
    )


def _demo_channel():
    """Prefer the seeded demo workspace so a test message lands somewhere visible."""
    from models import Membership, User

    demo = User.query.filter_by(email="demo@escalateiq.dev").first()
    if demo is not None:
        membership = Membership.query.filter_by(user_id=demo.id, status="active").first()
        if membership is not None:
            channel = Channel.query.filter_by(
                tenant_id=membership.tenant_id, enabled=True
            ).first()
            if channel is not None:
                return channel
    return Channel.query.filter_by(enabled=True).order_by(Channel.id).first()


@bp.get("/widget-demo")
def widget_demo():
    """The widget with a real channel key, so the script actually connects."""
    channel = _demo_channel()
    return render_template(
        "public/widget_demo.html", sample_key=channel.public_key if channel else None
    )


@bp.post("/checkout")
def checkout():
    """Landing-page CTA: opens the trial instead of charging a card."""
    from flask import redirect, url_for

    return redirect(url_for("auth.signup"))


@bp.get("/demo-site")
def demo_site():
    """A fake customer website with the real widget installed on it."""
    channel = _demo_channel()
    return render_template(
        "public/tenant_site.html", sample_key=channel.public_key if channel else None
    )


@bp.post("/demo")
def demo_request():
    company = (request.form.get("company") or "").strip()
    contact = (request.form.get("contact") or "").strip()
    if not company or not contact:
        flash("اكتب اسم الشركة ووسيلة تواصل", "warn")
        return redirect(url_for("public.landing"))
    db.session.add(
        Lead(
            company=company[:160],
            contact=contact[:120],
            email=(request.form.get("email") or "").strip()[:190] or None,
            sector=request.form.get("sector") or "telecom",
            agents=request.form.get("agents", type=int) or 10,
            need=(request.form.get("need") or "")[:1000] or None,
            source="website",
        )
    )
    db.session.commit()
    flash("وصلنا طلبك، فريق المبيعات هيتواصل معاك خلال يوم عمل.", "ok")
    return redirect(url_for("public.landing"))
