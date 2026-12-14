"""Scoring core: text prep, redaction, lexicon, tenant rules, levels."""

from __future__ import annotations

import pytest

from scoring import engine, pii
from scoring.lexicon import BASE_SIGNALS, INTENT_POINTS
from scoring.text import clean, has_any, normalize


# --------------------------------------------------------------------------- #
# Text preparation
# --------------------------------------------------------------------------- #
def test_arabic_variants_collapse():
    assert normalize("أحمد إبراهيم آدم") == "احمد ابراهيم ادم"
    assert normalize("شكوَةٌ") == "شكوه"
    assert normalize("مصطفى") == "مصطفي"


def test_digits_and_diacritics_are_removed():
    assert normalize("٠١٢٣٤٥٦٧٨٩") == "0123456789"
    assert "َ" not in normalize("كَلام")


def test_repeated_letters_and_latin_case():
    assert clean("زززززفت") == "زفت"
    assert clean("CANCEL   NOW") == "cancel now"


def test_keyword_match_survives_spelling():
    assert has_any(clean("هالغي الخدمة"), ["الغي"]) is True
    assert has_any(clean("عايز أعرف مواعيد الفرع"), ["الغي"]) is False


# --------------------------------------------------------------------------- #
# PII
# --------------------------------------------------------------------------- #
def test_redacts_card_phone_and_email():
    text = "كارت 4532 0151 1283 0366 وموبايلي 01012345678 وإيميلي a.b@test.com"
    redacted, counts = pii.redact(text)
    assert "[CARD]" in redacted and "[PHONE]" in redacted and "[EMAIL]" in redacted
    assert counts["card"] == 1 and counts["phone"] == 1 and counts["email"] == 1


def test_redaction_covers_national_id_and_iban():
    redacted, counts = pii.redact("رقمي القومي 28901011234567 وحسابي EG380019000500000000263180002")
    assert "[ID]" in redacted and "[IBAN]" in redacted
    assert counts == {"iban": 1, "national_id": 1}


def test_plain_sentence_carries_no_pii():
    assert pii.carries_no_pii("الخدمة اتأخرت")


# --------------------------------------------------------------------------- #
# Lexicon scoring
# --------------------------------------------------------------------------- #
def test_cancellation_and_public_threat_stack():
    sheet = engine.score(clean("هشتكي على جهاز حماية المستهلك وهلغي الخط"), {"intent": "cancel"})
    labels = {hit.title_en for hit in sheet.hits}
    assert "Cancellation intent" in labels
    assert "External escalation threat" in labels
    assert sheet.total >= 60


def test_score_is_capped_at_100():
    text = (
        "هشتكي محامي جهاز حماية المستهلك فضح بوست "
        "الغي فسخ العقد احتيال نصب خصم غلط استرداد"
    )
    sheet = engine.score(clean(text), {"intent": "cancel"})
    # 70 threat + 40 fraud + 10 refund + 60 cancellation would be 180, and the
    # intent must not be added twice once the cancellation signal fired
    assert sheet.total == 100
    assert sheet.total <= 100


def test_weights_match_the_fitted_table():
    """The shipped weights must be the ones scripts/fit_weights.py produced.

    This is the regression guard for the professor's question «where do the
    weights come from»: if somebody hand-edits a number, the test fails and the
    fitted table has to be regenerated.
    """
    import json
    from pathlib import Path

    path = Path(__file__).resolve().parents[2] / "data" / "fitted_weights.json"
    if not path.exists():
        pytest.skip("fitted_weights.json not generated")

    fitted = json.loads(path.read_text(encoding="utf-8"))["points"]
    shipped = {signal.key: signal.points for signal in BASE_SIGNALS}
    for key, expected in fitted.items():
        if key == "intent_complaint":
            assert INTENT_POINTS["complaint"] == expected, key
        else:
            assert shipped[key] == expected, f"{key}: shipped {shipped[key]} != fitted {expected}"


def test_fitted_thresholds_are_the_documented_ones():
    import json
    from pathlib import Path

    path = Path(__file__).resolve().parents[2] / "data" / "fitted_weights.json"
    if not path.exists():
        pytest.skip("fitted_weights.json not generated")
    thresholds = json.loads(path.read_text(encoding="utf-8"))["thresholds"]
    assert engine.level_for(thresholds["watch"], 70, thresholds["watch"]) == 2
    assert engine.level_for(thresholds["escalate"], thresholds["escalate"], thresholds["watch"]) == 3


def test_repeated_complaint_gets_a_boost():
    first = engine.score("تاني نفس المشكلة", {"complaint_count": 0})
    again = engine.score("تاني نفس المشكلة", {"complaint_count": 1})
    assert again.total == first.total + 5


# --------------------------------------------------------------------------- #
# Tenant rules
# --------------------------------------------------------------------------- #
class FakeRule:
    def __init__(self, join_mode="and", enabled=True):
        self.id = 9
        self.enabled = enabled
        self.title_ar = "قاعدة"
        self.title_en = "Rule"
        self.join_mode = join_mode
        self.conditions = [
            {"type": "keywords_any", "value": ["مرحبا"]},
            {"type": "intent_in", "value": ["complaint"]},
        ]
        self.actions = [{"type": "points", "value": 12}]


def test_rule_needs_every_condition_when_joining_with_and():
    rule = FakeRule("and")
    assert engine.score_tenant_rules([rule], "مرحبا", {"intent": "inquiry"}) == []
    hits = engine.score_tenant_rules([rule], "مرحبا", {"intent": "complaint"})
    assert hits and hits[0].points == 12


def test_rule_needs_one_condition_when_joining_with_or():
    hits = engine.score_tenant_rules([FakeRule("or")], "مرحبا", {"intent": "inquiry"})
    assert len(hits) == 1


def test_disabled_rule_is_ignored():
    assert engine.score_tenant_rules([FakeRule(enabled=False)], "مرحبا", {}) == []


def test_fraud_pseudo_intent_matches_the_lexicon():
    rule = FakeRule()
    rule.conditions = [{"type": "intent_in", "value": ["fraud"]}]
    hits = engine.score_tenant_rules([rule], "الكارت اتسحب ومش انا اللي عملت العملية", {})
    assert hits and hits[0].points == 12


# --------------------------------------------------------------------------- #
# Levels
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "score,expected",
    # warning=40 is honoured as given: the risk band starts at 40, not at 50
    [(0, 0), (19, 0), (20, 1), (39, 1), (40, 2), (49, 2), (50, 2), (69, 2),
     (70, 3), (100, 3)],
)
def test_level_boundaries(score, expected):
    assert engine.level_for(score, threshold=70, warning=40) == expected


def test_clamp_guards_bad_input():
    assert engine.clamp(-5) == 0
    assert engine.clamp(180) == 100
    assert engine.clamp("abc") == 0
