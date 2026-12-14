"""Jinja filters and the values every template receives."""

from __future__ import annotations

from datetime import datetime, timezone

from flask import current_app, g, request

LEVELS = {
    0: ("طبيعي", "Normal", "#2F9E62", "#E9F6EF"),
    1: ("تحت المراقبة", "Watch", "#B7791F", "#FDF3E3"),
    2: ("مخاطر", "Risk", "#C2410C", "#FDECE3"),
    3: ("تصعيد", "Critical", "#B3261E", "#FBE9E7"),
}

STATUSES = {
    "open": ("مفتوحة", "Open"),
    "escalated": ("مُصعّدة", "Escalated"),
    "resolved": ("مغلقة", "Resolved"),
}

INTENTS = {
    "cancel": "إلغاء",
    "refund": "استرداد",
    "complaint": "شكوى",
    "inquiry": "استفسار",
    "thanks": "شكر",
}


def _arabic() -> bool:
    return g.get("locale", "ar") == "ar"


def timeago(value) -> str:
    if value is None:
        return "—"
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    seconds = int((datetime.now(timezone.utc) - value).total_seconds())
    if seconds < 60:
        return "الآن" if _arabic() else "now"
    minutes = seconds // 60
    if minutes < 60:
        return f"من {minutes} د" if _arabic() else f"{minutes}m ago"
    hours = minutes // 60
    if hours < 24:
        return f"من {hours} س" if _arabic() else f"{hours}h ago"
    days = hours // 24
    return f"من {days} ي" if _arabic() else f"{days}d ago"


def level_label(level: int) -> str:
    arabic, english, _, _ = LEVELS.get(int(level or 0), LEVELS[0])
    return arabic if _arabic() else english


def level_color(level: int) -> str:
    return LEVELS.get(int(level or 0), LEVELS[0])[2]


def level_bg(level: int) -> str:
    return LEVELS.get(int(level or 0), LEVELS[0])[3]


def status_label(status: str) -> str:
    arabic, english = STATUSES.get(status, ("—", "—"))
    return arabic if _arabic() else english


def intent_label(intent: str) -> str:
    return INTENTS.get(intent, intent or "—")


def egp(value) -> str:
    try:
        return f"{int(value):,} ج.م."
    except (TypeError, ValueError):
        return "—"


def score_band(score: int) -> str:
    if score >= 70:
        return "critical"
    if score >= 40:
        return "risk"
    if score >= 20:
        return "watch"
    return "normal"


JINJA_FILTERS = {
    "timeago": timeago,
    "level_label": level_label,
    "level_color": level_color,
    "level_bg": level_bg,
    "status_label": status_label,
    "intent_label": intent_label,
    "egp": egp,
    "score_band": score_band,
}


def current_locale() -> str:
    return g.get("locale", "ar")


def translate(arabic: str, english: str) -> str:
    return arabic if current_locale() == "ar" else english


def public_base_url() -> str:
    """The absolute address the widget snippet must point at.

    Precedence: an explicit ``PUBLIC_BASE_URL``, then the Host header as the
    browser sent it (``$http_host`` keeps the port), then Flask's own
    ``url_root``. Without the first two, a deployment behind nginx emits
    ``http://host/embed.js`` with no port and the widget never loads.
    """
    configured = (current_app.config.get("PUBLIC_BASE_URL") or "").rstrip("/")
    if configured:
        return configured
    host = request.headers.get("Host")
    if host and "/" not in host:
        scheme = request.headers.get("X-Forwarded-Proto") or request.scheme
        return f"{scheme}://{host}".rstrip("/")
    return request.url_root.rstrip("/")


def inject_defaults() -> dict:
    role_level = {"agent": 1, "supervisor": 2, "admin": 3}.get(g.get("role") or "", 0)
    menu = [
        {"endpoint": endpoint, "ar": arabic, "en": english}
        for minimum, endpoint, arabic, english in _menu()
        if {"agent": 1, "supervisor": 2, "admin": 3}[minimum] <= role_level
    ]
    return {
        "t": translate,
        "locale": current_locale(),
        "menu": menu,
        "current_user": g.get("user"),
        "current_tenant": g.get("tenant"),
        "current_role": g.get("role"),
        "is_platform_admin": g.get("is_platform_admin", False),
        "impersonating": g.get("impersonating", False),
        "ai_enabled": bool(g.get("ai_enabled", True)),
        "public_base_url": public_base_url(),
    }


def _menu() -> list[tuple[str, str, str, str]]:
    """Kept as a function so tests can assert on the menu without Flask."""
    from app import MENU

    return MENU
