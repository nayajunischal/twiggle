// Screenshot the Finch order rail in two real previews with Playwright.
//   node browser.mjs MAIN_URL MAIN_PNG TASK_URL TASK_PNG
// MAIN_URL serves the primary checkout (with the bug); TASK_URL serves the
// agent's task folder (with the fix). Both use fictional seed tickets.
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");

const [mainUrl, mainPng, taskUrl, taskPng] = process.argv.slice(2);
const browser = await chromium.launch();
const page = await browser.newPage({
  viewport: { width: 1280, height: 800 },
  deviceScaleFactor: 2,
  colorScheme: "light",
});

for (const [url, file] of [[mainUrl, mainPng], [taskUrl, taskPng]]) {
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
