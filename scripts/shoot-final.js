// One clean run: seed demo conversations first, then visit the widget so the
// agent desk shows both the seeded history and the live widget conversation.
const { chromium } = require("playwright");
const fs = require("fs");
const path = require("path");

const BASE = "http://127.0.0.1:5055";
const OUT = path.join(__dirname, "..", "report", "screens");

const VISITOR_LINES = [
  "مساء الخير، لقيت مبلغ متخصم مرتين من كارت البنك",
  "وكلمتكم امبارح ومحدش رد، وأنا مش عايزة أضيع وقتي تاني",
  "هشتكي على جهاز حماية المستهلك وهالغي الاشتراك",
];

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

  const shot = async (name, opts = {}) => {
    await page.waitForTimeout(opts.wait ?? 1100);
    await page.screenshot({
      path: path.join(OUT, `${name}.png`),
      fullPage: opts.full !== false,
    });
    const kb = (fs.statSync(path.join(OUT, `${name}.png`)).size / 1024).toFixed(0);
    console.log(`  ${name.padEnd(26)} ${kb} KB`);
  };

  // -------------------------------------------------------- customer first
  console.log("customer");
  await page.goto(`${BASE}/demo-site`, { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(1200);
  await page.locator('button[aria-label="Open support chat"]').first().click();
  await page.waitForTimeout(1800);

  const frameEl = page.locator('iframe[title="Support chat"]').first();
  const frame = await (await frameEl.elementHandle()).contentFrame();
  await frame.waitForSelector("#text");

  for (const line of VISITOR_LINES) {
    await frame.locator("#text").fill(line);
    await frame.locator('button[type="submit"]').click();
    await page.waitForTimeout(3200);
  }

  await page.screenshot({
    path: path.join(OUT, "08-widget-on-site.png"),
    fullPage: false,
  });
  console.log("  08-widget-on-site");

  const box = await frameEl.boundingBox();
  await page.screenshot({
    path: path.join(OUT, "09-widget-only.png"),
    clip: {
      x: Math.max(0, box.x - 6),
      y: Math.max(0, box.y - 6),
      width: Math.min(box.width + 12, 1400 - box.x),
      height: Math.min(box.height + 12, 900 - box.y),
    },
  });
  console.log("  09-widget-only");

  // ------------------------------------------------------------- agent side
  console.log("agent");
  await page.goto(`${BASE}/login`, { waitUntil: "domcontentloaded" });
  await page.locator('input[name="email"]').fill("demo@escalateiq.dev");
  await page.locator('input[name="password"]').fill("Demo12345");
  await page.locator('button[type="submit"]').first().click();
  await page.waitForLoadState("domcontentloaded");
  await page.waitForTimeout(1200);

  await page.goto(`${BASE}/app/`, { waitUntil: "domcontentloaded" });
  await shot("11-agent-desk");

  // the live widget conversation is the top row; open it
  const top = page.locator('a[href*="/app/conversation/"]').first();
  await top.click();
  await page.waitForLoadState("domcontentloaded");
  await shot("12-conversation", { wait: 1700 });

  const pages = [
    ["14-supervisor", "/app/supervisor"],
    ["15-rules", "/app/rules"],
    ["16-replay", "/app/replay"],
    ["17-analytics", "/app/analytics"],
    ["18-ai-lab", "/app/ai-lab"],
    ["19-history", "/app/history"],
  ];
  for (const [name, url] of pages) {
    await page.goto(`${BASE}${url}`, { waitUntil: "domcontentloaded" });
    await shot(name);
  }

  await context.close();
  await browser.close();
  console.log("\ndone");
})();
