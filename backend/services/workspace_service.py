"""Workspace helper: memberships and settings shortcuts."""

from __future__ import annotations


def add_membership_silently(tenant_id: int, user, role: str) -> None:
    """Add a member if absent; used by the seeder and by tests."""
    from models import Membership, db

    existing = Membership.query.filter_by(tenant_id=tenant_id, user_id=user.id).first()
    if existing is not None:
        existing.role = role
        existing.status = "active"
    else:
        db.session.add(
            Membership(tenant_id=tenant_id, user_id=user.id, role=role, status="active")
        )
    db.session.flush()
