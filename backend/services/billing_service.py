"""Plans, trials, invoices and the numbers the owner dashboard shows."""

from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone

from models import Invoice, Plan, Subscription, Tenant, UsageCounter, db

PLAN_CATALOGUE = [
    {
        "slug": "starter",
        "name_ar": "أساسي",
        "name_en": "Starter",
        "tagline_ar": "لفرق صغيرة بتبدأ تنظّم خدمة العملاء",
        "price_monthly": 4500,
        "seat_limit": 5,
        "conv_limit": 10000,
        "trial_days": 14,
        "features": [
            "حتى 5 موظفين و10,000 محادثة",
            "10 قواعد تصعيد",
            "درجة تصعيد لحظية",
            "لوحة الموظف",
            "دعم بالبريد",
        ],
    },
    {
        "slug": "growth",
        "name_ar": "احترافي",
        "name_en": "Professional",
        "tagline_ar": "لفرق دعم كاملة فيها مشرفين ومستويات",
        "price_monthly": 13500,
        "seat_limit": 20,
        "conv_limit": 25000,
        "trial_days": 14,
        "features": [
            "كل ما في الأساسي",
            "حتى 20 موظف و25,000 محادثة",
            "قواعد غير محدودة",
            "الردود المقترحة والملخصات",
            "تحليلات الإدارة",
            "تكامل Slack وWebhook",
        ],
    },
    {
        "slug": "enterprise",
        "name_ar": "مؤسسات",
        "name_en": "Enterprise",
        "tagline_ar": "للبنوك وشركات الاتصالات الكبيرة",
        "price_monthly": 0,
        "seat_limit": 200,
        "conv_limit": 1000000,
        "trial_days": 30,
        "features": [
            "كل ما في الاحترافي",
            "تحليل مخصص لقطاعك",
            "تكامل مع أنظمتك",
            "مدير حساب مخصص",
            "اتفاقية مستوى خدمة",
            "نشر داخل شبكتك",
        ],
    },
]


def ensure_plans() -> list[Plan]:
    created = False
    for spec in PLAN_CATALOGUE:
        if Plan.query.filter_by(slug=spec["slug"]).first() is None:
            db.session.add(Plan(**spec))
            created = True
    if created:
        db.session.commit()
    return Plan.query.order_by(Plan.price_monthly).all()


def default_plan() -> Plan | None:
    """Starter, created on demand so a fresh database still has plans."""
    ensure_plans()
    return Plan.query.filter_by(slug="starter").first() or Plan.query.first()


def plan_by_slug(slug: str) -> Plan | None:
    ensure_plans()
    return Plan.query.filter_by(slug=slug, active=True).first()


def subscription_of(tenant_id: int) -> Subscription | None:
    return (
        Subscription.query.filter_by(tenant_id=tenant_id)
        .order_by(Subscription.id.desc())
        .first()
    )


def current_plan(tenant_id: int) -> Plan | None:
    subscription = subscription_of(tenant_id)
    if subscription and subscription.plan_id:
        return Plan.query.get(subscription.plan_id)
    tenant = Tenant.query.get(tenant_id)
    return Plan.query.get(tenant.plan_id) if tenant and tenant.plan_id else None


def trial_days_left(tenant_id: int) -> int | None:
    subscription = subscription_of(tenant_id)
    if subscription is None or subscription.trial_ends_at is None:
        return None
    ends = subscription.trial_ends_at
    if ends.tzinfo is None:
        ends = ends.replace(tzinfo=timezone.utc)
    return max(0, (ends - datetime.now(timezone.utc)).days)


def usage_this_month(tenant_id: int) -> UsageCounter:
    month = datetime.now(timezone.utc).strftime("%Y-%m")
    counter = UsageCounter.query.filter_by(tenant_id=tenant_id, month=month).first()
    if counter is None:
        counter = UsageCounter(tenant_id=tenant_id, month=month)
        db.session.add(counter)
        db.session.commit()
    return counter


def checkout(
    *, tenant_id: int, plan_slug: str, cycle: str = "monthly", seats: int = 1
) -> Subscription:
    """Fake gateway: records the subscription and the invoice, charges nothing."""
    plan = plan_by_slug(plan_slug)
    if plan is None:
        raise ValueError("الباقة غير موجودة")
    if not 1 <= seats <= plan.seat_limit:
        raise ValueError(f"عدد المقاعد من 1 إلى {plan.seat_limit}")

    price = plan.price_monthly * (10 if cycle == "yearly" else 1) * seats
    now = datetime.now(timezone.utc)

    subscription = subscription_of(tenant_id)
    if subscription is None:
        subscription = Subscription(tenant_id=tenant_id, plan_id=plan.id)
        db.session.add(subscription)
    subscription.plan_id = plan.id
    subscription.status = "active"
    subscription.cycle = cycle
    subscription.seats = seats
    subscription.price = price
    subscription.period_start = now
    subscription.period_end = now + timedelta(days=365 if cycle == "yearly" else 30)

    tenant = Tenant.query.get(tenant_id)
    if tenant:
        tenant.plan_id = plan.id
        tenant.status = "active"

    db.session.add(
        Invoice(
            tenant_id=tenant_id,
            number=f"INV-{now:%Y%m}-{secrets.token_hex(3).upper()}",
            amount=price,
            status="due",
            due_at=now + timedelta(days=7),
        )
    )
    db.session.commit()
    return subscription


def invoices_of(tenant_id: int) -> list[Invoice]:
    return (
        Invoice.query.filter_by(tenant_id=tenant_id)
        .order_by(Invoice.issued_at.desc())
        .limit(24)
        .all()
    )


def monthly_recurring_revenue() -> int:
    total = 0
    for subscription in Subscription.query.filter_by(status="active").all():
        total += (
            subscription.price
            if subscription.cycle == "monthly"
            else int(subscription.price / 12)
        )
    return total


def revenue_by_month(months: int = 6) -> list[dict]:
    now = datetime.now(timezone.utc)
    rows: list[dict] = []
    for offset in range(months - 1, -1, -1):
        start = (now.replace(day=1) - timedelta(days=31 * offset)).replace(
            day=1, hour=0, minute=0, second=0
        )
        end = (start + timedelta(days=32)).replace(day=1)
        amounts = (
            Invoice.query.filter(Invoice.issued_at >= start, Invoice.issued_at < end)
            .with_entities(Invoice.amount)
            .all()
        )
        rows.append(
            {
                "label": start.strftime("%Y-%m"),
                "amount": sum(amount for (amount,) in amounts),
            }
        )
    return rows
