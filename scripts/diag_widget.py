"""Why did the widget conversations score 0?

Read-only: prints the newest conversations with their messages and analyses.
Run from backend/:  python ..\\scripts\\diag_widget.py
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
from models import Analysis, Conversation, Message

app = create_app(Settings)

with app.app_context():
    rows = Conversation.query.order_by(Conversation.id.desc()).limit(5).all()
    for convo in rows:
        msgs = (
            Message.query.filter_by(conversation_id=convo.id)
            .order_by(Message.id)
            .all()
        )
        analyses = Analysis.query.filter_by(conversation_id=convo.id).all()
        print(
            f"convo {convo.id}  score={convo.score}  level={convo.level}  "
            f"ref={convo.visitor_ref!r}  msgs={len(msgs)}  analyses={len(analyses)}"
        )
        for msg in msgs:
            print(f"    [{msg.sender:7}] {msg.body[:70]}")
        for an in analyses:
            print(
                f"    analysis: score={an.score} rules={an.rules_points} "
                f"model={an.model_points} used={an.used_model} "
                f"reasons={[r.get('label') for r in (an.reasons or [])]}"
            )
        print()
