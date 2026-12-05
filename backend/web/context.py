"""Per-request context: who is logged in, which workspace is active, which role.

Every request passes through here once. Routes then read ``g`` and never dig
through the session themselves.
"""

from __future__ import annotations

from flask import g, session

from models import Membership, Tenant, User

ROLE_LEVEL = {"agent": 1, "supervisor": 2, "admin": 3}


def load_context() -> None:
    g.user = None
    g.tenant = None
    g.tenant_id = None
    g.role = None
    g.is_platform_admin = False
    g.memberships = []
    # ``impersonating`` is only true while a platform admin is inside somebody
    # else's workspace, so a template can show a way back out.
    g.impersonating = False

    user_id = session.get("user_id")
    if not user_id:
        return

    user = User.query.get(user_id)
    if user is None:
        session.clear()
        return

    g.user = user
    g.is_platform_admin = bool(user.is_platform_admin)
    g.memberships = (
        Membership.query.filter_by(user_id=user.id, status="active")
        .order_by(Membership.id)
        .all()
    )

    wanted = session.get("tenant_id")
    membership = next((m for m in g.memberships if m.tenant_id == wanted), None)
    if membership is None and g.memberships:
        membership = g.memberships[0]
    if membership is not None:
        session["tenant_id"] = membership.tenant_id
        g.tenant_id = membership.tenant_id
        g.role = membership.role
        g.tenant = Tenant.query.get(membership.tenant_id)
        return

    # No membership, but support opened this workspace deliberately.
    if wanted and g.is_platform_admin:
        tenant = Tenant.query.get(wanted)
        if tenant is not None:
            g.tenant_id = tenant.id
            g.tenant = tenant
            g.role = "admin"  # support access is read-and-act, never listed
            g.impersonating = True


def switch_workspace(tenant_id: int) -> bool:
    """Only workspaces the user is a member of can become active."""
    if tenant_id not in {membership.tenant_id for membership in g.memberships}:
        return False
    session["tenant_id"] = tenant_id
    return True
