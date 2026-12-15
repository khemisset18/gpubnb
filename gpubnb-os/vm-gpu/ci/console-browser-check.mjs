// Opens the renter's VM console page in a real browser (Chromium through
// Playwright) and checks that noVNC connects to the VM screen and draws it.
//
// Usage: node console-browser-check.mjs CONSOLE_URL SCREENSHOT.png
// Exit 0 when the page reports "connected" and the canvas holds a drawn frame.
import { createRequire } from 'node:module';

// CommonJS resolution so that a Playwright found through NODE_PATH works too.
const { chromium } = createRequire(import.meta.url)('playwright');

const [url, screenshot] = process.argv.slice(2);
if (!url || !screenshot) {
  console.error('Usage: node console-browser-check.mjs CONSOLE_URL SCREENSHOT.png');
  process.exit(2);
}
const browser = await chromium.launch();
const errors = [];
try {
  const page = await browser.newPage({ viewport: { width: 1024, height: 768 } });
  page.on('pageerror', (error) => errors.push(String(error)));
  page.on('console', (message) => { if (message.type() === 'error') errors.push(message.text()); });
  await page.goto(url, { waitUntil: 'load' });
  await page.waitForSelector('body[data-state="connected"]', { timeout: 60_000 });
  const frame = await page.waitForFunction(() => {
    const canvas = document.querySelector('#screen canvas');
    if (!canvas || canvas.width < 8 || canvas.height < 8) return null;
    const pixels = canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height).data;
    let drawn = 0;
    for (let i = 0; i < pixels.length; i += 4) if (pixels[i + 3] !== 0) drawn += 1;
    return drawn > 0 ? { width: canvas.width, height: canvas.height, drawn } : null;
  }, null, { timeout: 60_000, polling: 500 });
  const result = await frame.jsonValue();
  const status = await page.textContent('#status');
  const ctrlAltDel = await page.isEnabled('#cad');
  await page.screenshot({ path: screenshot });
  console.log(JSON.stringify({ ok: true, status, ctrlAltDel, canvas: result, errors }));
  if (errors.length) process.exitCode = 1;
} catch (error) {
  console.log(JSON.stringify({ ok: false, error: String(error), errors }));
  process.exitCode = 1;
} finally {
  await browser.close();
}
