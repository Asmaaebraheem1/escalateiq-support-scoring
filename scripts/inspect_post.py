"""Inspect the raw bytes the browser actually posts to the widget.

Captures every /w/<key>/messages POST from a real Edge session and prints the
request body bytes plus the Content-Type header. This answers, with evidence,
whether the browser mangles the Arabic or the server does.

Run from backend/:  python ..\\scripts\\inspect_post.py
"""

import io
import json
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

SENT = "هشتكي على جهاز حماية المستهلك وهالغي الاشتراك"

JS = r"""
const { chromium } = require("playwright");
const TEXT = %s;

(async () => {
  const browser = await chromium.launch({
    executablePath: "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe",
  });
  const page = await browser.newPage();
  const bodies = [];

  page.on("request", (req) => {
    if (req.url().includes("/messages") && req.method() === "POST") {
      bodies.push({
        url: req.url(),
        contentType: req.headers()["content-type"] || "(none)",
        postData: req.postData() || "(binary/none)",
      });
    }
  });

  await page.goto("http://127.0.0.1:5055/demo-site", { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(1200);
  await page.locator('button[aria-label="Open support chat"]').first().click();
  await page.waitForTimeout(1800);

  const frame = await (
    await page.locator('iframe[title="Support chat"]').first().elementHandle()
  ).contentFrame();
  await frame.waitForSelector("#text");
  await frame.locator("#text").fill(TEXT);
  await frame.locator('button[type="submit"]').click();
  await page.waitForTimeout(3000);

  console.log(JSON.stringify(bodies, null, 2));
  await browser.close();
})();
"""  % json.dumps(SENT, ensure_ascii=False)

script = Path(__file__).with_name("_inspect.js")
script.write_text(JS, encoding="utf-8")

print("text typed in the box :", SENT)
print("utf-8 bytes          :", SENT.encode("utf-8")[:24].hex())
print()

result = subprocess.run(
    ["node", str(script)], capture_output=True, text=True, encoding="utf-8"
)
print(result.stdout[-3000:] if result.stdout else "")
if result.returncode:
    print("node stderr:", result.stderr[-1500:])

script.unlink(missing_ok=True)

# and what the server stored
import bootstrap

bootstrap.ensure_ai_importable()

from app import create_app
from config import Settings
from models import Message

app = create_app(Settings)
with app.app_context():
    row = Message.query.filter_by(sender="visitor").order_by(Message.id.desc()).first()
    print("\nlast stored message  :", repr(row.body[:50]))
    print("matches what we sent :", row.body == SENT)
