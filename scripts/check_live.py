"""Verify the live deployment after the fixes."""

import io
import re
import sys
import urllib.error
import urllib.request

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

BASE = "http://57.131.133.24:8081"


def get(path):
    try:
        with urllib.request.urlopen(BASE + path, timeout=20) as response:
            return response.status, response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")
    except Exception as exc:  # noqa: BLE001 - report, never crash the check
        return None, str(exc)


print("== pages ==")
for path in ["/", "/demo-site", "/agent", "/login", "/simulator", "/embed.js"]:
    status, _ = get(path)
    print(f"  {path:<14} {status}")

print()
print("== 1. the chat on the demo site ==")
status, html = get("/demo-site")
srcs = re.findall(r'<script[^>]+src="([^"]*embed\.js)"', html)
print("  embed.js src      :", srcs)
if srcs:
    good = srcs[0].startswith("http://57.131.133.24:8081/")
    print("  full address+port :", good)
print("  'open chat' button:", "افتح الشات" in html)
keys = re.findall(r'data-key="([^"]+)"', html)
print("  channel key       :", keys)

if keys:
    status, frame = get("/w/" + keys[0])
    print("  widget frame      :", status, len(frame) if status == 200 else "")
    banned = ["درجة", "تحليل", "ذكاء", "مخاطر", "احتمال", "risk", "score"]
    found = [word for word in banned if word in frame] if status == 200 else []
    print("  AI words visible  :", found or "none OK")

print()
print("== 2. the agent portal ==")
status, html = get("/agent")
print("  /agent            :", status)
print("  staff page        :", "بوابة الموظفين" in html)
print("  mentions manager  :", "ادخل من هنا" in html)

_, login_html = get("/login")
print("  login -> portal   :", "/agent" in login_html)
_, landing = get("/")
print("  landing -> portal :", "/agent" in landing)
