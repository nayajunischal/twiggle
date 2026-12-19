// Screenshot the Finch order rail in real previews with Playwright.
//   node browser.mjs URL PNG [URL PNG ...]
// Each URL is a running Finch server. All use fictional seed tickets.
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");

const args = process.argv.slice(2);
const shots = [];
for (let i = 0; i + 1 < args.length; i += 2) shots.push([args[i], args[i + 1]]);
const browser = await chromium.launch();
const page = await browser.newPage({
  viewport: { width: 1280, height: 800 },
  deviceScaleFactor: 2,
  colorScheme: "light",
});

for (const [url, file] of shots) {
  await page.goto(url);
  await page.waitForSelector("#rail article");
  await page.evaluate(() => document.fonts.ready);
  await page.waitForTimeout(300);
  // Freeze the header clock so both shots match.
  await page.evaluate(() => {
    const clock = document.querySelector("#clock");
    const freeze = () => { clock.textContent = "Fri, Dec 18 · 9:41 AM"; };
    freeze();
    new MutationObserver(freeze).observe(clock, { childList: true });
  });
  await page.mouse.move(0, 0);
  await page.screenshot({ path: file });
}
await browser.close();
