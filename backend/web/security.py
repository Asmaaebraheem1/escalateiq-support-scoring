"""Sessions, JWT, role guards, rate limiting and the tenant guard.

Two auth mechanisms on purpose:

* server-rendered panels  -> session cookie + CSRF token
* JSON integrations       -> short-lived JWT (access + refresh)

Everything here is a guard, not a feature. If a rule belongs to the business
(«can a supervisor edit a rule?») it lives in ``services/``. This file only
answers «who is asking, and are they allowed to be here at all».
"""

from __future__ import annotations

import functools
import threading
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone

import jwt
from flask import current_app, g, redirect, request, session, url_for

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
    """Start a clean session.

    ``session.clear()`` is what stops session fixation: whatever anonymous
    cookie the browser arrived with is thrown away, and Flask issues a new one
    for the authenticated user.
    """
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
# Sliding-window rate limit (in-process, one dict per key prefix)
# --------------------------------------------------------------------------- #
_buckets: dict[str, deque] = defaultdict(deque)
_buckets_lock = threading.Lock()


def rate_limited(key: str, *, limit: int, window: float = 60.0) -> bool:
    """True when ``key`` has been used more than ``limit`` times in ``window``.

    Deliberately in-process: a single Flask worker protects itself, which is
    the deployment this project ships with. A multi-worker deployment needs
    Redis behind the same signature — the call sites would not change.
    """
    if limit <= 0:
        return False
    now = time.monotonic()
    with _buckets_lock:
        bucket = _buckets[key]
        while bucket and now - bucket[0] > window:
            bucket.popleft()
        if len(bucket) >= limit:
            return True
        bucket.append(now)
        return False


def reset_rate_limits() -> None:
    """Tests call this between cases so counters never leak across them."""
    with _buckets_lock:
        _buckets.clear()


def client_key(prefix: str) -> str:
    return f"{prefix}:{request.remote_addr or 'anon'}"


def login_rate_limited(email: str = "") -> bool:
    """Two windows: per IP, and per (IP, email) so one address cannot grind."""
    ip = request.remote_addr or "anon"
    if rate_limited(f"login:ip:{ip}", limit=20, window=300):
        return True
    if email and rate_limited(f"login:{ip}:{email.strip().lower()}", limit=6, window=300):
        return True
    return False


def forgot_rate_limited(email: str = "") -> bool:
    return rate_limited(f"forgot:{request.remote_addr or 'anon'}:{email.lower()}", limit=3)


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
# Visitor tokens for the widget
# --------------------------------------------------------------------------- #
def visitor_token(conversation_id: int, channel_id: int) -> str:
    now = datetime.now(timezone.utc)
    ttl = timedelta(hours=current_app.config.get("VISITOR_TOKEN_HOURS", 12))
    return jwt.encode(
        {
            "sub": str(conversation_id),
            "ch": channel_id,
            "typ": "visitor",
            "iat": now,
            "exp": now + ttl,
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


# --------------------------------------------------------------------------- #
# Same-origin guard for state-changing posts on the public site
# --------------------------------------------------------------------------- #
def origin_ok() -> bool:
    """Reject a form post that a different site's page initiated.

    CSRF tokens already cover the authenticated panels; the public forms (lead
    capture, simulator) are anonymous, so the origin is all we can check.
    """
    origin = request.headers.get("Origin") or request.headers.get("Referer") or ""
    if not origin:
        return True  # a same-origin form post in older browsers sends neither
    from urllib.parse import urlparse

    host = urlparse(origin).hostname or ""
    allowed = request.host.split(":")[0]
    return host == allowed or host.endswith(".localhost")


def commit() -> None:
    from models import db

    db.session.commit()
