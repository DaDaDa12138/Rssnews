// R50: the feed-health page must expose the stored-copy verification state and
// the per-feed recovery actions, not a bare "has bytes" boolean.
import { createRequire } from 'node:module';
import assert from 'node:assert/strict';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const BASE_URL = (process.env.R50_BASE_URL || process.env.R39_BASE_URL || 'http://127.0.0.1:8091').replace(/\/$/, '');
const USERNAME = process.env.R50_USERNAME || process.env.R39_USERNAME || 'r37local';
const PASSWORD = process.env.R50_PASSWORD || process.env.R39_PASSWORD || 'R37localpass!';
const CHROME = process.env.CHROME_PATH || '/usr/bin/chromium';
let checks = 0;
const check = (name, fn) => { fn(); checks += 1; console.log('ok - ' + name); };
const browser = await chromium.launch({ executablePath: CHROME, args: ['--no-sandbox', '--disable-dev-shm-usage'] });
const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, locale: 'zh-CN' });
const page = await context.newPage();
const pageErrors = [];
page.on('pageerror', (e) => pageErrors.push(String(e)));
try {
    await page.goto(BASE_URL + '/', { waitUntil: 'domcontentloaded', timeout: 60000 });
    if (await page.locator('input[name="login-username"]').count()) {
        await page.fill('input[name="login-username"]', USERNAME);
        await page.fill('input[name="login-password"]', PASSWORD);
        await page.locator('input[name="login-password"]').press('Enter');
    }
    await page.waitForFunction(() => window.NEWSBLUR && NEWSBLUR.reader, null, { timeout: 60000 });
    await page.evaluate(() => NEWSBLUR.reader.open_feed_health());
    await page.waitForSelector('.NB-feed-health-row', { timeout: 30000 });
    const rowCount = await page.locator('.NB-feed-health-row').count();
    check('the health page renders at least one subscription row', () => assert.ok(rowCount >= 1));
    await page.locator('.NB-feed-health-row .NB-feed-health-details-toggle').first().click();
    await page.waitForTimeout(300);
    const detail = await page.locator('.NB-feed-health-row .NB-feed-health-details').first().innerText();
    check('the details explain cached full-text verification', () => {
        assert.ok(detail.includes('Cached full text') || detail.includes('已保存全文'), detail.slice(0, 300));
        assert.ok(detail.includes('Full-text fetch') || detail.includes('全文抓取'), detail.slice(0, 300));
    });
    const hasRefresh = await page.locator('.NB-feed-health-row .NB-feed-health-refresh').count();
    check('the details expose a per-feed recovery action', () => assert.ok(hasRefresh >= 1));
    check('the health page has no uncaught errors', () => assert.deepEqual(pageErrors, []));
    const counts = await page.evaluate(() => NEWSBLUR.FulltextJobs.counts({ items: [
        { status: 'saved', retry_class: 'saved' },
        { status: 'existing_fulltext', retry_class: 'saved' },
        { status: 'no_fulltext', retry_class: 'rss_no_better' },
        { status: 'no_fulltext', retry_class: 'unknown' },
    ] }));
    check('full-text job counts do not double-count saved outcomes', () => {
        assert.equal(counts.saved, 1);
        assert.equal(counts.existing_fulltext, 1);
        assert.equal(counts.rss_no_better, 1);
        assert.equal(counts.unknown, 1);
    });
    console.log('R50 browser checks passed: ' + checks);
} finally {
    await browser.close();
}
