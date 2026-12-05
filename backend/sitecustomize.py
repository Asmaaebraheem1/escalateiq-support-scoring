"""Make the sibling ``escalateiq_ai`` package importable.

The AI layer lives in ``../escalateiq_ai`` so it can be deployed and tested
on its own. Adding the project root to ``sys.path`` is the no-install route;
``pip install -e ../escalateiq_ai`` is the professional route (see pyproject).
"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
AI_PACKAGE = PROJECT_ROOT / "escalateiq_ai"

if AI_PACKAGE.is_dir() and str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
