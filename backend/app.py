"""Application factory.

Wiring order matters: config -> db -> context -> blueprints -> guards -> CLI.
Everything the factory does is visible here; there is no hidden ``__init__``
magic, which is what makes a 60-line factory preferable to a framework.
"""

from __future__ import annotations

from bootstrap import ensure_ai_importable

ensure_ai_importable()

import os
from datetime import timedelta
from pathlib import Path

from flask import Flask, g, jsonify, redirect, render_template, request, url_for
from flask_wtf.csrf import CSRFProtect, CSRFError

from escalateiq_ai.provider import ModelClient
from escalateiq_ai.worker import AnalysisWorker
from config import Settings
from web import context as ctx
from web.security import HttpError
from models import ModelAnswerCache, db

csrf = CSRFProtect()

FRONTEND = Path(__file__).resolve().parent.parent / "frontend"

MENU = [
    ("agent", "inbox.desk", "الوارد", "Inbox"),
    ("agent", "inbox.history", "السجل", "History"),
    ("supervisor", "inbox.supervisor", "التصعيدات", "Escalations"),
    ("supervisor", "rules.index", "القواعد", "Rules"),
    ("supervisor", "inbox.analytics", "التحليلات", "Analytics"),
    ("admin", "settings.lab", "مختبر النموذج", "Model lab"),
    ("admin", "settings.index", "الإعدادات", "Settings"),
    ("admin", "settings.billing", "الاشتراك", "Billing"),
]


# --------------------------------------------------------------------------- #
# Model cache adapter: keeps the AI package free of Flask
# --------------------------------------------------------------------------- #
class DatabaseAnswerCache:
    """Small adapter so ``AnalysisWorker`` never imports SQLAlchemy."""

    def get(self, key: str):
        row = ModelAnswerCache.query.filter_by(key=key).first()
        return dict(row.payload) if row is not None else None

    def put(self, key: str, kind: str, payload: dict) -> None:
        db.session.add(ModelAnswerCache(key=key, kind=kind, payload=payload))
        db.session.flush()


def build_worker(settings: Settings) -> AnalysisWorker | None:
    """Return a worker, or ``None`` when the deployment runs rules-only."""
    if not settings.AI_ENABLED:
        return None
    if not settings.AI_API_KEY:
        return None  # rules-only mode is a valid production mode
    client = ModelClient(
        base_url=settings.AI_PROVIDER_URL,
        api_key=settings.AI_API_KEY,
        model=settings.AI_MODEL,
        timeout=settings.AI_TIMEOUT_SECONDS,
        max_retries=settings.AI_MAX_RETRIES,
    )
    return AnalysisWorker(
        client,
        cache_store=DatabaseAnswerCache(),
        daily_budget=settings.AI_DAILY_CALL_BUDGET,
    )


# --------------------------------------------------------------------------- #
# Factory
# --------------------------------------------------------------------------- #
def create_app(config_object: type[Settings] = Settings) -> Flask:
    app = Flask(__name__, template_folder=str(FRONTEND / "templates"), static_folder=str(FRONTEND / "static"))
    app.config.from_object(config_object)
    app.config["SQLALCHEMY_DATABASE_URI"] = config_object.DATABASE_URI
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
    app.config["SQLALCHEMY_ENGINE_OPTIONS"] = {
        "pool_pre_ping": True,
        "connect_args": {"timeout": 20},
    }
    app.config["SESSION_COOKIE_HTTPONLY"] = config_object.SESSION_COOKIE_HTTPONLY
    app.config["SESSION_COOKIE_SAMESITE"] = config_object.SESSION_COOKIE_SAMESITE
    app.config["MAX_CONTENT_LENGTH"] = config_object.MAX_BODY_BYTES
    app.config["WTF_CSRF_ENABLED"] = config_object.CSRF_ENABLED
    app.config["WTF_CSRF_TIME_LIMIT"] = config_object.CSRF_TIME_LIMIT
    app.permanent_session_lifetime = timedelta(
        days=config_object.SESSION_LIFETIME_DAYS
    )
    app.config["TEMPLATES_AUTO_RELOAD"] = config_object.ENV == "development"

    db.init_app(app)
    csrf.init_app(app)

    with app.app_context():
        db.create_all()

    register_blueprints(app)
    register_guards(app)
    register_error_handlers(app)
    register_template_helpers(app)
    register_cli(app)

    app.extensions["analysis_worker"] = build_worker(config_object)
    return app


def register_blueprints(app: Flask) -> None:
    from web.routes import (
        agent_routes,
        auth_routes,
        platform_routes,
        public_routes,
        rules_routes,
        settings_routes,
        widget_routes,
    )

    app.register_blueprint(public_routes.bp)
    app.register_blueprint(auth_routes.bp)
    app.register_blueprint(widget_routes.bp)
    for blueprint in (
        agent_routes.bp,
        rules_routes.bp,
        settings_routes.bp,
    ):
        app.register_blueprint(blueprint, url_prefix="/app")
    app.register_blueprint(platform_routes.bp, url_prefix="/admin")

    # The widget and the JSON API authenticate with their own tokens.
    csrf.exempt(widget_routes.bp)


def register_guards(app: Flask) -> None:
    app.before_request(ctx.load_context)

    @app.before_request
    def platform_staff_without_workspace():
        """Platform staff land on the tenant list instead of a blank 403."""
        if (
            request.path.startswith("/app/")
            and g.get("is_platform_admin")
            and not g.get("tenant_id")
        ):
            return redirect(url_for("platform.tenants"))
        return None


def register_error_handlers(app: Flask) -> None:
    def wants_json() -> bool:
        return request.path.startswith("/api/") or request.accept_mimetypes.best == (
            "application/json"
        )

    @app.errorhandler(HttpError)
    def on_http_error(exc: HttpError):
        if wants_json():
            return (
                jsonify({"ok": False, "error": {"code": exc.code, "message": exc.message}}),
                exc.status,
            )
        return render_template("error.html", message=exc.message, status=exc.status), exc.status

    @app.errorhandler(CSRFError)
    def on_csrf(exc: CSRFError):
        return render_template("error.html", message="انتهت صلاحية النموذج، أعد المحاولة", status=400), 400

    @app.errorhandler(404)
    def on_404(exc):
        return render_template("error.html", message="الصفحة غير موجودة", status=404), 404

    @app.errorhandler(500)
    def on_500(exc):
        app.logger.exception("unhandled error")
        if wants_json():
            return jsonify({"ok": False, "error": {"code": "internal", "message": "خطأ غير متوقع"}}), 500
        return render_template("error.html", message="حدث خطأ غير متوقع", status=500), 500


def register_template_helpers(app: Flask) -> None:
    from web import view_helpers

    app.jinja_env.filters.update(view_helpers.JINJA_FILTERS)
    app.context_processor(view_helpers.inject_defaults)


def register_cli(app: Flask) -> None:
    @app.cli.command("init-db")
    def init_db():
        db.create_all()
        print("database ready")

    @app.cli.command("seed")
    def seed_command():
        from services import seed_service

        db.create_all()
        seed_service.seed_everything()
        print("demo data seeded")

    @app.cli.command("rotate-channel-keys")
    def rotate_keys():
        from models import Channel
        import secrets

        for channel in Channel.query.all():
            channel.secret = secrets.token_hex(24)
        db.session.commit()
        print(f"rotated {Channel.query.count()} channels")


def wsgi_app():  # pragma: no cover - entry point for gunicorn/flask run
    return create_app()


if __name__ == "__main__":  # pragma: no cover
    create_app().run(
        host=os.getenv("HOST", "127.0.0.1"),
        port=int(os.getenv("PORT", "5055")),
        debug=os.getenv("APP_ENV", "development") == "development",
    )
