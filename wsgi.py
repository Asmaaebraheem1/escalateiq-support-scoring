"""WSGI entrypoint for a production server (gunicorn / uWSGI / waitress).

Why this file exists
--------------------
The Flask app lives in ``backend/`` and its modules import each other *flat*
(``from config import Settings``, ``from models import db``, ...). That works
locally only because you run from inside ``backend/``. Under gunicorn the
working directory is the project root, so ``backend/`` has to be placed on
``sys.path`` before ``app`` is imported. Doing it here keeps the application
code untouched and gives every host one obvious entrypoint.

Local development is unchanged::

    cd backend
    python app.py          # http://127.0.0.1:5055

Production::

    gunicorn wsgi:application
"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
BACKEND = PROJECT_ROOT / "backend"

# backend/ first (flat imports), project root second (escalateiq_ai package).
for _path in (BACKEND, PROJECT_ROOT):
    _entry = str(_path)
    if _entry not in sys.path:
        sys.path.insert(0, _entry)

from app import wsgi_app  # noqa: E402  (sys.path must be set up first)

application = wsgi_app()

if __name__ == "__main__":  # pragma: no cover - convenience for `python wsgi.py`
    application.run(
        host="127.0.0.1",
        port=int(__import__("os").getenv("PORT", "5055")),
    )
