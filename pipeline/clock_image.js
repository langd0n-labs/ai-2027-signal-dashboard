// Photographs site/card.html at 1200x630 for the newest month in data/signals.json and writes
// data/clock/clock-YYYY-MM.png: the link-preview image, the RSS entry's picture and the phone share image.
// Serves site/ and data/ from disk through Playwright's request routing, so no web server is needed.
//
//     npm install --no-save playwright@1.66.1 && npx playwright install chromium
//     node pipeline/clock_image.js
//
// .github/workflows/clock-image.yml runs it on PRs that change the card, so the runner's rendering can be checked.
// Exits 0 without an image when the newest month has no clock reading (overall is null).
const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright");

const ROOT = path.resolve(__dirname, "..");
const ORIGIN = "http://clock.local";
const TYPES = { ".html": "text/html", ".css": "text/css", ".js": "text/javascript", ".json": "application/json" };

(async () => {
  const doc = JSON.parse(fs.readFileSync(path.join(ROOT, "data", "signals.json"), "utf8"));
  const period = doc.overall?.period;
  if (!doc.overall || !Number.isInteger(doc.overall.seconds) || !/^\d{4}-\d{2}$/.test(period ?? "")) {
    console.log("No clock reading for the newest month; no image.");
    return;
  }
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ viewport: { width: 1200, height: 630 }, deviceScaleFactor: 1 });
    await page.route(`${ORIGIN}/**`, (route) => {
      let rel = decodeURIComponent(new URL(route.request().url()).pathname).replace(/^\/+/, "");
      // data/ comes from the repository's data/, the rest from site/. Nothing outside those two.
      let base = path.join(ROOT, "site");
      if (rel.startsWith("data/")) { base = path.join(ROOT, "data"); rel = rel.slice(5); }
      const file = path.resolve(base, rel);
      if (!file.startsWith(base + path.sep) || !fs.existsSync(file)) return route.fulfill({ status: 404, body: "" });
      route.fulfill({ status: 200, contentType: TYPES[path.extname(file)] ?? "application/octet-stream", body: fs.readFileSync(file) });
    });
    await page.route((url) => !url.href.startsWith(ORIGIN), (route) => route.abort());  // no analytics or other outside requests
    await page.goto(`${ORIGIN}/card.html`);
    await page.waitForSelector("body[data-ready]");
    if ((await page.getAttribute("body", "data-ready")) !== "1") throw new Error("card.html could not render the clock");
    await page.evaluate(() => document.fonts.ready);
    // The runner's fonts differ from a desktop's: fail rather than publish clipped text.
    const clipped = await page.evaluate(() => [...document.querySelectorAll("#clock-card .overall-text, #clock-card .num")]
      .some((e) => e.scrollWidth > e.clientWidth + 1 || e.getBoundingClientRect().right > 1200 || e.getBoundingClientRect().bottom > 630));
    if (clipped) throw new Error("The clock text does not fit in 1200x630");
    const out = path.join(ROOT, "data", "clock", `clock-${period}.png`);
    fs.mkdirSync(path.dirname(out), { recursive: true });
    await page.screenshot({ path: out });
    console.log(`Wrote ${path.relative(ROOT, out)}`);
  } finally {
    await browser.close();
  }
})().catch((err) => { console.error(err); process.exit(1); });
