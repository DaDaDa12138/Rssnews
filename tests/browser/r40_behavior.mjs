// R40 browser behavior checks: feed-health parser diagnostics, i18n, dark and
// 390px layout. Requires R40_BROWSER_SEED=1 and playwright-core.
import { createRequire } from 'node:module';
import assert from 'node:assert/strict';

const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');

const BASE_URL = (process.env.R40_BASE_URL || process.env.R39_BASE_URL || 'http://127.0.0.1:8091').replace(/\/$/, '');
const USERNAME = process.env.R39_USERNAME || 'r37local';
const PASSWORD = process.env.R39_PASSWORD || 'R37localpass!';
const CHROME = process.env.CHROME_PATH || process.env.CHROME_BIN || '/usr/bin/chromium';
const SHOT = process.env.R40_SHOT || '';

let checks = 0;
const check = (name, fn) => { fn(); checks += 1; console.log('ok - ' + name); };

const browser = await chromium.launch({ executablePath: CHROME, args: ['--no-sandbox', '--disable-dev-shm-usage'] });
const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
const page = await context.newPage();
const pageErrors = [];
page.on('pageerror', (error) => pageErrors.push(String(error)));

try {
    await page.goto(BASE_URL + '/', { waitUntil: 'domcontentloaded', timeout: 60000 });
    if (await page.locator('input[name="login-username"]').count()) {
        await page.fill('input[name="login-username"]', USERNAME);
        await page.fill('input[name="login-password"]', PASSWORD);
        await page.getByRole('button', { name: 'Log In' }).click();
    }
    await page.waitForFunction(() => window.NEWSBLUR && NEWSBLUR.reader && NEWSBLUR.assets, null, { timeout: 60000 });
    await page.evaluate(() => new NEWSBLUR.ReaderFeedHealth());
    await page.waitForSelector('.NB-feed-health-row', { timeout: 30000 });
    const row = page.locator('.NB-feed-health-row').filter({ hasText: 'R39 Browser Feed' }).first();
    await row.locator('.NB-feed-health-details-toggle').click();
    await row.locator('.NB-feed-health-parser-line').waitFor({ timeout: 10000 });
    const desktop = await row.evaluate((el) => {
        const line = el.querySelector('.NB-feed-health-parser-line');
        const meta = el.querySelector('.NB-feed-health-parser-meta');
        const modal = el.closest('.NB-modal');
        return {
            line: line ? line.textContent : '',
            meta: meta ? meta.textContent : '',
            modalSW: modal ? modal.scrollWidth : 0,
            modalCW: modal ? modal.clientWidth : 0,
            docSW: document.documentElement.scrollWidth,
            inner: innerWidth,
        };
    });
    check('health details show actual parser, parity, ingest and check identity', () => {
        assert.match(desktop.line, /影子对比/);
        assert.match(desktop.line, /Rust 解析成功/);
        assert.match(desktop.line, /入库成功/);
        assert.match(desktop.meta, /解析器检查/);
        assert.match(desktop.meta, /实际刷新/);
        assert.match(desktop.meta, /sha256/);
    });
    check('desktop health modal has no horizontal overflow', () => {
        assert.equal(desktop.docSW, desktop.inner);
        assert.ok(desktop.modalSW <= desktop.modalCW + 1, JSON.stringify(desktop));
    });

    await page.setViewportSize({ width: 390, height: 844 });
    await page.waitForTimeout(350);
    const mobile = await row.evaluate((el) => {
        const modal = el.closest('.NB-modal');
        return {
            docSW: document.documentElement.scrollWidth,
            inner: innerWidth,
            modalSW: modal ? modal.scrollWidth : 0,
            modalCW: modal ? modal.clientWidth : 0,
            lineWidth: el.querySelector('.NB-feed-health-parser-line').getBoundingClientRect().width,
        };
    });
    check('390px health modal stays inside the viewport', () => {
        assert.equal(mobile.docSW, mobile.inner);
        assert.ok(mobile.modalSW <= mobile.modalCW + 1, JSON.stringify(mobile));
        assert.ok(mobile.lineWidth > 0);
    });

    const lightColor = await row.evaluate((el) => getComputedStyle(el).color);
    await page.evaluate(() => document.body.classList.add('NB-dark'));
    await page.waitForTimeout(500);
    const darkColor = await row.evaluate((el) => getComputedStyle(el).color);
    check('health details have a distinct dark theme', () => { assert.notEqual(lightColor, darkColor); });
    check('no page errors', () => { assert.deepEqual(pageErrors, []); });

    if (SHOT) await page.screenshot({ path: SHOT, fullPage: false });
} finally {
    await browser.close();
}
console.log(`${checks} checks passed`);
