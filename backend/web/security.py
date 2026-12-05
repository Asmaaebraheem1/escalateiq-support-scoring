"""Sessions, JWT, role guards and the tenant guard.

Two auth mechanisms on purpose:

* server-rendered panels  -> session cookie + CSRF token
* ``/api/v1`` integrations -> short-lived JWT (+ a refresh token)
"""

from __future__ import annotations

import functools
from datetime import datetime, timedelta, timezone

import jwt
from flask import current_app, g, redirect, request, session, url_for

from models import Conversation, Rule, db

ROLE_LEVEL = {"agent": 1, "supervisor": 2, "admin": 3}


class HttpError(Exception):
    """Carries an HTTP status and a machine-readable code."""

    def __init__(self, message: str, status: int = 400, code: str = "bad_request"):
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code


# --------------------------------------------------------------------------- #
# Session helpers
# --------------------------------------------------------------------------- #
def login_session(user_id: int, tenant_id: int | None) -> None:
    session.clear()
    session["user_id"] = user_id
    session["tenant_id"] = tenant_id


def logout_session() -> None:
    session.clear()


def login_required(view):
    @functools.wraps(view)
    def wrapper(*args, **kwargs):
        if g.get("user") is None:
            return redirect(url_for("auth.login", next=request.path))
        return view(*args, **kwargs)

    return wrapper


def role_required(minimum: str):
    """Guard a route by the role the user holds *in the active workspace*."""
    required = ROLE_LEVEL[minimum]

    def decorator(view):
        @functools.wraps(view)
        def wrapper(*args, **kwargs):
            if g.get("user") is None:
                return redirect(url_for("auth.login", next=request.path))
            if ROLE_LEVEL.get(g.get("role") or "", 0) < required:
                raise HttpError("لا تملك صلاحية الوصول", 403, "forbidden")
            return view(*args, **kwargs)

        return wrapper

    return decorator


def tenant_required() -> int:
    tenant_id = g.get("tenant_id")
    if not tenant_id:
        raise HttpError("مطلوب مساحة عمل", 403, "tenant_required")
    return int(tenant_id)


# --------------------------------------------------------------------------- #
# JWT
# --------------------------------------------------------------------------- #
def issue_tokens(user_id: int) -> dict:
    now = datetime.now(timezone.utc)
    secret = current_app.config["SECRET_KEY"]
    algorithm = current_app.config["JWT_ALGORITHM"]
    access_minutes = current_app.config["JWT_ACCESS_MINUTES"]
    refresh_days = current_app.config["JWT_REFRESH_DAYS"]

    def encode(kind: str, ttl: timedelta) -> str:
        return jwt.encode(
            {"sub": str(user_id), "typ": kind, "iat": now, "exp": now + ttl},
            secret,
            algorithm=algorithm,
        )

    return {
        "access_token": encode("access", timedelta(minutes=access_minutes)),
        "refresh_token": encode("refresh", timedelta(days=refresh_days)),
        "expires_in": access_minutes * 60,
    }


def decode_token(token: str, expected: str = "access") -> int:
    try:
        payload = jwt.decode(
            token,
            current_app.config["SECRET_KEY"],
            algorithms=[current_app.config["JWT_ALGORITHM"]],
        )
    except jwt.PyJWTError as exc:
        raise HttpError("توكن غير صالح أو منتهي", 401, "unauthorized") from exc
    if payload.get("typ") != expected:
        raise HttpError("نوع توكن غير صحيح", 401, "unauthorized")
    return int(payload["sub"])


def bearer_user_id() -> int | None:
    header = request.headers.get("Authorization", "")
    if not header.startswith("Bearer "):
        return None
    return decode_token(header.removeprefix("Bearer ").strip())


def api_user_required(view):
    @functools.wraps(view)
    def wrapper(*args, **kwargs):
        user_id = bearer_user_id()
        if user_id is None:
            raise HttpError("مطلوب توكن", 401, "unauthorized")
        g.api_user_id = user_id
        return view(*args, **kwargs)

    return wrapper


# --------------------------------------------------------------------------- #
# Tenant isolation helpers
# --------------------------------------------------------------------------- #
def conversation_for(tenant_id: int, conversation_id: int) -> Conversation:
    conversation = Conversation.query.filter_by(
        id=conversation_id, tenant_id=tenant_id
    ).first()
    if conversation is None:
        # 404 on purpose: a 403 would confirm the row exists elsewhere
        raise HttpError("المحادثة غير موجودة", 404, "not_found")
    return conversation


def rule_for(tenant_id: int, rule_id: int) -> Rule:
    rule = Rule.query.filter_by(id=rule_id, tenant_id=tenant_id).first()
    if rule is None:
        raise HttpError("القاعدة غير موجودة", 404, "not_found")
    return rule


def visitor_token(conversation_id: int, channel_id: int) -> str:
    now = datetime.now(timezone.utc)
    return jwt.encode(
        {
            "sub": str(conversation_id),
            "ch": channel_id,
            "typ": "visitor",
            "iat": now,
            "exp": now + timedelta(days=7),
        },
        current_app.config["SECRET_KEY"],
        algorithm=current_app.config["JWT_ALGORITHM"],
    )


def decode_visitor(token: str) -> tuple[int, int]:
    try:
        payload = jwt.decode(
            token,
            current_app.config["SECRET_KEY"],
            algorithms=[current_app.config["JWT_ALGORITHM"]],
        )
    except jwt.PyJWTError as exc:
        raise HttpError("الجلسة غير صالحة", 401, "invalid_session") from exc
    if payload.get("typ") != "visitor":
        raise HttpError("الجلسة غير صالحة", 401, "invalid_session")
    return int(payload["sub"]), int(payload["ch"])


def commit() -> None:
    db.session.commit()
