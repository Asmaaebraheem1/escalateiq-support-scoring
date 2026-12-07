// Just the widget: open it, send two messages, capture the panel and the frame.
const { chromium } = require("playwright");
const fs = require("fs");
const path = require("path");

const BASE = "http://127.0.0.1:5055";
const OUT = path.join(__dirname, "..", "report", "screens");

(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const browser = await chromium.launch({
    executablePath:
      "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe",
  });
  const context = await browser.newContext({
    viewport: { width: 1400, height: 900 },
    locale: "ar-EG",
    deviceScaleFactor: 2,
  });
  const page = await context.newPage();
  page.setDefaultTimeout(25000);

  await page.goto(`${BASE}/demo-site`, { waitUntil: "networkidle" });
  await page.waitForTimeout(1200);

  const launcher = page.locator('button[aria-label="Open support chat"]');
  console.log("launcher found:", await launcher.count());
  if (await launcher.count()) {
    await launcher.first().click();
    await page.waitForTimeout(2200);
  }

  const frameEl = page.locator('iframe[title="Support chat"]').first();
  console.log("iframe found:", await frameEl.count());

  const handle = await frameEl.elementHandle();
  const frame = await handle.contentFrame();
  console.log("frame ready:", !!frame);

  if (frame) {
    await frame.waitForSelector("#text", { timeout: 15000 });
    await frame.locator("#text").click();
    await frame.locator("#text").type("هالغي الاشتراك ومحتاج حد يرد عليا بسرعة", {
      delay: 32,
    });
    await frame.locator('button[type="submit"]').click();
    await page.waitForTimeout(3600);

    await frame.locator("#text").click();
    await frame
      .locator("#text")
      .type("وكلمتكم امبارح ومحدش رد، والفاتورة اتخصمت مرتين", { delay: 28 });
    await frame.locator('button[type="submit"]').click();
    await page.waitForTimeout(3800);

    // the whole page with the chat open, for context
    await page.screenshot({
      path: path.join(OUT, "08-widget-on-site.png"),
      fullPage: false,
    });
    console.log("  ok  08-widget-on-site");

    // the chat window alone, tightly cropped
    const box = await frameEl.boundingBox();
    if (box) {
      await page.screenshot({
        path: path.join(OUT, "09-widget-only.png"),
        clip: {
          x: Math.max(0, box.x - 6),
          y: Math.max(0, box.y - 6),
          width: Math.min(box.width + 12, 1400 - box.x),
          height: Math.min(box.height + 12, 900 - box.y),
        },
      });
      console.log("  ok  09-widget-only");
    }
  }

  await context.close();
  await browser.close();
})();
