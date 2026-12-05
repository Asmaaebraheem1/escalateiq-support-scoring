"""Smoke test the seeded demo: log in as each seeded account and open its pages.

Run from ``backend/``:  python ..\\scripts\\smoke_demo.py
"""

import io
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

import bootstrap

bootstrap.ensure_ai_importable()

from app import create_app
from config import Settings


class ScriptSettings(Settings):
    """Same database as the dev server, CSRF off so the script can post forms."""

    CSRF_ENABLED = False


app = create_app(ScriptSettings)

ACCOUNTS = {
    "demo@escalateiq.dev": ("Demo12345", ["/app/", "/app/supervisor", "/app/rules", "/app/analytics", "/app/billing", "/app/ai-lab", "/app/settings", "/app/settings/team"]),
    "agent@noor-telecom.test": ("Passw0rd!", ["/app/", "/app/history"]),
    "supervisor@noor-telecom.test": ("Passw0rd!", ["/app/", "/app/supervisor", "/app/rules"]),
    "owner@escalateiq.dev": ("Admin12345", ["/admin/", "/admin/tenants", "/admin/leads", "/admin/revenue", "/admin/model-ops"]),
}

failures = 0
for email, (password, pages) in ACCOUNTS.items():
    client = app.test_client()
    login = client.post("/login", data={"email": email, "password": password})
    print(f"\n{email}: login {login.status_code} -> {login.headers.get('Location')}")
    for path in pages:
        response = client.get(path)
        ok = response.status_code == 200
        failures += 0 if ok else 1
        print(("  ok  " if ok else "  FAIL"), response.status_code, path)

# the dashboard a visitor sees without logging in
public = app.test_client()
for path in ["/", "/pricing", "/simulator", "/how-ai-works", "/journey", "/widget-demo", "/demo-site"]:
    response = public.get(path)
    ok = response.status_code == 200
    failures += 0 if ok else 1
    print(("    ok  " if ok else "    FAIL"), response.status_code, path)

print("\nfailures:", failures)
