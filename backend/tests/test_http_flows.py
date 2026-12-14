"""End-to-end behaviour through the web layer: pages, roles, tenancy, widget."""

from __future__ import annotations

import pytest

from models import Conversation, Message, TenantSettings, db

def test_landing_and_pricing_render(client):
    assert client.get("/").status_code == 200
    assert client.get("/pricing").status_code == 200


def test_public_simulator_scores_a_message(client):
    response = client.post(
        "/simulator",
        data={"text": "أنا زهقت، خصمتوا مني مرتين وهشتكي على جهاز حماية المستهلك"},
    )
    assert response.status_code == 200
    page = response.get_data(as_text=True)
    # threat (70) + fraud (40) capped at 100, and the reason must be spelled out
    assert "100" in page
    assert "بيهدد" in page


def test_signup_creates_workspace_plan_and_channel(client, app):
    response = client.post(
        "/signup",
        data={
            "email": "new@company.dev",
            "password": "Passw0rd!",
            "name": "نيو",
            "company": "New Company",
            "sector": "ecommerce",
        },
        follow_redirects=False,
    )
    assert response.status_code in (302, 303)
    with app.app_context():
        from models import Channel, Membership, Subscription, Tenant

        tenant = Tenant.query.filter_by(name_ar="New Company").first()
        assert tenant is not None
        assert Membership.query.filter_by(tenant_id=tenant.id, role="admin").count() == 1
        assert Channel.query.filter_by(tenant_id=tenant.id).count() == 1
        assert Subscription.query.filter_by(tenant_id=tenant.id).count() == 1


def test_duplicate_email_is_rejected(client, workspace):
    response = client.post(
        "/signup",
        data={
            "email": "owner@test.dev",
            "password": "Passw0rd!",
            "name": "مكرر",
            "company": "Dup",
        },
    )
    assert response.status_code == 400


def test_login_sets_the_session(client, workspace):
    response = client.post(
        "/login",
        data={"email": "owner@test.dev", "password": "Passw0rd!"},
        follow_redirects=False,
    )
    assert response.status_code in (302, 303)
    assert client.get("/app/").status_code == 200


def test_bad_password_is_rejected(client, workspace):
    response = client.post(
        "/login", data={"email": "owner@test.dev", "password": "wrong"}
    )
    assert response.status_code == 400


def test_anonymous_visitor_is_redirected_from_the_desk(client):
    response = client.get("/app/", follow_redirects=False)
    assert response.status_code in (302, 303)
    assert "/login" in response.headers["Location"]


# --------------------------------------------------------------------------- #
# Widget round trip
# --------------------------------------------------------------------------- #
def test_widget_full_round_trip(client, app, channel_key):
    started = client.post(f"/w/{channel_key}/session", json={"visitor": "v-1"})
    assert started.status_code == 200
    token = started.get_json()["data"]["token"]

    sent = client.post(
        f"/w/{channel_key}/messages",
        json={"token": token, "text": "هالغي الاشتراك ومحتاج أتكلم مع حد"},
    )
    assert sent.status_code == 201

    with app.app_context():
        conversation = Conversation.query.first()
        assert conversation is not None
        assert conversation.score >= 35
        message = Message.query.first()
        assert message.body_redacted == message.body_clean


def test_widget_redacts_pii_before_storing(client, app, channel_key):
    token = client.post(f"/w/{channel_key}/session", json={}).get_json()["data"]["token"]
    client.post(
        f"/w/{channel_key}/messages",
        json={"token": token, "text": "اتصل بي 01012345678 أو a@b.com"},
    )
    with app.app_context():
        message = Message.query.first()
        assert "[PHONE]" in message.body_redacted
        assert "[EMAIL]" in message.body_redacted
        assert "01012345678" not in message.body_redacted


def test_widget_rejects_empty_and_oversized_messages(client, channel_key):
    token = client.post(f"/w/{channel_key}/session", json={}).get_json()["data"]["token"]
    assert (
        client.post(f"/w/{channel_key}/messages", json={"token": token, "text": " "}).status_code
        == 422
    )
    long_text = "ا" * 2001
    assert (
        client.post(
            f"/w/{channel_key}/messages", json={"token": token, "text": long_text}
        ).status_code
        == 422
    )


def test_widget_rejects_a_foreign_token(client, app, channel_key):
    from models import Channel
    from services import auth_service

    with app.app_context():
        auth_service.register_user("other@test.dev", "Passw0rd!", "آخر", "Other Co")
        other_key = (
            Channel.query.filter(Channel.public_key != channel_key).first().public_key
        )
    token = client.post(f"/w/{other_key}/session", json={}).get_json()["data"]["token"]
    response = client.post(
        f"/w/{channel_key}/messages", json={"token": token, "text": "مرحبا"}
    )
    assert response.status_code == 401


# --------------------------------------------------------------------------- #
# Agent desk
# --------------------------------------------------------------------------- #
def _seed_conversation(app, workspace, body="هشتكي وهالغي الخط"):
    from models import Channel
    from services import conversation_service

    with app.app_context():
        channel = Channel.query.filter_by(tenant_id=workspace["tenant_id"]).first()
        convo = conversation_service.open_conversation(
            channel=channel, visitor_ref="seed"
        )
        conversation_service.add_visitor_message(convo, body)
        return convo.id


def test_conversation_page_shows_reasons_and_replies(client, app, workspace):
    convo_id = _seed_conversation(app, workspace)
    client.post("/login", data={"email": "owner@test.dev", "password": "Passw0rd!"})
    response = client.get(f"/app/conversation/{convo_id}")
    assert response.status_code == 200
    page = response.get_data(as_text=True)
    assert "إلغاء" in page or "هشتكي" in page


def test_agent_reply_and_status_change(client, app, workspace):
    convo_id = _seed_conversation(app, workspace)
    client.post("/login", data={"email": "owner@test.dev", "password": "Passw0rd!"})
    client.post(
        f"/app/conversation/{convo_id}/reply",
        data={"body": "أنا آسف، هحل الموضوع حالاً"},
    )
    client.post(f"/app/conversation/{convo_id}/status", data={"status": "resolved"})
    with app.app_context():
        conversation = Conversation.query.get(convo_id)
        assert conversation.status == "resolved"
        assert (
            Message.query.filter_by(conversation_id=convo_id, sender="agent").count() == 1
        )


def test_feedback_is_recorded(client, app, workspace):
    convo_id = _seed_conversation(app, workspace)
    client.post("/login", data={"email": "owner@test.dev", "password": "Passw0rd!"})
    client.post(f"/app/conversation/{convo_id}/feedback", data={"verdict": "ok"})
    with app.app_context():
        from models import Feedback

        assert Feedback.query.filter_by(conversation_id=convo_id).count() == 1


# --------------------------------------------------------------------------- #
# Tenant isolation
# --------------------------------------------------------------------------- #
def test_a_foreign_conversation_is_a_404(client, app, workspace):
    from models import Channel
    from services import auth_service, conversation_service

    with app.app_context():
        _user, other_tenant, _membership = auth_service.register_user(
            "second@test.dev", "Passw0rd!", "ثاني", "Second Co"
        )
        channel = Channel.query.filter_by(tenant_id=other_tenant.id).first()
        foreign_id = conversation_service.open_conversation(
            channel=channel, visitor_ref="x"
        ).id

    client.post("/login", data={"email": "owner@test.dev", "password": "Passw0rd!"})
    assert client.get(f"/app/conversation/{foreign_id}").status_code == 404


def test_service_refuses_cross_tenant_read(app, workspace):
    from models import Channel
    from services import auth_service, conversation_service

    with app.app_context():
        _user, other, _membership = auth_service.register_user(
            "third@test.dev", "Passw0rd!", "ثالث", "Third Co"
        )
        channel = Channel.query.filter_by(tenant_id=other.id).first()
        convo = conversation_service.open_conversation(channel=channel, visitor_ref="y")
        with pytest.raises(conversation_service.ConversationError):
            conversation_service.get_conversation(workspace["tenant_id"], convo.id)


# --------------------------------------------------------------------------- #
# Roles
# --------------------------------------------------------------------------- #
def test_agent_cannot_open_admin_settings(client, app, workspace):
    from models import Membership, User
    from services import auth_service

    with app.app_context():
        agent = User(
            email="agent2@test.dev",
            name="موظف",
            password_hash=auth_service.hash_password("Passw0rd!"),
        )
        db.session.add(agent)
        db.session.flush()
        db.session.add(
            Membership(tenant_id=workspace["tenant_id"], user_id=agent.id, role="agent")
        )
        db.session.commit()

    client.post("/login", data={"email": "agent2@test.dev", "password": "Passw0rd!"})
    assert client.get("/app/settings").status_code == 403
    assert client.get("/app/settings/channels").status_code == 403


# --------------------------------------------------------------------------- #
# Settings, rules, billing
# --------------------------------------------------------------------------- #
def test_thresholds_are_saved_and_ordered(client, app, workspace):
    client.post("/login", data={"email": "owner@test.dev", "password": "Passw0rd!"})
    client.post(
        "/app/settings",
        data={
            "escalate_at": 60,
            "warn_at": 80,  # invalid: must be pushed below the threshold
            "model_weight": 20,
            "auto_escalate": "on",
        },
    )
    with app.app_context():
        settings = TenantSettings.query.get(workspace["tenant_id"])
        assert settings.escalate_at == 60
        assert settings.warn_at == 59
        assert settings.model_weight == 20


def test_rule_survives_a_save_and_toggle(client, app, workspace):
    from models import Rule

    client.post("/login", data={"email": "owner@test.dev", "password": "Passw0rd!"})
    client.post(
        "/app/rules/save",
        data={
            "title_ar": "كلمة مفتاحية",
            "condition_type": ["keywords_any"],
            "condition_value": ["مرحبا,أهلاً"],
            "points": 17,
        },
    )
    with app.app_context():
        rule = Rule.query.filter_by(title_ar="كلمة مفتاحية").first()
        assert rule is not None
        assert rule.conditions == [{"type": "keywords_any", "value": ["مرحبا", "أهلاً"]}]
        assert rule.actions == [{"type": "points", "value": 17}]
        rule_id = rule.id

    client.post(f"/app/rules/{rule_id}/toggle")
    with app.app_context():
        assert Rule.query.get(rule_id).enabled is False


def test_checkout_activates_the_plan_and_issues_an_invoice(client, app, workspace):
    from models import Invoice, Subscription

    client.post("/login", data={"email": "owner@test.dev", "password": "Passw0rd!"})
    client.post(
        "/app/billing/subscribe",
        data={"plan": "growth", "cycle": "yearly", "seats": 2},
    )
    with app.app_context():
        subscription = Subscription.query.filter_by(
            tenant_id=workspace["tenant_id"]
        ).first()
        assert subscription.status == "active"
        assert subscription.price > 0
        assert Invoice.query.filter_by(tenant_id=workspace["tenant_id"]).count() >= 1


def test_an_out_of_range_seat_count_is_rejected(client, app, workspace):
    client.post("/login", data={"email": "owner@test.dev", "password": "Passw0rd!"})
    response = client.post(
        "/app/billing/subscribe", data={"plan": "starter", "seats": 999}
    )
    assert response.status_code in (302, 303)  # flash + redirect, never a crash


# --------------------------------------------------------------------------- #
# Platform
# --------------------------------------------------------------------------- #
def test_platform_area_rejects_a_regular_admin(client, workspace):
    client.post("/login", data={"email": "owner@test.dev", "password": "Passw0rd!"})
    assert client.get("/admin/").status_code == 403


def test_platform_owner_can_open_the_back_office(client, app):
    from models import User
    from services import auth_service

    with app.app_context():
        auth_service.register_user("platform@test.dev", "Passw0rd!", "منصة", "Platform")
        user = User.query.filter_by(email="platform@test.dev").first()
        user.is_platform_admin = True
        db.session.commit()

    client.post("/login", data={"email": "platform@test.dev", "password": "Passw0rd!"})
    assert client.get("/admin/").status_code == 200
    assert client.get("/admin/tenants").status_code == 200
    assert client.get("/admin/model-ops").status_code == 200
