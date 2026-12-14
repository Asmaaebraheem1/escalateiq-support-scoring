"""Live check: sign in through /agent on the deployed server and read that desk."""

import http.cookiejar
import io
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

BASE = "http://57.131.133.24:8081"


def session():
    jar = http.cookiejar.CookieJar()
    return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))


def get(opener, path):
    try:
        with opener.open(BASE + path, timeout=20) as response:
            return response.status, response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")


def post(opener, path, data):
    body = urllib.parse.urlencode(data).encode()
    request = urllib.request.Request(BASE + path, data=body, method="POST")
    request.add_header("Content-Type", "application/x-www-form-urlencoded")
    try:
        with opener.open(request, timeout=20) as response:
            return response.status, response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")


def token(html):
    match = re.search(r'name="csrf_token" value="([^"]+)"', html)
    return match.group(1) if match else ""


print("== the agent, through the staff portal ==")
agent = session()
status, page = get(agent, "/agent")
status, _ = post(
    agent,
    "/agent",
    {"csrf_token": token(page), "email": "agent@noor-telecom.test", "password": "Passw0rd!"},
)
print("  login status        :", status)
status, desk = get(agent, "/app/")
print("  desk                :", status)
print("  says 'my shift'     :", "شغلي اليوم" in desk)
print("  hides settings      :", "الإعدادات" not in desk)
print("  hides rules         :", "القواعد" not in desk)
print("  hides escalations   :", "الإشراف" not in desk)

print()
print("== the manager, through the normal login ==")
manager = session()
status, page = get(manager, "/login")
status, _ = post(
    manager,
    "/login",
    {"csrf_token": token(page), "email": "demo@escalateiq.dev", "password": "Demo12345"},
)
print("  login status        :", status)
status, desk = get(manager, "/app/")
print("  desk                :", status)
print("  sees everything     :", "المحادثات المرتبة بالمخاطر" in desk)
print("  has settings        :", "الإعدادات" in desk)

print()
print("== the manager is refused at the staff portal ==")
intruder = session()
status, page = get(intruder, "/agent")
status, body = post(
    intruder,
    "/agent",
    {"csrf_token": token(page), "email": "demo@escalateiq.dev", "password": "Demo12345"},
)
print("  status              :", status)
print("  correct message     :", "مش حساب موظف" in body)
