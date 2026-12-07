"""The embeddable chat widget.

The visitor never logs in. A signed short-lived token identifies the
conversation, and the channel's public key decides which workspace receives it.
Rate limiting lives here because this is the only unauthenticated write path.

Analysis is handed to the analyzer: inline in tests, on a worker thread in
production, so a slow model provider never makes the visitor wait.
"""

from __future__ import annotations

import json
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

from models import Channel, Conversation, Message
from services import audit_service, conversation_service
from web.security import HttpError, decode_visitor, rate_limited, visitor_token

bp = Blueprint("widget", __name__)


def _json_payload() -> dict:
    """Read the request body as UTF-8, whatever the browser claims.

    ``request.get_json()`` trusts the charset in the Content-Type header, and
    some browsers send none or a legacy one for XHR/fetch. Arabic then arrives
    as mojibake, the lexicons match nothing, and every conversation scores 0.
    The widget is the one place this can happen, so it decodes the bytes here.
    """
    raw = request.get_data(cache=True) or b""
    if not raw:
        return {}
    try:
        decoded = raw.decode("utf-8")
    except UnicodeDecodeError:
        # Last resort: the browser really did transcode it. cp1252 is what
        # Chrome/Edge fall back to, so decode that and repair the double-encode.
        decoded = raw.decode("cp1252", errors="replace")
        try:
            decoded = decoded.encode("cp1252").decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            pass
    try:
        payload = json.loads(decoded)
    except json.JSONDecodeError:
        return {}
    return payload if isinstance(payload, dict) else {}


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


def _analyzer():
    """``None`` means «score inline»; the service handles both cases."""
    return current_app.extensions.get("analyzer")


@bp.get("/embed.js")
def embed_script():
    """The loader a customer site drops in with a single script tag.

    ``send_from_directory`` hands back a passthrough response; calling
    ``.get_data()`` on it raises, so the file is returned as-is and the cache
    header is set on the response instead.
    """
    response = send_from_directory(
        current_app.static_folder, "embed.js", mimetype="application/javascript"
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
    if rate_limited(
        f"ws:{key}:{ip}",
        limit=current_app.config.get("WIDGET_SESSION_LIMIT", 10),
        window=60,
    ):
        raise HttpError("محاولات كثيرة، استنى دقيقة", 429, "rate_limited")

    payload = _json_payload()
    conversation = conversation_service.open_conversation(
        channel=channel,
        visitor_ref=str(payload.get("visitor") or "anon")[:64],
        visitor_name=(payload.get("name") or None),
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
    if rate_limited(
        f"wm:{key}:{ip}",
        limit=current_app.config.get("WIDGET_RATE_LIMIT", 30),
        window=60,
    ):
        raise HttpError("محاولات كثيرة، استنى دقيقة", 429, "rate_limited")

    payload = _json_payload()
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
        conversation,
        body,
        worker=_worker(),
        analyzer=_analyzer(),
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
