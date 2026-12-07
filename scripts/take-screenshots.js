// Capture every screen the report needs. Run while the server is up:
//   node scripts/take-screenshots.js
const { chromium } = require("playwright");
const fs = require("fs");
const path = require("path");

const BASE = "http://127.0.0.1:5055";
const OUT = path.join(__dirname, "..", "report", "screens");

const SHOTS = [];

(async () => {
  fs.mkdirSync(OUT, { recursive: true });

  const browser = await chromium.launch({
    executablePath: 'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe',
  });
  const context = await browser.newContext({
    viewport: { width: 1400, height: 900 },
    locale: "ar-EG",
    deviceScaleFactor: 2,
  });

  const page = await context.newPage();
  page.setDefaultTimeout(20000);

  const shot = async (name, opts = {}) => {
    const file = path.join(OUT, `${name}.png`);
    await page.waitForTimeout(opts.wait ?? 900);
    await page.screenshot({ path: file, fullPage: opts.full !== false });
    const size = (fs.statSync(file).size / 1024).toFixed(0);
    console.log(`  ok  ${name.padEnd(28)} ${size} KB`);
    SHOTS.push(name);
  };

  // ---------------------------------------------------------------- public
  console.log("public pages");
  await page.goto(`${BASE}/`, { waitUntil: "networkidle" });
  await shot("01-landing", { full: false });

  await page.goto(`${BASE}/simulator`, { waitUntil: "networkidle" });
  await shot("02-simulator-empty", { full: false });

  await page.locator('textarea[name="text"]').fill(
    "أنا زهقت، خصمتوا مني مرتين وهشتكي على جهاز حماية المستهلك"
  );
  await page.locator('button[type="submit"]').first().click();
  await page.waitForLoadState("networkidle");
  await shot("03-simulator-result");

  await page.goto(`${BASE}/how-ai-works`, { waitUntil: "networkidle" });
  await shot("04-how-ai-works");

  await page.goto(`${BASE}/pricing`, { waitUntil: "networkidle" });
  await shot("05-pricing");

  await page.goto(`${BASE}/map`, { waitUntil: "networkidle" });
  await shot("06-site-map");

  // ---------------------------------------------------- the customer side
  console.log("customer side");
  await page.goto(`${BASE}/demo-site`, { waitUntil: "networkidle" });
  await shot("07-demo-site", { full: false });

  const launcher = page.locator('button[aria-label="Open support chat"]');
  if (await launcher.count()) {
    await launcher.first().click();
    await page.waitForTimeout(1600);
    const frame = page.frameLocator("iframe");
    const box = frame.locator("#text");
    if (await box.count()) {
      await box.click();
      await box.type("هالغي الاشتراك ومحتاج حد يرد عليا بسرعة", { delay: 30 });
      await frame.locator('button[type="submit"]').click();
      await page.waitForTimeout(3300);
      await frame.locator("#text").click();
      await frame
        .locator("#text")
        .type("وكلمتكم امبارح ومحدش رد، والفاتورة اتخصمت مرتين", { delay: 28 });
      await frame.locator('button[type="submit"]').click();
      await page.waitForTimeout(3500);
    }
    await shot("08-widget-customer", { full: false, wait: 500 });
  }

  // switch into the iframe document itself for a clean crop
  const frameEl = page.locator("iframe").first();
  if (await frameEl.count()) {
    const handle = await frameEl.elementHandle();
    const frameObj = await handle.contentFrame();
    if (frameObj) {
      await frameObj.screenshot({ path: path.join(OUT, "09-widget-only.png") });
      console.log("  ok  09-widget-only");
      SHOTS.push("09-widget-only");
    }
  }

  // ------------------------------------------------------------ the agent
  console.log("agent side");
  await page.goto(`${BASE}/login`, { waitUntil: "networkidle" });
  await shot("10-login", { full: false });

  await page.locator('input[name="email"]').fill("demo@escalateiq.dev");
  await page.locator('input[name="password"]').fill("Demo12345");
  await page.locator('button[type="submit"]').first().click();
  await page.waitForLoadState("networkidle");
  await page.waitForTimeout(1200);

  await page.goto(`${BASE}/app/`, { waitUntil: "networkidle" });
  await shot("11-agent-desk");

  const firstRow = page.locator('a[href*="/app/conversation/"]').first();
  if (await firstRow.count()) {
    await firstRow.click();
    await page.waitForLoadState("networkidle");
    await shot("12-conversation", { wait: 1500 });

    // the "why this score" block on its own
    for (const sel of ["#why", ".why", "section.why-panel"]) {
      const block = page.locator(sel).first();
      if (await block.count()) {
        await block.screenshot({ path: path.join(OUT, "13-why-score.png") });
        console.log("  ok  13-why-score");
        SHOTS.push("13-why-score");
        break;
      }
    }
  }

  await page.goto(`${BASE}/app/supervisor`, { waitUntil: "networkidle" });
  await shot("14-supervisor");

  await page.goto(`${BASE}/app/rules`, { waitUntil: "networkidle" });
  await shot("15-rules");

  const replay = await page.request.get(`${BASE}/app/replay`);
  if (replay.ok()) {
    await page.goto(`${BASE}/app/replay`, { waitUntil: "networkidle" });
    await shot("16-replay");
  }

  await page.goto(`${BASE}/app/analytics`, { waitUntil: "networkidle" });
  await shot("17-analytics");

  await page.goto(`${BASE}/app/ai-lab`, { waitUntil: "networkidle" });
  await shot("18-ai-lab");

  await page.goto(`${BASE}/app/history`, { waitUntil: "networkidle" });
  await shot("19-history");

  await page.goto(`${BASE}/app/settings`, { waitUntil: "networkidle" });
  await shot("20-settings", { full: false });

  await page.goto(`${BASE}/app/channels`, { waitUntil: "networkidle" });
  await shot("21-channels", { full: false });

  // ---------------------------------------------------------- the platform
  console.log("platform side");
  await page.goto(`${BASE}/logout`, { waitUntil: "networkidle" }).catch(() => {});
  await page.goto(`${BASE}/login`, { waitUntil: "networkidle" });
  await page.locator('input[name="email"]').fill("owner@escalateiq.dev");
  await page.locator('input[name="password"]').fill("Admin12345");
  await page.locator('button[type="submit"]').first().click();
  await page.waitForLoadState("networkidle");
  await page.goto(`${BASE}/admin`, { waitUntil: "networkidle" });
  await shot("22-admin-overview");

  await page.goto(`${BASE}/admin/tenants`, { waitUntil: "networkidle" });
  await shot("23-admin-tenants", { full: false });

  await page.goto(`${BASE}/admin/model-ops`, { waitUntil: "networkidle" });
  await shot("24-admin-model-ops");

  await page.goto(`${BASE}/admin/audit`, { waitUntil: "networkidle" });
  await shot("25-admin-audit", { full: false });

  await context.close();
  await browser.close();

  console.log(`\n${SHOTS.length} screenshots in ${OUT}`);
})();
