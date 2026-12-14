"""Live check: log in through /agent and read the desk as that agent."""

import http.cookiejar
import io
import re
import sys
import urllib.parse
import urllib.request

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

BASE = "http://127.0.0.1:5055"
jar = http.cookiejar.CookieJar()
opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))


def get(path):
    with opener.open(BASE + path, timeout=15) as response:
        return response.status, response.read().decode("utf-8", "replace")


def post(path, data):
    body = urllib.parse.urlencode(data).encode()
    request = urllib.request.Request(BASE + path, data=body, method="POST")
    request.add_header("Content-Type", "application/x-www-form-urlencoded")
    try:
        with opener.open(request, timeout=15) as response:
            return response.status, response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")


status, page = get("/agent")
token = re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)
print("/agent                 :", status)

status, page = post(
    "/agent",
    {
        "csrf_token": token,
        "email": "agent@noor-telecom.test",
        "password": "Passw0rd!",
    },
)
print("login as agent         :", status)

status, desk = get("/app/")
print("desk                   :", status)
print("shows 'my shift'       :", "شغلي اليوم" in desk)
print("no settings in nav     :", "الإعدادات" not in desk)
print("no rules in nav        :", ">القواعد<" not in desk)

subjects = re.findall(r'class="table-row[^"]*"[\s\S]{0,400}?>([^<>]{4,40})<', desk)
print("conversations listed   :", len(subjects))
for text in subjects[:6]:
    print("   -", text.strip())

print()
status, page = get("/login")
token = re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)
status, _ = post(
    "/login",
    {"csrf_token": token, "email": "demo@escalateiq.dev", "password": "Demo12345"},
)
print("manager login          :", status)
status, desk = get("/app/")
print("manager desk           :", status)
print("manager sees all view  :", "المحادثات المرتبة بالمخاطر" in desk)
print("manager has settings   :", "الإعدادات" in desk)
