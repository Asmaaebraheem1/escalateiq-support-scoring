"""The agent portal and the per-agent queue.

Two claims are protected here:

1. There is a separate front door for field staff (``/agent``), and it refuses
   a manager account instead of quietly granting it the agent desk.
2. An agent's inbox is their own work plus what nobody has taken — never the
   whole workspace, which is the manager's view.
"""

from __future__ import annotations

from models import Channel, Conversation, Membership, User, db
from services import auth_service, conversation_service


def _field_user(app, tenant_id: int, email: str, role: str = "agent") -> int:
    """A real user with a real password hash, so authenticate() can pass."""
    with app.app_context():
        user = User(
            email=email,
            name="موظف ميداني",
            password_hash=auth_service.hash_password("Passw0rd!"),
        )
        db.session.add(user)
        db.session.flush()
        db.session.add(Membership(user_id=user.id, tenant_id=tenant_id, role=role))
        db.session.commit()
        return user.id


def _conversation(app, tenant_id: int, *, assigned_to=None, score=50) -> int:
    with app.app_context():
        channel = Channel.query.filter_by(tenant_id=tenant_id).first()
        convo = Conversation(
            tenant_id=tenant_id,
            channel_id=channel.id if channel is not None else None,
            visitor_ref="t-1",
            visitor_name="عميل",
            subject=f"موضوع {score}",
            status="open",
            score=score,
            level=2,
            assigned_to=assigned_to,
        )
        db.session.add(convo)
        db.session.commit()
        return convo.id


# --------------------------------------------------------------------------- #
# The portal is its own page
# --------------------------------------------------------------------------- #
def test_agent_portal_renders_a_dedicated_login_page(client):
    response = client.get("/agent")
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "بوابة الموظفين" in body
    assert "تسجيل دخول فريق الدعم" in body


def test_manager_is_refused_at_the_agent_portal(client, app, workspace):
    response = client.post(
        "/agent",
        data={"email": "owner@test.dev", "password": "Passw0rd!"},
    )
    assert response.status_code == 403
    assert "مش حساب موظف" in response.get_data(as_text=True)


def test_wrong_password_is_refused_without_a_session(client, app, workspace):
    _field_user(app, workspace["tenant_id"], "field@test.dev")
    response = client.post(
        "/agent", data={"email": "field@test.dev", "password": "wrong-one"}
    )
    assert response.status_code == 400
    # the portal must not have created a session
    assert client.get("/app/", follow_redirects=False).status_code in (301, 302)


def test_agent_login_succeeds_and_is_audited(client, app, workspace):
    from models import AuditLog

    _field_user(app, workspace["tenant_id"], "field2@test.dev")
    response = client.post(
        "/agent",
        data={"email": "field2@test.dev", "password": "Passw0rd!"},
        follow_redirects=False,
    )
    assert response.status_code in (302, 303)

    with app.app_context():
        row = AuditLog.query.filter_by(action="login").order_by(AuditLog.id.desc()).first()
        assert row is not None
        assert (row.meta or {}).get("via") == "agent_portal"


def test_agent_lands_on_the_desk_and_sees_their_own_queue(client, app, workspace):
    _field_user(app, workspace["tenant_id"], "field3@test.dev")
    client.post("/agent", data={"email": "field3@test.dev", "password": "Passw0rd!"})

    page = client.get("/app/").get_data(as_text=True)
    assert "شغلي اليوم" in page


# --------------------------------------------------------------------------- #
# The queue filter lives in the query
# --------------------------------------------------------------------------- #
def test_queue_keeps_only_mine_and_unassigned(app, workspace):
    agent_id = _field_user(app, workspace["tenant_id"], "q1@test.dev")
    mine = _conversation(app, workspace["tenant_id"], assigned_to=agent_id, score=90)
    unassigned = _conversation(app, workspace["tenant_id"], score=80)
    foreign = _conversation(app, workspace["tenant_id"], assigned_to=999, score=70)

    with app.app_context():
        rows = conversation_service.queue(
            workspace["tenant_id"], mine=agent_id, include_unassigned=True
        )
        ids = {row.id for row in rows}
        assert mine in ids
        assert unassigned in ids
        assert foreign not in ids
        # still ordered by risk
        assert [row.score for row in rows] == sorted(
            (row.score for row in rows), reverse=True
        )


def test_queue_without_unassigned_is_only_mine(app, workspace):
    agent_id = _field_user(app, workspace["tenant_id"], "q2@test.dev")
    mine = _conversation(app, workspace["tenant_id"], assigned_to=agent_id)
    _conversation(app, workspace["tenant_id"], score=80)

    with app.app_context():
        rows = conversation_service.queue(workspace["tenant_id"], mine=agent_id)
        assert {row.id for row in rows} == {mine}


def test_manager_queue_is_unfiltered(app, workspace):
    first = _conversation(app, workspace["tenant_id"], assigned_to=999, score=60)
    second = _conversation(app, workspace["tenant_id"], score=50)

    with app.app_context():
        ids = {row.id for row in conversation_service.queue(workspace["tenant_id"])}
        assert first in ids and second in ids


# --------------------------------------------------------------------------- #
# The manager login sends each role somewhere sensible
# --------------------------------------------------------------------------- #
def test_manager_login_still_lands_on_the_platform(client, workspace):
    response = client.post(
        "/login",
        data={"email": "owner@test.dev", "password": "Passw0rd!"},
        follow_redirects=False,
    )
    assert response.status_code in (302, 303)
    assert "/app/" in response.headers["Location"]


def test_plain_agent_login_goes_to_the_desk(client, app, workspace):
    _field_user(app, workspace["tenant_id"], "field4@test.dev")
    response = client.post(
        "/login",
        data={"email": "field4@test.dev", "password": "Passw0rd!"},
        follow_redirects=False,
    )
    assert response.status_code in (302, 303)
    assert "/app/" in response.headers["Location"]


def test_supervisor_login_goes_to_escalations(client, app, workspace):
    _field_user(app, workspace["tenant_id"], "sup@test.dev", role="supervisor")
    response = client.post(
        "/login",
        data={"email": "sup@test.dev", "password": "Passw0rd!"},
        follow_redirects=False,
    )
    assert response.status_code in (302, 303)
    assert "/supervisor" in response.headers["Location"]
