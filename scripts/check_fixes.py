"""Local smoke check for the two fixes: demo-site chat + agent portal."""

import io
import re
import sys
import urllib.request

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

BASE = "http://127.0.0.1:5055"


def get(path):
    with urllib.request.urlopen(BASE + path, timeout=15) as response:
        return response.status, response.read().decode("utf-8", "replace")


print("== 1. demo site ==")
status, html = get("/demo-site")
print("  /demo-site              :", status)
srcs = re.findall(r'<script[^>]+src="([^"]*embed\.js)"', html)
print("  embed.js src            :", srcs)
if srcs:
    print("  has port                :", re.search(r":\d+", srcs[0]) is not None)
print("  callout button          :", "افتح الشات" in html)
keys = re.findall(r'data-key="([^"]+)"', html)
print("  channel key             :", keys)

if srcs:
    status, script = get(srcs[0].replace(BASE, "") if srcs[0].startswith(BASE) else "/embed.js")
    print("  embed.js loads          :", status, len(script), "bytes")
    print("  launcher attribute      :", "data-escalateiq-launcher" in script)

if keys:
    status, frame = get("/w/" + keys[0])
    print("  widget frame            :", status)
    banned = ["درجة", "تحليل", "ذكاء", "مخاطر", "risk", "score"]
    found = [word for word in banned if word in frame]
    print("  AI words on visitor page:", found or "none OK")

print()
print("== 2. agent portal ==")
status, html = get("/agent")
print("  /agent                  :", status)
print("  is staff page           :", "بوابة الموظفين" in html)
print("  manager link present    :", "ادخل من هنا" in html)

status, login_html = get("/login")
print("  /login links to portal  :", "/agent" in login_html)

status, landing = get("/")
print("  landing links to portal :", "/agent" in landing)
