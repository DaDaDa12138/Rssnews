// R54: reader overlay identity, content-mode semantics, focus geometry and
// real table/long-URL layout.  This is a behavior test: every assertion is made
// against the live DOM, the live Backbone model and the actual rendered layout.
//
// Run against the local rssnews_test stack:
//   NODE_PATH=/opt/dsh-projects/rssnews/.tools/node_modules \
//     node tests/browser/r54_reader_behavior.mjs
//
// The local stack serves the compiled asset bundle.  To test the source under
// review without rebuilding (and without touching generated static files), the
// script injects media/js/newsblur/views/story_detail_view.js,
// grid_reader_view.js and media/css/reader/grid.css after login.  This is a
// local/CI source-injection scope; it is not a compiled-bundle verification.
import { createRequire } from 'node:module';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const BASE_URL = (process.env.R54_BASE_URL || process.env.R53_BASE_URL || process.env.R52_BASE_URL || 'http://127.0.0.1:8091').replace(/\/$/, '');
const USERNAME = process.env.R54_USERNAME || process.env.R53_USERNAME || process.env.R39_USERNAME || 'r37local';
const PASSWORD = process.env.R54_PASSWORD || process.env.R53_PASSWORD || process.env.R39_PASSWORD || 'R37localpass!';
const FEED_ID = Number(process.env.R54_FEED_ID || process.env.R39_FEED_ID || 1);
const CHROME = process.env.CHROME_PATH || '/usr/bin/chromium';
const SHOT_DIR = process.env.R54_SCREENSHOT_DIR || path.join(ROOT, 'r54-evidence', 'reader-ui');
fs.mkdirSync(SHOT_DIR, { recursive: true });

let checks = 0;
function ok(name, fn) {
    fn();
    checks += 1;
    console.log('ok - ' + name);
}
function within(rect, outer, margin = 1) {
    return !!rect && !!outer &&
        rect.left >= outer.left - margin &&
        rect.right <= outer.right + margin &&
        rect.top >= outer.top - margin &&
        rect.bottom <= outer.bottom + margin;
}

async function login(page) {
    await page.goto(BASE_URL + '/', { waitUntil: 'domcontentloaded', timeout: 60000 });
    if (await page.locator('input[name="login-username"]').count()) {
        await page.fill('input[name="login-username"]', USERNAME);
        await page.fill('input[name="login-password"]', PASSWORD);
        await page.locator('input[name="login-password"]').press('Enter');
    }
    await page.waitForFunction(() => window.NEWSBLUR && NEWSBLUR.reader && NEWSBLUR.assets, null, { timeout: 60000 });
}

async function injectReaderSource(page) {
    await page.addStyleTag({ path: path.join(ROOT, 'media/css/reader/grid.css') });
    await page.addScriptTag({ path: path.join(ROOT, 'media/js/newsblur/views/story_detail_view.js') });
    await page.addScriptTag({ path: path.join(ROOT, 'media/js/newsblur/views/grid_reader_view.js') });
    await page.evaluate(() => {
        const old = NEWSBLUR.app.grid_reader;
        if (old) {
            try { old.close(); } catch (e) {}
            try { old.remove(); } catch (e) {}
            if (old.$el) old.$el.remove();
        }
        const view = new NEWSBLUR.Views.GridReaderView();
        NEWSBLUR.app.grid_reader = view;
        document.body.appendChild(view.el);
    });
    await page.waitForFunction(() => NEWSBLUR.app.grid_reader && typeof NEWSBLUR.app.grid_reader.state === 'function', null, { timeout: 10000 });
}

async function openFeed(page) {
    await page.evaluate((id) => {
        NEWSBLUR.reader.open_feed(id, { force: true });
    }, FEED_ID);
    await page.waitForFunction((id) => NEWSBLUR.reader.active_feed === id && NEWSBLUR.assets.stories.length >= 2, FEED_ID, { timeout: 30000 });
    // Several panes keep their own story titles in the DOM; only the active
    // pane's copies are visible, so wait for a visible one instead of the first.
    await page.waitForFunction(() => {
        const titles = Array.from(document.querySelectorAll('.NB-story-title-container .story_title'));
        return titles.some((el) => el.getClientRects().length > 0);
    }, null, { timeout: 30000 });
    await page.evaluate(() => NEWSBLUR.reader.switch_story_layout('grid', true));
    await page.waitForFunction(() => {
        const cards = Array.from(document.querySelectorAll('.NB-grid-card'));
        return cards.length >= 2 && cards.some((el) => el.getClientRects().length > 0);
    }, null, { timeout: 30000 });
}

async function state(page) {
    return page.evaluate(() => NEWSBLUR.app.grid_reader.state());
}

async function waitForOpen(page, expected = {}) {
    await page.waitForFunction((want) => {
        const gr = NEWSBLUR.app.grid_reader;
        if (!gr || !gr.state) return false;
        const s = gr.state();
        if (!s.is_open) return false;
        if (want.hash && s.story_hash !== want.hash) return false;
        if (want.mode && s.content_mode !== want.mode) return false;
        if (want.focus !== undefined && s.focus !== want.focus) return false;
        if (s.content_loading) return false;
        if (want.geometry !== false && !s.focusState.geometry_matches) return false;
        return true;
    }, expected, { timeout: 30000 });
}

async function waitForClosed(page) {
    await page.waitForFunction(() => {
        const gr = NEWSBLUR.app.grid_reader;
        return gr && !gr.is_open();
    }, null, { timeout: 10000 });
}

async function waitForListScrollIdle(page, quietMs = 1400) {
    // The reader throttles its window-resize handler to 1s and then animates
    // the story list scroll (260ms). Wait until no animation is running and
    // the list position has been quiet long enough to cover both.
    await page.evaluate((quiet) => new Promise((resolve) => {
        const list = document.getElementById('story_titles');
        let last = list ? list.scrollTop : 0;
        let quietSince = performance.now();
        const tick = () => {
            const top = list ? list.scrollTop : 0;
            const animated = !!(window.jQuery && list && window.jQuery(list).is(':animated'));
            const now = performance.now();
            if (animated || top !== last) {
                last = top;
                quietSince = now;
                requestAnimationFrame(tick);
                return;
            }
            if (now - quietSince >= quiet) resolve();
            else requestAnimationFrame(tick);
        };
        requestAnimationFrame(tick);
    }), quietMs);
}

function assertOpenState(s, label, expected = {}) {
    assert.equal(s.is_open, true, label + ': overlay is not open');
    assert.ok(s.story_hash, label + ': story_hash missing');
    assert.equal(s.dom.story_hash, s.story_hash, label + ': DOM story_hash');
    assert.equal(s.model.story_hash, s.story_hash, label + ': model story_hash');
    assert.equal(s.detail.story_hash, s.story_hash, label + ': detail story_hash');
    assert.equal(s.render_root.story_hash, s.story_hash, label + ': render root story_hash');
    assert.equal(s.render_root.key, 'grid-reader-story', label + ': render root key');
    assert.equal(s.render_root.render_generation, s.render_generation, label + ': render root generation');
    assert.equal(s.dom.render_root, 'grid-reader-story', label + ': DOM render root');
    assert.equal(String(s.story_feed_id), s.dom.story_feed_id, label + ': feed id DOM');
    assert.equal(s.model.story_feed_id, s.story_feed_id, label + ': feed id model');
    assert.equal(s.story_title, s.model.story_title, label + ': title model');
    assert.equal(s.story_title, s.dom.story_title, label + ': title DOM');
    assert.ok(s.detail.model_matches, label + ': detail model must be the overlay model');
    assert.equal(s.dom.model_cid, s.model.cid, label + ': model cid');
    assert.equal(s.dom.detail_cid, s.detail.cid, label + ': detail cid');
    assert.equal(s.dom.render_generation, String(s.render_generation), label + ': render generation attr');
    assert.equal(s.dom.selection_generation, String(s.selection_generation), label + ': selection generation attr');
    assert.equal(s.dom.content_generation, String(s.content_generation), label + ': content generation attr');
    assert.equal(s.dom.content_mode, s.content_mode, label + ': content mode attr');
    assert.equal(s.dom.content_source, s.content_source, label + ': content source attr');
    assert.equal(s.detail.content_mode, s.content_mode, label + ': detail content mode');
    assert.equal(s.content.source, s.content_source, label + ': state content source');
    assert.equal(s.selection.generation, s.selection_generation, label + ': selection object generation');
    assert.ok(s.selection.active_matches_current, label + ': active story must be the overlay model');
    assert.equal(s.selection.active_story_hash, s.story_hash, label + ': active story hash');
    assert.equal(s.pressed[s.content_mode], true, label + ': pressed button for mode');
    for (const mode of Object.keys(s.pressed)) {
        if (mode !== s.content_mode) assert.equal(s.pressed[mode], false, label + ': other mode must be unpressed: ' + mode);
    }
    assert.equal(s.focus, s.focusState.focus, label + ': focus and focusState.focus');
    assert.equal(s.focusState.flag, s.focus, label + ': reader flag must match real layout');
    assert.equal(s.focusState.aria_pressed, s.focus, label + ': focus aria-pressed');
    assert.equal(s.dom.focus_active, s.focus ? 'true' : 'false', label + ': focus DOM attr');
    assert.ok(s.focusState.geometry_matches, label + ': panel geometry does not match focus mode: ' + JSON.stringify(s.focusState));
    assert.ok(s.content.rendered.length > 0, label + ': rendered content must be non-empty');
    if (s.content_source.indexOf('fulltext') === 0) {
        if (s.content.content_sha256 && s.content.cached_content_sha256) {
            assert.equal(s.content.content_sha256, s.content.cached_content_sha256, label + ': fulltext sha must match the response');
            assert.equal(s.content.response_sha256_matches, true, label + ': response sha flag');
        }
    }
    if (expected.hash) assert.equal(s.story_hash, expected.hash, label + ': expected hash');
    if (expected.mode) assert.equal(s.content_mode, expected.mode, label + ': expected mode');
    if (expected.source) assert.equal(s.content_source, expected.source, label + ': expected source');
    if (expected.focus !== undefined) assert.equal(s.focus, expected.focus, label + ': expected focus');
    if (expected.selection_generation !== undefined) {
        assert.equal(s.selection_generation, expected.selection_generation, label + ': expected selection generation');
    }
    if (expected.render_generation !== undefined) {
        assert.equal(s.render_generation, expected.render_generation, label + ': expected render generation');
    }
}

async function readLayout(page) {
    return page.evaluate(() => {
        const rect = (el) => el ? el.getBoundingClientRect().toJSON() : null;
        const style = (el) => el ? {
            overflowWrap: getComputedStyle(el).overflowWrap,
            wordBreak: getComputedStyle(el).wordBreak,
            whiteSpace: getComputedStyle(el).whiteSpace,
            display: getComputedStyle(el).display,
            position: getComputedStyle(el).position
        } : null;
        const panel = document.querySelector('.NB-grid-reader-panel');
        const content = document.querySelector('.NB-grid-reader-story .NB-feed-story-content');
        const body = document.querySelector('.NB-grid-reader-body');
        const table = content ? content.querySelector('table') : null;
        const wrapper = table ? table.closest('.NB-grid-table-scroll-wrap') : null;
        const rows = table ? Array.from(table.querySelectorAll('tbody > tr')).map((tr) => Array.from(tr.children).map((cell) => ({
            tag: cell.tagName,
            label: cell.getAttribute('data-label'),
            text: (cell.innerText || '').trim(),
            before: getComputedStyle(cell, '::before').content,
            rect: rect(cell)
        }))) : [];
        const thead = table ? Array.from(table.querySelectorAll('thead > tr')).map((tr) => Array.from(tr.children).map((cell) => ({
            tag: cell.tagName,
            text: (cell.textContent || '').trim(),
            colspan: cell.colSpan,
            rowspan: cell.rowSpan,
            rect: rect(cell)
        }))) : [];
        const longP = content ? Array.from(content.querySelectorAll('p')).find((p) => (p.textContent || '').trim().indexOf('bare long URL') === 0) : null;
        const longAnchor = content ? content.querySelector('a[href^="https://example.com/bbbb"]') : null;
        const pre = content ? content.querySelector('pre') : null;
        const img = content ? content.querySelector('img') : null;
        let ch = null;
        if (content) {
            const probe = document.createElement('span');
            probe.style.cssText = 'position:absolute;visibility:hidden;white-space:nowrap;';
            probe.textContent = 'x';
            content.appendChild(probe);
            const widths = {};
            for (const n of [65, 70, 75]) {
                probe.style.width = n + 'ch';
                widths[n] = probe.getBoundingClientRect().width;
            }
            probe.remove();
            ch = widths;
        }
        const buttons = Array.from(document.querySelectorAll('.NB-grid-reader-content-toolbar button')).map((b) => ({
            text: (b.innerText || '').trim(),
            mode: b.getAttribute('data-content-mode'),
            hidden: !!b.hidden,
            disabled: !!b.disabled,
            pressed: b.getAttribute('aria-pressed'),
            rect: rect(b)
        }));
        return {
            viewport: { innerWidth: window.innerWidth, innerHeight: window.innerHeight, dpr: window.devicePixelRatio || 1 },
            doc: {
                scrollWidth: document.documentElement.scrollWidth,
                clientWidth: document.documentElement.clientWidth,
                bodyScrollWidth: document.body.scrollWidth
            },
            body: body ? { scrollTop: body.scrollTop, scrollHeight: body.scrollHeight, clientHeight: body.clientHeight } : null,
            panel: rect(panel),
            content: content ? {
                rect: rect(content),
                scrollWidth: content.scrollWidth,
                clientWidth: content.clientWidth,
                style: style(content),
                ch
            } : null,
            table: table ? {
                className: table.className,
                caption: table.caption ? (table.caption.innerText || '').trim() : '',
                rowCount: rows.length,
                rows,
                thead,
                rect: rect(table),
                scrollWidth: table.scrollWidth,
                clientWidth: table.clientWidth,
                style: style(table),
                wrapper: wrapper ? {
                    className: wrapper.className,
                    rect: rect(wrapper),
                    scrollWidth: wrapper.scrollWidth,
                    clientWidth: wrapper.clientWidth,
                    scrollTop: wrapper.scrollTop,
                    scrollLeft: wrapper.scrollLeft,
                    tabindex: wrapper.getAttribute('tabindex'),
                    role: wrapper.getAttribute('role'),
                    label: wrapper.getAttribute('aria-label'),
                    style: style(wrapper)
                } : null
            } : null,
            longP: longP ? { rect: rect(longP), scrollWidth: longP.scrollWidth, clientWidth: longP.clientWidth, style: style(longP), text: longP.textContent.trim().slice(0, 80) } : null,
            longAnchor: longAnchor ? { rect: rect(longAnchor), style: style(longAnchor), text: longAnchor.textContent.trim().slice(0, 80) } : null,
            pre: pre ? { rect: rect(pre), scrollWidth: pre.scrollWidth, clientWidth: pre.clientWidth, style: style(pre) } : null,
            img: img ? { rect: rect(img), naturalWidth: img.naturalWidth, complete: img.complete } : null,
            buttons
        };
    });
}

async function shot(page, name) {
    const file = path.join(SHOT_DIR, name);
    await page.screenshot({ path: file });
    console.log('screenshot - ' + file);
}

function assertNoHorizontalOverflow(layout, label) {
    assert.ok(layout.doc.scrollWidth <= layout.viewport.innerWidth + 1,
        label + ': document horizontal overflow ' + layout.doc.scrollWidth + ' > ' + layout.viewport.innerWidth);
    assert.ok(layout.body ? layout.body.scrollTop >= 0 : true, label + ': body state');
}

function assertTableCellsInside(table, label, contentRect) {
    assert.ok(table, label + ': table missing');
    for (let r = 0; r < table.rows.length; r++) {
        for (let c = 0; c < table.rows[r].length; c++) {
            const cell = table.rows[r][c];
            assert.ok(within(cell.rect, contentRect, 2), label + ': cell outside content at row ' + r + ' col ' + c);
        }
    }
}

function svgDataUri() {
    const svg = '<svg xmlns="http://www.w3.org/2000/svg" width="3000" height="1200">' +
        '<rect width="3000" height="1200" fill="#dfe8f2"/>' +
        '<text x="80" y="650" font-size="160" fill="#1b3b5a">R54 wide image fixture</text>' +
        '</svg>';
    return 'data:image/svg+xml,' + encodeURIComponent(svg);
}

function nineByThreeFixture() {
    const rows = [];
    for (let i = 1; i <= 9; i++) {
        rows.push('<tr><th scope="row">2024-01-0' + i + '</th><td>1,234' + i + '</td><td>+12' + i + '</td></tr>');
    }
    return '<table><caption>Star history</caption>' +
        '<thead><tr><th scope="col">Date</th><th scope="col">Star</th><th scope="col">Daily change</th></tr></thead>' +
        '<tbody>' + rows.join('') + '</tbody></table>' +
        '<p>bare long URL: https://example.com/' + 'a'.repeat(220) + '</p>' +
        '<p><a href="https://example.com/' + 'b'.repeat(180) + '">' + 'b'.repeat(180) + '</a></p>' +
        '<pre><code>const veryLongIdentifier = "' + 'x'.repeat(220) + '";\n</code></pre>' +
        '<p><img src="' + svgDataUri() + '" alt="large test image"></p>';
}

function wideTableFixture() {
    const cols = ['Row', 'C1', 'C2', 'C3', 'C4', 'C5', 'C6', 'C7', 'C8'];
    const rows = [];
    for (let r = 1; r <= 20; r++) {
        const cells = cols.map((c, i) => {
            const tag = i === 0 ? 'th' : 'td';
            const scope = i === 0 ? ' scope="row"' : '';
            return '<' + tag + scope + '>R' + r + ' ' + c + '</' + tag + '>';
        });
        rows.push('<tr>' + cells.join('') + '</tr>');
    }
    return '<table><caption>Wide telemetry</caption><thead><tr>' +
        cols.map((c) => '<th scope="col">' + c + '</th>').join('') +
        '</tr></thead><tbody>' + rows.join('') + '</tbody></table>';
}

function headerlessFixture() {
    const rows = [];
    for (let r = 1; r <= 3; r++) {
        rows.push('<tr><td>row ' + r + ' col 1</td><td>row ' + r + ' col 2</td><td>row ' + r + ' col 3</td></tr>');
    }
    return '<table><caption>Headerless telemetry</caption><tbody>' + rows.join('') + '</tbody></table>';
}

function multiLevelFixture() {
    return '<table><caption>Quarterly metrics</caption><thead>' +
        '<tr><th rowspan="2" scope="col">Metric</th><th colspan="2" scope="colgroup">Quarter</th></tr>' +
        '<tr><th scope="col">Q1</th><th scope="col">Q2</th></tr>' +
        '</thead><tbody><tr><th scope="row">Revenue</th><td>1</td><td>2</td></tr></tbody></table>';
}

const browser = await chromium.launch({
    executablePath: CHROME,
    args: ['--no-sandbox', '--disable-dev-shm-usage', '--disable-gpu']
});
const errors = [];
let context;
let page;
let initialPrefs;
let initialFulltextPref;
let identityStory;
let layoutStory;
let layoutOriginalContent;
let listStyle;
try {
    context = await browser.newContext({ viewport: { width: 1440, height: 900 }, locale: 'zh-CN' });
    page = await context.newPage();
    page.on('pageerror', (e) => errors.push(String(e)));
    await login(page);
    await openFeed(page);

    initialPrefs = await page.evaluate(() => ({
        focus: !!NEWSBLUR.assets.preference('focus_mode'),
        theme: NEWSBLUR.assets.preference('theme') || 'light',
        dark: document.body.classList.contains('NB-dark')
    }));
    initialFulltextPref = await page.evaluate(() => NEWSBLUR.Preferences.story_fulltext_preference || 'rss');
    await page.evaluate(() => {
        NEWSBLUR.reader.set_focus_mode(false, { save: false, restore: false });
        NEWSBLUR.Preferences.story_fulltext_preference = 'cached';
    });
    await page.waitForFunction(() => !document.body.classList.contains('NB-focus-mode'));
    await injectReaderSource(page);

    const info = await page.evaluate(() => {
        const gr = NEWSBLUR.app.grid_reader;
        const views = gr.visible_story_views();
        const stories = views.map((v) => v.model);
        const order = stories.map((s) => s.get('story_hash'));
        const candidates = [];
        stories.forEach((s, index) => {
            const cached = s.get('cached_fulltext') || {};
            if (cached.available && s.get('story_content')) {
                candidates.push({
                    hash: s.get('story_hash'),
                    feed: s.get('story_feed_id'),
                    title: s.get('story_title'),
                    index: index,
                    cached: true,
                    has_full: !!s.get('original_text')
                });
            }
        });
        const layout = stories.find((s) => {
            const cached = s.get('cached_fulltext') || {};
            return !cached.available && !s.get('original_text') && s.get('story_content');
        });
        return {
            order,
            candidates,
            layout: layout ? { hash: layout.get('story_hash'), feed: layout.get('story_feed_id'), title: layout.get('story_title') } : null
        };
    });
    assert.ok(info.order.length >= 3, 'local fixture must expose at least three visible stories');
    assert.ok(info.candidates.length > 0, 'local fixture must expose a cached fulltext story');
    identityStory = info.candidates.find((c) => c.index > 0 && c.index < info.order.length - 1) || info.candidates[0];
    assert.ok(identityStory.index > 0 && identityStory.index < info.order.length - 1,
        'identity story must have a previous and next visible story; got index ' + identityStory.index);
    assert.ok(info.layout, 'local fixture must expose an RSS-only story for layout fixtures');
    layoutStory = info.layout;

    let originalPath = null;
    const originalRequests = [];
    originalPath = await page.evaluate(() => {
        const raw = NEWSBLUR.URLs && NEWSBLUR.URLs['original-text'];
        if (!raw) return null;
        return new URL(raw, location.origin).pathname;
    });
    assert.ok(originalPath, 'original-text URL must be available for request counting');
    page.on('request', (request) => {
        try {
            if (new URL(request.url()).pathname === originalPath) originalRequests.push(request.url());
        } catch (e) {}
    });

    const identityCard = page.locator('.NB-story-title-container[data-nb-story-hash="' + identityStory.hash + '"] .story_title:visible').first();
    await identityCard.scrollIntoViewIfNeeded();
    await identityCard.click();
    await waitForOpen(page, { hash: identityStory.hash });
    const sInitial = await state(page);
    assertOpenState(sInitial, 'initial cached open', { hash: identityStory.hash });
    ok('initial list click opens the real model with matching identity', () => {
        assert.equal(sInitial.model.active_story, true);
        assert.equal(sInitial.content.cached_available, true);
    });
    if (sInitial.content_mode === 'fulltext') {
        // A story that already carries saved full text opens as fulltext-saved;
        // one that fetches the cache on open reports fulltext-cached. Both are
        // legitimate cached opens and must expose the saved response sha.
        assert.ok(['fulltext-cached', 'fulltext-saved'].includes(sInitial.content_source),
            'unexpected cached fulltext source: ' + sInitial.content_source);
        assert.ok(sInitial.content.content_sha256, 'cached fulltext must expose its response sha');
    }

    await page.locator('.NB-grid-reader-open .NB-grid-reader-content-mode[data-content-mode="rss"]').click();
    await waitForOpen(page, { hash: identityStory.hash, mode: 'rss' });
    const sRss = await state(page);
    assertOpenState(sRss, 'RSS state', { hash: identityStory.hash, mode: 'rss', source: 'rss' });
    assert.equal(sRss.selection_generation, sInitial.selection_generation);
    assert.equal(sRss.render_generation, sInitial.render_generation);
    ok('RSS state keeps story/render identity and switches content source', () => {
        assert.equal(sRss.content.has_rss, true);
        assert.equal(sRss.content.content_sha256, '');
    });

    const requestsBeforeFulltext = originalRequests.length;
    await page.locator('.NB-grid-reader-open .NB-grid-reader-content-mode[data-content-mode="fulltext"]').click();
    await waitForOpen(page, { hash: identityStory.hash, mode: 'fulltext' });
    const sFull = await state(page);
    assertOpenState(sFull, 'fulltext state', { hash: identityStory.hash, mode: 'fulltext' });
    assert.equal(sFull.content_source, 'fulltext-saved');
    assert.equal(sFull.selection_generation, sRss.selection_generation);
    assert.equal(sFull.render_generation, sRss.render_generation);
    assert.ok(sFull.content_generation > sRss.content_generation, 'content generation must advance on content switch');
    ok('fulltext state uses the saved response without re-fetching', () => {
        assert.equal(originalRequests.length, requestsBeforeFulltext,
            'RSS -> fulltext must not request original-text again when saved text is present');
        assert.equal(sFull.content.content_sha256, sFull.content.cached_content_sha256);
        assert.equal(sFull.content.response_sha256_matches, true);
        assert.equal(sFull.content.has_full, true);
    });

    await page.locator('.NB-grid-reader-open .NB-grid-reader-content-mode[data-content-mode="rss"]').click();
    await waitForOpen(page, { hash: identityStory.hash, mode: 'rss' });
    const sRss2 = await state(page);
    assertOpenState(sRss2, 'RSS state after fulltext', { hash: identityStory.hash, mode: 'rss', source: 'rss' });
    await page.locator('.NB-grid-reader-open .NB-grid-reader-content-mode[data-content-mode="fulltext"]').click();
    await waitForOpen(page, { hash: identityStory.hash, mode: 'fulltext' });
    const sFull2 = await state(page);
    assertOpenState(sFull2, 'fulltext state after RSS', { hash: identityStory.hash, mode: 'fulltext' });
    ok('RSS/fulltext toggling is local and does not repeat the response request', () => {
        assert.equal(originalRequests.length, requestsBeforeFulltext);
        assert.ok(sFull2.content_generation > sRss2.content_generation);
        assert.equal(sFull2.content.content_sha256, sFull.content.content_sha256);
    });

    const selectionBeforeFocus = sFull2.selection_generation;
    const renderBeforeFocus = sFull2.render_generation;
    const contentBeforeFocus = sFull2.content_generation;
    await page.locator('.NB-grid-reader-open .NB-grid-reader-focus').click();
    await waitForOpen(page, { hash: identityStory.hash, focus: true });
    const sFocus = await state(page);
    assertOpenState(sFocus, 'focus state', { hash: identityStory.hash, focus: true });
    ok('focus mode is a real layout state, not a CSS-only width', () => {
        assert.equal(sFocus.focusState.panel_width, 1320);
        assert.equal(sFocus.focusState.flag, true);
        assert.equal(sFocus.selection_generation, selectionBeforeFocus);
        assert.equal(sFocus.render_generation, renderBeforeFocus);
        assert.equal(sFocus.content_generation, contentBeforeFocus);
    });

    await page.keyboard.press('Escape');
    await page.waitForFunction(() => !document.body.classList.contains('NB-focus-mode'), null, { timeout: 5000 });
    await waitForOpen(page, { hash: identityStory.hash, focus: false });
    const sFocusOff = await state(page);
    assertOpenState(sFocusOff, 'focus exited', { hash: identityStory.hash, focus: false });
    ok('first Escape exits focus without losing the story or its content', () => {
        assert.equal(sFocusOff.focusState.panel_width, 780);
        assert.equal(sFocusOff.selection_generation, sFocus.selection_generation);
        assert.equal(sFocusOff.content_generation, sFocus.content_generation);
    });

    await page.keyboard.press('Escape');
    await waitForClosed(page);
    const sClosed = await state(page);
    assert.ok(sClosed.last_closed, 'closed state must retain a close snapshot');
    ok('second Escape closes and the close snapshot matches the live story', () => {
        assert.equal(sClosed.closed, true);
        assert.equal(sClosed.last_closed.story_hash, identityStory.hash);
        assert.equal(sClosed.last_closed.selection_generation, sFocusOff.selection_generation);
        assert.equal(sClosed.last_closed.content_mode, sFocusOff.content_mode);
    });
    await page.waitForFunction((hash) => {
        const active = document.activeElement;
        const container = active && active.closest('.NB-story-title-container');
        return !!container && container.getAttribute('data-nb-story-hash') === hash;
    }, identityStory.hash, { timeout: 5000 });
    const closeFocusIsStoryTitle = await page.evaluate(() => document.activeElement.classList.contains('story_title'));
    ok('closing returns focus to the story card that was being read', () => {
        assert.equal(closeFocusIsStoryTitle, true);
    });

    await page.keyboard.press('Enter');
    await waitForOpen(page, { hash: identityStory.hash });
    const sReopen = await state(page);
    assertOpenState(sReopen, 'reopened state', { hash: identityStory.hash });
    ok('Enter reopens the focused card and advances selection generation', () => {
        assert.equal(sReopen.selection_generation, sFocusOff.selection_generation + 1);
        assert.ok(sReopen.render_generation > sFocusOff.render_generation);
        assert.equal(sReopen.content.content_sha256, sFocus.content.content_sha256);
    });

    await page.keyboard.press('ArrowRight');
    await waitForOpen(page, { hash: info.order[identityStory.index + 1] });
    const sNext = await state(page);
    assertOpenState(sNext, 'next story', { hash: info.order[identityStory.index + 1] });
    ok('ArrowRight opens the next real story and advances the selection generation', () => {
        assert.equal(sNext.selection_generation, sReopen.selection_generation + 1);
        assert.ok(sNext.render_generation > sReopen.render_generation);
        assert.notEqual(sNext.story_hash, sReopen.story_hash);
    });

    await page.keyboard.press('k');
    await waitForOpen(page, { hash: identityStory.hash });
    const sPrev = await state(page);
    assertOpenState(sPrev, 'previous story', { hash: identityStory.hash });
    ok('k returns to the previous real story with matching identity', () => {
        assert.equal(sPrev.selection_generation, sNext.selection_generation + 1);
        assert.ok(sPrev.render_generation > sNext.render_generation);
    });

    await page.keyboard.press('Escape');
    await waitForClosed(page);
    await page.waitForFunction((hash) => {
        const active = document.activeElement;
        const container = active && active.closest('.NB-story-title-container');
        return !!container && container.getAttribute('data-nb-story-hash') === hash;
    }, identityStory.hash, { timeout: 5000 });

    // Layout fixture: real DOM at 1440, focus, 390, 320, 360 and 1024.
    const layoutSet = await page.evaluate(({ hash, html }) => {
        const gr = NEWSBLUR.app.grid_reader;
        const view = gr.visible_story_views().find((v) => v.model.get('story_hash') === hash);
        if (!view) return false;
        const story = view.model;
        const original = story.get('story_content') || '';
        story.set('story_content', html);
        return { original: original };
    }, { hash: layoutStory.hash, html: nineByThreeFixture() });
    assert.ok(layoutSet, 'layout story must still be visible');
    layoutOriginalContent = layoutSet.original;
    await page.locator('.NB-story-title-container[data-nb-story-hash="' + layoutStory.hash + '"] .story_title:visible').first().click();
    await waitForOpen(page, { hash: layoutStory.hash, mode: 'rss' });
    const sLayout = await state(page);
    assertOpenState(sLayout, 'layout open', { hash: layoutStory.hash, mode: 'rss', source: 'rss' });
    const desktop = await readLayout(page);
    assertNoHorizontalOverflow(desktop, 'desktop 1440');
    ok('desktop 1440: 9x3 table keeps its semantic header, caption and all cells', () => {
        assert.ok(desktop.table.className.indexOf('NB-grid-table-local-scroll') !== -1, 'expected local scroll table: ' + desktop.table.className);
        assert.equal(desktop.table.className.indexOf('NB-grid-table-stacked'), -1);
        assert.equal(desktop.table.caption, 'Star history');
        assert.equal(desktop.table.rowCount, 9);
        assert.equal(desktop.table.thead.length, 1);
        assert.deepEqual(desktop.table.thead[0].map((c) => c.text), ['Date', 'Star', 'Daily change']);
        for (const row of desktop.table.rows) {
            assert.equal(row.length, 3);
            assert.deepEqual(row.map((c) => c.label), [null, null, null]);
        }
        assertTableCellsInside(desktop.table, 'desktop 1440', desktop.content.rect);
    });
    ok('desktop 1440: table wrapper is a labelled keyboard region with sticky-capable tall layout', () => {
        assert.ok(desktop.table.wrapper, 'table scroll wrapper missing');
        assert.equal(desktop.table.wrapper.role, 'region');
        assert.equal(desktop.table.wrapper.tabindex, '0');
        assert.equal(desktop.table.wrapper.label, 'Scrollable table');
        assert.ok(desktop.table.wrapper.className.indexOf('NB-grid-table-tall') !== -1,
            'tall table should use vertical wrapper: ' + desktop.table.wrapper.className);
        assert.ok(desktop.table.wrapper.scrollWidth <= desktop.table.wrapper.clientWidth + 1);
    });
    ok('desktop 1440: bare URL, anchor, pre and large image are bounded', () => {
        assert.ok(desktop.longP, 'bare URL paragraph missing');
        assert.equal(desktop.longP.style.overflowWrap, 'anywhere');
        assert.ok(desktop.longP.scrollWidth <= desktop.longP.clientWidth + 1);
        assert.ok(within(desktop.longP.rect, desktop.content.rect, 2));
        assert.ok(desktop.longAnchor, 'long anchor missing');
        assert.equal(desktop.longAnchor.style.overflowWrap, 'anywhere');
        assert.ok(within(desktop.longAnchor.rect, desktop.content.rect, 2));
        assert.ok(desktop.pre, 'pre missing');
        assert.equal(desktop.pre.style.overflowWrap, 'anywhere');
        assert.ok(desktop.pre.scrollWidth <= desktop.pre.clientWidth + 1);
        assert.ok(desktop.img, 'image missing');
        assert.ok(desktop.img.naturalWidth > 0, 'image should have loaded');
        assert.ok(desktop.img.rect.width <= desktop.content.rect.width + 1);
        assert.ok(within(desktop.img.rect, desktop.content.rect, 2));
    });
    ok('desktop 1440: reading measure is 65-75ch', () => {
        assert.ok(desktop.content.ch, 'measure probe missing');
        assert.ok(desktop.content.rect.width >= desktop.content.ch[65] - 2,
            'content narrower than 65ch: ' + desktop.content.rect.width + ' < ' + desktop.content.ch[65]);
        assert.ok(desktop.content.rect.width <= desktop.content.ch[75] + 2,
            'content wider than 75ch: ' + desktop.content.rect.width + ' > ' + desktop.content.ch[75]);
    });
    await page.evaluate(() => {
        const body = document.querySelector('.NB-grid-reader-body');
        body.scrollTop = body.scrollHeight;
    });
    await page.waitForFunction(() => {
        const body = document.querySelector('.NB-grid-reader-body');
        const button = document.querySelector('.NB-grid-reader-back-top');
        return body && body.scrollTop >= 240 && button && !button.hidden;
    }, null, { timeout: 5000 });
    const backTopVisible = await page.evaluate(() => {
        const button = document.querySelector('.NB-grid-reader-back-top');
        return !!button && !button.hidden;
    });
    ok('long reading exposes a real back-to-top control', () => {
        assert.equal(backTopVisible, true);
    });
    await page.locator('.NB-grid-reader-back-top').click();
    await page.waitForFunction(() => {
        const body = document.querySelector('.NB-grid-reader-body');
        const button = document.querySelector('.NB-grid-reader-back-top');
        return body && body.scrollTop <= 1 && button && button.hidden;
    }, null, { timeout: 5000 });
    checks += 1;
    console.log('ok - back-to-top returns the reading body to the top');
    await shot(page, 'r54-reader-desktop-1440.png');

    await page.locator('.NB-grid-reader-open .NB-grid-reader-focus').click();
    await waitForOpen(page, { hash: layoutStory.hash, focus: true });
    const desktopFocus = await readLayout(page);
    assertNoHorizontalOverflow(desktopFocus, 'desktop focus 1440');
    ok('desktop focus 1440: panel 1320 and content stays at 65-75ch', () => {
        assert.equal(desktopFocus.panel.width, 1320);
        assert.ok(desktopFocus.content.rect.width >= desktopFocus.content.ch[65] - 2);
        assert.ok(desktopFocus.content.rect.width <= desktopFocus.content.ch[75] + 2);
        assert.ok(desktopFocus.table.className.indexOf('NB-grid-table-local-scroll') !== -1);
        assert.equal(desktopFocus.table.className.indexOf('NB-grid-table-stacked'), -1);
    });
    await shot(page, 'r54-reader-desktop-focus-1440.png');

    const targetTheme = initialPrefs.dark ? 'light' : 'dark';
    await page.evaluate((theme) => NEWSBLUR.reader.switch_theme(theme), targetTheme);
    await page.waitForFunction((dark) => document.body.classList.contains('NB-dark') === dark, !initialPrefs.dark, { timeout: 5000 });
    await page.waitForFunction(() => !document.body.classList.contains('NB-theme-transitioning'), null, { timeout: 5000 });
    const sTheme = await state(page);
    assertOpenState(sTheme, 'theme switch', { hash: layoutStory.hash, focus: true });
    const themeLayout = await readLayout(page);
    assertNoHorizontalOverflow(themeLayout, 'theme switch 1440');
    ok('theme change keeps the same story, content and focus state', () => {
        assert.equal(sTheme.selection_generation, sLayout.selection_generation);
        assert.equal(sTheme.render_generation, sLayout.render_generation);
        assert.equal(sTheme.content_generation, sLayout.content_generation);
        assert.equal(sTheme.story_hash, layoutStory.hash);
    });
    await shot(page, 'r54-reader-theme-' + targetTheme + '-1440.png');
    await page.evaluate((theme) => NEWSBLUR.reader.switch_theme(theme), initialPrefs.theme);
    await page.waitForFunction((dark) => document.body.classList.contains('NB-dark') === dark, initialPrefs.dark, { timeout: 5000 });
    await page.waitForFunction(() => !document.body.classList.contains('NB-theme-transitioning'), null, { timeout: 5000 });

    await page.setViewportSize({ width: 390, height: 844 });
    await waitForOpen(page, { hash: layoutStory.hash, focus: true });
    await page.waitForFunction(() => window.innerWidth === 390 && document.querySelector('.NB-grid-reader-panel').getBoundingClientRect().width >= 389, null, { timeout: 5000 });
    await page.waitForFunction(() => {
        const table = document.querySelector('.NB-grid-reader-story table');
        return table && table.classList.contains('NB-grid-table-stacked');
    }, null, { timeout: 5000 });
    const s390 = await state(page);
    assertOpenState(s390, '390 focus', { hash: layoutStory.hash, focus: true });
    const mobile390 = await readLayout(page);
    assertNoHorizontalOverflow(mobile390, '390 focus');
    ok('390x844 focus: panel is fullscreen and every toolbar control stays visible', () => {
        assert.equal(s390.focusState.panel_width, 390);
        assert.ok(s390.focusState.panel_height >= 843, 'panel height ' + s390.focusState.panel_height);
        const visibleButtons = mobile390.buttons.filter((b) => !b.hidden && b.rect && b.rect.width > 0);
        assert.ok(visibleButtons.length >= 3, 'expected mode/focus controls');
        for (const button of visibleButtons) {
            assert.ok(within(button.rect, mobile390.panel, 2), 'toolbar button clipped: ' + button.text + ' ' + JSON.stringify(button.rect));
        }
    });
    ok('390 focus: 9x3 table stacks every row with its real column label', () => {
        assert.ok(mobile390.table.className.indexOf('NB-grid-table-stacked') !== -1, 'table not stacked: ' + mobile390.table.className);
        assert.equal(mobile390.table.caption, 'Star history');
        assert.equal(mobile390.table.rowCount, 9);
        for (let r = 0; r < mobile390.table.rows.length; r++) {
            const row = mobile390.table.rows[r];
            assert.equal(row.length, 3, 'row ' + r + ' cell count');
            assert.deepEqual(row.map((c) => c.label), ['Date', 'Star', 'Daily change'], 'row ' + r + ' labels');
            for (const cell of row) {
                assert.ok(cell.before && cell.before.indexOf(cell.label) !== -1,
                    'row ' + r + ' label pseudo content missing: ' + cell.before);
                assert.ok(within(cell.rect, mobile390.content.rect, 2), 'row ' + r + ' cell clipped');
            }
        }
    });
    ok('390 focus: long URL, anchor, pre and image still do not overflow', () => {
        assert.equal(mobile390.longP.style.overflowWrap, 'anywhere');
        assert.ok(mobile390.longP.scrollWidth <= mobile390.longP.clientWidth + 1);
        assert.ok(within(mobile390.longP.rect, mobile390.content.rect, 2));
        assert.ok(within(mobile390.longAnchor.rect, mobile390.content.rect, 2));
        assert.ok(mobile390.pre.scrollWidth <= mobile390.pre.clientWidth + 1);
        assert.ok(mobile390.img.rect.width <= mobile390.content.rect.width + 1);
        assert.ok(within(mobile390.img.rect, mobile390.content.rect, 2));
    });
    await shot(page, 'r54-reader-mobile-focus-390.png');

    await page.setViewportSize({ width: 320, height: 844 });
    await page.waitForFunction(() => window.innerWidth === 320 && document.querySelector('.NB-grid-reader-panel').getBoundingClientRect().width >= 319, null, { timeout: 5000 });
    await page.waitForFunction(() => {
        const table = document.querySelector('.NB-grid-reader-story table');
        return table && table.classList.contains('NB-grid-table-stacked');
    }, null, { timeout: 5000 });
    const s320 = await state(page);
    assertOpenState(s320, '320 focus', { hash: layoutStory.hash, focus: true });
    const mobile320 = await readLayout(page);
    assertNoHorizontalOverflow(mobile320, '320 focus');
    ok('320 focus: stacked table and long content remain usable', () => {
        assert.equal(s320.focusState.panel_width, 320);
        assert.ok(mobile320.table.className.indexOf('NB-grid-table-stacked') !== -1);
        assert.equal(mobile320.table.rowCount, 9);
        for (const row of mobile320.table.rows) {
            assert.deepEqual(row.map((c) => c.label), ['Date', 'Star', 'Daily change']);
        }
        assert.ok(mobile320.img.rect.width <= mobile320.content.rect.width + 1);
        assert.ok(mobile320.longP.scrollWidth <= mobile320.longP.clientWidth + 1);
    });
    await shot(page, 'r54-reader-mobile-focus-320.png');

    await page.setViewportSize({ width: 360, height: 844 });
    await page.waitForFunction(() => window.innerWidth === 360 && document.querySelector('.NB-grid-reader-panel').getBoundingClientRect().width >= 359, null, { timeout: 5000 });
    await page.waitForFunction(() => {
        const table = document.querySelector('.NB-grid-reader-story table');
        return table && table.classList.contains('NB-grid-table-stacked');
    }, null, { timeout: 5000 });
    const s360 = await state(page);
    assertOpenState(s360, '360 focus', { hash: layoutStory.hash, focus: true });
    const mobile360 = await readLayout(page);
    assertNoHorizontalOverflow(mobile360, '360 focus');
    ok('360 focus: stacked table labels and bounds still hold', () => {
        assert.equal(s360.focusState.panel_width, 360);
        assert.ok(mobile360.table.className.indexOf('NB-grid-table-stacked') !== -1);
        for (const row of mobile360.table.rows) {
            assert.deepEqual(row.map((c) => c.label), ['Date', 'Star', 'Daily change']);
        }
    });

    await page.setViewportSize({ width: 1024, height: 768 });
    await page.waitForFunction(() => window.innerWidth === 1024 && Math.abs(document.querySelector('.NB-grid-reader-panel').getBoundingClientRect().width - 976) <= 1, null, { timeout: 5000 });
    await page.waitForFunction(() => {
        const table = document.querySelector('.NB-grid-reader-story table');
        return table && table.classList.contains('NB-grid-table-local-scroll');
    }, null, { timeout: 5000 });
    const s1024 = await state(page);
    assertOpenState(s1024, '1024 focus', { hash: layoutStory.hash, focus: true });
    const desktop1024 = await readLayout(page);
    assertNoHorizontalOverflow(desktop1024, '1024 focus');
    ok('1024 focus: the panel follows min(1320px, 100vw - 48px)', () => {
        assert.equal(s1024.focusState.panel_width, 976);
        assert.ok(desktop1024.table.className.indexOf('NB-grid-table-local-scroll') !== -1);
    });

    // Wide table: local horizontal scrolling and a sticky header, keyboard reachable.
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.waitForFunction(() => window.innerWidth === 1440, null, { timeout: 5000 });
    await page.keyboard.press('Escape');
    await page.waitForFunction(() => !document.body.classList.contains('NB-focus-mode'), null, { timeout: 5000 });
    await page.evaluate((html) => {
        const gr = NEWSBLUR.app.grid_reader;
        gr.story.set('story_content', html);
        gr.apply_content(html);
    }, wideTableFixture());
    await page.waitForFunction(() => {
        const table = document.querySelector('.NB-grid-reader-story table');
        const wrapper = table && table.closest('.NB-grid-table-scroll-wrap');
        return table && wrapper && wrapper.scrollWidth > wrapper.clientWidth + 1;
    }, null, { timeout: 5000 });
    const wide = await readLayout(page);
    assertNoHorizontalOverflow(wide, 'wide table 1440');
    ok('wide 9-column table uses one local scroll region, not clipped columns', () => {
        assert.ok(wide.table.className.indexOf('NB-grid-table-local-scroll') !== -1);
        assert.ok(wide.table.wrapper.scrollWidth > wide.table.wrapper.clientWidth + 1);
        assert.equal(wide.table.wrapper.role, 'region');
        assert.equal(wide.table.wrapper.tabindex, '0');
        assert.ok(wide.table.wrapper.className.indexOf('NB-grid-table-tall') !== -1);
        assert.equal(wide.table.wrapper.style.position, 'static');
        assert.equal(wide.table.rows[0].length, 9);
        assert.equal(wide.table.rows.length, 20);
    });
    await page.locator('.NB-grid-table-scroll-wrap').focus();
    await page.keyboard.press('End');
    await page.waitForFunction(() => {
        const wrapper = document.querySelector('.NB-grid-table-scroll-wrap');
        return wrapper && wrapper.scrollLeft > 0;
    }, null, { timeout: 5000 });
    const wideEnd = await readLayout(page);
    ok('keyboard End reaches the last column inside the local table region', () => {
        const lastHeader = wideEnd.table.thead[0][wideEnd.table.thead[0].length - 1];
        assert.ok(within(lastHeader.rect, wideEnd.table.wrapper.rect, 2),
            'last header is not reachable: ' + JSON.stringify(lastHeader.rect) + ' vs ' + JSON.stringify(wideEnd.table.wrapper.rect));
        assert.equal(wideEnd.table.rows[0].length, 9);
    });
    await page.keyboard.press('Home');
    await page.waitForFunction(() => {
        const wrapper = document.querySelector('.NB-grid-table-scroll-wrap');
        return wrapper && wrapper.scrollLeft <= 1;
    }, null, { timeout: 5000 });
    await page.keyboard.press('ArrowDown');
    await page.keyboard.press('ArrowDown');
    await page.keyboard.press('ArrowDown');
    await page.keyboard.press('ArrowDown');
    await page.waitForFunction(() => {
        const wrapper = document.querySelector('.NB-grid-table-scroll-wrap');
        return wrapper && wrapper.scrollTop > 0;
    }, null, { timeout: 5000 });
    const wideDown = await readLayout(page);
    ok('keyboard ArrowDown scrolls a tall table without changing the story', () => {
        assert.equal(wideDown.table.wrapper.scrollTop > 0, true);
        assert.equal(wideDown.table.wrapper.scrollLeft <= 1, true);
        assert.equal(wideDown.table.wrapper.style.position, 'static');
    });
    await page.evaluate(() => {
        const wrapper = document.querySelector('.NB-grid-table-scroll-wrap');
        wrapper.scrollTop = wrapper.scrollHeight;
    });
    await page.waitForFunction(() => {
        const wrapper = document.querySelector('.NB-grid-table-scroll-wrap');
        const rows = wrapper.querySelectorAll('tbody > tr');
        const last = rows[rows.length - 1].getBoundingClientRect();
        const box = wrapper.getBoundingClientRect();
        return last.bottom <= box.bottom + 1 && last.top >= box.top - 1;
    }, null, { timeout: 5000 });
    ok('the last row is reachable at the end of the local table region', () => {});
    await shot(page, 'r54-reader-wide-table-1440.png');

    // Headerless table: keep it semantic and locally scrollable, never fake labels.
    await page.evaluate((html) => {
        const gr = NEWSBLUR.app.grid_reader;
        gr.story.set('story_content', html);
        gr.apply_content(html);
    }, headerlessFixture());
    await page.waitForFunction(() => {
        const table = document.querySelector('.NB-grid-reader-story table');
        const wrapper = table && table.closest('.NB-grid-table-scroll-wrap');
        return table && wrapper && table.className.indexOf('NB-grid-table-local-scroll') !== -1;
    }, null, { timeout: 5000 });
    const headerless = await readLayout(page);
    assertNoHorizontalOverflow(headerless, 'headerless 1440');
    ok('headerless table stays a real semantic table with no invented column labels', () => {
        assert.equal(headerless.table.className.indexOf('NB-grid-table-stacked'), -1);
        assert.equal(headerless.table.thead.length, 0);
        assert.equal(headerless.table.rowCount, 3);
        for (const row of headerless.table.rows) {
            assert.deepEqual(row.map((c) => c.label), [null, null, null]);
        }
        assert.equal(headerless.table.wrapper.role, 'region');
        assert.equal(headerless.table.wrapper.tabindex, '0');
    });

    // Multi-level header: preserve rowspan/colspan and scroll locally.
    await page.evaluate((html) => {
        const gr = NEWSBLUR.app.grid_reader;
        gr.story.set('story_content', html);
        gr.apply_content(html);
    }, multiLevelFixture());
    await page.waitForFunction(() => {
        const table = document.querySelector('.NB-grid-reader-story table');
        return table && table.querySelectorAll('thead > tr').length === 2;
    }, null, { timeout: 5000 });
    const multi = await readLayout(page);
    assertNoHorizontalOverflow(multi, 'multi-level 1440');
    ok('multi-level header preserves its thead rows and spans', () => {
        assert.equal(multi.table.thead.length, 2);
        assert.equal(multi.table.thead[0][0].rowspan, 2);
        assert.equal(multi.table.thead[0][1].colspan, 2);
        assert.equal(multi.table.className.indexOf('NB-grid-table-stacked'), -1);
    });

    // 390 headerless: no fake labels and no document-level horizontal scroll.
    await page.setViewportSize({ width: 390, height: 844 });
    await page.waitForFunction(() => window.innerWidth === 390, null, { timeout: 5000 });
    await page.evaluate((html) => {
        const gr = NEWSBLUR.app.grid_reader;
        gr.story.set('story_content', html);
        gr.apply_content(html);
    }, headerlessFixture());
    await page.waitForFunction(() => {
        const table = document.querySelector('.NB-grid-reader-story table');
        const wrapper = table && table.closest('.NB-grid-table-scroll-wrap');
        return table && wrapper && table.className.indexOf('NB-grid-table-local-scroll') !== -1;
    }, null, { timeout: 5000 });
    const headerless390 = await readLayout(page);
    assertNoHorizontalOverflow(headerless390, 'headerless 390');
    ok('390 headerless table remains semantic, locally scrollable and unlabelled', () => {
        assert.equal(headerless390.table.className.indexOf('NB-grid-table-stacked'), -1);
        assert.equal(headerless390.table.thead.length, 0);
        for (const row of headerless390.table.rows) {
            assert.deepEqual(row.map((c) => c.label), [null, null, null]);
        }
        assert.ok(headerless390.table.wrapper.scrollWidth > headerless390.table.wrapper.clientWidth + 1);
    });

    // Focus/scroll restore through Tab and Enter, using a genuinely scrollable list.
    await page.keyboard.press('Escape');
    await waitForClosed(page);
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.waitForFunction(() => window.innerWidth === 1440, null, { timeout: 5000 });
    await waitForListScrollIdle(page);
    listStyle = await page.evaluate(() => {
        const list = document.getElementById('story_titles');
        const before = { maxHeight: list.style.maxHeight, overflowY: list.style.overflowY };
        list.style.maxHeight = '120px';
        list.style.overflowY = 'auto';
        list.scrollTop = 0;
        return { before, scrollHeight: list.scrollHeight, clientHeight: list.clientHeight };
    });
    assert.ok(listStyle.scrollHeight > listStyle.clientHeight, 'story list fixture must be scrollable');
    await page.locator('.NB-story-title-container[data-nb-story-hash="' + layoutStory.hash + '"] .story_title:visible').first().focus();
    // Focus first: focusing a card can scroll the list, so the position we
    // expect to restore must be taken after the keyboard target is in place.
    const beforeScroll = await page.evaluate(() => {
        const list = document.getElementById('story_titles');
        list.scrollTop = Math.min(30, list.scrollHeight - list.clientHeight);
        return list.scrollTop;
    });
    assert.ok(beforeScroll > 0, 'story list fixture must expose a non-zero scroll position');
    await page.keyboard.press('Enter');
    await waitForOpen(page, { hash: layoutStory.hash });
    await page.keyboard.press('Tab');
    const tabState = await page.evaluate(() => {
        const active = document.activeElement;
        const panel = document.querySelector('.NB-grid-reader-panel');
        return {
            inside: !!(active && panel && panel.contains(active)),
            tag: active ? active.tagName : '',
            text: active ? (active.innerText || active.getAttribute('aria-label') || '').trim().slice(0, 80) : ''
        };
    });
    ok('Tab from the dialog moves focus to a real control inside the overlay', () => {
        assert.equal(tabState.inside, true, 'focus left the overlay: ' + JSON.stringify(tabState));
        assert.ok(tabState.tag === 'BUTTON' || tabState.tag === 'A' || tabState.tag === 'INPUT', 'unexpected focus target: ' + JSON.stringify(tabState));
    });
    await page.keyboard.press('Escape');
    await waitForClosed(page);
    await page.waitForFunction((hash) => {
        const active = document.activeElement;
        const container = active && active.closest('.NB-story-title-container');
        return !!container && container.getAttribute('data-nb-story-hash') === hash;
    }, layoutStory.hash, { timeout: 5000 });
    const afterScroll = await page.evaluate(() => document.getElementById('story_titles').scrollTop);
    const restoreFocusIsStoryTitle = await page.evaluate(() => document.activeElement.classList.contains('story_title'));
    ok('closing after Tab/Enter returns focus and restores the list scroll position', () => {
        assert.ok(Math.abs(afterScroll - beforeScroll) <= 1, 'scrollTop ' + afterScroll + ' != ' + beforeScroll);
        assert.equal(restoreFocusIsStoryTitle, true);
    });

    await page.evaluate(({ before }) => {
        const list = document.getElementById('story_titles');
        list.style.maxHeight = before.maxHeight;
        list.style.overflowY = before.overflowY;
    }, { before: listStyle.before });

    assert.deepEqual(errors, [], 'page errors: ' + errors.join(' | '));
    console.log('R54 reader behavior passed: ' + checks + ' checks');
} finally {
    try {
        if (page && !page.isClosed()) {
            await page.evaluate(({ focus, theme, fulltext }) => {
                if (NEWSBLUR.Preferences) NEWSBLUR.Preferences.story_fulltext_preference = fulltext;
                if (NEWSBLUR.reader && NEWSBLUR.reader.set_focus_mode) {
                    NEWSBLUR.reader.set_focus_mode(focus, { save: false, restore: false });
                }
                if (NEWSBLUR.reader && NEWSBLUR.reader.switch_theme) NEWSBLUR.reader.switch_theme(theme);
            }, { focus: initialPrefs ? initialPrefs.focus : false, theme: initialPrefs ? initialPrefs.theme : 'light', fulltext: initialFulltextPref || 'rss' }).catch(() => {});
        }
    } catch (e) {}
    if (context) await context.close().catch(() => {});
    await browser.close().catch(() => {});
}
