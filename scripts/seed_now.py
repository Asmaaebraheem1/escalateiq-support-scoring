"""Run the demo seed inside the real app context (works under gunicorn setup).

``python -m flask --app app:wsgi_app seed`` depends on how the entrypoint is
imported, so this script calls the app factory directly instead.
"""

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parent / "backend"
for candidate in (BACKEND, HERE.parent):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

from app import wsgi_app  # noqa: E402
from services import seed_service  # noqa: E402

app = wsgi_app()
with app.app_context():
    seed_service.seed_everything()
    print("seeded inside the real app context")
