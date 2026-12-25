// R57-A: grid continue-reading behavior.
//
// Covers the overlay-aware capture/restore path added in R57:
//   * GridReaderView.reading_context() instead of reader.story_scroller()
//   * scroll -> debounce -> localStorage record (layout=grid)
//   * reload -> dashboard card/rail -> exact story_hash -> grid overlay restore
//   * zero translate / AI / fulltext network requests during capture + restore
//   * rapid A->B switching and background list scrolling do not cross records
//   * fulltext record without local full text falls back to RSS with a hint
//   * invalid grid record is cleared and does not open another story
//   * zh-Hans catalog is active and the continue-reading copy is localized
//
// Run against the local rssnews_test stack:
//   NODE_PATH=/opt/dsh-projects/rssnews/.tools/node_modules \
//   CHROME_PATH=/usr/bin/chromium \
//   node tests/browser/r57_continue_grid_behavior.mjs
//
// CI env:
//   R57_BASE_URL (default http://127.0.0.1:8091)
//   R57_USERNAME, R57_PASSWORD, R57_FEED_ID, R57_GUID_A, R57_GUID_B
//   (fall back to R39_USERNAME/R39_PASSWORD/R39_FEED_ID/R39_GUID_A/R39_GUID_B)
//   CHROME_PATH, NODE_PATH (Playwright is resolved from NODE_PATH)
//
// The R39 seed is the primary fixture: long COMPLEX_HTML RSS story
// (r38-complex-layout) plus short RSS stories r37-local-0/r37-local-1, and
// user r39browser with language=zh-hans.

import assert from 'node:assert/strict';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');

const BASE_URL = (process.env.R57_BASE_URL || process.env.R55_BASE_URL || process.env.R54_BASE_URL || 'http://127.0.0.1:8091').replace(/\/$/, '');
const CHROME = process.env.CHROME_PATH || '/usr/bin/chromium';
const DEFAULTS = {
    username: 'r39browser',
    password: 'r39-browser-password',
    feedId: 2,
    guidA: 'r38-complex-layout',
    guidB: 'r37-local-0',
};
const USERNAME = process.env.R57_USERNAME || process.env.R39_USERNAME || DEFAULTS.username;
const PASSWORD = process.env.R57_PASSWORD || process.env.R39_PASSWORD || DEFAULTS.password;
const FEED_ID = Number(process.env.R57_FEED_ID || process.env.R39_FEED_ID || DEFAULTS.feedId);
const GUID_A = process.env.R57_GUID_A || process.env.R39_GUID_A || DEFAULTS.guidA;
const GUID_B = process.env.R57_GUID_B || process.env.R39_GUID_B || DEFAULTS.guidB;

const STORAGE_PREFIX = 'nb-continue-reading:v1:user:';
const NOTICE_PREFIX = 'nb-continue-reading:notice:v1:user:';
const PENDING_KEY = 'nb-continue-reading:pending:v1';
const BLOCK_SELECTOR = 'p, h1, h2, h3, h4, h5, h6, li, blockquote, pre, td, th, figcaption';
// Only xhr/fetch requests are counted, so static assets such as translator.js
// never match.  The endpoints are /reader/translate, /rss_feeds/original_text
// and the AI digest/summary routes.
const FORBIDDEN_REQUEST = /(\/reader\/translate|original_text|ai[-_]?digest|ai[-_]?summary|ai_digest|ai_summary)/i;
// R57 P0 fix: restoring a fulltext record on a fresh page may read the server's
// saved full text through the cached-only read. That path never fetches the
// publisher and never calls AI; any other original_text request is forbidden.
function isCachedOnlyFulltextRead(url) {
    return /original_text/i.test(url) && /[?&]cached_only=1(?:&|$)/.test(url);
}
function isForbiddenRequest(url) {
    if (!FORBIDDEN_REQUEST.test(url)) return false;
    return !isCachedOnlyFulltextRead(url);
}
function cachedOnlyReads(tracker, mark) {
    return tracker.requests.slice(mark)
        .filter((r) => (r.type === 'xhr' || r.type === 'fetch') && isCachedOnlyFulltextRead(r.url));
}

let checks = 0;
function ok(label) {
    checks += 1;
    console.log('ok - ' + label);
}

async function waitReader(page, requireContinue) {
    await page.waitForFunction((need) => {
        if (!window.NEWSBLUR || !NEWSBLUR.reader || !NEWSBLUR.assets || !NEWSBLUR.Globals) return false;
        if (!NEWSBLUR.Globals.user_id) return false;
        if (need && (!NEWSBLUR.ReaderContinue || !NEWSBLUR.ReaderContinue._state.ready)) return false;
        return true;
    }, requireContinue, { timeout: 60000 });
}

async function login(page) {
    await page.goto(BASE_URL + '/', { waitUntil: 'domcontentloaded', timeout: 60000 });
    if (await page.locator('input[name="login-username"]').count()) {
        await page.fill('input[name="login-username"]', USERNAME);
        await page.fill('input[name="login-password"]', PASSWORD);
        await page.locator('input[name="login-password"]').press('Enter');
    }
    await waitReader(page, true);
    return page.evaluate(() => String(NEWSBLUR.Globals.user_id));
}

function track(page) {
    const state = { requests: [], errors: [] };
    page.on('request', (req) => state.requests.push({ url: req.url(), type: req.resourceType() }));
    page.on('pageerror', (err) => state.errors.push(String(err)));
    return state;
}

async function ensureZhCatalog(page) {
    const current = await page.evaluate(async () => {
        const res = await fetch('/profile/language', { credentials: 'same-origin' });
        const data = await res.json();
        return data.language || 'auto';
    });
    if (!/^zh[-_]hans$/i.test(current)) {
        const result = await page.evaluate(async () => {
            const body = new URLSearchParams();
            body.set('language', 'zh-Hans');
            const res = await fetch('/profile/language', {
                method: 'POST',
                credentials: 'same-origin',
                headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
                body: body.toString()
            });
            return await res.json();
        });
        assert.equal(result.code, 1, 'language switch accepted');
        await page.reload({ waitUntil: 'domcontentloaded', timeout: 60000 });
        await waitReader(page, true);
    }
    const strings = await page.evaluate(() => ({
        continueReading: gettext('Continue reading'),
        device: gettext('Saved on this device only'),
        paragraph: gettext('Paragraph %(number)s'),
        lastRead: gettext('Last read'),
        clearRecord: gettext('Clear continue reading record'),
        cleared: gettext('Continue reading was cleared: that story is no longer available in this feed.'),
        fulltextMissing: gettext('Saved full text is not available on this device. Showing the RSS content.')
    }));
    assert.equal(strings.continueReading, '继续阅读');
    assert.equal(strings.device, '仅保存在此设备');
    assert.equal(strings.paragraph, '第 %(number)s 段');
    assert.equal(strings.lastRead, '上次阅读');
    assert.equal(strings.clearRecord, '清除继续阅读记录');
    assert.ok(strings.cleared.includes('继续阅读记录已清除'));
    assert.ok(strings.fulltextMissing.includes('已保存的全文在此设备上不可用'));
}

async function clearContinueStorage(page) {
    await page.evaluate(() => {
        Object.keys(localStorage)
            .filter((k) => k.indexOf('nb-continue-reading') === 0)
            .forEach((k) => localStorage.removeItem(k));
        Object.keys(sessionStorage)
            .filter((k) => k.indexOf('nb-continue-reading') === 0)
            .forEach((k) => sessionStorage.removeItem(k));
        if (window.NEWSBLUR && NEWSBLUR.ReaderContinue) NEWSBLUR.ReaderContinue.render();
    });
}

async function cardInfo(page) {
    return page.evaluate(() => {
        const card = document.getElementById('NB-continue-reading-card');
        const rail = document.getElementById('NB-continue-reading');
        const text = (el, sel) => {
            const node = el ? el.querySelector(sel) : null;
            return node ? node.textContent.trim() : null;
        };
        const clear = card ? card.querySelector('[data-continue-action="clear"]') : null;
        return {
            exists: !!card,
            hidden: card ? card.hidden : null,
            visible: !!(card && card.getClientRects().length),
            hash: card ? card.getAttribute('data-continue-hash') : null,
            feed: card ? card.getAttribute('data-continue-feed') : null,
            title: text(card, '.NB-continue-card-title'),
            source: text(card, '.NB-continue-card-source'),
            position: text(card, '.NB-continue-card-position'),
            time: text(card, '.NB-continue-card-time'),
            kicker: text(card, '.NB-continue-card-kicker'),
            empty: text(card, '.NB-continue-card-empty-text'),
            cardAria: card ? card.getAttribute('aria-label') : null,
            clearAria: clear ? clear.getAttribute('aria-label') : null,
            railExists: !!rail,
            railHidden: rail ? rail.hidden : null,
            railVisible: !!(rail && rail.getClientRects().length),
            railLabel: text(rail, '.NB-rail-label'),
            railAria: rail ? rail.getAttribute('aria-label') : null,
            railHref: rail ? rail.getAttribute('href') : null
        };
    });
}

async function readRecord(page, key) {
    return page.evaluate((k) => {
        const raw = localStorage.getItem(k);
        return raw ? JSON.parse(raw) : null;
    }, key);
}

async function readNotice(page, key) {
    return page.evaluate((k) => localStorage.getItem(k), key);
}

async function openGridFeed(page) {
    await page.evaluate((id) => NEWSBLUR.reader.open_feed(id, { force: true }), FEED_ID);
    await page.waitForFunction((id) => NEWSBLUR.reader.active_feed === id && NEWSBLUR.assets.stories.length >= 2, FEED_ID, { timeout: 30000 });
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

async function storyInfo(page, guid) {
    const info = await page.evaluate((g) => {
        const model = NEWSBLUR.assets.stories.find((s) => s.id === g || s.get('story_guid') === g);
        if (!model) return null;
        const feed = model.feed();
        return {
            hash: model.get('story_hash'),
            title: model.get('story_title'),
            source: feed ? (feed.get('feed_title') || '') : '',
            guid: model.get('story_guid')
        };
    }, guid);
    assert.ok(info, `story ${guid} not found in feed ${FEED_ID}`);
    return info;
}

async function clickGridCard(page, hash) {
    const card = page.locator(`.NB-story-title-container[data-nb-story-hash="${hash}"] .story_title:visible`).first();
    await card.waitFor({ state: 'visible', timeout: 20000 });
    await card.click();
}

async function waitGridOpen(page, hash, mode) {
    await page.waitForFunction(({ hash, mode }) => {
        const gr = window.NEWSBLUR && NEWSBLUR.app && NEWSBLUR.app.grid_reader;
        if (!gr || !gr.is_open()) return false;
        const s = gr.state();
        if (!s.is_open || s.story_hash !== hash) return false;
        if (s.content_loading) return false;
        if (mode && s.content_mode !== mode) return false;
        const ctx = gr.reading_context && gr.reading_context();
        return !!(ctx && ctx.ready && ctx.story_hash === hash);
    }, { hash, mode: mode || null }, { timeout: 30000 });
}

async function scrollGrid(page, opts = {}) {
    return page.evaluate(({ selector, deep }) => {
        const gr = NEWSBLUR.app.grid_reader;
        const ctx = gr.reading_context();
        if (!ctx) return { error: 'no reading context' };
        const scroller = ctx.scroll_element;
        const content = ctx.content_root;
        const blocks = content.querySelectorAll(selector);
        const sRect = scroller.getBoundingClientRect();
        const max = Math.max(0, scroller.scrollHeight - scroller.clientHeight);
        const candidates = [];
        for (let i = 1; i < blocks.length; i++) {
            const rect = blocks[i].getBoundingClientRect();
            if (rect.height <= 0 || rect.width <= 0) continue;
            const blockTop = rect.top - sRect.top + scroller.scrollTop;
            for (const offset of [0.5, 0.25, 0.75]) {
                const target = blockTop + offset * rect.height - sRect.height * 0.25;
                if (target > 5 && target < max - 5) {
                    candidates.push({ paragraph: i, offset: offset, target: target });
                    break;
                }
            }
        }
        if (!candidates.length) return { error: 'no scroll candidate', blocks: blocks.length, max: max };
        const choice = deep ? candidates[Math.floor(candidates.length * 0.8)] : candidates[0];
        // The product only captures after real reader input.  Programmatic
        // scrollTop is not user intent, so announce a wheel event first.
        scroller.dispatchEvent(new WheelEvent('wheel', { bubbles: true, cancelable: true, deltaY: 120 }));
        scroller.scrollTop = choice.target;
        return { choice: choice, max: max, actual: scroller.scrollTop, blocks: blocks.length, candidates: candidates.length };
    }, { selector: BLOCK_SELECTOR, deep: !!opts.deep });
}

async function measureGrid(page, record) {
    return page.evaluate(({ record, selector }) => {
        const gr = NEWSBLUR.app.grid_reader;
        const ctx = gr && gr.reading_context && gr.reading_context();
        if (!ctx) return { error: 'no context' };
        const scroller = ctx.scroll_element;
        const content = ctx.content_root;
        const blocks = content.querySelectorAll(selector);
        const sRect = scroller.getBoundingClientRect();
        const lineY = sRect.top + sRect.height * 0.25;
        let first = -1;
        let last = -1;
        let lineBlock = null;
        let lineOffset = 0;
        for (let i = 0; i < blocks.length; i++) {
            const rect = blocks[i].getBoundingClientRect();
            if (rect.height <= 0 || rect.width <= 0) continue;
            if (first === -1) first = i;
            last = i;
            if (lineY >= rect.top && lineY <= rect.bottom) {
                lineBlock = i;
                lineOffset = Math.round(((lineY - rect.top) / rect.height) * 10000) / 10000;
                break;
            }
            if (rect.top > lineY) {
                lineBlock = i;
                lineOffset = 0;
                break;
            }
        }
        let reading = null;
        if (lineBlock !== null) {
            reading = { paragraph: lineBlock, offset: lineOffset };
        } else if (last !== -1) {
            if (lineY < blocks[first].getBoundingClientRect().top) reading = { paragraph: first, offset: 0 };
            else reading = { paragraph: last, offset: 1 };
        }

        let expected = null;
        if (record && record.anchor && blocks.length) {
            let idx = Math.min(Math.max(record.anchor.paragraph, 0), blocks.length - 1);
            let block = blocks[idx];
            let rect = block.getBoundingClientRect();
            if (rect.height <= 0) {
                for (let distance = 1; distance < blocks.length; distance++) {
                    const after = idx + distance;
                    const before = idx - distance;
                    if (after < blocks.length && blocks[after].getBoundingClientRect().height > 0) {
                        block = blocks[after];
                        rect = block.getBoundingClientRect();
                        break;
                    }
                    if (before >= 0 && blocks[before].getBoundingClientRect().height > 0) {
                        block = blocks[before];
                        rect = block.getBoundingClientRect();
                        break;
                    }
                }
            }
            if (rect.height > 0) {
                const blockTop = rect.top - sRect.top + scroller.scrollTop;
                const max = Math.max(0, scroller.scrollHeight - scroller.clientHeight);
                expected = blockTop + record.anchor.offset * rect.height - sRect.height * 0.25;
                expected = Math.max(0, Math.min(max, expected));
            }
        }

        return {
            hash: ctx.story_hash,
            contentMode: ctx.content_mode,
            scrollTop: scroller.scrollTop,
            maxScroll: Math.max(0, scroller.scrollHeight - scroller.clientHeight),
            blockCount: blocks.length,
            reading: reading,
            expected: expected,
            selectionGeneration: ctx.selection_generation,
            contentGeneration: ctx.content_generation
        };
    }, { record: record, selector: BLOCK_SELECTOR });
}

async function waitForRecord(page, key, predicate, timeout = 15000) {
    const started = Date.now();
    let last = null;
    while (Date.now() - started < timeout) {
        last = await readRecord(page, key);
        if (last && predicate(last)) return last;
        await page.waitForTimeout(150);
    }
    throw new Error('record was not captured: ' + JSON.stringify(last));
}

function assertRestoredGrid(result, record, expectedMode, label) {
    assert.equal(result.hash, record.story_hash, label + ': same story');
    assert.ok(result.reading, label + ': reading line should be in a block');
    assert.ok(Math.abs(result.reading.paragraph - record.anchor.paragraph) <= 1,
        `${label}: paragraph within 1 (got ${result.reading.paragraph}, want ${record.anchor.paragraph})`);
    assert.ok(Math.abs(result.reading.offset - record.anchor.offset) <= 0.10,
        `${label}: offset within 0.10 (got ${result.reading.offset}, want ${record.anchor.offset})`);
    if (result.expected !== null) {
        assert.ok(Math.abs(result.scrollTop - result.expected) <= 6,
            `${label}: scrollTop near the anchor target (got ${result.scrollTop}, want ${result.expected})`);
    }
    assert.equal(result.contentMode, expectedMode, label + ': content mode');
}

async function assertNoForbidden(page, tracker, mark, label) {
    const requests = tracker.requests
        .slice(mark)
        .filter((r) => (r.type === 'xhr' || r.type === 'fetch') && isForbiddenRequest(r.url));
    assert.equal(requests.length, 0, `${label}: unexpected requests: ${requests.map((r) => r.url).join(', ')}`);
    const dom = await page.evaluate(() => {
        const visible = (el) => !el.hidden && el.getClientRects().length > 0;
        return {
            translations: Array.from(document.querySelectorAll('.NB-ai-translation')).filter(visible).length,
            summaries: Array.from(document.querySelectorAll('.NB-ai-summary-body')).filter(visible).length
        };
    });
    assert.equal(dom.translations, 0, label + ': auto translation is visible');
    assert.equal(dom.summaries, 0, label + ': auto summary is visible');
}

async function main() {
    console.log(`# R57-A grid continue reading: ${BASE_URL}`);
    const browser = await chromium.launch({
        executablePath: CHROME,
        headless: true,
        args: ['--no-sandbox', '--disable-dev-shm-usage']
    });
    const allErrors = [];
    try {
        const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
        const page = await context.newPage();
        const tracker = track(page);
        page.on('pageerror', (err) => allErrors.push(String(err)));

        const uid = await login(page);
        ok(`primary account ${USERNAME} logged in (uid ${uid})`);

        await ensureZhCatalog(page);
        ok('zh-Hans catalog active for continue-reading strings');

        const startedInFocus = await page.evaluate(() => !!(NEWSBLUR.reader.flags && NEWSBLUR.reader.flags.focus_mode));
        if (startedInFocus) {
            const focusSaved = page.waitForResponse(
                (r) => r.request().method() === 'POST' && r.url().indexOf('/profile/set_preference') >= 0,
                { timeout: 8000 }
            ).catch(() => null);
            await page.evaluate(() => NEWSBLUR.reader.set_focus_mode(false));
            await focusSaved;
            await page.waitForFunction(() => !document.body.classList.contains('NB-focus-mode'), null, { timeout: 5000 });
        }
        ok('normal layout (focus mode off) before the grid checks: ' + (startedInFocus ? 'exited saved focus mode' : 'already normal'));

        await clearContinueStorage(page);
        const primaryKey = STORAGE_PREFIX + uid;
        const noticeKey = NOTICE_PREFIX + uid;
        let info = await cardInfo(page);
        assert.equal(info.railHidden, true, 'rail entry starts hidden with no record');
        assert.equal(info.hidden, true, 'dashboard card starts hidden with no record');
        ok('empty state hides the entry and the dashboard card');

        await openGridFeed(page);
        ok('feed opened in grid layout');

        const storyA = await storyInfo(page, GUID_A);
        const storyB = await storyInfo(page, GUID_B);

        // The saved-fulltext fixture is a different document than the RSS body.
        // Force RSS at runtime so the anchor paragraph is reproducible after
        // reload; the fulltext fallback path is exercised separately below.
        await page.evaluate(() => { NEWSBLUR.Preferences.story_fulltext_preference = 'rss'; });
        const layoutBefore = await page.evaluate((id) => NEWSBLUR.assets.view_setting(id, 'layout'), FEED_ID);
        assert.equal(layoutBefore, 'grid', 'feed should be in grid layout before capture');

        await clickGridCard(page, storyA.hash);
        await waitGridOpen(page, storyA.hash, 'rss');
        await page.waitForFunction(() => {
            const rc = NEWSBLUR.ReaderContinue;
            return !!(rc && rc._state && rc._state.ready && !rc._state.restoring);
        }, null, { timeout: 10000 });
        await page.waitForTimeout(1200);
        assert.equal(await readRecord(page, primaryKey), null,
            'initial overlay render must not capture without reader input');
        ok('opening the grid overlay does not capture a record by itself');

        let mark = tracker.requests.length;
        const scrollA = await scrollGrid(page, { deep: false });
        assert.ok(scrollA.choice && scrollA.choice.paragraph >= 1,
            'grid scroll must land on a non-first paragraph: ' + JSON.stringify(scrollA));
        let record = await waitForRecord(page, primaryKey,
            (r) => r.layout === 'grid' && r.story_hash === storyA.hash && r.anchor && r.anchor.paragraph >= 1);
        assert.equal(record.v, 1);
        assert.equal(String(record.user_id), String(uid));
        assert.equal(String(record.feed_id), String(FEED_ID));
        assert.equal(record.story_hash, storyA.hash);
        assert.equal(record.content_mode, 'rss');
        assert.equal(record.layout, 'grid');
        assert.equal(record.title, storyA.title);
        assert.equal(record.source, storyA.source);
        assert.deepEqual(Object.keys(record.anchor).sort(), ['offset', 'paragraph']);
        assert.ok(Number.isInteger(record.anchor.paragraph) && record.anchor.paragraph >= 1);
        assert.ok(record.anchor.offset >= 0 && record.anchor.offset <= 1);
        assert.ok(record.saved_at > 0 && record.saved_at <= Date.now() + 5000);
        const capturedA = await measureGrid(page, record);
        assert.equal(capturedA.reading.paragraph, record.anchor.paragraph, 'captured anchor matches the reading line');
        assert.ok(Math.abs(capturedA.reading.offset - record.anchor.offset) <= 0.02);
        ok(`grid capture: ${record.story_hash} paragraph ${record.anchor.paragraph + 1} offset ${record.anchor.offset} layout=grid`);
        await assertNoForbidden(page, tracker, mark, 'capture');
        ok('capture sends no translation/AI/fulltext requests');

        // Rapid A -> B: open B without waiting for the debounce.  open() must
        // flush A's latest position before B replaces the overlay.
        const scrollA2 = await scrollGrid(page, { deep: true });
        assert.ok(scrollA2.choice, 'deep scroll should find a candidate');
        await page.waitForTimeout(120);
        const measuredA2 = await measureGrid(page, null);
        await page.evaluate(({ hash }) => {
            const story = NEWSBLUR.assets.stories.find((s) => s.get('story_hash') === hash);
            NEWSBLUR.app.grid_reader.open(story, story.story_title_view);
        }, { hash: storyB.hash });
        await waitGridOpen(page, storyB.hash, 'rss');
        const afterSwitch = await readRecord(page, primaryKey);
        assert.ok(afterSwitch, 'switching stories should flush the current anchor');
        assert.equal(afterSwitch.story_hash, storyA.hash, 'rapid A->B must keep A, not B');
        assert.equal(afterSwitch.anchor.paragraph, measuredA2.reading.paragraph, 'flush must use A\'s latest reading line');
        assert.ok(Math.abs(afterSwitch.anchor.offset - measuredA2.reading.offset) <= 0.02);
        await page.waitForTimeout(1200);
        const stillA = await readRecord(page, primaryKey);
        assert.equal(stillA.story_hash, storyA.hash, 'B initial render must not overwrite A');
        assert.deepEqual(stillA.anchor, afterSwitch.anchor);
        ok('rapid A->B flush keeps A; B initial render does not overwrite it');

        // The B fixture is a short RSS story and cannot scroll.  Switch back to
        // the long A story and capture a new anchor there; the B initial render
        // check above already proves the switch did not overwrite A.
        await page.evaluate(({ hash }) => {
            const story = NEWSBLUR.assets.stories.find((s) => s.get('story_hash') === hash);
            NEWSBLUR.app.grid_reader.open(story, story.story_title_view);
        }, { hash: storyA.hash });
        await waitGridOpen(page, storyA.hash, 'rss');
        const beforeA3 = await readRecord(page, primaryKey);
        assert.ok(beforeA3, 'the previous A record should still exist after switching back');
        const scrollA3 = await scrollGrid(page, { deep: true });
        assert.ok(scrollA3.choice && scrollA3.choice.paragraph >= 1);
        record = await waitForRecord(page, primaryKey,
            (r) => r.layout === 'grid' && r.story_hash === storyA.hash && r.anchor &&
                r.anchor.paragraph >= 1 && r.saved_at > beforeA3.saved_at);
        assert.equal(record.content_mode, 'rss');
        const capturedB = await measureGrid(page, record);
        assert.equal(capturedB.reading.paragraph, record.anchor.paragraph);
        ok(`grid capture after switching back: ${record.story_hash} paragraph ${record.anchor.paragraph + 1}`);

        const beforeBg = await readRecord(page, primaryKey);
        await page.evaluate(() => {
            const list = document.getElementById('story_titles');
            if (list) list.scrollTop = list.scrollTop + 160;
            const container = document.querySelector('.NB-feed-stories-container');
            if (container) container.scrollTop = container.scrollTop + 160;
        });
        await page.waitForTimeout(1200);
        const afterBg = await readRecord(page, primaryKey);
        assert.equal(afterBg.story_hash, beforeBg.story_hash);
        assert.deepEqual(afterBg.anchor, beforeBg.anchor, 'background list scrolling must not replace the overlay anchor');
        ok('background list scrolling does not replace the overlay anchor');

        // ---- Dashboard: localized card/rail and the saved grid layout ----
        await page.goto(BASE_URL + '/', { waitUntil: 'domcontentloaded' });
        await waitReader(page, true);
        await page.waitForFunction((hash) => {
            const card = document.getElementById('NB-continue-reading-card');
            return !!(card && card.getClientRects().length && card.getAttribute('data-continue-hash') === hash);
        }, record.story_hash, { timeout: 15000 });
        const dashboardRecord = await readRecord(page, primaryKey);
        assert.ok(dashboardRecord);
        assert.equal(dashboardRecord.story_hash, record.story_hash);
        assert.equal(dashboardRecord.layout, 'grid');
        record = dashboardRecord;

        info = await cardInfo(page);
        assert.equal(info.exists, true);
        assert.equal(info.visible, true);
        assert.equal(info.hash, record.story_hash);
        assert.equal(info.feed, String(FEED_ID));
        assert.equal(info.title, record.title);
        assert.equal(info.source, record.source);
        assert.ok(info.kicker && info.kicker.includes('继续阅读'));
        assert.ok(info.kicker && info.kicker.includes('仅保存在此设备'));
        assert.ok(info.position && info.position.includes(`第 ${record.anchor.paragraph + 1} 段`), 'localized paragraph label');
        assert.ok(info.position && !info.position.includes('%'), 'no fake percentage');
        assert.ok(info.time && info.time.includes('上次阅读'));
        assert.ok(info.clearAria && info.clearAria.includes('清除继续阅读记录'));
        assert.equal(info.cardAria, '继续阅读');
        assert.equal(info.railLabel, '继续阅读');
        assert.ok(info.railAria && info.railAria.includes(record.title));
        assert.ok(info.railAria && info.railAria.includes('仅保存在此设备'));
        assert.ok(info.railHref && info.railHref.includes('story='));
        ok('dashboard card and rail use zh-Hans continue-reading copy');

        const layoutDashboard = await page.evaluate((id) => NEWSBLUR.assets.view_setting(id, 'layout'), FEED_ID);
        assert.equal(layoutDashboard, 'grid', 'layout preference must still be grid on the dashboard');
        ok('layout preference remains grid before restore');

        // ---- Restore from the dashboard card ----
        mark = tracker.requests.length;
        await page.locator('#NB-continue-reading-card .NB-continue-card-open').click();
        await page.waitForFunction(({ feed, hash }) => {
            const u = new URL(location.href);
            return u.pathname.startsWith('/site/' + feed) && u.searchParams.get('story') === hash;
        }, { feed: FEED_ID, hash: record.story_hash }, { timeout: 30000 });
        await waitReader(page, true);
        await page.waitForFunction((hash) => {
            const gr = NEWSBLUR.app.grid_reader;
            if (!gr) return false;
            const s = gr.state();
            if (!s.is_open || s.story_hash !== hash || s.content_loading) return false;
            if (sessionStorage.getItem('nb-continue-reading:pending:v1')) return false;
            const rc = NEWSBLUR.ReaderContinue;
            return !!(rc && rc._state && !rc._state.pending && !rc._state.restoring);
        }, record.story_hash, { timeout: 30000 });
        let restored = null;
        const deadline = Date.now() + 15000;
        while (Date.now() < deadline) {
            restored = await measureGrid(page, record);
            if (restored && restored.reading &&
                Math.abs(restored.reading.paragraph - record.anchor.paragraph) <= 1 &&
                Math.abs(restored.reading.offset - record.anchor.offset) <= 0.10) break;
            await page.waitForTimeout(200);
        }
        assert.ok(restored && restored.reading, 'restored grid content must expose a reading line');
        assertRestoredGrid(restored, record, 'rss', 'grid restore');
        await assertNoForbidden(page, tracker, mark, 'restore');
        ok(`grid restore: ${record.story_hash} paragraph ${restored.reading.paragraph + 1} offset ${restored.reading.offset}`);
        ok('restore sends no translation/AI/fulltext requests');

        const layoutAfterRestore = await page.evaluate((id) => NEWSBLUR.assets.view_setting(id, 'layout'), FEED_ID);
        assert.equal(layoutAfterRestore, 'grid', 'restoring a grid record must not change the layout preference');
        ok('restore keeps the saved grid layout preference');

        // ---- Fulltext record whose saved full text is on the server (R57 P0 fix) ----
        // A fresh page has no local full text but the server keeps a saved copy.
        // Restoring must read that copy through cached_only=1, land on the same
        // paragraph and never fall back to RSS or fetch the publisher / call AI.
        // The r39 seed's saved copy is two short paragraphs, so the saved copy the
        // server returns here is long enough to scroll and anchor inside.
        const longSaved = Array.from({ length: 24 }, (_, i) =>
            '<p>Saved full text paragraph ' + (i + 1) +
            ' — the reader restores a position inside this saved copy, not inside the RSS body. ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.</p>').join('');
        await page.route('**/original_text**', (route) => route.fulfill({
            status: 200,
            contentType: 'application/json',
            body: JSON.stringify({
                feed_id: FEED_ID,
                story_hash: record.story_hash,
                original_text: longSaved,
                original_text_meta: {
                    status: 'saved',
                    reason: 'quality_better',
                    candidate: { chars: longSaved.length, score: 0.9, paragraphs: 24 },
                    fetched_at: new Date().toISOString()
                },
                cache_revision: 'r57-test-cache',
                content_sha256: 'r57-test-cache',
                cache_valid: true,
                cache_verification: 'verified',
                cached_only: true,
                failed: false
            })
        }));
        const switchedToFulltext = await page.evaluate(() => {
            const buttons = Array.from(document.querySelectorAll('.NB-grid-reader-content-mode[data-content-mode="fulltext"]'))
                .filter((el) => el.getClientRects().length > 0);
            if (!buttons.length) return false;
            buttons[0].click();
            return true;
        });
        assert.equal(switchedToFulltext, true, 'the grid overlay exposes a fulltext content-mode button');
        await page.waitForFunction((hash) => {
            const gr = NEWSBLUR.app.grid_reader;
            const s = gr && gr.state();
            return !!(s && s.is_open && s.story_hash === hash && !s.content_loading && s.content_mode === 'fulltext');
        }, record.story_hash, { timeout: 20000 });
        const fullScroll = await scrollGrid(page, { deep: true });
        assert.ok(fullScroll.choice, 'fulltext scroll should find a candidate: ' + JSON.stringify(fullScroll));
        const fullRecord = await waitForRecord(page, primaryKey,
            (r) => r.story_hash === record.story_hash && r.content_mode === 'fulltext' && r.anchor && r.anchor.paragraph >= 1, 15000);
        assert.equal(fullRecord.layout, 'grid', 'the fulltext record keeps the grid layout marker');

        await page.goto(BASE_URL + '/', { waitUntil: 'domcontentloaded' });
        await waitReader(page, true);
        await page.waitForFunction((hash) => {
            const card = document.getElementById('NB-continue-reading-card');
            return !!(card && card.getClientRects().length && card.getAttribute('data-continue-hash') === hash);
        }, record.story_hash, { timeout: 15000 });
        mark = tracker.requests.length;
        await page.locator('#NB-continue-reading').click();
        await page.waitForFunction(({ feed, hash }) => {
            const u = new URL(location.href);
            return u.pathname.startsWith('/site/' + feed) && u.searchParams.get('story') === hash;
        }, { feed: FEED_ID, hash: record.story_hash }, { timeout: 30000 });
        await waitReader(page, true);
        await page.waitForFunction((hash) => {
            const gr = NEWSBLUR.app.grid_reader;
            if (!gr) return false;
            const s = gr.state();
            if (!s.is_open || s.story_hash !== hash || s.content_loading || s.content_mode !== 'fulltext') return false;
            if (sessionStorage.getItem('nb-continue-reading:pending:v1')) return false;
            const rc = NEWSBLUR.ReaderContinue;
            return !!(rc && rc._state && !rc._state.pending && !rc._state.restoring);
        }, record.story_hash, { timeout: 30000 });
        restored = null;
        const deadlineFull = Date.now() + 15000;
        while (Date.now() < deadlineFull) {
            restored = await measureGrid(page, fullRecord);
            if (restored && restored.reading &&
                Math.abs(restored.reading.paragraph - fullRecord.anchor.paragraph) <= 1 &&
                Math.abs(restored.reading.offset - fullRecord.anchor.offset) <= 0.10) break;
            await page.waitForTimeout(200);
        }
        assertRestoredGrid(restored, fullRecord, 'fulltext', 'fulltext restore');
        const fullReads = cachedOnlyReads(tracker, mark);
        assert.equal(fullReads.length, 1, 'fulltext restore reads the saved full text exactly once: ' + JSON.stringify(fullReads.map((r) => r.url)));
        await assertNoForbidden(page, tracker, mark, 'fulltext restore');
        await page.unroute('**/original_text**');
        ok('a fulltext record restores the server saved full text once via cached_only and lands on the same paragraph');

        // ---- Fulltext record with no server-side saved full text: RSS fallback + hint ----
        await page.goto(BASE_URL + '/', { waitUntil: 'domcontentloaded' });
        await waitReader(page, true);
        await page.waitForFunction((hash) => {
            const card = document.getElementById('NB-continue-reading-card');
            return !!(card && card.getClientRects().length && card.getAttribute('data-continue-hash') === hash);
        }, record.story_hash, { timeout: 15000 });
        const fulltextRecord = Object.assign({}, record, { content_mode: 'fulltext', saved_at: Date.now() });
        await page.evaluate(({ key, rec }) => {
            localStorage.setItem(key, JSON.stringify(rec));
            NEWSBLUR.ReaderContinue.render();
        }, { key: primaryKey, rec: fulltextRecord });
        await page.waitForFunction((hash) => {
            const card = document.getElementById('NB-continue-reading-card');
            return !!(card && card.getAttribute('data-continue-hash') === hash && card.querySelector('.NB-continue-card-open'));
        }, record.story_hash, { timeout: 10000 });
        // The server answers the cached-only read with "no saved full text", which is
        // what a story that never had a saved copy returns in production.
        await page.route('**/original_text**', (route) => route.fulfill({
            status: 200,
            contentType: 'application/json',
            body: JSON.stringify({
                story_hash: record.story_hash,
                original_text: null,
                original_text_meta: {},
                failed: true,
                reason: 'no_cached_fulltext',
                cached_only: true
            })
        }));
        mark = tracker.requests.length;
        await page.locator('#NB-continue-reading').click();
        await page.waitForFunction(({ feed, hash }) => {
            const u = new URL(location.href);
            return u.pathname.startsWith('/site/' + feed) && u.searchParams.get('story') === hash;
        }, { feed: FEED_ID, hash: record.story_hash }, { timeout: 30000 });
        await waitReader(page, true);
        await page.waitForFunction((hash) => {
            const gr = NEWSBLUR.app.grid_reader;
            if (!gr) return false;
            const s = gr.state();
            if (!s.is_open || s.story_hash !== hash || s.content_loading || s.content_mode !== 'rss') return false;
            if (sessionStorage.getItem('nb-continue-reading:pending:v1')) return false;
            const rc = NEWSBLUR.ReaderContinue;
            const status = document.querySelector('.NB-grid-reader-content-status');
            return !!(rc && rc._state && !rc._state.pending && !rc._state.restoring &&
                status && status.textContent.includes('已保存的全文在此设备上不可用'));
        }, record.story_hash, { timeout: 30000 });
        restored = null;
        const deadline2 = Date.now() + 15000;
        while (Date.now() < deadline2) {
            restored = await measureGrid(page, record);
            if (restored && restored.reading &&
                Math.abs(restored.reading.paragraph - record.anchor.paragraph) <= 1 &&
                Math.abs(restored.reading.offset - record.anchor.offset) <= 0.10) break;
            await page.waitForTimeout(200);
        }
        assertRestoredGrid(restored, record, 'rss', 'fulltext fallback');
        const statusText = await page.evaluate(() => {
            const node = document.querySelector('.NB-grid-reader-content-status');
            return node ? node.textContent : '';
        });
        assert.ok(statusText.includes('已保存的全文在此设备上不可用'), 'fallback hint is visible');
        assert.equal(cachedOnlyReads(tracker, mark).length, 1, 'the fallback reads the saved full text cache exactly once');
        await assertNoForbidden(page, tracker, mark, 'fulltext fallback');
        await page.unroute('**/original_text**');
        ok('a fulltext record without a server-side saved full text falls back to RSS with a localized hint and no fulltext/AI requests');

        // ---- Invalid grid record: clear + localized notice, never open another story ----
        await page.goto(BASE_URL + '/', { waitUntil: 'domcontentloaded' });
        await waitReader(page, true);
        const missingHash = `${FEED_ID}:deadbeef`;
        await page.evaluate(({ key, rec }) => {
            localStorage.setItem(key, JSON.stringify(rec));
            NEWSBLUR.ReaderContinue.render();
        }, {
            key: primaryKey,
            rec: {
                v: 1,
                user_id: String(uid),
                story_hash: missingHash,
                feed_id: String(FEED_ID),
                title: 'Missing grid story',
                source: 'R39 Browser Feed',
                content_mode: 'rss',
                anchor: { paragraph: 0, offset: 0 },
                saved_at: Date.now(),
                layout: 'grid'
            }
        });
        await page.waitForFunction((hash) => {
            const card = document.getElementById('NB-continue-reading-card');
            return !!(card && card.getAttribute('data-continue-hash') === hash);
        }, missingHash, { timeout: 10000 });
        mark = tracker.requests.length;
        await page.locator('#NB-continue-reading').click();
        await page.waitForFunction(({ feed, hash }) => {
            const u = new URL(location.href);
            return u.pathname.startsWith('/site/' + feed) && u.searchParams.get('story') === hash;
        }, { feed: FEED_ID, hash: missingHash }, { timeout: 30000 });
        await page.waitForFunction((key) => !localStorage.getItem(key), primaryKey, { timeout: 30000 });
        const missing = await page.evaluate(({ key, noticeKey }) => {
            const card = document.getElementById('NB-continue-reading-card');
            const toast = Array.from(document.querySelectorAll('.NB-message-text'))
                .map((el) => el.textContent.trim()).join(' | ');
            const story = NEWSBLUR.reader.active_story;
            return {
                record: localStorage.getItem(key),
                notice: localStorage.getItem(noticeKey),
                empty: card ? ((card.querySelector('.NB-continue-card-empty-text') || {}).textContent || '') : '',
                toast: toast,
                active: story ? story.get('story_hash') : null,
                selected: NEWSBLUR.assets.stories.filter((s) => s.get('selected')).length,
                gridOpen: !!(NEWSBLUR.app.grid_reader && NEWSBLUR.app.grid_reader.is_open())
            };
        }, { key: primaryKey, noticeKey });
        assert.equal(missing.record, null);
        assert.ok(missing.empty.includes('继续阅读记录已清除'), 'localized empty state');
        assert.ok(missing.notice && missing.notice.includes('继续阅读记录已清除'));
        assert.ok(/继续阅读记录已清除|此文章在该订阅源中已不可用/.test(missing.toast), 'localized toast');
        assert.equal(missing.active, null, 'an invalid story must not open another story');
        assert.equal(missing.selected, 0, 'no other story may be selected');
        assert.equal(missing.gridOpen, false, 'no grid overlay may open for another story');
        const missingRequests = tracker.requests.slice(mark)
            .filter((r) => r.url.includes('story_changes') && r.url.includes('deadbeef'));
        assert.ok(missingRequests.length >= 1 && missingRequests.length <= 2,
            `bounded story_changes requests, got ${missingRequests.length}`);
        ok('invalid grid record is cleared with localized notice and no other story opens');

        // ---- Per-user records and logout ----
        await page.goto(BASE_URL + '/', { waitUntil: 'domcontentloaded' });
        await waitReader(page, true);
        await page.evaluate(({ key, rec }) => {
            localStorage.setItem(key, JSON.stringify(rec));
            NEWSBLUR.ReaderContinue.render();
        }, { key: primaryKey, rec: record });
        await page.waitForFunction((hash) => {
            const card = document.getElementById('NB-continue-reading-card');
            return !!(card && card.getAttribute('data-continue-hash') === hash);
        }, record.story_hash, { timeout: 10000 });
        const otherKey = STORAGE_PREFIX + '999999';
        const otherRecord = {
            v: 1,
            user_id: '999999',
            story_hash: `${FEED_ID}:cafebabe`,
            feed_id: String(FEED_ID),
            title: 'Other account grid story',
            source: 'R39 Browser Feed',
            content_mode: 'rss',
            anchor: { paragraph: 0, offset: 0 },
            saved_at: Date.now() - 120000,
            layout: 'grid'
        };
        await page.evaluate(({ key, rec }) => {
            localStorage.setItem(key, JSON.stringify(rec));
            NEWSBLUR.ReaderContinue.render();
        }, { key: otherKey, rec: otherRecord });
        const stillOurs = await cardInfo(page);
        assert.equal(stillOurs.title, record.title, 'another user record must not replace the current card');
        assert.notEqual(stillOurs.title, otherRecord.title);
        const logout = page.locator('a[href*="logout"]:visible').first();
        if (await logout.count()) await logout.click();
        else await page.evaluate(() => NEWSBLUR.reader.logout());
        await page.waitForFunction(() => !!document.querySelector('input[name="login-username"]'), null, { timeout: 30000 });
        assert.equal(await readRecord(page, primaryKey), null, 'logout must clear the current user record');
        assert.ok(await readRecord(page, otherKey), 'logout must not clear another user record');
        ok('records are per-user and logout clears only the current user');

        assert.deepEqual(allErrors, [], 'page errors');
        assert.deepEqual(tracker.errors, [], 'tracked page errors');
        ok('no page errors');
        console.log(`PASS ${checks} checks`);
    } finally {
        await browser.close();
    }
}

main().catch((err) => {
    console.error(err && err.stack ? err.stack : err);
    process.exit(1);
});
