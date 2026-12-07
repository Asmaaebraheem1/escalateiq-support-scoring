"""Is the widget corruption in the browser, or on the server?

Sends a plain UTF-8 JSON request straight to the running server, then reads the
row back. If the stored text is correct here but broken from the browser, the
bug is in the page/JS; if it is broken here too, the bug is server-side.

Run from backend/:  python ..\\scripts\\diag_encoding.py
"""

import io
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

import requests

import bootstrap

bootstrap.ensure_ai_importable()

from app import create_app
from config import Settings
from models import Channel, Conversation, Message

BASE = "http://127.0.0.1:5055"
SENT = "هشتكي على جهاز حماية المستهلك وهالغي الاشتراك"

app = create_app(Settings)

with app.app_context():
    channel = Channel.query.filter_by(enabled=True).first()
    key = channel.public_key

print("channel        :", key)
print("text sent      :", SENT)

session = requests.post(f"{BASE}/w/{key}/session", json={"visitor": "enc-check"})
print("session status :", session.status_code)
token = session.json()["data"]["token"]

# send exactly what a browser sends: UTF-8 bytes, application/json
response = requests.post(
    f"{BASE}/w/{key}/messages",
    data=json.dumps({"token": token, "text": SENT}).encode("utf-8"),
    headers={"Content-Type": "application/json"},
)
print("message status :", response.status_code)

with app.app_context():
    row = (
        Message.query.filter_by(sender="visitor")
        .order_by(Message.id.desc())
        .first()
    )
    print("text stored    :", row.body[:60])
    print("matches        :", row.body == SENT)
    convo = Conversation.query.get(row.conversation_id)
    print("convo score    :", convo.score)

print()
print("=" * 60)
print("If 'matches' is True above, the server is fine and the bug is")
print("in the page or the way the browser sends the request.")
print("=" * 60)

# what does the page itself advertise?
page = requests.get(f"{BASE}/w/{key}")
print("page content-type:", page.headers.get("Content-Type"))
