"""Shared pytest fixtures: a fresh database per test, no network, no model."""

from __future__ import annotations

import pytest

from app import create_app
from config import TestSettings
from models import Channel, db


@pytest.fixture()
def app():
    application = create_app(TestSettings)
    with application.app_context():
        db.create_all()
        yield application
        db.session.remove()
        db.drop_all()


@pytest.fixture(autouse=True)
def _reset_guards():
    """Rate-limit counters are process-global; clear them per test."""
    from web.security import reset_rate_limits

    reset_rate_limits()
    yield
    reset_rate_limits()


@pytest.fixture()
def client(app):
    return app.test_client()


@pytest.fixture()
def workspace(app):
    """One admin user + workspace + widget channel, created through the service."""
    from services import auth_service

    with app.app_context():
        user, tenant, _membership = auth_service.register_user(
            "owner@test.dev", "Passw0rd!", "مالك", "Test Telecom", "telecom"
        )
        return {"tenant_id": tenant.id, "user_id": user.id}


@pytest.fixture()
def channel_key(app, workspace):
    with app.app_context():
        return Channel.query.filter_by(tenant_id=workspace["tenant_id"]).first().public_key


@pytest.fixture()
def signed_in(client, workspace):
    response = client.post(
        "/login",
        data={"email": "owner@test.dev", "password": "Passw0rd!"},
        follow_redirects=False,
    )
    assert response.status_code in (302, 303)
    return response


@pytest.fixture()
def worker(app):
    """A worker with a fake client: predictable, no network, no cost."""

    class FakeClient:
        def __init__(self, payload, fail=False):
            self.payload = payload
            self.fail = fail
            self.calls = 0

        def analyse(self, kind, text):
            from escalateiq_ai.provider import CallReport, ModelUnavailable

            self.calls += 1
            if self.fail:
                raise ModelUnavailable("provider down")
            return self.payload, CallReport(kind=kind, model="fake", ok=True)

    from escalateiq_ai.worker import AnalysisWorker

    payload = {
        "emotion": {"anger": 80, "frustration": 60, "satisfaction": 0},
        "intent": "cancel",
        "urgency": 85,
        "escalate": True,
        "reasons": [{"label": "نية إلغاء صريحة", "pts": 30}],
        "trend": "rising",
        "suggested_replies": ["آسف جداً", "هحل الموضوع", "هرد عليك بسرعة"],
        "summary": "العميل غاضب ويريد الإلغاء.",
    }
    return AnalysisWorker(FakeClient(payload))
