import {createInterface} from 'node:readline';
import {chromium} from '/opt/agentos/dependencies/node_modules/playwright-core/index.mjs';

const origin = 'https://agentos.invalid';
const pathPattern = /^\/(?:[a-zA-Z0-9_-]+\/)*[a-zA-Z0-9_.-]*$/;
const policy = "default-src 'none'; style-src 'unsafe-inline'; img-src data:; form-action 'none'; base-uri 'none'; frame-ancestors 'none'";
const send = value => process.stdout.write(JSON.stringify(value) + '\n');
const input = createInterface({input: process.stdin, crlfDelay: Infinity});
let browser;
try {
  const lines = input[Symbol.asyncIterator]();
  const first = await lines.next();
  if (first.done) throw new Error('invalid_bundle');
  const bundle = JSON.parse(first.value);
  if (bundle?.op !== 'open' || !Array.isArray(bundle.documents) ||
      bundle.documents.length < 1 || bundle.documents.length > 12) throw new Error('invalid_bundle');
  const documents = new Map();
  for (const doc of bundle.documents) {
    if (typeof doc?.path !== 'string' || doc.path.length > 120 || !pathPattern.test(doc.path) ||
        new URL(doc.path, origin).pathname !== doc.path || documents.has(doc.path) ||
        typeof doc.html !== 'string' || Buffer.byteLength(doc.html) > 32 * 1024) throw new Error('invalid_bundle');
    documents.set(doc.path, doc.html);
  }
  if (!documents.has(bundle.path)) throw new Error('invalid_bundle');

  browser = await chromium.launch({timeout: 10000});
  const context = await browser.newContext({
    javaScriptEnabled: false, serviceWorkers: 'block', acceptDownloads: false,
    viewport: {width: 960, height: 640}, deviceScaleFactor: 1,
  });
  await context.route('**/*', async route => {
    const request = route.request();
    const url = new URL(request.url());
    const document = documents.get(url.pathname);
    if (url.origin !== origin || url.search || request.method() !== 'GET' ||
        request.resourceType() !== 'document' || document === undefined) {
      await route.abort('blockedbyclient');
      return;
    }
    await route.fulfill({status: 200, contentType: 'text/html; charset=utf-8', headers: {
      'content-security-policy': policy, 'x-content-type-options': 'nosniff',
      'referrer-policy': 'no-referrer', 'cache-control': 'no-store',
    }, body: document});
  });
  const page = await context.newPage();
  page.setDefaultTimeout(2500);
  context.on('page', other => { if (other !== page) void other.close().catch(() => {}); });
  async function go(path) {
    if (typeof path !== 'string' || !documents.has(path)) throw new Error('document_denied');
    await page.goto(origin + path, {waitUntil: 'domcontentloaded'});
  }
  await go(bundle.path);
  send({type: 'ready'});
  for (let index = 0; index < 20; index++) {
    const message = await lines.next();
    if (message.done) break;
    try {
      const action = JSON.parse(message.value);
      if (action.op === 'close') break;
      if (action.op === 'goto') {
        await go(action.path);
      } else if (action.op === 'click' && typeof action.text === 'string' && action.text.length > 0 && action.text.length <= 120) {
        const link = page.getByRole('link', {name: action.text, exact: true});
        const href = await link.getAttribute('href');
        const target = new URL(href ?? '', page.url());
        if (target.origin !== origin || target.search || !documents.has(target.pathname) ||
            await link.getAttribute('download') !== null || await link.getAttribute('target') !== null) {
          throw new Error('document_denied');
        }
        await link.click();
      } else if (action.op === 'fill' && typeof action.label === 'string' && action.label.length > 0 &&
                 action.label.length <= 120 && typeof action.text === 'string' && action.text.length <= 1000) {
        const control = page.getByLabel(action.label, {exact: true});
        const type = await control.getAttribute('type');
        if (type && !['text', 'search'].includes(type.toLowerCase())) throw new Error('control_denied');
        await control.fill(action.text);
      } else if (action.op === 'screenshot') {
        const image = await page.screenshot({type: 'jpeg', quality: 55, timeout: 3000});
        send({type: 'screenshot', mime: 'image/jpeg', data: image.toString('base64')});
        continue;
      } else if (action.op !== 'inspect') {
        throw new Error('action_denied');
      }
      const url = new URL(page.url());
      if (url.origin !== origin || !documents.has(url.pathname)) throw new Error('document_denied');
      const text = await page.locator('body').innerText();
      send({type: 'document', path: url.pathname, title: (await page.title()).slice(0, 300), text: text.slice(0, 12000)});
    } catch {
      send({type: 'error', code: 'action_failed'});
    }
  }
} catch {
  send({type: 'error', code: 'browser_unavailable_or_invalid_bundle'});
  process.exitCode = 1;
} finally {
  input.close();
  process.stdin.pause();
  if (browser) await browser.close();
}
