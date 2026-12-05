// Records the real app into a video: chromium + playwright context video.
// Run:  node scripts/record-demo.js
const { chromium } = require("playwright");
const fs = require("fs");
const path = require("path");

const BASE = "http://127.0.0.1:5055";
const OUT = path.join(__dirname, "..", "demo-video");

const pause = (page, ms) => page.waitForTimeout(ms);

async function typeSlowly(page, selector, text, delay = 45) {
  const el = page.locator(selector);
  await el.click();
  await el.type(text, { delay });
}

(async () => {
  fs.mkdirSync(OUT, { recursive: true });

  const browser = await chromium.launch();
  const context = await browser.newContext({
    viewport: { width: 1440, height: 900 },
    locale: "ar-EG",
    recordVideo: { dir: OUT, size: { width: 1440, height: 900 } },
  });
  const page = await context.newPage();

  const step = (n, label) => console.log(`  ${n}. ${label}`);

  // ---- 1. the pitch ------------------------------------------------------
  step(1, "landing page");
  await page.goto(BASE + "/", { waitUntil: "networkidle" });
  await pause(page, 2500);
  await page.mouse.wheel(0, 700);
  await pause(page, 1800);
  await page.mouse.wheel(0, 700);
  await pause(page, 1500);

  // ---- 2. the simulator --------------------------------------------------
  step(2, "simulator: paste a real customer message");
  await page.goto(BASE + "/simulator", { waitUntil: "networkidle" });
  await pause(page, 800);
  await typeSlowly(
    page,
    'textarea[name="text"]',
    "أنا زهقت، خصمتوا مني مرتين وهشتكي على جهاز حماية المستهلك"
  );
  await pause(page, 900);
  await page.click('button[type="submit"]');
  await page.waitForLoadState("networkidle");
  await pause(page, 3200);

  // ---- 3. the customer's screen (plain chat) ----------------------------
  step(3, "demo site: the widget as a customer sees it");
  await page.goto(BASE + "/demo-site", { waitUntil: "networkidle" });
  await pause(page, 1500);
  await page.mouse.wheel(0, 400);
  await pause(page, 800);

  // open the launcher the embed script injected
  const launcher = page.locator('button[aria-label="Open support chat"]');
  if (await launcher.count()) {
    await launcher.first().click();
    await pause(page, 1500);
    const frame = page.frameLocator("iframe");
    const box = frame.locator("#text");
    if (await box.count()) {
      await box.click();
      await box.type("هالغي الاشتراك ومحتاج حد يرد عليا بسرعة", { delay: 40 });
      await pause(page, 600);
      await frame.locator('button[type="submit"]').click();
      await pause(page, 3200);
      await frame.locator("#text").click();
      await frame
        .locator("#text")
        .type("وكلمتكم امبارح ومحدش رد، الفاتورة اتخصمت مرتين", { delay: 35 });
      await pause(page, 500);
      await frame.locator('button[type="submit"]').click();
      await pause(page, 3000);
    }
    await pause(page, 1200);
  }

  // ---- 4. the agent's screen --------------------------------------------
  step(4, "agent login");
  await page.goto(BASE + "/login", { waitUntil: "networkidle" });
  await pause(page, 700);
  await typeSlowly(page, 'input[name="email"]', "demo@escalateiq.dev");
  await typeSlowly(page, 'input[name="password"]', "Demo12345");
  await pause(page, 500);
  await page.click('button[type="submit"]');
  await page.waitForLoadState("networkidle");
  await pause(page, 2200);

  step(5, "the inbox: ranked by risk");
  await page.mouse.wheel(0, 300);
  await pause(page, 1600);

  step(6, "the conversation: why this score");
  await page.locator('.table-row[href*="/app/conversation/"]').first().click();
  await page.waitForLoadState("networkidle");
  await pause(page, 3000);
  await page.mouse.wheel(0, 400);
  await pause(page, 2000);

  // ---- 5. rules ----------------------------------------------------------
  step(7, "rules builder");
  await page.goto(BASE + "/app/rules", { waitUntil: "networkidle" });
  await pause(page, 2200);
  await page.mouse.wheel(0, 500);
  await pause(page, 1600);

  step(8, "replay: impact on the last 25 conversations");
  await page.locator('form[action$="/rules/replay"] button').first().click();
  await page.waitForLoadState("networkidle");
  await pause(page, 2800);

  // ---- 6. analytics ------------------------------------------------------
  step(9, "analytics");
  await page.goto(BASE + "/app/analytics", { waitUntil: "networkidle" });
  await pause(page, 2800);
  await page.mouse.wheel(0, 500);
  await pause(page, 1800);

  // ---- 7. the model lab --------------------------------------------------
  step(10, "model lab: a real call, latency and tokens");
  await page.goto(BASE + "/app/ai-lab", { waitUntil: "networkidle" });
  await pause(page, 2400);

  // ---- 8. close ----------------------------------------------------------
  step(11, "pricing");
  await page.goto(BASE + "/pricing", { waitUntil: "networkidle" });
  await pause(page, 3000);

  await context.close();
  await browser.close();

  const files = fs
    .readdirSync(OUT)
    .filter((f) => f.endsWith(".webm"))
    .map((f) => ({ f, t: fs.statSync(path.join(OUT, f)).mtimeMs }))
    .sort((a, b) => b.t - a.t);

  if (files.length) {
    const src = path.join(OUT, files[0].f);
    const dst = path.join(OUT, "escalateiq-demo.webm");
    fs.copyFileSync(src, dst);
    console.log("\nvideo:", dst);
    console.log("size :", (fs.statSync(dst).size / 1024 / 1024).toFixed(1), "MB");
  } else {
    console.log("no video produced");
  }
})();
