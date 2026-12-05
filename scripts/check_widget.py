"""Check the two new pages and the widget end to end.

Run from backend/:  python ..\\scripts\\check_widget.py
"""

import io
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

import bootstrap

bootstrap.ensure_ai_importable()

from app import create_app
from config import Settings
from models import Analysis, Channel, Conversation


class LocalSettings(Settings):
    CSRF_ENABLED = False


app = create_app(LocalSettings)
client = app.test_client()

print("=" * 70)
print("NEW PAGES")
print("=" * 70)
for path in ["/map", "/tour", "/widget-demo", "/demo-site"]:
    response = client.get(path)
    body = response.get_data(as_text=True)
    print(f"{response.status_code}  {path:<16} {len(body):>6} bytes")

print()
print("=" * 70)
print("WIDGET: does /demo-site hand over a real key?")
print("=" * 70)
with app.app_context():
    from models import Membership, User

    demo = User.query.filter_by(email="demo@escalateiq.dev").first()
    demo_tenant = (
        Membership.query.filter_by(user_id=demo.id, status="active").first().tenant_id
        if demo
        else None
    )
    channel = (
        Channel.query.filter_by(enabled=True, tenant_id=demo_tenant).first()
        if demo_tenant
        else None
    )
    real_key = channel.public_key if channel else None
print("demo workspace  :", demo_tenant)
print("channel in db   :", real_key)

html = client.get("/demo-site").get_data(as_text=True)
print("embed.js link :", "embed.js" in html)
print("real key used :", bool(real_key) and real_key in html)

print()
print("=" * 70)
print("VISITOR SCREEN: any AI visible to the customer?")
print("=" * 70)
if real_key:
    chat = client.get(f"/w/{real_key}").get_data(as_text=True)
    banned = [
        "درجة",
        "تحليل",
        "ذكاء",
        "مخاطر",
        "نموذج",
        "احتمال",
        "الذكاء الاصطناعي",
        "risk",
        ">score<",
    ]
    hits = [word for word in banned if word in chat]
    print("forbidden words :", hits or "none  OK")
    print("has input box   :", 'id="composer"' in chat)
    print("has message log :", 'id="log"' in chat)
else:
    print("no channel, skipped")

print()
print("=" * 70)
print("ROUND TRIP: visitor message -> agent dashboard")
print("=" * 70)
if real_key:
    token = client.post(f"/w/{real_key}/session", json={"visitor": "check"}).get_json()[
        "data"
    ]["token"]
    sent = client.post(
        f"/w/{real_key}/messages",
        json={"token": token, "text": "هالغي الاشتراك ومحتاج حد يرد عليا"},
    )
    print("POST message    :", sent.status_code)

    with app.app_context():
        convo = Conversation.query.order_by(Conversation.id.desc()).first()
        convo_id = convo.id
        analysis = (
            Analysis.query.filter_by(conversation_id=convo.id)
            .order_by(Analysis.id.desc())
            .first()
        )
        print(f"conversation    : #{convo.id} score={convo.score} level={convo.level}")
        labels = []
        if analysis:
            labels = [reason["label"] for reason in analysis.reasons]
            print(f"reasons         : {labels}")
            print(f"replies         : {len(analysis.suggestions)} drafts")
        else:
            print("analysis        : not created")

    client.post(
        "/login", data={"email": "demo@escalateiq.dev", "password": "Demo12345"}
    )
    page = client.get(f"/app/conversation/{convo_id}")
    agent_html = page.get_data(as_text=True)
    print("agent page      :", page.status_code)
    print("shows the why   :", "ليه الدرجة" in agent_html)
    print("shows reasons   :", any(label in agent_html for label in labels))
