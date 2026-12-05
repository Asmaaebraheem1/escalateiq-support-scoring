"""Every table in one place.

Tenancy rule: any row that belongs to a customer workspace carries
``tenant_id``. Platform rows (users, plans, leads, prompt versions) do not.
Reads always go through a helper that filters by tenant, so a cross-tenant
leak needs a deliberate mistake rather than a forgotten ``where``.
"""

from __future__ import annotations

from datetime import datetime, timezone

from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)

db = SQLAlchemy()


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Timestamped:
    created_at = db.Column(DateTime, default=utcnow, nullable=False)
    updated_at = db.Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


# --------------------------------------------------------------------------- #
# People and workspaces
# --------------------------------------------------------------------------- #
class User(Timestamped, db.Model):
    __tablename__ = "users"

    id = db.Column(Integer, primary_key=True)
    email = db.Column(String(190), unique=True, nullable=False, index=True)
    password_hash = db.Column(String(255), nullable=False)
    name = db.Column(String(120), nullable=False)
    locale = db.Column(String(5), default="ar", nullable=False)
    is_platform_admin = db.Column(Boolean, default=False, nullable=False)
    last_login_at = db.Column(DateTime, nullable=True)


class Tenant(Timestamped, db.Model):
    __tablename__ = "tenants"

    id = db.Column(Integer, primary_key=True)
    slug = db.Column(String(60), unique=True, nullable=False, index=True)
    name_ar = db.Column(String(160), nullable=False)
    name_en = db.Column(String(160), nullable=False)
    sector = db.Column(String(40), default="telecom", nullable=False)
    status = db.Column(String(20), default="trial", nullable=False)  # trial|active|paused|canceled
    plan_id = db.Column(Integer, ForeignKey("plans.id"), nullable=True)


class Membership(Timestamped, db.Model):
    __tablename__ = "memberships"
    __table_args__ = (UniqueConstraint("tenant_id", "user_id", name="uq_membership"),)

    id = db.Column(Integer, primary_key=True)
    tenant_id = db.Column(Integer, ForeignKey("tenants.id"), nullable=False, index=True)
    user_id = db.Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    role = db.Column(String(20), default="agent", nullable=False)  # admin|supervisor|agent
    status = db.Column(String(20), default="active", nullable=False)


class Invite(Timestamped, db.Model):
    __tablename__ = "invites"

    id = db.Column(Integer, primary_key=True)
    tenant_id = db.Column(Integer, ForeignKey("tenants.id"), nullable=False, index=True)
    email = db.Column(String(190), nullable=False, index=True)
    role = db.Column(String(20), default="agent", nullable=False)
    token = db.Column(String(64), unique=True, nullable=False, index=True)
    expires_at = db.Column(DateTime, nullable=False)
    accepted_at = db.Column(DateTime, nullable=True)


class PasswordReset(db.Model):
    """One live reset token per user; issuing a new one kills the previous.

    Only the token is stored, never a password. ``used_at`` makes the row
    single-use so a leaked link cannot be replayed.
    """

    __tablename__ = "password_resets"

    id = db.Column(Integer, primary_key=True)
    user_id = db.Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    token = db.Column(String(64), unique=True, nullable=False, index=True)
    expires_at = db.Column(DateTime, nullable=False)
    used_at = db.Column(DateTime, nullable=True)
    created_at = db.Column(DateTime, default=utcnow, nullable=False)


class AuditLog(db.Model):
    __tablename__ = "audit_log"

    id = db.Column(Integer, primary_key=True)
    tenant_id = db.Column(Integer, ForeignKey("tenants.id"), nullable=True, index=True)
    user_id = db.Column(Integer, ForeignKey("users.id"), nullable=True)
    action = db.Column(String(80), nullable=False)
    meta = db.Column(db.JSON, default=dict)
    created_at = db.Column(DateTime, default=utcnow, nullable=False)


# --------------------------------------------------------------------------- #
# Workspace configuration
# --------------------------------------------------------------------------- #
class TenantSettings(Timestamped, db.Model):
    __tablename__ = "tenant_settings"

    tenant_id = db.Column(Integer, ForeignKey("tenants.id"), primary_key=True)
    locale = db.Column(String(5), default="ar", nullable=False)
    timezone = db.Column(String(40), default="Africa/Cairo", nullable=False)
    escalate_at = db.Column(Integer, default=70, nullable=False)
    warn_at = db.Column(Integer, default=40, nullable=False)
    redact_pii = db.Column(Boolean, default=True, nullable=False)
    retention_days = db.Column(Integer, default=90, nullable=False)
    model_weight = db.Column(Integer, default=60, nullable=False)
    auto_escalate = db.Column(Boolean, default=True, nullable=False)
    auto_summary = db.Column(Boolean, default=True, nullable=False)
    notify_email = db.Column(String(190), nullable=True)


class Channel(Timestamped, db.Model):
    __tablename__ = "channels"

    id = db.Column(Integer, primary_key=True)
    tenant_id = db.Column(Integer, ForeignKey("tenants.id"), nullable=False, index=True)
    kind = db.Column(String(20), default="widget", nullable=False)
    name = db.Column(String(80), nullable=False)
    public_key = db.Column(String(48), unique=True, nullable=False, index=True)
    secret = db.Column(String(64), nullable=False)
    allowed_domains = db.Column(String(500), default="*", nullable=False)
    brand_color = db.Column(String(9), default="#0E6F7A", nullable=False)
    enabled = db.Column(Boolean, default=True, nullable=False)


# --------------------------------------------------------------------------- #
# Conversations
# --------------------------------------------------------------------------- #
class Conversation(Timestamped, db.Model):
    __tablename__ = "conversations"

    id = db.Column(Integer, primary_key=True)
    tenant_id = db.Column(Integer, ForeignKey("tenants.id"), nullable=False, index=True)
    channel_id = db.Column(Integer, ForeignKey("channels.id"), nullable=False)
    visitor_ref = db.Column(String(64), nullable=False, index=True)
    visitor_name = db.Column(String(120), nullable=True)
    subject = db.Column(String(160), nullable=True)
    status = db.Column(String(20), default="open", nullable=False)  # open|escalated|resolved
    level = db.Column(Integer, default=0, nullable=False)
    score = db.Column(Integer, default=0, nullable=False)
    assigned_to = db.Column(Integer, ForeignKey("users.id"), nullable=True)
    complaint_count = db.Column(Integer, default=0, nullable=False)
    last_visitor_at = db.Column(DateTime, nullable=True)


class Message(db.Model):
    __tablename__ = "messages"

    id = db.Column(Integer, primary_key=True)
    tenant_id = db.Column(Integer, ForeignKey("tenants.id"), nullable=False, index=True)
    conversation_id = db.Column(
        Integer, ForeignKey("conversations.id"), nullable=False, index=True
    )
    sender = db.Column(String(10), default="visitor", nullable=False)
    body = db.Column(Text, nullable=False)  # exactly what the customer typed
    body_clean = db.Column(Text, nullable=False)
    body_redacted = db.Column(Text, nullable=False)
    meta = db.Column(db.JSON, default=dict)  # {"pii": {...}, "ai_error": "..."}
    created_at = db.Column(DateTime, default=utcnow, nullable=False, index=True)


class Analysis(db.Model):
    __tablename__ = "analyses"

    id = db.Column(Integer, primary_key=True)
    tenant_id = db.Column(Integer, ForeignKey("tenants.id"), nullable=False, index=True)
    conversation_id = db.Column(
        Integer, ForeignKey("conversations.id"), nullable=False, index=True
    )
    message_id = db.Column(Integer, ForeignKey("messages.id"), nullable=True)
    emotions = db.Column(db.JSON, default=dict)
    intent = db.Column(String(24), default="inquiry", nullable=False)
    urgency = db.Column(Float, default=0.0, nullable=False)
    trend = db.Column(String(12), default="flat", nullable=False)
    reasons = db.Column(db.JSON, default=list)
    suggestions = db.Column(db.JSON, default=list)
    model_points = db.Column(Integer, default=0, nullable=False)
    rules_points = db.Column(Integer, default=0, nullable=False)
    score = db.Column(Integer, default=0, nullable=False)
    level = db.Column(Integer, default=0, nullable=False)
    model = db.Column(String(80), nullable=True)
    prompt_version = db.Column(String(24), nullable=True)
    latency_ms = db.Column(Integer, default=0, nullable=False)
    used_model = db.Column(Boolean, default=False, nullable=False)
    created_at = db.Column(DateTime, default=utcnow, nullable=False, index=True)


class Summary(db.Model):
    __tablename__ = "summaries"

    id = db.Column(Integer, primary_key=True)
    tenant_id = db.Column(Integer, ForeignKey("tenants.id"), nullable=False, index=True)
    conversation_id = db.Column(
        Integer, ForeignKey("conversations.id"), nullable=False, index=True
    )
    body = db.Column(Text, nullable=False)
    prompt_version = db.Column(String(24), nullable=True)
    created_at = db.Column(DateTime, default=utcnow, nullable=False)


class Feedback(db.Model):
    __tablename__ = "feedback"

    id = db.Column(Integer, primary_key=True)
    tenant_id = db.Column(Integer, ForeignKey("tenants.id"), nullable=False, index=True)
    conversation_id = db.Column(
        Integer, ForeignKey("conversations.id"), nullable=False, index=True
    )
    agent_id = db.Column(Integer, ForeignKey("users.id"), nullable=True)
    verdict = db.Column(String(10), nullable=False)  # ok|wrong
    review_status = db.Column(String(12), nullable=True)  # accepted|rejected
    note = db.Column(String(400), nullable=True)
    created_at = db.Column(DateTime, default=utcnow, nullable=False)


# --------------------------------------------------------------------------- #
# Tenant rules
# --------------------------------------------------------------------------- #
class Rule(Timestamped, db.Model):
    __tablename__ = "rules"

    id = db.Column(Integer, primary_key=True)
    tenant_id = db.Column(Integer, ForeignKey("tenants.id"), nullable=False, index=True)
    title_ar = db.Column(String(160), nullable=False)
    title_en = db.Column(String(160), nullable=False)
    join_mode = db.Column(String(3), default="and", nullable=False)  # and|or
    enabled = db.Column(Boolean, default=True, nullable=False)
    conditions = db.Column(db.JSON, default=list)
    actions = db.Column(db.JSON, default=list)
    version = db.Column(Integer, default=1, nullable=False)


class RuleHit(db.Model):
    __tablename__ = "rule_hits"

    id = db.Column(Integer, primary_key=True)
    tenant_id = db.Column(Integer, ForeignKey("tenants.id"), nullable=False, index=True)
    rule_id = db.Column(Integer, ForeignKey("rules.id"), nullable=False)
    conversation_id = db.Column(Integer, ForeignKey("conversations.id"), nullable=True)
    analysis_id = db.Column(Integer, ForeignKey("analyses.id"), nullable=True)
    points = db.Column(Integer, default=0, nullable=False)
    created_at = db.Column(DateTime, default=utcnow, nullable=False)


# --------------------------------------------------------------------------- #
# Model bookkeeping — never stores message text
# --------------------------------------------------------------------------- #
class PromptVersion(Timestamped, db.Model):
    __tablename__ = "prompt_versions"
    __table_args__ = (UniqueConstraint("kind", "version", name="uq_prompt_version"),)

    id = db.Column(Integer, primary_key=True)
    kind = db.Column(String(24), nullable=False)
    version = db.Column(String(16), nullable=False)
    body = db.Column(Text, nullable=False)
    active = db.Column(Boolean, default=True, nullable=False)


class ModelAnswerCache(db.Model):
    """Cache of validated answers, keyed by prompt version + text hash."""

    __tablename__ = "model_answer_cache"

    id = db.Column(Integer, primary_key=True)
    key = db.Column(String(64), unique=True, nullable=False, index=True)
    kind = db.Column(String(24), nullable=False)
    payload = db.Column(db.JSON, nullable=False)
    created_at = db.Column(DateTime, default=utcnow, nullable=False)


class ModelCall(db.Model):
    __tablename__ = "model_calls"

    id = db.Column(Integer, primary_key=True)
    tenant_id = db.Column(Integer, ForeignKey("tenants.id"), nullable=True, index=True)
    kind = db.Column(String(24), nullable=False)
    model = db.Column(String(80), nullable=True)
    prompt_version = db.Column(String(16), nullable=True)
    latency_ms = db.Column(Integer, default=0, nullable=False)
    tokens_in = db.Column(Integer, default=0, nullable=False)
    tokens_out = db.Column(Integer, default=0, nullable=False)
    ok = db.Column(Boolean, default=True, nullable=False)
    error = db.Column(String(200), nullable=True)
    created_at = db.Column(DateTime, default=utcnow, nullable=False, index=True)


# --------------------------------------------------------------------------- #
# Commercial side of the SaaS
# --------------------------------------------------------------------------- #
class Plan(Timestamped, db.Model):
    __tablename__ = "plans"

    id = db.Column(Integer, primary_key=True)
    slug = db.Column(String(40), unique=True, nullable=False)
    name_ar = db.Column(String(80), nullable=False)
    name_en = db.Column(String(80), nullable=False)
    tagline_ar = db.Column(String(160), default="")
    price_monthly = db.Column(Integer, default=0, nullable=False)
    seat_limit = db.Column(Integer, default=3, nullable=False)
    conv_limit = db.Column(Integer, default=1000, nullable=False)
    features = db.Column(db.JSON, default=list)
    trial_days = db.Column(Integer, default=14, nullable=False)
    active = db.Column(Boolean, default=True, nullable=False)


class Subscription(Timestamped, db.Model):
    __tablename__ = "subscriptions"

    id = db.Column(Integer, primary_key=True)
    tenant_id = db.Column(Integer, ForeignKey("tenants.id"), nullable=False, index=True)
    plan_id = db.Column(Integer, ForeignKey("plans.id"), nullable=False)
    status = db.Column(String(20), default="trial", nullable=False)
    cycle = db.Column(String(10), default="monthly", nullable=False)
    seats = db.Column(Integer, default=1, nullable=False)
    price = db.Column(Integer, default=0, nullable=False)
    trial_ends_at = db.Column(DateTime, nullable=True)
    period_start = db.Column(DateTime, default=utcnow, nullable=False)
    period_end = db.Column(DateTime, nullable=True)


class Invoice(db.Model):
    __tablename__ = "invoices"

    id = db.Column(Integer, primary_key=True)
    tenant_id = db.Column(Integer, ForeignKey("tenants.id"), nullable=False, index=True)
    number = db.Column(String(32), unique=True, nullable=False)
    amount = db.Column(Integer, default=0, nullable=False)
    status = db.Column(String(12), default="due", nullable=False)  # paid|due|overdue
    issued_at = db.Column(DateTime, default=utcnow, nullable=False)
    due_at = db.Column(DateTime, nullable=True)


class UsageCounter(db.Model):
    __tablename__ = "usage_counters"
    __table_args__ = (UniqueConstraint("tenant_id", "month", name="uq_usage_month"),)

    id = db.Column(Integer, primary_key=True)
    tenant_id = db.Column(Integer, ForeignKey("tenants.id"), nullable=False, index=True)
    month = db.Column(String(7), nullable=False)  # YYYY-MM
    conversations = db.Column(Integer, default=0, nullable=False)
    messages = db.Column(Integer, default=0, nullable=False)
    model_calls = db.Column(Integer, default=0, nullable=False)


class Lead(db.Model):
    __tablename__ = "leads"

    id = db.Column(Integer, primary_key=True)
    company = db.Column(String(160), nullable=False)
    contact = db.Column(String(120), nullable=False)
    email = db.Column(String(190), nullable=True)
    sector = db.Column(String(40), default="telecom", nullable=False)
    agents = db.Column(Integer, default=10, nullable=False)
    source = db.Column(String(60), default="website", nullable=False)
    need = db.Column(Text, nullable=True)
    stage = db.Column(Integer, default=0, nullable=False)  # 0..4
    notes = db.Column(db.JSON, default=list)
    created_at = db.Column(DateTime, default=utcnow, nullable=False)


class SupportTicket(Timestamped, db.Model):
    __tablename__ = "support_tickets"

    id = db.Column(Integer, primary_key=True)
    tenant_id = db.Column(Integer, ForeignKey("tenants.id"), nullable=False, index=True)
    subject = db.Column(String(160), nullable=False)
    body = db.Column(Text, nullable=False)
    priority = db.Column(String(10), default="normal", nullable=False)
    status = db.Column(String(12), default="open", nullable=False)
    reply = db.Column(Text, nullable=True)
