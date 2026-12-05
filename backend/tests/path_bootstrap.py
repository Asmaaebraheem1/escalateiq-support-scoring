"""Pytest bootstrap: make the sibling ``escalateiq_ai`` package importable."""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if (PROJECT_ROOT / "escalateiq_ai").is_dir() and str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
