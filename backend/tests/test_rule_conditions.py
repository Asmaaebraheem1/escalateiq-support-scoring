"""Coverage rules for the scoring core — the part that must never regress."""

from __future__ import annotations

import pytest

from scoring import engine, pii
from scoring.text import clean


class _Rule:
    """Structural stand-in for the ORM rule; keeps scoring independent of Flask."""

    def __init__(self, conditions, actions, join_mode="and", enabled=True, rule_id=1):
        self.id = rule_id
        self.enabled = enabled
        self.title_ar = "قاعدة اختبار"
        self.title_en = "Test rule"
        self.join_mode = join_mode
        self.conditions = conditions
        self.actions = actions


@pytest.mark.parametrize(
    "condition,message,expected",
    [
        ({"type": "keywords_all", "value": ["خصم", "مرتين"]}, "خصم مرتين على الفاتورة", True),
        ({"type": "keywords_all", "value": ["خصم", "مرتين"]}, "خصم فقط", False),
        ({"type": "keywords_not", "value": ["شكرا"]}, "عندي مشكلة", True),
        ({"type": "keywords_not", "value": ["شكرا"]}, "شكرا على الخدمة", False),
        ({"type": "emotion_gte", "value": {"anger": 50}}, "غاضب جداً", True),
        ({"type": "wait_minutes_gte", "value": 10}, "أي نص", True),
        ({"type": "complaints_gte", "value": 2}, "أي نص", True),
        ({"type": "messages_gte", "value": 3}, "أي نص", True),
    ],
)
def test_every_condition_type_behaves(condition, message, expected):
    ctx = {
        "intent": "complaint",
        "emotions": {"anger": 70},
        "wait_minutes": 12,
        "complaint_count": 2,
        "message_count": 4,
    }
    hits = engine.score_tenant_rules(
        [_Rule([condition], [{"type": "points", "value": 9}])], message, ctx
    )
    assert bool(hits) is expected


def test_a_rule_that_matches_but_has_no_points_still_counts_as_ten():
    hits = engine.score_tenant_rules(
        [_Rule([{"type": "keywords_any", "value": ["مرحبا"]}], [])],
        "مرحبا",
        {"intent": "inquiry"},
    )
    assert hits[0].points == 10


def test_rules_and_lexicon_add_up_to_the_score_sheet():
    rule = _Rule([{"type": "intent_in", "value": ["cancel"]}], [{"type": "points", "value": 20}])
    sheet = engine.score(
        clean("هالغي الاشتراك"), {"intent": "cancel"}, [rule]
    )
    # cancellation signal (35) + tenant rule (20)
    assert sheet.total == 55
    assert {hit.source for hit in sheet.hits} == {"base", "tenant"}


def test_redaction_is_idempotent():
    once, _ = pii.redact("كارت 4532 0151 1283 0366")
    twice, counts = pii.redact(once)
    assert once == twice and counts == {}


def test_emoji_and_english_do_not_break_cleaning():
    assert clean("CANCEL NOW!!! 😡") .startswith("cancel now")
    assert clean("") == ""
