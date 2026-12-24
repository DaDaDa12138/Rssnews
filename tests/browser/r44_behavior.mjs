// R44 health workbench lifecycle checks on the seeded local browser user.
import { createRequire } from 'node:module';
import assert from 'node:assert/strict';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const BASE_URL = (process.env.R44_BASE_URL || process.env.R43_BASE_URL || 'http://127.0.0.1:8091').replace(/\/$/, '');
const USERNAME = process.env.R39_USERNAME || 'r39browser';
const PASSWORD = process.env.R39_PASSWORD || 'r39-browser-password';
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
    await page.waitForFunction(() => window.NEWSBLUR && NEWSBLUR.reader && NEWSBLUR.assets, null, { timeout: 60000 });
    const responses = [];
    page.on('response', (r) => { if (/feed-health/.test(r.url())) responses.push(r.url() + ' ' + r.status()); });
    await page.evaluate(() => NEWSBLUR.reader.open_feed_health());
    await page.waitForSelector('.NB-feed-health-row', { timeout: 30000 });
    const rows = await page.evaluate(() => Array.from(document.querySelectorAll('.NB-feed-health-row')).map((row) => ({
        id: row.getAttribute('data-feed-id'),
        lifecycle: ((row.querySelector('.NB-feed-health-lifecycle')?.textContent || '') + ' ' + (row.querySelector('.NB-feed-health-outcome')?.textContent || '')),
        status: row.querySelector('.NB-feed-health-status')?.textContent || '',
    })));
    check('health workbench renders rows with lifecycle data', () => {
        assert.ok(rows.length > 0);
        assert.ok(rows.every((r) => r.id && r.lifecycle));
    });
    check('lifecycle distinguishes attempt, success and current result', () => {
        const text = rows[0].lifecycle;
        assert.match(text, /最近尝试|Last attempt/);
        assert.match(text, /最近成功更新|最后成功|Last successful/);
        assert.match(text, /当前结果|Current result/);
        assert.doesNotMatch(text, /undefined|Invalid Date/);
    });
    check('health request returned 200', () => { assert.ok(responses.length > 0 && responses.every((s) => s.endsWith(' 200')), JSON.stringify(responses)); });
    check('no uncaught page errors', () => { assert.deepEqual(pageErrors, []); });
    console.log(`${checks} checks passed`);
} finally {
    await browser.close();
}
