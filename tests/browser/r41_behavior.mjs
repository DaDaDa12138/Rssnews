// R41 browser behavior checks: bounded table edge cases, reflow after image/font
// load, and same-hash fulltext responses that must not overwrite the shared model.
import { createRequire } from 'node:module';
import assert from 'node:assert/strict';

const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');

const BASE_URL = (process.env.R41_BASE_URL || process.env.R39_BASE_URL || 'http://127.0.0.1:8091').replace(/\/$/, '');
const USERNAME = process.env.R39_USERNAME || 'r37local';
const PASSWORD = process.env.R39_PASSWORD || 'R37localpass!';
const CHROME = process.env.CHROME_PATH || process.env.CHROME_BIN || '/usr/bin/chromium';
const FEED_ID = Number(process.env.R39_FEED_ID || 1);
const GUID_A = process.env.R39_GUID_A || 'r38-complex-layout';
const SHOT = process.env.R41_SHOT || '';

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
    await page.evaluate((feedId) => NEWSBLUR.reader.open_feed(feedId, { force: true }), FEED_ID);
    await page.waitForFunction((feedId) => NEWSBLUR.reader.active_feed === feedId, FEED_ID, { timeout: 30000 });
    await page.evaluate(() => NEWSBLUR.reader.switch_story_layout('grid'));
    await page.waitForFunction(() => document.querySelectorAll('.NB-grid-card').length > 0, null, { timeout: 30000 });
    const hash = await page.evaluate(({ guid, feedId }) => {
        const story = NEWSBLUR.assets.stories.find((item) =>
            (item.get('story_guid') === guid || item.get('id') === guid) &&
            Number(item.get('story_feed_id')) === Number(feedId));
        return story && story.get('story_hash');
    }, { guid: GUID_A, feedId: FEED_ID });
    assert.ok(hash);
    await page.evaluate((h) => NEWSBLUR.app.grid_reader.open(NEWSBLUR.assets.get_story(h)), hash);
    await page.waitForSelector('.NB-grid-reader-story', { timeout: 30000 });
    await page.click('.NB-grid-reader-content-mode[data-content-mode="rss"]');
    await page.waitForFunction(() => document.querySelectorAll('.NB-grid-reader-story table').length >= 10, null, { timeout: 30000 });

    await page.setViewportSize({ width: 390, height: 844 });
    await page.waitForTimeout(400);
    // keep the seeded single-column table visibly wider than the reader; the
    // client strips width styles from feed HTML, so set it after layout.
    await page.evaluate(() => {
        const single = document.querySelector('#r41-single');
        if (single) {
            single.style.width = '700px';
            single.style.minWidth = '700px';
            single.style.maxWidth = 'none';
            NEWSBLUR.app.grid_reader.normalize_tables();
        }
    });
    const edge = await page.evaluate(() => {
        const content = document.querySelector('.NB-grid-reader-story .NB-feed-story-content');
        const label = (id) => [...document.querySelectorAll(`#${id} [data-label]`)].map((e) => e.getAttribute('data-label'));
        const single = document.querySelector('#r41-single');
        const dupOuter = document.querySelector('#r41-dup-outer');
        const dupInner = document.querySelector('#r41-dup-inner');
        return {
            docSW: document.documentElement.scrollWidth,
            inner: innerWidth,
            contentSW: content.scrollWidth,
            contentCW: content.clientWidth,
            labelsRowspan: label('r41-rowspan0'),
            labelsHeaders: label('r41-headers'),
            stackedRowspan: document.querySelector('#r41-rowspan0').classList.contains('NB-grid-table-stacked'),
            nestedStacked: document.querySelectorAll('.NB-grid-table-stacked .NB-grid-table-stacked').length,
            singleWrapped: !!single.closest('.NB-grid-table-scroll-wrap'),
            singleRegion: single.closest('.NB-grid-table-scroll-wrap')?.getAttribute('role'),
            outerStacked: dupOuter.classList.contains('NB-grid-table-stacked'),
            innerStacked: dupInner.classList.contains('NB-grid-table-stacked'),
        };
    });
    check('R41 edge tables do not create page overflow at 390px', () => {
        assert.equal(edge.docSW, edge.inner);
        assert.equal(edge.contentSW, edge.contentCW);
    });
    check('rowspan=0 spans the row group and keeps a visible label', () => {
        assert.ok(edge.stackedRowspan, JSON.stringify(edge));
        assert.ok(edge.labelsRowspan.includes('Group'), JSON.stringify(edge.labelsRowspan));
        assert.ok(edge.labelsRowspan.includes('Key'), JSON.stringify(edge.labelsRowspan));
    });
    check('explicit headers= labels use only this table and ignore duplicate nested ids', () => {
        assert.ok(edge.labelsHeaders.includes('Status'), JSON.stringify(edge.labelsHeaders));
        assert.ok(edge.labelsHeaders.includes('Name'), JSON.stringify(edge.labelsHeaders));
        assert.ok(edge.outerStacked);
        assert.ok(!edge.innerStacked);
        assert.equal(edge.nestedStacked, 0);
    });
    check('a one-column wide table gets a labelled local scroll region', () => {
        assert.ok(edge.singleWrapped, JSON.stringify(edge));
        assert.equal(edge.singleRegion, 'region');
    });

    // The table is already normalized; remove the wrapper and verify an image
    // load event triggers the delegated re-measure path.
    await page.evaluate(() => {
        const table = document.querySelector('#r41-single');
        const wrap = table.closest('.NB-grid-table-scroll-wrap');
        if (wrap) wrap.replaceWith(table);
    });
    await page.waitForTimeout(50);
    await page.evaluate(() => {
        const img = new Image();
        img.alt = 'r41-load-probe';
        img.src = 'data:image/svg+xml,%3Csvg xmlns=%22http://www.w3.org/2000/svg%22 width=%22120%22 height=%22120%22%3E%3Crect width=%22120%22 height=%22120%22 fill=%22%2306c%22/%3E%3C/svg%3E';
        const content = document.querySelector('.NB-grid-reader-story .NB-feed-story-content');
        content.appendChild(img);
    });
    await page.waitForTimeout(400);
    const afterLoad = await page.evaluate(() => !!document.querySelector('#r41-single').closest('.NB-grid-table-scroll-wrap'));
    check('image load re-measures table overflow', () => { assert.ok(afterLoad); });

    // Same-hash assetmodel race: force (slow) and cached-only (fast) overlap,
    // and cached-only (slow) must not overwrite a newer force response.
    await page.route('**/rss_feeds/original_text**', async (route) => {
        const url = new URL(route.request().url());
        const force = url.searchParams.get('force') === '1';
        const delay = force ? 700 : 80;
        await new Promise((resolve) => setTimeout(resolve, delay));
        await route.fulfill({
            status: 200,
            contentType: 'application/json',
            body: JSON.stringify({
                code: 0,
                original_text: `<p>${force ? 'R41_FRESH_FORCE' : 'R41_STALE_CACHED'}</p>`,
                original_text_meta: { status: 'saved', reason: 'test', candidate: { chars: 18 } },
            }),
        }).catch(() => {});
    });
    const race1 = await page.evaluate((h) => new Promise((resolve) => {
        const done = [];
        NEWSBLUR.assets.fetch_original_text(h, () => { done.push('force'); if (done.length === 2) resolve(done); }, null, { force: true });
        setTimeout(() => NEWSBLUR.assets.fetch_original_text(h, () => { done.push('cached'); if (done.length === 2) resolve(done); }, null, { cached_only: true }), 20);
    }), hash);
    const model1 = await page.evaluate((h) => NEWSBLUR.assets.get_story(h).get('original_text'), hash);
    check('slow force response wins over later cached-only response', () => {
        assert.equal(race1.length, 2);
        assert.match(model1, /R41_FRESH_FORCE/);
        assert.doesNotMatch(model1, /R41_STALE_CACHED/);
    });

    await page.unroute('**/rss_feeds/original_text**');
    await page.route('**/rss_feeds/original_text**', async (route) => {
        const url = new URL(route.request().url());
        const force = url.searchParams.get('force') === '1';
        const delay = force ? 80 : 700;
        await new Promise((resolve) => setTimeout(resolve, delay));
        await route.fulfill({
            status: 200,
            contentType: 'application/json',
            body: JSON.stringify({
                code: 0,
                original_text: `<p>${force ? 'R41_NEWER_FORCE' : 'R41_LATE_CACHED'}</p>`,
                original_text_meta: { status: 'saved', reason: 'test', candidate: { chars: 18 } },
            }),
        }).catch(() => {});
    });
    const race2 = await page.evaluate((h) => new Promise((resolve) => {
        const done = [];
        NEWSBLUR.assets.fetch_original_text(h, () => { done.push('cached'); if (done.length === 2) resolve(done); }, null, { cached_only: true });
        setTimeout(() => NEWSBLUR.assets.fetch_original_text(h, () => { done.push('force'); if (done.length === 2) resolve(done); }, null, { force: true }), 20);
    }), hash);
    const model2 = await page.evaluate((h) => NEWSBLUR.assets.get_story(h).get('original_text'), hash);
    check('late cached response cannot overwrite a newer force response', () => {
        assert.equal(race2.length, 2);
        assert.match(model2, /R41_NEWER_FORCE/);
        assert.doesNotMatch(model2, /R41_LATE_CACHED/);
    });

    const healthPage = await context.newPage();
    const healthErrors = [];
    healthPage.on('pageerror', (error) => healthErrors.push(String(error)));
    await healthPage.goto(BASE_URL + '/', { waitUntil: 'domcontentloaded', timeout: 60000 });
    await healthPage.evaluate(() => new NEWSBLUR.ReaderFeedHealth());
    await healthPage.waitForSelector('.NB-feed-health-row', { timeout: 30000 });
    const healthRow = healthPage.locator('.NB-feed-health-row').filter({ hasText: 'R39 Browser Feed' }).first();
    await healthRow.waitFor({ timeout: 15000 });
    const quick = await healthRow.evaluate((el) => ({
        summary: el.querySelector('.NB-feed-health-parser-summary')?.textContent || '',
        detailsVisible: (() => {
            const line = el.querySelector('.NB-feed-health-parser-line');
            return !!(line && line.getClientRects().length);
        })(),
    }));
    check('concise parser status is visible before opening technical details', () => {
        assert.match(quick.summary, /影子对比/);
        assert.match(quick.summary, /Rust 解析成功/);
        assert.match(quick.summary, /Python 写入/);
        assert.match(quick.summary, /入库成功/);
        assert.equal(quick.detailsVisible, false);
    });
    check('parser paths/sha stay in expandable technical details', () => {
        assert.doesNotMatch(quick.summary, /sha256/i);
        assert.doesNotMatch(quick.summary, /解析器检查/);
    });
    check('health page has no uncaught errors', () => { assert.deepEqual(healthErrors, []); });
    await healthPage.close();

    if (SHOT) await page.screenshot({ path: SHOT, fullPage: false });
    check('no uncaught page errors', () => { assert.deepEqual(pageErrors, []); });
} finally {
    await browser.close();
}
console.log(`${checks} checks passed`);
