import io
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

import bootstrap

bootstrap.ensure_ai_importable()

from services import scoring_service

tests = [
    "السلام عليكم عايز اعرف مواعيد الفرع",
    "النت بيقطع عندي",
    "هالغي الاشتراك",
    "هشتكي على جهاز حماية المستهلك وهالغي الخط",
]

for text in tests:
    result = scoring_service.score_only(text)
    print(f'{result["points"]:>3}  {result["intent"]:<10}  {text}')
    for reason in result["reasons"]:
        print(f'      +{reason["pts"]:<3} {reason["label"]}')
    print()
