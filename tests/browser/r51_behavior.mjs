// R51: feed-health details must not duplicate the refresh action, and the
// RSS-no-better full-text outcome is a neutral success, not a red failure.
import { createRequire } from 'node:module';
import assert from 'node:assert/strict';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const BASE_URL = (process.env.R51_BASE_URL || process.env.R50_BASE_URL || process.env.R39_BASE_URL || 'http://127.0.0.1:8091').replace(/\/$/, '');
const USERNAME = process.env.R51_USERNAME || process.env.R50_USERNAME || process.env.R39_USERNAME || 'r37local';
const PASSWORD = process.env.R51_PASSWORD || process.env.R50_PASSWORD || process.env.R39_PASSWORD || 'R37localpass!';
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
    const row = page.locator('.NB-feed-health-row').first();
    const rowText = await row.innerText();
    check('health row exposes a fetch-attempt line', () => {
        assert.ok(rowText.includes('最近抓取尝试') || rowText.includes('最近尝试') || rowText.includes('Last fetch attempt'), rowText.slice(0, 500));
    });
    await row.locator('.NB-feed-health-details-toggle').click();
    await page.waitForTimeout(250);
    const detailRefresh = await row.locator('.NB-feed-health-details .NB-feed-health-refresh').count();
    check('health details do not repeat the refresh action', () => {
        assert.equal(detailRefresh, 0);
    });
    const badge = await page.evaluate(() => {
        NEWSBLUR.FulltextJobs.render({
            job_id: 'r51-neutral-test', state: 'done', items: [{
                status: 'no_fulltext', retry_class: 'rss_no_better', title: 'RSS enough',
                feed_id: 1, feed_title: 'Feed', reason: 'quality_not_better'
            }]
        });
        const node = document.querySelector('.NB-fulltext-job-rss_no_better .NB-fulltext-job-status');
        if (!node) return null;
        return { text: node.textContent, color: getComputedStyle(node).color };
    });
    check('RSS-no-better renders as a neutral outcome', () => {
        assert.ok(badge, 'missing neutral badge');
        assert.notEqual(badge.color, 'rgb(179, 38, 30)');
    });
    check('the health page has no uncaught errors', () => assert.deepEqual(pageErrors, []));
    console.log('R51 browser checks passed: ' + checks);
} finally {
    await browser.close();
}
