"""Seed data used by the demo and by the screenshots.

Two workspaces so the platform pages have something to show, one of them with a
full conversation history ending in an escalation.
"""

from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone

from models import (
    Analysis,
    Channel,
    Conversation,
    Feedback,
    Lead,
    Message,
    Rule,
    RuleHit,
    Summary,
    SupportTicket,
    Tenant,
    TenantSettings,
    User,
    db,
)
from services import auth_service, billing_service, conversation_service, workspace_service

DEMO_PASSWORD = "Demo12345"
OWNER_EMAIL = "owner@escalateiq.dev"

CONVERSATIONS = [
    {
        "visitor": "منى عبد الله",
        "subject": "خصم مكرر على الفاتورة",
        "messages": [
            ("visitor", "مساء الخير، لقيت مبلغ متخصم مرتين من كارت البنك"),
            ("agent", "أهلاً منى، هحقق في الموضوع حالاً. ممكن آخر 4 أرقام من الكارت؟"),
            ("visitor", "الرقم 4532 0151 1283 0366، وأنا مش عايزة أضيع وقتي تاني"),
            ("visitor", "وكلمتكم امبارح ومحدش رد، وهشتكي على جهاز حماية المستهلك"),
        ],
    },
    {
        "visitor": "أحمد سالم",
        "subject": "استفسار عن الباقة",
        "messages": [
            ("visitor", "لو سمحت عايز أعرف كام الاشتراك الشهري؟"),
            ("agent", "أهلاً أحمد، الباقة الأساسية 4500 جنيه شهرياً."),
            ("visitor", "تمام شكراً، هل فيها رسوم تركيب؟"),
        ],
    },
    {
        "visitor": "كريم فؤاد",
        "subject": "الإنترنت بيقطع",
        "messages": [
            ("visitor", "النت بيقطع كل شوية من اسبوع، تعبت"),
            ("agent", "آسفين يا كريم، عملت تذكرة متابعة."),
            ("visitor", "كل مرة نفس الكلام، لو مفيش حل هالغي الخط"),
            ("visitor", "ومحتاجة ضروري النهارده، عندي شغل"),
        ],
    },
    {
        "visitor": "سارة سمير",
        "subject": "شكر على الخدمة",
        "messages": [
            ("visitor", "حبيت أشكر الموظف اللي رد عليّ، تعامل محترم"),
            ("agent", "شكراً سارة، كلامك وصل للفريق."),
        ],
    },
    {
        "visitor": "محمود حسن",
        "subject": "فاتورة أعلى من المتوقع",
        "messages": [
            ("visitor", "الفاتورة الشهر ده أعلى 300 جنيه، ليه؟"),
            ("agent", "هبعتلك تفصيل الرسوم بالبريد."),
            ("visitor", "خدعة! مش هأدفع حاجة مش طالبها، ورافع شكوى للحي"),
        ],
    },
]


def _user(email: str, name: str, password: str, platform: bool = False) -> User:
    user = User.query.filter_by(email=email).first()
    if user is None:
        user = User(
            email=email,
            name=name,
            password_hash=auth_service.hash_password(password),
            is_platform_admin=platform,
        )
        db.session.add(user)
        db.session.flush()
    return user


def _workspace(owner: User, company: str, sector: str, plan_slug: str) -> Tenant:
    """Find the workspace, or create it exactly once.

    ``create_tenant`` appends a numeric suffix when the slug is taken, so a
    second ``seed`` run would build a *new* workspace called «Noor Telecom» and
    leave the demo conversations behind in the old one. Looking the workspace up
    by name as well keeps re-seeding idempotent.
    """
    tenant = Tenant.query.filter(
        db.or_(Tenant.slug == auth_service.slugify(company), Tenant.name_ar == company)
    ).first()
    if tenant is None:
        tenant = auth_service.create_tenant(owner=owner, company=company, sector=sector)
        billing_service.checkout(tenant_id=tenant.id, plan_slug=plan_slug, seats=3)
        tenant.status = "active"
        db.session.commit()
    return tenant


def _first_channel(tenant_id: int) -> Channel:
    return Channel.query.filter_by(tenant_id=tenant_id).first()


def _conversation(tenant: Tenant, spec: dict) -> Conversation:
    channel = _first_channel(tenant.id)
    convo = Conversation(
        tenant_id=tenant.id,
        channel_id=channel.id,
        visitor_ref=f"seed-{random.randint(1000, 9999)}",
        visitor_name=spec["visitor"],
        subject=spec["subject"],
        status="open",
    )
    db.session.add(convo)
    db.session.flush()

    worker = None  # seeding never calls the provider
    for sender, body in spec["messages"]:
        if sender == "agent":
            message = Message(
                tenant_id=tenant.id,
                conversation_id=convo.id,
                sender="agent",
                body=body,
                body_clean=body,
                body_redacted=body,
            )
            db.session.add(message)
            continue
        conversation_service.add_visitor_message(convo, body, worker=worker)

    latest = conversation_service.latest_analysis(convo.id)
    if latest is not None:
        db.session.add(
            Summary(
                tenant_id=tenant.id,
                conversation_id=convo.id,
                body=(
                    f"المشكلة: {spec['subject']}\n"
                    f"سبب الغضب: {latest.reasons[0]['label'] if latest.reasons else 'تكرار المشكلة'}\n"
                    "الإجراء المطلوب: تواصل من مشرف خلال 15 دقيقة."
                ),
                prompt_version="seed",
            )
        )
    return convo


def seed_everything() -> None:
    billing_service.ensure_plans()

    owner = _user(OWNER_EMAIL, "مالك المنصة", "Admin12345", platform=True)
    admin = _user("demo@escalateiq.dev", "ديمو admin", DEMO_PASSWORD)
    supervisor = _user("supervisor@noor-telecom.test", "مشرفة", "Passw0rd!")
    agent = _user("agent@noor-telecom.test", "موظف", "Passw0rd!")

    tenant = _workspace(admin, "Noor Telecom", "telecom", "growth")
    second = _workspace(owner, "Cairo Bank", "banking", "enterprise")

    # The two seed users must live in the same workspace as the demo admin,
    # otherwise their logins land on an empty desk.
    workspace_service.add_membership_silently(tenant.id, supervisor, "supervisor")
    workspace_service.add_membership_silently(tenant.id, agent, "agent")

    if Conversation.query.filter_by(tenant_id=tenant.id).count() == 0:
        random.seed(7)
        for spec in CONVERSATIONS:
            _conversation(tenant, spec)

    # Give the agent a real queue. Without this the agent login is correct but
    # the desk is empty, which reads as a broken screen rather than a role.
    if Conversation.query.filter_by(tenant_id=tenant.id, assigned_to=agent.id).count() == 0:
        for convo in (
            Conversation.query.filter_by(tenant_id=tenant.id)
            .order_by(Conversation.score.desc())
            .limit(2)
            .all()
        ):
            convo.assigned_to = agent.id
        db.session.commit()

    if Lead.query.count() == 0:
        for company, contact, sector, stage in [
            ("Vodafone Egypt", "هبة منصور", "telecom", 3),
            ("Banque Misr", "أيمن رشدي", "banking", 2),
            ("Talabat", "نور الشربيني", "ecommerce", 4),
            ("Etisalat", "مصطفى كامل", "telecom", 1),
        ]:
            db.session.add(
                Lead(
                    company=company,
                    contact=contact,
                    sector=sector,
                    stage=stage,
                    agents=random.choice([8, 15, 40]),
                    source="website",
                )
            )

    if SupportTicket.query.count() == 0:
        db.session.add(
            SupportTicket(
                tenant_id=tenant.id,
                subject="مفتاح الويدجت لا يعمل",
                body=" script returned 403 on the production domain",
                priority="high",
                status="open",
            )
        )
    db.session.commit()


def reset_demo() -> None:
    """Delete the seeded conversations and everything hanging off them.

    Order matters: children before parents, otherwise the rows that reference a
    conversation survive it.
    """
    for tenant in Tenant.query.all():
        conversation_ids = [
            row.id
            for row in Conversation.query.filter_by(tenant_id=tenant.id).all()
        ]
        if not conversation_ids:
            continue
        RuleHit.query.filter(RuleHit.conversation_id.in_(conversation_ids)).delete(
            synchronize_session=False
        )
        Analysis.query.filter(
            Analysis.conversation_id.in_(conversation_ids)
        ).delete(synchronize_session=False)
        Summary.query.filter(
            Summary.conversation_id.in_(conversation_ids)
        ).delete(synchronize_session=False)
        Feedback.query.filter(
            Feedback.conversation_id.in_(conversation_ids)
        ).delete(synchronize_session=False)
        Message.query.filter(Message.conversation_id.in_(conversation_ids)).delete(
            synchronize_session=False
        )
        Conversation.query.filter(Conversation.id.in_(conversation_ids)).delete(
            synchronize_session=False
        )
    db.session.commit()
