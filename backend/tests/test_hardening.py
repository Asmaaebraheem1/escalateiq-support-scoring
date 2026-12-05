"""Tests for the hardening pass: audit, reset, retention, rate limits, worker.

These were added after the first review of the project. Each test names the
claim it protects, so a future change that breaks a claim fails here instead of
in front of a customer.
"""

from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone

from models import (
    Analysis,
    AuditLog,
    Channel,
    Message,
    TenantSettings,
    User,
    db,
)


def login(client, email="owner@test.dev", password="Passw0rd!"):
    return client.post("/login", data={"email": email, "password": password})


# --------------------------------------------------------------------------- #
# Audit log: the screen promised it, so it has to exist
# --------------------------------------------------------------------------- #
def test_login_writes_an_audit_row(client, app, workspace):
    login(client)
    with app.app_context():
        row = AuditLog.query.filter_by(action="login").first()
        assert row is not None
        assert row.user_id == workspace["user_id"]
        assert row.tenant_id == workspace["tenant_id"]


def test_failed_login_is_recorded_without_the_password(client, app, workspace):
    client.post("/login", data={"email": "owner@test.dev", "password": "wrong"})
    with app.app_context():
        row = AuditLog.query.filter_by(action="login_failed").first()
        assert row is not None
        assert "wrong" not in str(row.meta)


def test_settings_change_is_audited(client, app, workspace):
    login(client)
    client.post(
        "/app/settings",
        data={"escalate_at": 65, "warn_at": 30, "model_weight": 40},
    )
    with app.app_context():
        row = AuditLog.query.filter_by(action="settings_changed").first()
        assert row is not None
        assert row.meta["escalate_at"] == 65


def test_platform_impersonation_is_a_post_and_is_audited(client, app, workspace):
    from services import auth_service

    with app.app_context():
        auth_service.register_user("boss@test.dev", "Passw0rd!", "بوس", "Boss Co")
        boss = User.query.filter_by(email="boss@test.dev").first()
        boss.is_platform_admin = True
        db.session.commit()

    login(client, "boss@test.dev")
    # GET must not work any more: an <img src> could have done it
    assert client.get(f"/admin/tenants/{workspace['tenant_id']}/open").status_code == 405
    client.post(
        f"/admin/tenants/{workspace['tenant_id']}/open", data={"reason": "ticket 42"}
    )
    with app.app_context():
        row = AuditLog.query.filter_by(action="admin_impersonated").first()
        assert row is not None
        assert row.tenant_id == workspace["tenant_id"]
        assert row.meta["reason"] == "ticket 42"


def test_audit_page_shows_rows(client, app, workspace):
    from services import auth_service

    with app.app_context():
        auth_service.register_user("boss@test.dev", "Passw0rd!", "بوس", "Boss Co")
        boss = User.query.filter_by(email="boss@test.dev").first()
        boss.is_platform_admin = True
        db.session.commit()
    login(client, "boss@test.dev")
    response = client.get("/admin/audit")
    assert response.status_code == 200
    assert "سجل التدقيق" in response.get_data(as_text=True)


# --------------------------------------------------------------------------- #
# Password reset
# --------------------------------------------------------------------------- #
def test_forgot_does_not_reveal_whether_an_email_exists(client, workspace):
    known = client.post("/forgot", data={"email": "owner@test.dev"})
    unknown = client.post("/forgot", data={"email": "nobody@nowhere.dev"})
    assert known.status_code == unknown.status_code == 200
    assert "مسجل عندنا" in known.get_data(as_text=True)
    assert "مسجل عندنا" in unknown.get_data(as_text=True)


def test_reset_token_is_single_use(client, app, workspace):
    from services import auth_service

    with app.app_context():
        issued = auth_service.request_password_reset("owner@test.dev")
        token = issued["token"]

    first = client.post(f"/reset/{token}", data={"password": "NewPass123"})
    assert first.status_code in (302, 303)
    second = client.post(f"/reset/{token}", data={"password": "AnotherPass1"})
    assert second.status_code == 400

    assert login(client, password="NewPass123").status_code in (302, 303)


def test_a_new_request_invalidates_the_previous_token(client, app, workspace):
    from services import auth_service

    with app.app_context():
        first_token = auth_service.request_password_reset("owner@test.dev")["token"]
        auth_service.request_password_reset("owner@test.dev")

    response = client.post(f"/reset/{first_token}", data={"password": "Whatever123"})
    assert response.status_code == 400


def test_an_expired_reset_token_is_refused(client, app, workspace):
    from services import auth_service

    with app.app_context():
        token = auth_service.request_password_reset("owner@test.dev")["token"]
        row = auth_service.PasswordReset.query.filter_by(token=token).first()
        row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.session.commit()

    response = client.post(f"/reset/{token}", data={"password": "Whatever123"})
    assert response.status_code == 400


def test_password_change_requires_the_current_one(client, workspace):
    login(client)
    bad = client.post("/account", data={"current": "nope", "new": "BrandNew123"})
    assert bad.status_code == 400
    good = client.post("/account", data={"current": "Passw0rd!", "new": "BrandNew123"})
    assert good.status_code in (302, 303)


# --------------------------------------------------------------------------- #
# Rate limits
# --------------------------------------------------------------------------- #
def test_repeated_bad_logins_are_throttled(client, workspace):
    codes = [
        client.post(
            "/login", data={"email": "owner@test.dev", "password": "wrong"}
        ).status_code
        for _ in range(25)
    ]
    assert 429 in codes


def test_widget_message_rate_limit_uses_one_shared_counter(client, channel_key):
    token = client.post(f"/w/{channel_key}/session", json={}).get_json()["data"]["token"]
    codes = [
        client.post(
            f"/w/{channel_key}/messages",
            json={"token": token, "text": "رسالة اختبار"},
        ).status_code
        for _ in range(35)
    ]
    assert 429 in codes
    assert 201 in codes


# --------------------------------------------------------------------------- #
# Retention
# --------------------------------------------------------------------------- #
def test_retention_deletes_old_messages_and_keeps_new_ones(app, workspace):
    from services import conversation_service, retention_service

    with app.app_context():
        channel = Channel.query.filter_by(tenant_id=workspace["tenant_id"]).first()
        old_convo = conversation_service.open_conversation(channel=channel, visitor_ref="r")
        conversation_service.add_visitor_message(old_convo, "رسالة قديمة")
        Message.query.first().created_at = datetime.now(timezone.utc) - timedelta(days=400)

        new_convo = conversation_service.open_conversation(channel=channel, visitor_ref="n")
        conversation_service.add_visitor_message(new_convo, "رسالة جديدة")

        settings = TenantSettings.query.get(workspace["tenant_id"])
        settings.retention_days = 90
        db.session.commit()

        report = retention_service.purge_tenant(workspace["tenant_id"])
        assert report["messages"] == 1
        remaining = [row.body for row in Message.query.all()]
        assert "رسالة جديدة" in remaining
        assert "رسالة قديمة" not in remaining
        assert AuditLog.query.filter_by(action="retention_purged").count() == 1


def test_retention_dry_run_deletes_nothing(app, workspace):
    from services import conversation_service, retention_service

    with app.app_context():
        channel = Channel.query.filter_by(tenant_id=workspace["tenant_id"]).first()
        convo = conversation_service.open_conversation(channel=channel, visitor_ref="d")
        conversation_service.add_visitor_message(convo, "قديمة")
        Message.query.first().created_at = datetime.now(timezone.utc) - timedelta(days=400)
        db.session.commit()

        before = Message.query.count()
        report = retention_service.purge_tenant(workspace["tenant_id"], dry_run=True)
        assert report["messages"] == 1
        assert Message.query.count() == before


# --------------------------------------------------------------------------- #
# Background analysis
# --------------------------------------------------------------------------- #
def test_background_analyzer_scores_after_the_request(app, workspace):
    """The visitor must not wait for the model, but the score must appear."""
    from escalateiq_ai.provider import CallReport
    from escalateiq_ai.worker import AnalysisWorker
    from services import conversation_service
    from services.background_service import BackgroundAnalyzer

    class SlowClient:
        def analyse(self, kind, text):
            time.sleep(0.15)
            return (
                {
                    "emotion": {"anger": 70, "frustration": 50, "satisfaction": 0},
                    "intent": "cancel",
                    "urgency": 80,
                    "escalate": True,
                    "reasons": [{"label": "إلغاء", "pts": 30}],
                    "trend": "rising",
                    "suggested_replies": ["أ", "ب", "ج"],
                    "summary": "ملخص",
                },
                CallReport(kind=kind, model="fake"),
            )

    analyzer = BackgroundAnalyzer(app, AnalysisWorker(SlowClient()))
    analyzer.start()
    try:
        with app.app_context():
            channel = Channel.query.filter_by(tenant_id=workspace["tenant_id"]).first()
            convo = conversation_service.open_conversation(channel=channel, visitor_ref="bg")
            conversation_id = convo.id
            started = time.monotonic()
            conversation_service.add_visitor_message(
                convo, "هالغي الاشتراك", analyzer=analyzer
            )
            # the request path returned without waiting for the slow client
            assert time.monotonic() - started < 0.15
            assert Analysis.query.filter_by(conversation_id=conversation_id).count() == 0

        deadline = time.time() + 5
        while time.time() < deadline:
            with app.app_context():
                if Analysis.query.filter_by(conversation_id=conversation_id).count():
                    break
            time.sleep(0.05)

        with app.app_context():
            analysis = Analysis.query.filter_by(conversation_id=conversation_id).first()
            assert analysis is not None
            assert analysis.used_model is True
            assert analysis.model_points > 0
    finally:
        analyzer.stop()

    assert analyzer.stats()["mode"] == "thread"


def test_inline_analyzer_reports_its_mode(app):
    from services.background_service import InlineAnalyzer

    assert InlineAnalyzer(None).stats()["mode"] == "inline"


# --------------------------------------------------------------------------- #
# Model lab uses the workspace rules
# --------------------------------------------------------------------------- #
def test_model_lab_applies_workspace_rules(client, workspace):
    """The lab must score with the tenant's rules, not with an empty list.

    Before the fix ``lab_run`` passed ``rules=[]``, so the same text scored
    differently in the lab and on the desk. The rule below is worth 40 points, so
    a score of 40 proves the rule was applied.
    """
    login(client)
    client.post(
        "/app/rules/save",
        data={
            "title_ar": "كلمة سرية",
            "condition_type": ["keywords_any"],
            "condition_value": ["بطة"],
            "points": 40,
        },
    )
    page = client.post("/app/ai-lab", data={"text": "بطة بطة"})
    body = page.get_data(as_text=True)
    assert page.status_code == 200
    assert "الدرجة 40" in body, "the workspace rule did not reach the lab"


def test_purge_endpoint_respects_dry_run(client, app, workspace):
    login(client)
    before = client.post("/app/settings/purge", data={"dry_run": "1"})
    assert before.status_code in (302, 303)
    with app.app_context():
        assert AuditLog.query.filter_by(action="retention_purged").count() == 0
