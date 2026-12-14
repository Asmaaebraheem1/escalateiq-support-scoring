"""Configuration shared by the API process.

Every value is read from the environment so no secret ever lands in git.
Values that only the AI worker needs are prefixed ``AI_`` on purpose: the
service layer is the only place allowed to touch the model provider.
"""

from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent  # backend/
ENV_FILE = BASE_DIR / ".env"


def _load_env_file() -> None:
    """Minimal .env loader (keeps the project dependency-free)."""
    if not ENV_FILE.exists():
        return
    for raw in ENV_FILE.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_env_file()


def _flag(name: str, default: bool) -> bool:
    return os.getenv(name, "1" if default else "0").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def _number(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


def database_uri() -> str:
    raw = os.getenv("DATABASE_URL", "").strip()
    if not raw:
        return f"sqlite:///{BASE_DIR / 'app.sqlite3'}"
    if raw.startswith("sqlite:///") and not raw.startswith("sqlite:////"):
        tail = raw[len("sqlite:///") :]
        if not os.path.isabs(tail):
            tail = str(BASE_DIR / tail)
        return "sqlite:///" + tail
    return raw


class Settings:
    """One object, injected into the app factory."""

    ENV = os.getenv("APP_ENV", "development")
    SECRET_KEY = os.getenv("SECRET_KEY", "change-me-before-production")
    DATABASE_URI = database_uri()

    # session / csrf
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_LIFETIME_DAYS = _number("SESSION_LIFETIME_DAYS", 7)
    CSRF_ENABLED = _flag("CSRF_ENABLED", True)
    CSRF_TIME_LIMIT = None
    MAX_BODY_BYTES = _number("MAX_BODY_BYTES", 1 << 20)

    # auth
    JWT_ALGORITHM = "HS256"
    JWT_ACCESS_MINUTES = _number("JWT_ACCESS_MINUTES", 60)
    JWT_REFRESH_DAYS = _number("JWT_REFRESH_DAYS", 14)

    # scoring defaults (a tenant may override both)
    ESCALATION_THRESHOLD = _number("ESCALATION_THRESHOLD", 70)
    WARNING_THRESHOLD = _number("WARNING_THRESHOLD", 40)
    RULES_WEIGHT = _number("RULES_WEIGHT", 100)  # max points the rules may add
    MODEL_WEIGHT = _number("MODEL_WEIGHT", 60)  # max points the model may add

    # widget
    # Behind nginx the Host header often loses the port (``$host`` drops it), so
    # ``request.url_root`` would produce ``http://ip/embed.js`` and the browser
    # would fetch nothing. Setting PUBLIC_BASE_URL pins the address the snippet
    # must point at, whatever the proxy does.
    PUBLIC_BASE_URL = os.getenv("PUBLIC_BASE_URL", "").strip().rstrip("/")
    WIDGET_RATE_LIMIT = _number("WIDGET_RATE_LIMIT", 30)  # messages / minute / ip
    WIDGET_SESSION_LIMIT = _number("WIDGET_SESSION_LIMIT", 10)  # new chats / minute / ip
    VISITOR_TOKEN_HOURS = _number("VISITOR_TOKEN_HOURS", 12)
    ANALYZE_INLINE = _flag("ANALYZE_INLINE", True)

    # guard rails
    LOGIN_MAX_ATTEMPTS = _number("LOGIN_MAX_ATTEMPTS", 20)  # per ip / 5 minutes
    EXPOSE_RESET_LINK = _flag("EXPOSE_RESET_LINK", True)  # dev only: no mailer yet

    # AI worker
    AI_ENABLED = _flag("AI_ENABLED", True)
    AI_PROVIDER_URL = os.getenv("AI_PROVIDER_URL", "https://openrouter.ai/api/v1")
    AI_API_KEY = os.getenv("AI_API_KEY", "")
    AI_MODEL = os.getenv("AI_MODEL", "openrouter/free")
    AI_TIMEOUT_SECONDS = _number("AI_TIMEOUT_SECONDS", 20)
    AI_MAX_RETRIES = _number("AI_MAX_RETRIES", 1)
    AI_DAILY_CALL_BUDGET = _number("AI_DAILY_CALL_BUDGET", 2000)
    AI_MAX_SUGGESTIONS = _number("AI_MAX_SUGGESTIONS", 3)

    # billing runs on a fake gateway until a real one is wired in
    MOCK_PAYMENTS = _flag("MOCK_PAYMENTS", True)


class TestSettings(Settings):
    ENV = "test"
    SECRET_KEY = "test-key"
    CSRF_ENABLED = False
    AI_ENABLED = False
    DATABASE_URI = "sqlite:///:memory:"
    ANALYZE_INLINE = True  # deterministic: no thread in tests
    VISITOR_TOKEN_HOURS = 12
