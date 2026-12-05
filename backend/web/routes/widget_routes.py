"""The embeddable chat widget.

The visitor never logs in. A signed short-lived token identifies the
conversation, and the channel's public key decides which workspace receives it.
Rate limiting lives here because this is the only unauthenticated write path.
"""

from __future__ import annotations

import time
from collections import defaultdict, deque
from urllib.parse import urlparse

from flask import (
    Blueprint,
    Response,
    current_app,
    jsonify,
    render_template,
    request,
    send_from_directory,
)

from web.security import HttpError, decode_visitor, visitor_token
from models import Channel, Conversation, Message
from services import conversation_service

bp = Blueprint("widget", __name__)

_buckets: dict[str, deque] = defaultdict(deque)


def _rate_limited(bucket_key: str) -> bool:
    limit = current_app.config.get("WIDGET_RATE_LIMIT", 30)
    now = time.time()
    bucket = _buckets[bucket_key]
    while bucket and now - bucket[0] > 60:
        bucket.popleft()
    if len(bucket) >= limit:
        return True
    bucket.append(now)
    return False


def _channel_or_404(public_key: str) -> Channel:
    channel = Channel.query.filter_by(public_key=public_key, enabled=True).first()
    if channel is None:
        raise HttpError("القناة غير موجودة", 404, "channel_not_found")
    return channel


def _origin_allowed(channel: Channel) -> bool:
    allowed = (channel.allowed_domains or "*").strip()
    if allowed == "*" or not allowed:
        return True
    origin = request.headers.get("Origin") or request.headers.get("Referer") or ""
    host = urlparse(origin).hostname or ""
    return any(
        host == domain.strip() or host.endswith("." + domain.strip())
        for domain in allowed.split(",")
        if domain.strip()
    )


def _worker():
    return current_app.extensions.get("analysis_worker")


@bp.get("/embed.js")
def embed_script():
    response = Response(
        send_from_directory(
            current_app.static_folder, "embed.js", mimetype="application/javascript"
        ).get_data(),
        mimetype="application/javascript",
    )
    response.headers["Cache-Control"] = "public, max-age=300"
    return response


@bp.get("/w/<key>")
def frame(key: str):
    channel = _channel_or_404(key)
    return render_template("widget/chat.html", channel=channel)


@bp.post("/w/<key>/session")
def start_session(key: str):
    channel = _channel_or_404(key)
    if not _origin_allowed(channel):
        raise HttpError("النطاق غير مسموح", 403, "origin_blocked")
    ip = request.remote_addr or "anon"
    if _rate_limited(f"s:{key}:{ip}"):
        raise HttpError("محاولات كثيرة، استنى دقيقة", 429, "rate_limited")

    conversation = conversation_service.open_conversation(
        channel=channel,
        visitor_ref=(request.json or {}).get("visitor", "anon")[:64],
        visitor_name=(request.json or {}).get("name"),
    )
    return jsonify(
        {
            "ok": True,
            "data": {
                "token": visitor_token(conversation.id, channel.id),
                "conversation": conversation.id,
                "brand_color": channel.brand_color,
            },
        }
    )


@bp.post("/w/<key>/messages")
def send_message(key: str):
    channel = _channel_or_404(key)
    if not _origin_allowed(channel):
        raise HttpError("النطاق غير مسموح", 403, "origin_blocked")
    ip = request.remote_addr or "anon"
    if _rate_limited(f"m:{key}:{ip}"):
        raise HttpError("محاولات كثيرة، استنى دقيقة", 429, "rate_limited")

    payload = request.json or {}
    body = (payload.get("text") or "").strip()
    if not body:
        raise HttpError("الرسالة فاضية", 422, "empty_message")
    if len(body) > 2000:
        raise HttpError("الرسالة طويلة جداً", 422, "message_too_long")

    conversation_id, channel_id = decode_visitor(payload.get("token", ""))
    if channel_id != channel.id:
        raise HttpError("الجلسة لا تنتمي لهذه القناة", 401, "invalid_session")
    conversation = Conversation.query.get(conversation_id)
    if conversation is None or conversation.tenant_id != channel.tenant_id:
        raise HttpError("الجلسة غير صالحة", 401, "invalid_session")

    conversation_service.add_visitor_message(
        conversation, body, worker=_worker()
    )
    return jsonify({"ok": True, "data": {"stored": True}}), 201


@bp.get("/w/<key>/messages")
def poll_messages(key: str):
    channel = _channel_or_404(key)
    token = request.args.get("token", "")
    conversation_id, channel_id = decode_visitor(token)
    if channel_id != channel.id:
        raise HttpError("الجلسة غير صالحة", 401, "invalid_session")

    rows = (
        Message.query.filter_by(conversation_id=conversation_id)
        .order_by(Message.id)
        .limit(200)
        .all()
    )
    return jsonify(
        {
            "ok": True,
            "data": [
                {
                    "id": row.id,
                    "sender": row.sender,
                    "text": row.body,
                    "at": row.created_at.isoformat(),
                }
                for row in rows
            ],
        }
    )
