"""The lexicon: the part of the product that is actually domain knowledge.

Each entry encodes a decision a support supervisor already makes by hand:

    "هشتكي على جهاز حماية المستهلك"  ->  +25 (public escalation threat)
    "هالغي الاشتراك"                 ->  +35 (cancellation intent)

Points are additive and capped at 100. Every hit produces a bilingual reason
string, because a supervisor will not act on a number they cannot defend.
"""

from __future__ import annotations

from dataclasses import dataclass, field

INTENTS: dict[str, list[str]] = {
    "cancel": [
        "الغي",
        "الغاء",
        "هالغي",
        "هلغى",
        "الغى",
        "فسخ العقد",
        "مش عايز الخدمه",
        "مش عايزه الخدمه",
        "اوقف الخدمه",
        "اقفل الخط",
        "هسيبكم",
        "هروح لغيركم",
        "cancel",
        "unsubscribe",
    ],
    "refund": [
        "استرداد",
        "ارجعولي",
        "ارجعوا فلوسي",
        "رجعولي الفلوس",
        "فلوسي",
        "خصم غلط",
        "دفعت مرتين",
        "refund",
        "charged twice",
    ],
    "complaint": [
        "شكوى",
        "اشتكي",
        "هشتكي",
        "مش راضي",
        "زفت",
        "سيء",
        "وحش",
        "تعبان",
        "اتاخر",
        "مفيش رد",
        "محدش رد",
        "خدعه",
        "نصب",
        "احتيال",
        "مش محترم",
        "خدمه سيئه",
        "complaint",
    ],
    "inquiry": ["استفسار", "بسال", "عايز اعرف", "ازاي", "امتى", "فين", "كام"],
    "thanks": ["شكرا", "متشكر", "تسلم", "جزاك الله", "thanks", "thank you"],
}

# Intent itself carries risk: wanting to leave is riskier than wanting a refund.
INTENT_POINTS: dict[str, int] = {
    "cancel": 35,
    "refund": 12,
    "complaint": 20,
    "inquiry": 0,
    "thanks": 0,
}

EMOTION_WORDS: dict[str, list[str]] = {
    "anger": [
        "غاضب",
        "زفت",
        "قرف",
        "مقرف",
        "حراميه",
        "كلام فارغ",
        "بلا",
        "اسكت",
        "مش عايز اسمع",
        "هتجنن",
        "فاض بيا",
    ],
    "frustration": [
        "تعبان",
        "زهقت",
        "مليت",
        "كل مره",
        "تاني",
        "لسه",
        "مفيش فايده",
        "مش عارف",
        "محتار",
        "قلقان",
    ],
    "satisfaction": ["شكرا", "تمام", "ممتاز", "حلو", "تسلم", "ربنا يكرمك"],
}

URGENCY_WORDS: list[str] = [
    "بسرعه",
    "حالا",
    "فورا",
    "ضروري",
    "النهارده",
    "دلوقتي",
    "طوارئ",
    "urgent",
    "asap",
]


@dataclass(frozen=True)
class Signals:
    """One scored signal: what was found, what it is worth, how to explain it."""

    key: str
    title_ar: str
    title_en: str
    points: int
    keywords: tuple[str, ...]
    reason_ar: str
    reason_en: str
    boost_per_repeat: int = 0  # extra points when the customer complains again


BASE_SIGNALS: list[Signals] = [
    Signals(
        key="external_threat",
        title_ar="العميل بيهدد بالتصعيد الخارجي",
        title_en="External escalation threat",
        points=70,
        keywords=(
            "هشتكي",
            "محامي",
            "حمايه المستهلك",
            "جهاز حمايه",
            "فيسبوك",
            "بوست",
            "فضح",
            "قانون",
            "الجهات الرقابيه",
            "قضيه",
            "هرفع",
            "السوشيال",
            "ميديا",
        ),
        reason_ar="تهديد شكوى خارجية أو إجراء قانوني",
        reason_en="Threat of a public or legal complaint",
    ),
    Signals(
        key="cancellation",
        title_ar="نية إلغاء الخدمة",
        title_en="Cancellation intent",
        points=60,
        keywords=(
            "الغي",
            "الغاء",
            "فسخ العقد",
            "هسيبكم",
            "هروح لغيركم",
            "اوقف الخدمه",
            "هبص في بدائل",
            "شركه تانيه",
            "مش مكمل",
            "مش هكمل",
        ),
        reason_ar="نية إلغاء صريحة",
        reason_en="Explicit cancellation intent",
    ),
    Signals(
        key="fraud",
        title_ar="ادعاء احتيال أو خصم خاطئ",
        title_en="Fraud or wrong charge",
        points=40,
        keywords=(
            "احتيال",
            "نصب",
            "خدعه",
            "اتسرق",
            "مش انا",
            "خصم غلط",
            "دفعت مرتين",
            "اتخصم",
            "اتخصمت",
            "تعويض",
            "مش طالبه",
            "مش طالبها",
            # added from real reviews: money language
            "حرامي",
            "حراميه",
            "نصاب",
            "مش مسامح",
            "اتعلقت",
            "ضاعت",
            "خساره",
            "سرقه",
        ),
        reason_ar="ادعاء احتيال أو خصم غير مصرح",
        reason_en="Fraud claim or unauthorised charge",
    ),
    Signals(
        key="repeated",
        title_ar="شكوى متكررة في نفس المحادثة",
        title_en="Repeated complaint",
        points=35,
        keywords=(
            "تاني",
            "كل مره",
            "لسه",
            "مفيش رد",
            "محدش رد",
            "من امبارح",
            "اتكرر",
            "تالت مره",
            "مش اول مره",
            "متكرره",
            "بقالها شهر",
            "بقالي يومين",
            # added from real reviews: people repeat with these
            "كل شويه",
            "كل شوية",
            "شهرين",
            "مره تانيه",
            "مش اول مره",
            "اول مره",
        ),
        reason_ar="تكرار الشكوى دون حل",
        reason_en="Same complaint repeated without resolution",
        boost_per_repeat=5,
    ),
    Signals(
        key="refund",
        title_ar="طلب استرداد",
        title_en="Refund request",
        points=10,
        keywords=("استرداد", "ارجعولي", "رجعولي الفلوس", "فلوسي"),
        reason_ar="طلب استرداد أموال",
        reason_en="Money-back request",
    ),
    Signals(
        key="complaint_language",
        title_ar="لغة شكوى في التطبيق",
        title_en="Complaint language",
        # 20 is the line where the watch band starts: one complaint word on its
        # own is enough to look at, not enough to escalate. Two of them, or one
        # plus a repeat, lands in the risk band.
        points=20,
        keywords=(
            # breakage
            "مش بيفتح",
            "مش عايز يفتح",
            "لا يعمل",
            "لا يستجيب",
            "مش شغال",
            "مش شغاله",
            "مش راضي",
            "بيعلق",
            "بيهنج",
            "بطيء",
            "بطيئ",
            "تقيل",
            "عطل",
            "يتحمل",
            "يفتح",
            # anger
            "فاشل",
            "زفت",
            "قرف",
            "زباله",
            "سئ",
            "سيء",
            "سيئه",
            "رديء",
            "وحش",
            # friction
            "مشكله",
            "مشكلة",
            "مش عارف",
            "تحديث",
            "اجدد",
            # mild complaints, taken from the training half only
            "ضعيف",
            "ضعيفه",
            "اسوا",
            "لا يتوافق",
            "اختفت",
            "يستغرق",
            "مش بترجع",
            "يفتحش",
            "يشتغلش",
            "حسبنا الله",
            "مش بيجيب",
            "مش بيرضي",
            "يتمسح",
            "بيفصل",
            "بيخلص",
            # mined from the 1283 reviews that have stars but no rubric label
            # (1-2 stars minus 5 stars, hand-labelled 120 excluded)
            "سيئ",
            "تسجيل",
            "دخول",
            "فلوس",
            "اسوء",
            "مش بيشتغل",
            "اسجل",
            "مفيش",
            "محدش",
            "احاول",
            "الاستهلاك",
            "خلصت",
        ),
        reason_ar="شكوى على الخدمة أو التطبيق",
        reason_en="Complaint about the service or the app",
    ),
]

# Intent labels used on the UI and in the reasons list.
INTENT_LABELS: dict[str, tuple[str, str]] = {
    "cancel": ("نية إلغاء", "Cancellation intent"),
    "refund": ("طلب استرداد", "Refund request"),
    "complaint": ("شكوى", "Complaint"),
}


@dataclass
class SignalHit:
    """A signal that actually fired on this message."""

    key: str
    title_ar: str
    title_en: str
    points: int
    reason_ar: str
    reason_en: str
    matched: list[str] = field(default_factory=list)
    source: str = "base"  # base | intent | tenant | model
    rule_id: int | None = None


@dataclass
class ScoreSheet:
    """Result of scoring one message."""

    total: int = 0
    hits: list[SignalHit] = field(default_factory=list)
