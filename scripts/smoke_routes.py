"""Render every GET page once so a broken template fails here, not in a demo.

Run from ``backend/``:  python ..\\scripts\\smoke_routes.py
"""

import io
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

import bootstrap

bootstrap.ensure_ai_importable()

from app import create_app
from config import TestSettings
from models import Channel, Conversation, db  # noqa: F401
from services import auth_service, billing_service, conversation_service, seed_service

app = create_app(TestSettings)

with app.app_context():
    db.create_all()
    billing_service.ensure_plans()

client = app.test_client()

with app.app_context():
    user, tenant, _ = auth_service.register_user(
        "smoke@test.dev", "Passw0rd!", "سموك", "Smoke Co", "telecom"
    )
    channel = Channel.query.filter_by(tenant_id=tenant.id).first()
    convo = conversation_service.open_conversation(channel=channel, visitor_ref="s-1")
    conversation_service.add_visitor_message(
        convo, "أنا زهقت، خصمتوا مني مرتين وهشتكي على جهاز حماية المستهلك"
    )
    convo_id = convo.id
    tenant_id = tenant.id

client.post("/login", data={"email": "smoke@test.dev", "password": "Passw0rd!"})

pages = [
    "/",
    "/pricing",
    "/journey",
    "/how-ai-works",
    "/simulator",
    "/widget-demo",
    "/demo-site",
    "/app/",
    "/app/?status=escalated",
    f"/app/conversation/{convo_id}",
    "/app/supervisor",
    "/app/history",
    "/app/rules",
    "/app/simulator",
    "/app/analytics",
    "/app/settings",
    "/app/settings/team",
    "/app/settings/channels",
    "/app/billing",
    "/app/support",
    "/app/ai-lab",
    "/app/analytics/export.csv",
    f"/app/conversation/{convo_id}/history.json",
]

failures = 0
for path in pages:
    response = client.get(path)
    flag = "ok " if response.status_code == 200 else "FAIL"
    print(f"{flag} {response.status_code} {path}")
    if response.status_code != 200:
        failures += 1
        body = response.get_data(as_text=True)
        for line in body.splitlines():
            if "property" in line or "Undefined" in line or "Error" in line:
                print("     ", line.strip()[:160])

posts = [
    ("/app/rules/replay", {}),
    ("/app/ai-lab", {"text": "هالغي الاشتراك دلوقتي"}),
]
for path, data in posts:
    response = client.post(path, data=data)
    print(("ok " if response.status_code == 200 else "FAIL"), response.status_code, "POST", path)
    failures += 0 if response.status_code == 200 else 1

# platform area
with app.app_context():
    from models import User

    admin = User.query.filter_by(email="smoke@test.dev").first()
    admin.is_platform_admin = True
    db.session.commit()

for path in ["/admin/", "/admin/tenants", "/admin/leads", "/admin/revenue", "/admin/plans", "/admin/support", "/admin/model-ops"]:
    response = client.get(path)
    print(("ok " if response.status_code == 200 else "FAIL"), response.status_code, path)
    if response.status_code != 200:
        failures += 1

print("\nfailures:", failures)
