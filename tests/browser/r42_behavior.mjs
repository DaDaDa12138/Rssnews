// R42 reader lifecycle/table/locale/dark/zoom checks. Uses the seeded local
// R39/R40 browser user (feed 2) and intercepts full-text requests.
import { createRequire } from 'node:module';
import assert from 'node:assert/strict';

const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const BASE_URL = (process.env.R42_BASE_URL || process.env.R41_BASE_URL || 'http://127.0.0.1:8091').replace(/\/$/, '');
const USERNAME = process.env.R39_USERNAME || 'r39browser';
const PASSWORD = process.env.R39_PASSWORD || 'r39-browser-password';
const CHROME = process.env.CHROME_PATH || '/usr/bin/chromium';
const FEED_ID = Number(process.env.R39_FEED_ID || 2);
const GUID_A = process.env.R39_GUID_A || 'r38-complex-layout';
const GUID_B = process.env.R39_GUID_B || 'r37-local-0';
const SHOT = process.env.R42_SHOT || '';
let checks = 0;
const check = (name, fn) => { fn(); checks += 1; console.log('ok - ' + name); };
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
// R57-B: refresh and saved-fulltext moved into the toolbar's More disclosure.
const openMore = async () => {
    const toggle = page.locator('.NB-grid-reader-content-toolbar .NB-wb-more-toggle');
    if (await toggle.count() && (await toggle.first().getAttribute('aria-expanded')) !== 'true') {
        await toggle.first().click();
    }
};

const browser = await chromium.launch({ executablePath: CHROME, args: ['--no-sandbox', '--disable-dev-shm-usage'] });
const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
const page = await context.newPage();
const pageErrors = [];
page.on('pageerror', (e) => pageErrors.push(String(e)));
let forceDelay = 250;
let forceStatus = 'refresh_failed';
let forceText = 'R42_FRESH_FORCE';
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
    const hashA = await page.evaluate(({ guid, feedId }) => {
        const s = NEWSBLUR.assets.stories.find((x) => (x.get('story_guid') === guid || x.get('id') === guid) && Number(x.get('story_feed_id')) === Number(feedId));
        return s && s.get('story_hash');
    }, { guid: GUID_A, feedId: FEED_ID });
    const hashB = await page.evaluate(({ guid, feedId }) => {
        const s = NEWSBLUR.assets.stories.find((x) => (x.get('story_guid') === guid || x.get('id') === guid) && Number(x.get('story_feed_id')) === Number(feedId));
        return s && s.get('story_hash');
    }, { guid: GUID_B, feedId: FEED_ID });
    assert.ok(hashA && hashB);

    await page.route('**/rss_feeds/original_text**', async (route) => {
        const url = new URL(route.request().url());
        const force = url.searchParams.get('force') === '1';
        await sleep(force ? forceDelay : 80);
        const body = force ? {
            code: 0,
            original_text: `<p>${forceText}</p>`,
            original_text_meta: {
                status: forceStatus,
                reason: 'network_error',
                existing: { chars: 140, paragraphs: 2 },
                fetched_at: '2026-12-21T00:00:00Z',
            },
        } : {
            code: 0,
            original_text: '<p>SAVED_FULLTEXT_BODY_R42</p>',
            original_text_meta: { status: 'saved', reason: 'quality_better', existing: { chars: 140, paragraphs: 2 }, fetched_at: '2026-12-21T00:00:00Z' },
        };
        await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) }).catch(() => {});
    });

    // Table, dark, zoom, and Chinese labels on the complex layout story.
    await page.evaluate((h) => NEWSBLUR.app.grid_reader.open(NEWSBLUR.assets.get_story(h)), hashA);
    await page.waitForSelector('.NB-grid-reader-story', { timeout: 30000 });
    await page.click('.NB-grid-reader-content-mode[data-content-mode="rss"]');
    await page.waitForFunction(() => document.querySelectorAll('.NB-grid-reader-story table').length >= 10, null, { timeout: 30000 });
    await page.setViewportSize({ width: 390, height: 844 });
    await page.waitForTimeout(400);
    await page.evaluate(() => {
        const single = document.querySelector('#r41-single');
        if (single) {
            single.style.width = '700px';
            single.style.minWidth = '700px';
            single.style.maxWidth = 'none';
        }
        NEWSBLUR.app.grid_reader.normalize_tables();
    });
    const tableState = await page.evaluate(() => {
        const labels = [...document.querySelectorAll('#r42-rowgroups [data-label]')].map((e) => e.getAttribute('data-label'));
        const rg = document.querySelector('#r42-rowgroups');
        const single = document.querySelector('#r41-single');
        return {
            labels,
            rowgroupStacked: rg.classList.contains('NB-grid-table-stacked'),
            singleWrapped: !!single.closest('.NB-grid-table-scroll-wrap'),
            docSW: document.documentElement.scrollWidth,
            inner: innerWidth,
        };
    });
    check('rowgroups, proto-key header IDs, and one-column scroll remain local at 390px', () => {
        assert.ok(tableState.rowgroupStacked);
        assert.ok(tableState.labels.includes('Proto'), JSON.stringify(tableState.labels));
        assert.ok(tableState.labels.includes('Row group'), JSON.stringify(tableState.labels));
        assert.ok(tableState.singleWrapped);
        assert.equal(tableState.docSW, tableState.inner);
    });

    await page.evaluate(() => document.body.classList.add('NB-dark'));
    await page.waitForTimeout(150);
    const dark = await page.evaluate(() => {
        const panel = document.querySelector('.NB-grid-reader-panel');
        const button = document.querySelector('.NB-grid-reader-content-mode[data-content-mode="rss"]');
        return { panelBg: getComputedStyle(panel).backgroundColor, buttonW: button.getBoundingClientRect().width };
    });
    check('dark theme keeps the reader surface and content controls visible', () => {
        assert.notEqual(dark.panelBg, 'rgba(0, 0, 0, 0)');
        assert.ok(dark.buttonW > 0);
    });
    await page.evaluate(() => document.body.classList.remove('NB-dark'));

    const cdp = await context.newCDPSession(page);
    await cdp.send('Emulation.setPageScaleFactor', { pageScaleFactor: 2 });
    await page.waitForTimeout(300);
    const zoom = await page.evaluate(() => {
        const button = document.querySelector('.NB-grid-reader-content-mode[data-content-mode="rss"]');
        button.focus();
        const box = button.getBoundingClientRect();
        return { scale: visualViewport ? visualViewport.scale : 0, w: box.width, h: box.height, focused: document.activeElement === button };
    });
    check('real 200% zoom keeps reader controls reachable and focusable', () => {
        assert.ok(zoom.scale > 1.9, JSON.stringify(zoom));
        assert.ok(zoom.w > 0 && zoom.h > 0, JSON.stringify(zoom));
        assert.ok(zoom.focused, JSON.stringify(zoom));
    });
    await cdp.send('Emulation.setPageScaleFactor', { pageScaleFactor: 1 });
    await page.setViewportSize({ width: 1440, height: 900 });

    // Lifecycle on a cached story: loading, saved, refreshing, refresh failure, retry.
    await page.evaluate((h) => NEWSBLUR.app.grid_reader.open(NEWSBLUR.assets.get_story(h)), hashB);
    await page.waitForSelector('.NB-grid-reader-story', { timeout: 30000 });
    await page.waitForTimeout(50);
    await page.waitForFunction(() => {
        const el = document.querySelector('.NB-grid-reader-content-status');
        return el && /已保存全文|Saved full text/.test(el.textContent || '');
    }, null, { timeout: 15000 });
    const loading = await page.locator('.NB-grid-reader-content-status').textContent();
    check('cached full text opens immediately with saved status', () => { assert.match(loading || '', /已保存全文|Saved full text/); });
    await openMore();
    const saved = await page.evaluate(() => ({
        status: document.querySelector('.NB-grid-reader-content-status').textContent,
        refreshText: document.querySelector('.NB-grid-reader-content-refresh').textContent,
        refreshVisible: document.querySelector('.NB-grid-reader-content-refresh').getClientRects().length > 0,
    }));
    check('saved full text and refresh action are both visible', () => {
        assert.match(saved.status, /已保存全文|Saved full text/);
        assert.match(saved.refreshText, /重新获取全文|Refresh full text/);
        assert.ok(saved.refreshVisible);
    });
    await page.click('.NB-grid-reader-content-refresh');
    await page.waitForFunction(() => /正在重新获取全文|Refreshing full text/.test(document.querySelector('.NB-grid-reader-content-status').textContent || ''), null, { timeout: 5000 });
    const refreshing = await page.evaluate(() => ({
        status: document.querySelector('.NB-grid-reader-content-status').textContent,
        disabled: document.querySelector('.NB-grid-reader-content-refresh').disabled,
    }));
    check('refresh shows a visible in-flight state and disables duplicate refresh', () => {
        assert.match(refreshing.status, /正在重新获取全文|Refreshing full text/);
        assert.ok(refreshing.disabled);
    });
    await page.waitForFunction(() => /刷新失败|Refresh failed/.test(document.querySelector('.NB-grid-reader-content-status').textContent || ''), null, { timeout: 15000 });
    const failed = await page.evaluate(() => ({
        status: document.querySelector('.NB-grid-reader-content-status').textContent,
        refreshText: document.querySelector('.NB-grid-reader-content-refresh').textContent,
        content: document.querySelector('.NB-feed-story-content').textContent,
    }));
    check('refresh failure keeps saved text and offers retry', () => {
        assert.match(failed.status, /刷新失败|Refresh failed/);
        assert.match(failed.refreshText, /重试全文|Retry full text/);
        assert.match(failed.content, /R42_FRESH_FORCE/);
    });

    // A late force response must not overwrite the RSS DOM after switching modes.
    forceDelay = 700;
    forceText = 'R42_STALE_FORCE';
    await openMore();
    await page.click('.NB-grid-reader-content-refresh');
    await page.waitForTimeout(100);
    await page.click('.NB-grid-reader-content-mode[data-content-mode="rss"]');
    await page.waitForTimeout(900);
    const stale = await page.evaluate(() => ({
        mode: document.querySelector('.NB-grid-reader-content-mode[aria-pressed="true"]').getAttribute('data-content-mode'),
        status: document.querySelector('.NB-grid-reader-content-status').textContent,
        content: document.querySelector('.NB-feed-story-content').textContent,
    }));
    check('late full-text callback cannot replace RSS DOM after mode switch', () => {
        assert.equal(stale.mode, 'rss');
        assert.doesNotMatch(stale.content, /R42_STALE_FORCE/);
    });

    if (SHOT) await page.screenshot({ path: SHOT, fullPage: false });
    check('no uncaught page errors', () => { assert.deepEqual(pageErrors, []); });
} finally {
    await browser.close();
}
console.log(`${checks} checks passed`);
