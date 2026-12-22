// R46: unified normal/grid content controls and stable dark theme.
import { createRequire } from 'node:module';
import assert from 'node:assert/strict';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const BASE_URL = (process.env.R46_BASE_URL || process.env.R39_BASE_URL || 'http://127.0.0.1:8091').replace(/\/$/, '');
const USERNAME = process.env.R46_USERNAME || process.env.R39_USERNAME || 'r37local';
const PASSWORD = process.env.R46_PASSWORD || process.env.R39_PASSWORD || 'R37localpass!';
const CHROME = process.env.CHROME_PATH || '/usr/bin/chromium';
const FEED_ID = Number(process.env.R46_FEED_ID || process.env.R39_FEED_ID || 2);
let checks = 0;
const check = (name, fn) => { fn(); checks += 1; console.log('ok - ' + name); };
const browser = await chromium.launch({ executablePath: CHROME, args: ['--no-sandbox', '--disable-dev-shm-usage'] });
const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, locale: 'zh-CN' });
const page = await context.newPage();
const pageErrors = [];
page.on('pageerror', (e) => pageErrors.push(String(e)));
async function settleTheme() {
    await page.waitForFunction(() => !document.body.classList.contains('NB-theme-transitioning'), null, { timeout: 5000 }).catch(() => {});
    await page.waitForTimeout(150);
}
try {
    await page.goto(BASE_URL + '/', { waitUntil: 'domcontentloaded', timeout: 60000 });
    if (await page.locator('input[name="login-username"]').count()) {
        await page.fill('input[name="login-username"]', USERNAME);
        await page.fill('input[name="login-password"]', PASSWORD);
        await page.locator('input[name="login-password"]').press('Enter');
    }
    await page.waitForFunction(() => window.NEWSBLUR && NEWSBLUR.reader && NEWSBLUR.assets, null, { timeout: 60000 });
    await page.evaluate((feedId) => NEWSBLUR.reader.open_feed(feedId, { force: true }), FEED_ID);
    await page.waitForFunction((feedId) => NEWSBLUR.reader.active_feed === feedId, FEED_ID, { timeout: 30000 });
    await page.evaluate(() => NEWSBLUR.reader.switch_story_layout('split'));
    await page.waitForSelector('.NB-feed-story-title', { timeout: 30000 });
    await page.locator('.NB-feed-story-title').first().click();
    await page.waitForSelector('.NB-story-content-toolbar', { timeout: 30000 });
    const toolbar = await page.evaluate(() => {
        const bar = document.querySelector('.NB-story-content-toolbar');
        return {
            visible: !!bar && bar.offsetParent !== null,
            modes: Array.from(bar.querySelectorAll('.NB-story-content-mode')).map((b) => b.textContent.trim()),
            rss: !!bar.querySelector('.NB-story-content-mode[data-content-mode="rss"]'),
            fulltext: !!bar.querySelector('.NB-story-content-mode[data-content-mode="fulltext"]'),
            saved: !!bar.querySelector('.NB-story-content-saved'),
            refresh: !!bar.querySelector('.NB-story-content-refresh'),
        };
    });
    check('normal reader exposes the same RSS/fulltext/saved/refresh toolbar', () => {
        assert.ok(toolbar.visible);
        assert.ok(toolbar.rss && toolbar.fulltext && toolbar.saved && toolbar.refresh);
        assert.ok(toolbar.modes.join(' ').match(/RSS 摘要|RSS summary/));
        assert.ok(toolbar.modes.join(' ').match(/全文|Full text/));
    });
    const before = await page.evaluate(() => ({
        text: (document.querySelector('.NB-feed-story[data-nb-story-hash] .NB-feed-story-content')?.innerText || '').slice(0, 80),
        status: document.querySelector('.NB-story-content-status')?.textContent || '',
    }));
    await page.locator('.NB-story-content-mode[data-content-mode="fulltext"]').first().click();
    await page.waitForTimeout(1200);
    const after = await page.evaluate(() => ({
        pressed: document.querySelector('.NB-story-content-mode[aria-pressed="true"]')?.textContent.trim() || '',
        status: document.querySelector('.NB-story-content-status')?.textContent || '',
        refreshHidden: document.querySelector('.NB-story-content-refresh')?.hidden,
        errors: document.querySelector('.NB-story-content-status')?.textContent || '',
    }));
    check('fulltext click has one visible terminal state and never silently becomes RSS', () => {
        assert.ok(after.pressed.length > 0);
        assert.ok(after.status.length > 0);
        assert.ok(after.pressed.match(/全文|Full text|RSS 摘要|RSS summary/));
        assert.doesNotMatch(after.status, /undefined|Invalid Date/);
        assert.ok(before.text.length > 0);
    });
    await page.evaluate(() => NEWSBLUR.reader.switch_theme('dark'));
    await settleTheme();
    const dark = await page.evaluate(() => {
        const el = document.querySelector('.NB-feed-story-content');
        const color = el ? getComputedStyle(el).color : '';
        const body = document.body;
        return { dark: body.classList.contains('NB-dark'), transitioning: body.classList.contains('NB-theme-transitioning'), color, text: (el?.innerText || '').slice(0, 80) };
    });
    check('dark theme is stable before evidence capture', () => {
        assert.ok(dark.dark && !dark.transitioning);
        const m = dark.color.match(/\d+/g) || [];
        assert.ok(m.length >= 3 && Number(m[0]) > 140, JSON.stringify(dark));
        assert.ok(dark.text.length > 0);
    });
    await page.evaluate(() => NEWSBLUR.reader.switch_theme('light'));
    await settleTheme();
    check('no uncaught page errors', () => assert.deepEqual(pageErrors, []));
    console.log(checks + ' checks passed');
} finally {
    await browser.close();
}
