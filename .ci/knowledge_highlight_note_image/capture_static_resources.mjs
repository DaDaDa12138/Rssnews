// CI-only image resource capture (real Chromium only; no synthetic mode).
// Captures ONLY prescribed static resources from real responses of the loaded image:
// - common_bundle: natural page-load network response of /saved/knowledge
// - staticfiles_manifest: explicit same-origin GET with cache:'no-store'
// - service_worker: explicit same-origin GET with cache:'no-store'
// The dedicated resource-capture Chromium contexts explicitly set
// serviceWorkers:'block'. This isolates the capture context only; the separate
// official production-profile behavior scenario still runs with DEBUG=False and
// real service-worker registration, and logged-in real-user SW/cache behavior is
// not claimed by this offline/isolated resource receipt.
// Never records request headers, cookies, credentials, session data or other bodies.
import { createRequire } from 'node:module';
import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';

const require = createRequire(import.meta.url);

const BASE_URL = (process.env.KH_BASE_URL || '').replace(/\/$/, '');
const EVIDENCE_DIR = process.env.KH_EVIDENCE_DIR || '';
const CHROME_PATH = process.env.CHROME_PATH || process.env.CHROME_BIN || '';
const STATIC_URL_PREFIX = process.env.KH_STATIC_URL_PREFIX || '/static/';
const PREFIX_NO_TRAIL = STATIC_URL_PREFIX.replace(/\/$/, '');
const STATICFILES_PATH = PREFIX_NO_TRAIL + '/staticfiles.json';
const COMMON_PATH_RE = new RegExp('^' + PREFIX_NO_TRAIL.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '/js/common\\.[0-9a-f]{12}\\.js$');
const BINDING = {
  commit: process.env.KH_IMAGE_COMMIT || '',
  tree: process.env.KH_IMAGE_TREE || '',
  archive_sha256: process.env.KH_IMAGE_ARCHIVE_SHA256 || '',
  config_image_id: process.env.KH_IMAGE_CONFIG_ID || '',
  build_inspect_id: process.env.KH_IMAGE_BUILD_INSPECT_ID || '',
  loaded_image_id: process.env.KH_IMAGE_LOADED_ID || '',
  container_image_id: process.env.KH_IMAGE_CONTAINER_ID || '',
};
const USERNAME = process.env.KH_USERNAME || '';
const PASSWORD = process.env.KH_PASSWORD || '';
const MAX_BYTES = {
  staticfiles: 2 * 1024 * 1024,
  common: 8 * 1024 * 1024,
  service_worker: 1 * 1024 * 1024,
};

function sha256(buf) {
  return crypto.createHash('sha256').update(buf).digest('hex');
}

function safeError(error) {
  return String(error && error.message ? error.message : error);
}

function makeResourceEntry(kind, acquisition, urlPath, status, body, filename) {
  return {
    kind,
    acquisition,
    from_service_worker: false,
    url_path: urlPath,
    status,
    bytes: body.length,
    sha256: sha256(body),
    body_file: 'resources/' + filename,
  };
}

function writeEvidence(outputDir, receipt, bodies) {
  const bodyDir = path.join(outputDir, 'resources');
  fs.mkdirSync(bodyDir, { recursive: true });
  for (const item of receipt.resources) {
    fs.writeFileSync(path.join(outputDir, item.body_file), bodies[item.kind]);
  }
  fs.writeFileSync(path.join(outputDir, 'resource-receipt.json'), JSON.stringify(receipt, null, 2) + '\n');
}

async function main() {
  const { chromium } = require(process.env.KH_PLAYWRIGHT_CORE || 'playwright-core');
  if (!BASE_URL || !EVIDENCE_DIR || !CHROME_PATH || !USERNAME || !PASSWORD) {
    throw new Error('KH_BASE_URL, KH_EVIDENCE_DIR, CHROME_PATH and synthetic fixture credentials are required');
  }
  for (const [key, value] of Object.entries(BINDING)) {
    if (!value) throw new Error('Missing image binding env: ' + key);
  }
  const receipt = {
    schema: 'kh-image-resource-receipt-v1',
    status: 'running',
    execution_mode: 'real_browser',
    ...BINDING,
    base_url: BASE_URL,
    capture_service_worker_policy: 'block',
    context_service_worker_controlled_before: null,
    context_service_worker_controlled_after_load: null,
    context_service_worker_controlled_after_requests: null,
    resources: [],
    failure: null,
  };
  let stage = 'browser-launch';
  let browser = null;
  try {
    browser = await chromium.launch({ executablePath: CHROME_PATH, args: ['--no-sandbox', '--disable-dev-shm-usage'] });
    const loginContext = await browser.newContext({ viewport: { width: 1440, height: 900 }, serviceWorkers: 'block' });
    const loginPage = await loginContext.newPage();
    const captured = new Map();
    const pending = [];
    let phase = 'login';
    let page = null;

    const responseHandler = (response) => {
      try {
        const url = new URL(response.url());
        if (url.origin !== new URL(BASE_URL).origin) return;
        const pathname = url.pathname;
        let kind = null;
        let acquisition = null;
        if (phase === 'natural-knowledge' && COMMON_PATH_RE.test(pathname)) {
          kind = 'common_bundle';
          acquisition = 'page_natural_response';
        } else if (phase === 'explicit-get' && pathname === STATICFILES_PATH) {
          kind = 'staticfiles_manifest';
          acquisition = 'explicit_same_origin_get';
        } else if (phase === 'explicit-get' && pathname === '/service-worker.js') {
          kind = 'service_worker';
          acquisition = 'explicit_same_origin_get';
        }
        if (!kind) return;
        pending.push((async () => {
          if (response.fromServiceWorker()) throw new Error('service-worker/cache response rejected: ' + pathname);
          const status = response.status();
          if (status !== 200) throw new Error('non-200 response for ' + pathname + ': ' + status);
          const body = Buffer.from(await response.body());
          const limit = kind === 'common_bundle' ? MAX_BYTES.common : (kind === 'service_worker' ? MAX_BYTES.service_worker : MAX_BYTES.staticfiles);
          if (!body.length || body.length > limit) throw new Error('resource body empty or exceeds bound: ' + pathname);
          if (captured.has(kind)) throw new Error('duplicate captured response for ' + kind);
          captured.set(kind, { kind, acquisition, pathname, status, body });
        })());
      } catch (error) {
        pending.push(Promise.reject(error));
      }
    };

    stage = 'synthetic-login';
    await loginPage.goto(BASE_URL + '/', { waitUntil: 'domcontentloaded', timeout: 60000 });
    const username = loginPage.locator('input[name="login-username"]');
    if (await username.count()) {
      await username.fill(USERNAME);
      await loginPage.locator('input[name="login-password"]').fill(PASSWORD);
      await loginPage.getByRole('button', { name: 'Log In' }).click();
      await loginPage.waitForFunction(() => window.NEWSBLUR && !document.querySelector('input[name="login-username"]'), null, { timeout: 30000 });
    }
    // Carry only synthetic session cookies in memory into a fresh knowledge-page
    // context so the common bundle is naturally loaded over the network by the
    // /saved/knowledge page itself (no prior browser cache, no service worker).
    const cookies = await loginContext.cookies(BASE_URL);
    await loginContext.close();
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, serviceWorkers: 'block' });
    await context.addCookies(cookies);
    page = await context.newPage();
    page.on('response', responseHandler);
    const controllerState = () => page.evaluate(() => Boolean(navigator.serviceWorker && navigator.serviceWorker.controller));

    stage = 'natural-knowledge-load';
    const controlledBefore = await controllerState();
    receipt.context_service_worker_controlled_before = controlledBefore;
    if (controlledBefore !== false) throw new Error('fresh capture context is already service-worker controlled before navigation');
    phase = 'natural-knowledge';
    await page.goto(BASE_URL + '/saved/knowledge', { waitUntil: 'domcontentloaded', timeout: 60000 });
    await page.waitForSelector('.NB-knowledge-item', { state: 'visible', timeout: 30000 });
    await Promise.all(pending.splice(0));
    await new Promise((resolve) => setTimeout(resolve, 250));
    await Promise.all(pending.splice(0));
    const controlledAfterLoad = await controllerState();
    receipt.context_service_worker_controlled_after_load = controlledAfterLoad;
    if (controlledAfterLoad !== false) throw new Error('service-worker controller present after page load in blocked capture context');
    if (!captured.has('common_bundle')) throw new Error('natural /saved/knowledge load did not capture a fingerprinted common bundle response');

    stage = 'explicit-staticfiles-get';
    phase = 'explicit-get';
    await page.evaluate(async (pathname) => {
      const r = await fetch(pathname, { cache: 'no-store', credentials: 'same-origin' });
      await r.arrayBuffer();
      return r.status;
    }, STATICFILES_PATH);
    await Promise.all(pending.splice(0));
    await new Promise((resolve) => setTimeout(resolve, 100));
    await Promise.all(pending.splice(0));
    const staticEntry = captured.get('staticfiles_manifest');
    if (!staticEntry) throw new Error('explicit same-origin GET did not capture staticfiles.json');
    let staticDoc;
    try { staticDoc = JSON.parse(staticEntry.body.toString('utf8')); } catch (error) { throw new Error('staticfiles.json response is not valid JSON'); }
    const mapped = staticDoc && staticDoc.paths ? staticDoc.paths['js/common.js'] : null;
    if (!mapped || !/^js\/common\.[0-9a-f]{12}\.js$/.test(mapped)) throw new Error('staticfiles.json lacks fingerprinted js/common.js mapping');
    const expectedCommonPath = PREFIX_NO_TRAIL + '/' + mapped;
    if (captured.get('common_bundle').pathname !== expectedCommonPath) {
      throw new Error('natural common bundle path does not match manifest-resolved fingerprinted path');
    }

    stage = 'explicit-service-worker-get';
    await page.evaluate(async () => {
      const r = await fetch('/service-worker.js', { cache: 'no-store', credentials: 'same-origin' });
      await r.arrayBuffer();
      return r.status;
    });
    await Promise.all(pending.splice(0));
    await new Promise((resolve) => setTimeout(resolve, 100));
    await Promise.all(pending.splice(0));
    if (!captured.has('service_worker')) throw new Error('explicit same-origin GET did not capture /service-worker.js');
    const controlledAfterRequests = await controllerState();
    receipt.context_service_worker_controlled_after_requests = controlledAfterRequests;
    if (controlledAfterRequests !== false) throw new Error('service-worker controller present after explicit requests in blocked capture context');

    stage = 'write-evidence';
    const order = [
      ['staticfiles_manifest', 'resource-staticfiles.json'],
      ['common_bundle', 'resource-common.js'],
      ['service_worker', 'resource-service-worker.js'],
    ];
    const bodies = {};
    for (const [kind, filename] of order) {
      const entry = captured.get(kind);
      bodies[kind] = entry.body;
      receipt.resources.push(makeResourceEntry(kind, entry.acquisition, entry.pathname, entry.status, entry.body, filename));
    }
    receipt.status = 'passed';
    writeEvidence(EVIDENCE_DIR, receipt, bodies);
    stage = 'done';
    console.log('RESOURCE_CAPTURE_PASSED resources=3 execution_mode=real_browser');
  } catch (error) {
    receipt.status = 'failed';
    receipt.execution_mode = 'real_browser';
    receipt.failure = { stage, message: safeError(error) };
    fs.mkdirSync(EVIDENCE_DIR, { recursive: true });
    fs.writeFileSync(path.join(EVIDENCE_DIR, 'resource-receipt.json'), JSON.stringify(receipt, null, 2) + '\n');
    console.error('RESOURCE_CAPTURE_FAILED stage=' + stage + ' message=' + safeError(error));
    process.exitCode = 1;
  } finally {
    if (browser) await browser.close().catch(() => {});
  }
}

try {
  await main();
} catch (error) {
  const receipt = {
    schema: 'kh-image-resource-receipt-v1',
    status: 'failed',
    execution_mode: 'real_browser',
    ...BINDING,
    base_url: BASE_URL,
    capture_service_worker_policy: 'block',
    context_service_worker_controlled_before: null,
    context_service_worker_controlled_after_load: null,
    context_service_worker_controlled_after_requests: null,
    resources: [],
    failure: { stage: 'preflight', message: safeError(error) },
  };
  if (EVIDENCE_DIR) {
    fs.mkdirSync(EVIDENCE_DIR, { recursive: true });
    fs.writeFileSync(path.join(EVIDENCE_DIR, 'resource-receipt.json'), JSON.stringify(receipt, null, 2) + '\n');
  }
  console.error('RESOURCE_CAPTURE_FAILED stage=preflight message=' + safeError(error));
  process.exitCode = 1;
}
