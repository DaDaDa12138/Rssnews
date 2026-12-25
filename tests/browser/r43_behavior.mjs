// R43 reader terminal/date/retry checks on the seeded local browser user.
import { createRequire } from 'node:module';
import assert from 'node:assert/strict';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const BASE_URL = (process.env.R43_BASE_URL || process.env.R42_BASE_URL || 'http://127.0.0.1:8091').replace(/\/$/, '');
const USERNAME = process.env.R39_USERNAME || 'r39browser';
const PASSWORD = process.env.R39_PASSWORD || 'r39-browser-password';
const CHROME = process.env.CHROME_PATH || '/usr/bin/chromium';
const FEED_ID = Number(process.env.R39_FEED_ID || 2);
const GUID_B = process.env.R39_GUID_B || 'r37-local-0';
let checks = 0;
const check = (name, fn) => { fn(); checks += 1; console.log('ok - ' + name); };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
// R57-B: refresh and saved-fulltext moved into the toolbar's More disclosure.
const openMore = async () => {
    const toggle = page.locator('.NB-grid-reader-content-toolbar .NB-wb-more-toggle');
    if (await toggle.count() && (await toggle.first().getAttribute('aria-expanded')) !== 'true') {
        await toggle.first().click();
    }
};
let forceMode = 'fail';
const browser = await chromium.launch({ executablePath: CHROME, args: ['--no-sandbox', '--disable-dev-shm-usage'] });
const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
const page = await context.newPage();
const pageErrors = [];
page.on('pageerror', (e) => pageErrors.push(String(e)));
try {
    await page.goto(BASE_URL + '/', { waitUntil: 'domcontentloaded', timeout: 60000 });
    if (await page.locator('input[name="login-username"]').count()) {
        await page.fill('input[name="login-username"]', USERNAME);
        await page.fill('input[name="login-password"]', PASSWORD);
        await page.getByRole('button', { name: 'Log In' }).click();
    }
    await page.waitForFunction(() => window.NEWSBLUR && NEWSBLUR.reader && NEWSBLUR.assets, null, { timeout: 60000 });
    await page.evaluate((id) => NEWSBLUR.reader.open_feed(id, { force: true }), FEED_ID);
    await page.waitForFunction((id) => NEWSBLUR.reader.active_feed === id, FEED_ID, { timeout: 30000 });
    await page.evaluate(() => NEWSBLUR.reader.switch_story_layout('grid'));
    await page.waitForFunction(() => document.querySelectorAll('.NB-grid-card').length > 0, null, { timeout: 30000 });
    const hash = await page.evaluate(({ guid, feedId }) => {
        const s = NEWSBLUR.assets.stories.find((x) => (x.get('story_guid') === guid || x.get('id') === guid) && Number(x.get('story_feed_id')) === Number(feedId));
        return s && s.get('story_hash');
    }, { guid: GUID_B, feedId: FEED_ID });
    assert.ok(hash);
    await page.route('**/rss_feeds/original_text**', async (route) => {
        const url = new URL(route.request().url());
        if (url.searchParams.get('force') !== '1') {
            await route.continue();
            return;
        }
        await sleep(80);
        const body = forceMode === 'fail'
            ? { code: 0, original_text: '', original_text_meta: { status: 'refresh_failed', reason: 'network_error' } }
            : { code: 0, original_text: '<p>R43_RETRY_OK</p>', original_text_meta: { status: 'saved', reason: 'quality_better', quality: { paragraphs: 1, chars: 14 }, fetched_at: '2026-12-21T00:00:00Z' } };
        await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) }).catch(() => {});
    });
    await page.evaluate((h) => NEWSBLUR.app.grid_reader.open(NEWSBLUR.assets.get_story(h)), hash);
    await page.waitForSelector('.NB-grid-reader-story', { timeout: 30000 });
    await page.waitForFunction(() => {
        const text = document.querySelector('.NB-grid-reader-content-status')?.textContent || '';
        return /已保存全文|Saved full text/.test(text) && !/加载已保存全文|Loading saved full text/.test(text);
    }, null, { timeout: 15000 });
    const savedLabel = await page.locator('.NB-grid-reader-content-status').textContent();
    check('saved full text uses a localized Chinese date', () => {
        assert.match(savedLabel || '', /已保存全文/);
        assert.doesNotMatch(savedLabel || '', /\b\d{1,2}\/\d{1,2}\/\d{4}\b/);
        assert.match(savedLabel || '', /\d{4}年\d{1,2}月\d{1,2}日/);
    });
    await page.click('.NB-grid-reader-content-mode[data-content-mode="rss"]');
    await page.waitForFunction(() => document.querySelector('.NB-grid-reader-content-mode[data-content-mode="rss"]')?.getAttribute('aria-pressed') === 'true', null, { timeout: 5000 });
    await page.evaluate(() => NEWSBLUR.app.grid_reader.fetch_fulltext(true));
    await page.waitForFunction(() => {
        const el = document.querySelector('.NB-grid-reader-content-refresh');
        return el && !el.hidden && /重试全文|Retry full text/.test(el.textContent || '');
    }, null, { timeout: 15000 });
    await page.click('.NB-grid-reader-content-mode[data-content-mode="rss"]');
    await page.waitForFunction(() => document.querySelector('.NB-grid-reader-content-mode[data-content-mode="rss"]')?.getAttribute('aria-pressed') === 'true', null, { timeout: 5000 });
    await openMore();
    const retry = await page.evaluate(() => {
        const el = document.querySelector('.NB-grid-reader-content-refresh');
        return { text: el?.textContent, visible: el ? el.getClientRects().length > 0 : false, mode: document.querySelector('.NB-grid-reader-content-mode[aria-pressed="true"]')?.dataset.contentMode };
    });
    check('refresh failure in RSS mode exposes a visible retry action', () => {
        assert.equal(retry.mode, 'rss');
        assert.ok(retry.visible);
        assert.match(retry.text || '', /重试全文|Retry full text/);
    });
    forceMode = 'ok';
    await page.click('.NB-grid-reader-content-refresh');
    await page.waitForFunction(() => /R43_RETRY_OK/.test(document.querySelector('.NB-grid-reader-story')?.textContent || ''), null, { timeout: 15000 });
    check('retry succeeds and replaces the RSS DOM with full text', () => { assert.ok(true); });
    const final = await page.evaluate(() => ({
        status: document.querySelector('.NB-grid-reader-content-status')?.textContent || '',
        refreshText: document.querySelector('.NB-grid-reader-content-refresh')?.textContent || '',
        mode: document.querySelector('.NB-grid-reader-content-mode[aria-pressed="true"]')?.dataset.contentMode,
    }));
    check('successful retry clears failure state and shows saved text', () => {
        assert.equal(final.mode, 'fulltext');
        assert.match(final.status, /已保存全文/);
        assert.match(final.refreshText, /重新获取全文|Refresh full text/);
    });
    check('no uncaught page errors', () => { assert.deepEqual(pageErrors, []); });
    console.log(`${checks} checks passed`);
} finally {
    await browser.close();
}
