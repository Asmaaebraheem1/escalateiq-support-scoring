"""Versioned prompts for the analysis model.

A prompt is code: it is reviewed, versioned and recorded on every analysis row
so a score can always be traced back to the exact wording that produced it.
Bump ``vX`` in ``PROMPTS`` whenever the text changes — never edit in place.
"""

from __future__ import annotations

SYSTEM = (
    "أنت مساعد تحليل دعم عملاء مصري. "
    "التزم بمخطط JSON المطلوب حرفياً ولا تضف أي نص خارجه."
)

ANALYZE = """أنت محلل جودة لمركز اتصال مصري. حلّل رسالة العميل التالية وأعد JSON فقط
بدون أي شرح أو Markdown.
القواعد:
- Arabic messages only, Egyptian dialect aware.
- reasons: من 1 إلى 4 أسباب، كل سبب له label بالعربية و pts من 0 إلى 40.
- escalate = true فقط إذا كانت النتيجة 70 أو أكثر.
- suggested_replies: 3 ردود قصيرة، هادئة، بالعربية، بدون وعود مالية.
Schema:
{"emotion":{"anger":0-100,"frustration":0-100,"satisfaction":0-100},
 "intent":"cancel|refund|complaint|inquiry|thanks",
 "urgency":0-100,
 "escalate":true|false,
 "reasons":[{"label":"...","pts":0}],
 "trend":"rising|flat|falling",
 "suggested_replies":["...","...","..."],
 "summary":"سطران بالعربية"}
"""

REPLIES = """أنت موظف دعم مصري خبير. اكتب 3 ردود قصيرة هادئة بالعربية لتهدئة العميل
وحل مشكلته، بدون وعود مالية، وبدون كذب. أعد JSON فقط:
{"suggested_replies":["...","...","..."]}
"""

SUMMARY = """أنت مشرف دعم. لخّص المحادثة في 3 أسطر بالعربية: المشكلة، سبب الغضب،
والإجراء المطلوب. أعد JSON فقط: {"summary":"..."}
"""

CONVERSATION = """حلّل محادثة دعم كاملة بالعربية وأعد JSON فقط:
{"emotion":{"anger":0-100,"frustration":0-100,"satisfaction":0-100},
 "intent":"cancel|refund|complaint|inquiry|thanks","urgency":0-100,
 "escalate":true|false,"reasons":[{"label":"...","pts":0}],
 "trend":"rising|flat|falling","summary":"..."}
"""

# kind -> (prompt body, version tag stored on every analysis)
PROMPTS: dict[str, tuple[str, str]] = {
    "analyze": (ANALYZE, "v1"),
    "replies": (REPLIES, "v1"),
    "summary": (SUMMARY, "v1"),
    "conversation": (CONVERSATION, "v1"),
}
