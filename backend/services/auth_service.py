"""Accounts, workspaces, invites and roles.

Signing up creates three things in one transaction, because a workspace without
a widget channel or without baseline rules is a broken product:

    user -> tenant -> membership(admin) -> settings -> channel -> 3 starter rules
"""

from __future__ import annotations

import re
import secrets
from datetime import datetime, timedelta, timezone

from werkzeug.security import check_password_hash, generate_password_hash

from models import (
    Channel,
    Invite,
    Membership,
    PasswordReset,
    Rule,
    Subscription,
    Tenant,
    TenantSettings,
    User,
    db,
)
from services import billing_service

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]{2,}$")
MIN_PASSWORD = 8
RESET_HOURS = 2

STARTER_RULES = [
    {
        "title_ar": "عميل VIP بيشتكي",
        "title_en": "VIP customer complaint",
        "join_mode": "and",
        "conditions": [
            {"type": "keywords_any", "value": ["شكوى", "زفت", "تعبان"]},
            {"type": "complaints_gte", "value": 1},
        ],
        "actions": [{"type": "points", "value": 15}],
    },
    {
        "title_ar": "انتظار أكثر من 10 دقائق",
        "title_en": "Waiting more than 10 minutes",
        "join_mode": "and",
        "conditions": [{"type": "wait_minutes_gte", "value": 10}],
        "actions": [{"type": "points", "value": 10}],
    },
    {
        "title_ar": "طلب إلغاء صريح",
        "title_en": "Explicit cancellation",
        "join_mode": "and",
        "conditions": [{"type": "intent_in", "value": ["cancel"]}],
        "actions": [{"type": "points", "value": 20}],
    },
]


class AuthError(Exception):
    """Credential, invite or role problem."""


# --------------------------------------------------------------------------- #
# Passwords
# --------------------------------------------------------------------------- #
def hash_password(raw: str) -> str:
    return generate_password_hash(raw)


def verify_password(raw: str, hashed: str) -> bool:
    return check_password_hash(hashed, raw)


def change_password(user: User, *, current: str, new: str) -> None:
    """Self-service password change; requires the current password."""
    if not verify_password(current or "", user.password_hash):
        raise AuthError("كلمة المرور الحالية غير صحيحة")
    if len(new or "") < MIN_PASSWORD:
        raise AuthError(f"كلمة المرور الجديدة لازم {MIN_PASSWORD} حروف على الأقل")
    if verify_password(new, user.password_hash):
        raise AuthError("كلمة المرور الجديدة زي القديمة")
    user.password_hash = hash_password(new)
    db.session.commit()


def request_password_reset(email: str) -> dict | None:
    """Create a reset token. Returns ``None`` for unknown emails.

    The caller must show the same message either way, otherwise the endpoint
    becomes an oracle for «which emails have an account here?».
    """
    email = (email or "").strip().lower()
    user = User.query.filter_by(email=email).first()
    if user is None:
        return None

    # one live token per user: issuing a new one invalidates the old
    PasswordReset.query.filter_by(user_id=user.id, used_at=None).delete()
    row = PasswordReset(
        user_id=user.id,
        token=secrets.token_urlsafe(32),
        expires_at=datetime.now(timezone.utc) + timedelta(hours=RESET_HOURS),
    )
    db.session.add(row)
    db.session.commit()
    return {"user": user, "token": row.token, "expires_at": row.expires_at}


def reset_password(token: str, *, new_password: str) -> User:
    row = PasswordReset.query.filter_by(token=token).first()
    if row is None or row.used_at is not None:
        raise AuthError("رابط الاستعادة غير صالح أو مستخدم")
    expires = row.expires_at
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    if expires < datetime.now(timezone.utc):
        raise AuthError("رابط الاستعادة انتهى، اطلب واحد جديد")
    if len(new_password or "") < MIN_PASSWORD:
        raise AuthError(f"كلمة المرور لازم {MIN_PASSWORD} حروف على الأقل")

    user = User.query.get(row.user_id)
    if user is None:
        raise AuthError("الحساب غير موجود")
    user.password_hash = hash_password(new_password)
    row.used_at = datetime.now(timezone.utc)
    db.session.commit()
    return user


def _validate_credentials(email: str, password: str) -> str:
    email = (email or "").strip().lower()
    if not EMAIL_RE.match(email):
        raise AuthError("صيغة البريد الإلكتروني غير صحيحة")
    if len(password or "") < MIN_PASSWORD:
        raise AuthError(f"كلمة المرور لازم {MIN_PASSWORD} حروف على الأقل")
    return email


def slugify(name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", (name or "workspace").lower()).strip("-")
    return (base or "workspace")[:40]


def _unique_slug(name: str) -> str:
    candidate = slugify(name)
    suffix = 0
    while Tenant.query.filter_by(slug=candidate).first() is not None:
        suffix += 1
        candidate = f"{slugify(name)}-{suffix}"
    return candidate


# --------------------------------------------------------------------------- #
# Registration
# --------------------------------------------------------------------------- #
def register_user(
    email: str, password: str, name: str, company: str, sector: str = "telecom"
) -> tuple[User, Tenant, Membership]:
    email = _validate_credentials(email, password)
    if User.query.filter_by(email=email).first() is not None:
        raise AuthError("البريد مستخدم بالفعل، جرّب تسجيل الدخول")

    user = User(
        email=email,
        password_hash=hash_password(password),
        name=(name or "بدون اسم").strip()[:120],
    )
    db.session.add(user)
    db.session.flush()

    tenant = create_tenant(owner=user, company=company, sector=sector)
    membership = Membership.query.filter_by(user_id=user.id, tenant_id=tenant.id).first()
    db.session.commit()
    return user, tenant, membership


def create_tenant(*, owner: User, company: str, sector: str = "telecom") -> Tenant:
    """Create the workspace, its configuration, its channel and starter rules."""
    plan = billing_service.default_plan()
    tenant = Tenant(
        slug=_unique_slug(company),
        name_ar=company.strip()[:160],
        name_en=company.strip()[:160],
        sector=sector,
        status="trial",
        plan_id=plan.id if plan else None,
    )
    db.session.add(tenant)
    db.session.flush()

    db.session.add(TenantSettings(tenant_id=tenant.id))
    db.session.add(
        Membership(tenant_id=tenant.id, user_id=owner.id, role="admin", status="active")
    )
    db.session.add(
        Channel(
            tenant_id=tenant.id,
            kind="widget",
            name="الموقع الرئيسي",
            public_key="pk_" + secrets.token_hex(12),
            secret=secrets.token_hex(24),
            allowed_domains="*",
        )
    )
    for spec in STARTER_RULES:
        db.session.add(Rule(tenant_id=tenant.id, **spec))
    if plan is not None:
        db.session.add(
            Subscription(
                tenant_id=tenant.id,
                plan_id=plan.id,
                status="trial",
                trial_ends_at=datetime.now(timezone.utc) + timedelta(days=plan.trial_days),
                period_start=datetime.now(timezone.utc),
                period_end=datetime.now(timezone.utc)
                + timedelta(days=plan.trial_days),
            )
        )
    db.session.flush()
    return tenant


# --------------------------------------------------------------------------- #
# Login
# --------------------------------------------------------------------------- #
def authenticate(email: str, password: str) -> tuple[User, Tenant | None, str | None]:
    user = User.query.filter_by(email=(email or "").strip().lower()).first()
    if user is None or not verify_password(password or "", user.password_hash):
        raise AuthError("البريد أو كلمة المرور غير صحيحة")
    user.last_login_at = datetime.now(timezone.utc)
    db.session.commit()

    membership = (
        Membership.query.filter_by(user_id=user.id, status="active")
        .order_by(Membership.id)
        .first()
    )
    if membership is None:
        return user, None, None
    tenant = Tenant.query.get(membership.tenant_id)
    return user, tenant, membership.role


def memberships_of(user_id: int) -> list[Membership]:
    return (
        Membership.query.filter_by(user_id=user_id, status="active")
        .order_by(Membership.id)
        .all()
    )


def role_in(user_id: int, tenant_id: int) -> str | None:
    membership = Membership.query.filter_by(
        user_id=user_id, tenant_id=tenant_id, status="active"
    ).first()
    return membership.role if membership else None


# --------------------------------------------------------------------------- #
# Team management
# --------------------------------------------------------------------------- #
ROLE_RANK = {"agent": 1, "supervisor": 2, "admin": 3}


def can_manage(actor_role: str, target_role: str) -> bool:
    return ROLE_RANK.get(actor_role, 0) > ROLE_RANK.get(target_role, 0)


def invite_member(
    *, tenant_id: int, email: str, role: str, invited_by: int | None = None
) -> Invite:
    email = (email or "").strip().lower()
    if not EMAIL_RE.match(email):
        raise AuthError("بريد غير صحيح")
    if role not in ROLE_RANK:
        raise AuthError("دور غير معروف")
    if Membership.query.join(User, User.id == Membership.user_id).filter(
        Membership.tenant_id == tenant_id, User.email == email
    ).first():
        raise AuthError("العضو موجود بالفعل")

    invite = Invite(
        tenant_id=tenant_id,
        email=email,
        role=role,
        token=secrets.token_urlsafe(24),
        created_by=invited_by,
        expires_at=datetime.now(timezone.utc) + timedelta(days=7),
    )
    db.session.add(invite)
    db.session.commit()
    return invite


def accept_invite(token: str, *, name: str, password: str) -> tuple[User, Tenant]:
    invite = Invite.query.filter_by(token=token).first()
    if invite is None or invite.accepted_at is not None:
        raise AuthError("الدعوة غير صالحة أو مستخدمة")
    expires = invite.expires_at
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    if expires < datetime.now(timezone.utc):
        raise AuthError("الدعوة منتهية")

    user = User.query.filter_by(email=invite.email).first()
    if user is None:
        user = User(
            email=invite.email,
            password_hash=hash_password(password),
            name=(name or invite.email.split("@")[0])[:120],
        )
        db.session.add(user)
        db.session.flush()
    db.session.add(
        Membership(
            tenant_id=invite.tenant_id, user_id=user.id, role=invite.role, status="active"
        )
    )
    invite.accepted_at = datetime.now(timezone.utc)
    db.session.commit()
    return user, Tenant.query.get(invite.tenant_id)


def change_role(*, tenant_id: int, membership_id: int, role: str, actor_role: str) -> Membership:
    membership = Membership.query.filter_by(
        id=membership_id, tenant_id=tenant_id
    ).first()
    if membership is None:
        raise AuthError("العضو غير موجود")
    if role not in ROLE_RANK:
        raise AuthError("دور غير معروف")
    if not can_manage(actor_role, membership.role):
        raise AuthError("لا تملك صلاحية تعديل هذا العضو")
    membership.role = role
    db.session.commit()
    return membership


def remove_member(*, tenant_id: int, membership_id: int, actor_role: str) -> None:
    membership = Membership.query.filter_by(
        id=membership_id, tenant_id=tenant_id
    ).first()
    if membership is None:
        raise AuthError("العضو غير موجود")
    if not can_manage(actor_role, membership.role):
        raise AuthError("لا تملك صلاحية إزالة هذا العضو")
    membership.status = "removed"
    db.session.commit()
