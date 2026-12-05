"""Explicit import-path bootstrap.

The AI layer is a sibling package (``../escalateiq_ai``) rather than a folder
inside the backend, because it is deployed and versioned on its own. Two ways to
make it importable, both supported:

1. ``pip install -e ../escalateiq_ai`` (pyproject.toml is provided) — recommended
2. this bootstrap, which is what the dev script and the tests rely on
"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
AI_PACKAGE = PROJECT_ROOT / "escalateiq_ai"


def ensure_ai_importable() -> None:
    if AI_PACKAGE.is_dir() and str(PROJECT_ROOT) not in sys.path:
        sys.path.insert(0, str(PROJECT_ROOT))
