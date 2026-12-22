// R45 health contract and local wide-table keyboard scroll checks.
import { createRequire } from 'node:module';
import assert from 'node:assert/strict';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const BASE_URL = (process.env.R45_BASE_URL || process.env.R39_BASE_URL || 'http://127.0.0.1:8091').replace(/\/$/, '');
const USERNAME = process.env.R45_USERNAME || process.env.R39_USERNAME || 'r37local';
const PASSWORD = process.env.R45_PASSWORD || process.env.R39_PASSWORD || 'R37localpass!';
const CHROME = process.env.CHROME_PATH || '/usr/bin/chromium';
const FEED_ID = Number(process.env.R45_FEED_ID || process.env.R39_FEED_ID || 1);
const GUID = process.env.R45_GUID || 'r38-complex-layout';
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
    await page.evaluate(() => NEWSBLUR.reader.open_feed_health());
    await page.waitForSelector('.NB-feed-health-row', { timeout: 30000 });
    const rows = await page.evaluate(() => Array.from(document.querySelectorAll('.NB-feed-health-row')).map((row) => ({
        id: row.getAttribute('data-feed-id'),
        lifecycle: row.querySelector('.NB-feed-health-lifecycle')?.textContent || '',
        outcome: row.querySelector('.NB-feed-health-outcome')?.textContent || '',
        status: row.querySelector('.NB-feed-health-status')?.textContent || '',
        button: !!row.querySelector('.NB-feed-health-refresh'),
    })));
    console.log(JSON.stringify(rows.slice(0, 5)));
    check('health rows expose lifecycle and outcome contract', () => {
        assert.ok(rows.length > 0);
        assert.ok(rows.every((r) => r.id && r.lifecycle && r.outcome && r.button));
        assert.match(rows[0].outcome, /最近内容入库|最近内容写入|Last content ingest/);
        assert.match(rows[0].outcome, /下一步|Next:/);
        assert.doesNotMatch(rows[0].lifecycle + rows[0].outcome, /undefined|Invalid Date/);
    });
    const target = rows.find((r) => r.status.includes('正常') || r.status.includes('OK')) || rows[0];
    const before = await page.evaluate((id) => document.querySelector(`.NB-feed-health-row[data-feed-id="${id}"] .NB-feed-health-lifecycle`)?.textContent || '', target.id);
    await page.click(`.NB-feed-health-row[data-feed-id="${target.id}"] .NB-feed-health-refresh`);
    await page.waitForFunction((id) => {
        const el = document.querySelector(`.NB-feed-health-row[data-feed-id="${id}"] .NB-feed-health-refresh-status`);
        return el && /done|failed|完成|失败/.test(el.getAttribute('data-state') || '') ;
    }, target.id, { timeout: 120000 });
    const after = await page.evaluate((id) => {
        const row = document.querySelector(`.NB-feed-health-row[data-feed-id="${id}"]`);
        const status = row?.querySelector('.NB-feed-health-refresh-status');
        return { state: status?.getAttribute('data-state') || '', text: status?.textContent || '', lifecycle: row?.querySelector('.NB-feed-health-lifecycle')?.textContent || '' };
    }, target.id);
    check('single-feed refresh reaches an explicit terminal state without stale text', () => {
        assert.match(after.state, /done|failed/);
        assert.ok(after.text.length > 0);
        assert.doesNotMatch(after.lifecycle + after.text, /undefined|Invalid Date|Refreshing…|刷新中/);
    });
    await page.setViewportSize({ width: 390, height: 844 });
    await page.waitForTimeout(300);
    const narrow = await page.evaluate(() => ({ sw: document.documentElement.scrollWidth, iw: innerWidth }));
    check('health workbench has no page-level horizontal overflow at 390px', () => { assert.ok(narrow.sw <= narrow.iw + 1, JSON.stringify(narrow)); });

    // Wide-table local scroll and keyboard contract on a real reader story.
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.evaluate(() => { if (window.jQuery && jQuery.modal && jQuery.modal.close) jQuery.modal.close(); });
    await page.waitForTimeout(300);
    await page.evaluate((feedId) => NEWSBLUR.reader.open_feed(feedId, { force: true }), FEED_ID);
    await page.waitForFunction((feedId) => NEWSBLUR.reader.active_feed === feedId, FEED_ID, { timeout: 30000 });
    await page.evaluate(() => NEWSBLUR.reader.switch_story_layout('grid'));
    await page.waitForFunction(() => document.querySelectorAll('.NB-grid-card').length > 0, null, { timeout: 30000 });
    const hash = await page.evaluate(({ guid, feedId }) => {
        const story = NEWSBLUR.assets.stories.find((item) => (item.get('story_guid') === guid || item.get('id') === guid) && Number(item.get('story_feed_id')) === Number(feedId));
        return story && story.get('story_hash');
    }, { guid: GUID, feedId: FEED_ID });
    assert.ok(hash, 'seeded wide-table story missing');
    await page.evaluate((h) => NEWSBLUR.app.grid_reader.open(NEWSBLUR.assets.get_story(h)), hash);
    await page.waitForSelector('.NB-grid-reader-story', { timeout: 30000 });
    await page.waitForFunction(() => document.querySelector('.NB-grid-reader-story .NB-feed-story-content'), null, { timeout: 30000 });
    await page.setViewportSize({ width: 390, height: 844 });
    await page.waitForTimeout(300);
    const scroll = await page.evaluate(() => {
        const content = document.querySelector('.NB-grid-reader-story .NB-feed-story-content');
        const table = document.createElement('table');
        table.id = 'r45-wide-table';
        table.style.width = '900px';
        table.style.minWidth = '900px';
        const tr = document.createElement('tr');
        for (let i = 0; i < 8; i++) { const td = document.createElement('td'); td.textContent = 'wide-column-' + i + '-value'; tr.appendChild(td); }
        table.appendChild(tr);
        content.appendChild(table);
        if (NEWSBLUR.app.grid_reader.normalize_tables) NEWSBLUR.app.grid_reader.normalize_tables();
        const wrap = table.closest('.NB-grid-table-scroll-wrap');
        if (!wrap) return { wrapped: false };
        wrap.focus();
        const before = wrap.scrollLeft;
        return { wrapped: true, role: wrap.getAttribute('role'), tabindex: wrap.getAttribute('tabindex'), clientWidth: wrap.clientWidth, scrollWidth: wrap.scrollWidth, before, docSW: document.documentElement.scrollWidth, inner: innerWidth };
    });
    await page.keyboard.press('ArrowRight');
    await page.waitForTimeout(150);
    scroll.after = await page.evaluate(() => document.querySelector('#r45-wide-table').closest('.NB-grid-table-scroll-wrap').scrollLeft);
    check('wide table is a focusable local scroll region with keyboard scrolling', () => {
        assert.ok(scroll.wrapped, JSON.stringify(scroll));
        assert.ok(scroll.scrollWidth > scroll.clientWidth, JSON.stringify(scroll));
        assert.ok(scroll.docSW <= scroll.inner + 1, JSON.stringify(scroll));
        assert.ok(scroll.role === 'region' || scroll.role === 'group', JSON.stringify(scroll));
        assert.ok(scroll.tabindex === '0' || scroll.tabindex === 0, JSON.stringify(scroll));
        assert.ok(scroll.after > scroll.before, JSON.stringify(scroll));
    });

    // Reader fulltext: one terminal callback, failure leaves the model intact,
    // and an explicit retry gets a new request id and applies fresh content.
    // Close the split reader first so a stale normal-view detail cannot
    // re-render while the direct asset request is under test.
    await page.evaluate(() => { NEWSBLUR.reader.switch_story_layout('list'); });
    await page.waitForTimeout(300);
    let fulltextCalls = 0;
    let allowFulltextSuccess = false;
    await page.route('**/rss_feeds/original_text**', async (route) => {
        fulltextCalls += 1;
        if (!allowFulltextSuccess) {
            await route.fulfill({ status: 500, contentType: 'application/json', body: JSON.stringify({ failed: true }) });
        } else {
            await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({
                code: 0,
                original_text: '<p>R45_RETRY_OK</p>',
                original_text_meta: { status: 'saved', reason: 'test', fetched_at: '2026-12-22T06:00:00Z', candidate: { chars: 16 } },
            }) });
        }
    });
    const fulltextHash = await page.evaluate(() => NEWSBLUR.assets.stories.at(0).get('story_hash'));
    const firstFulltext = await page.evaluate((hash) => new Promise((resolve) => {
        const calls = [];
        NEWSBLUR.assets.fetch_original_text(hash, (data, outcome) => calls.push({ kind: 'success', request_id: outcome.request_id, accepted: outcome.accepted }), (a, b, c, d, outcome) => calls.push({ kind: 'error', request_id: outcome && outcome.request_id, accepted: outcome && outcome.accepted }), { force: true });
        setTimeout(() => resolve({ calls, text: NEWSBLUR.assets.get_story(hash).get('original_text') || '' }), 6000);
    }), fulltextHash);
    allowFulltextSuccess = true;
    const secondFulltext = await page.evaluate((hash) => new Promise((resolve) => {
        const calls = [];
        const started = Date.now();
        NEWSBLUR.assets.fetch_original_text(hash, (data, outcome) => calls.push({ kind: 'success', request_id: outcome.request_id, accepted: outcome.accepted }), (a, b, c, d, outcome) => calls.push({ kind: 'error', request_id: outcome && outcome.request_id, accepted: outcome && outcome.accepted }), { force: true });
        const poll = () => {
            const text = NEWSBLUR.assets.get_story(hash).get('original_text') || '';
            if (text.includes('R45_RETRY_OK') || Date.now() - started > 15000) {
                resolve({ calls, text });
            } else {
                setTimeout(poll, 100);
            }
        };
        setTimeout(poll, 100);
    }), fulltextHash);
    check('fulltext failure has one terminal callback and retry applies new content', () => {
        assert.equal(firstFulltext.calls.length, 1);
        assert.equal(firstFulltext.calls[0].kind, 'error');
        assert.doesNotMatch(firstFulltext.text, /R45_RETRY_OK/);
        assert.equal(secondFulltext.calls.length, 1);
        assert.equal(secondFulltext.calls[0].kind, 'success');
        assert.ok(secondFulltext.calls[0].request_id > firstFulltext.calls[0].request_id);
        assert.match(secondFulltext.text, /R45_RETRY_OK/);
    });
    await page.unroute('**/rss_feeds/original_text**');

    check('no uncaught page errors', () => { assert.deepEqual(pageErrors, []); });
    console.log(`${checks} checks passed`);
} finally {
    await browser.close();
}
