// R56 P1-C: real browser 200% zoom readability.
//
// The test starts Chromium with a tiny MV3 helper extension. The service
// worker calls chrome.tabs.setZoom(tabId, 2), which uses the same HostZoomMap
// mechanism as Ctrl+'+'. The 100% CSS layout viewport is 1440x900 and becomes
// 720x450 with devicePixelRatio 2. This is a real browser zoom, not a viewport
// override or a CSS transform. The headless window outer size can include
// browser chrome, so only the CSS viewport is asserted exactly.
//
// Run against the local rssnews stack:
//   NODE_PATH=/opt/dsh-projects/rssnews/.tools/node_modules \
//     CHROME_PATH=/usr/bin/chromium node tests/browser/r56_zoom_behavior.mjs
//
// CI note: Chrome 137+ ignores --load-extension in some builds, so CI installs
// the full Playwright/Chrome-for-Testing Chromium and points CHROME_PATH at it.
// When the helper extension, the zoom or the 720x450 layout is unavailable the
// test prints an explicit BLOCKED reason and exits non-zero (R57-D01). It never
// reports a pass without observing the real 200% zoom.
import { createRequire } from 'node:module';
import assert from 'node:assert/strict';
import path from 'node:path';
import fs from 'node:fs/promises';
import os from 'node:os';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const EXT_DIR = path.join(ROOT, 'tests', 'browser', 'zoom_extension');
const BASE_URL = (process.env.R56_BASE_URL || process.env.R55_BASE_URL || process.env.R54_BASE_URL || 'http://127.0.0.1:8091').replace(/\/$/, '');
const USERNAME = process.env.R56_USERNAME || process.env.R55_USERNAME || process.env.R54_USERNAME || 'r54reader';
const PASSWORD = process.env.R56_PASSWORD || process.env.R55_PASSWORD || process.env.R54_PASSWORD || 'r54-reader-password';
const FEED_ID = Number(process.env.R56_FEED_ID || process.env.R55_FEED_ID || process.env.R54_FEED_ID || 0) || 5;
const CHROME = process.env.CHROME_PATH || '/usr/bin/chromium';
const ZOOM_FACTOR = 2;
const ZOOM_TYPE = 'browser-zoom (chrome.tabs.setZoom / HostZoomMap)';
const EXTENSION_NAME = 'R56 Zoom 200%';
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

let checks = 0;
class BlockedError extends Error {}
function blocked(reason, detail) {
    const suffix = detail === undefined ? '' : ': ' + JSON.stringify(detail);
    console.error('BLOCKED - r56_zoom_behavior: ' + reason + suffix);
    console.error('# checks: ' + checks);
    throw new BlockedError(reason + suffix);
}
async function check(name, fn) {
    await fn();
    checks += 1;
    console.log('ok ' + checks + ' - ' + name);
}

const errors = [];
function watchPage(page, label) {
    page.on('pageerror', (error) => errors.push(label + ': ' + String(error)));
}

async function findExtensionWorker(context) {
    const deadline = Date.now() + 12000;
    while (Date.now() < deadline) {
        for (const worker of context.serviceWorkers()) {
            try {
                const name = await worker.evaluate(() => chrome.runtime.getManifest().name);
                if (name === EXTENSION_NAME) return worker;
            } catch (error) {
                // The worker may be starting or stopping; try again.
            }
        }
        await sleep(250);
    }
    return null;
}

async function login(page) {
    await page.goto(BASE_URL + '/', { waitUntil: 'domcontentloaded', timeout: 60000 });
    if (await page.locator('input[name="login-username"]').count()) {
        await page.fill('input[name="login-username"]', USERNAME);
        await page.fill('input[name="login-password"]', PASSWORD);
        await page.locator('input[name="login-password"]').press('Enter');
    }
    await page.waitForFunction(() => {
        return window.NEWSBLUR && NEWSBLUR.reader && NEWSBLUR.assets && NEWSBLUR.Globals && NEWSBLUR.Globals.user_id;
    }, null, { timeout: 60000 });
}

async function ensureZoom(worker, page, label) {
    const url = page.url();
    const result = await worker.evaluate(async ({ url, zoom }) => {
        const tabs = await chrome.tabs.query({});
        const tab = tabs.find((item) => item.url === url);
        if (!tab) {
            return { error: 'tab-not-found', url, tabs: tabs.map((item) => item.url) };
        }
        const before = await chrome.tabs.getZoom(tab.id);
        let appliedBy = 'sw-onUpdated';
        if (Math.abs(before - zoom) > 0.001) {
            await chrome.tabs.setZoom(tab.id, zoom);
            appliedBy = 'sw-test-triggered';
        }
        const after = await chrome.tabs.getZoom(tab.id);
        const settings = await chrome.tabs.getZoomSettings(tab.id);
        return { tabId: tab.id, url: tab.url, before, after, settings, appliedBy };
    }, { url, zoom: ZOOM_FACTOR });
    result.label = label;
    return result;
}

async function measure(page) {
    return page.evaluate(() => {
        const se = document.scrollingElement || document.documentElement;
        const vv = window.visualViewport;
        return {
            url: location.href,
            innerWidth: window.innerWidth,
            innerHeight: window.innerHeight,
            outerWidth: window.outerWidth,
            outerHeight: window.outerHeight,
            devicePixelRatio: window.devicePixelRatio,
            visualViewport: vv ? { width: vv.width, height: vv.height, scale: vv.scale } : null,
            scrollingElement: {
                scrollWidth: se.scrollWidth,
                clientWidth: se.clientWidth,
                scrollHeight: se.scrollHeight,
                clientHeight: se.clientHeight
            },
            matchMedia768: window.matchMedia('(max-width: 768px)').matches
        };
    });
}

async function inspect(page, selector) {
    return page.evaluate((sel) => {
        const vw = window.innerWidth;
        const vh = window.innerHeight;
        return Array.from(document.querySelectorAll(sel)).map((el) => {
            const r = el.getBoundingClientRect();
            const style = window.getComputedStyle(el);
            const hasBox = r.width > 0 && r.height > 0;
            const visible = hasBox && style.display !== 'none' && style.visibility !== 'hidden' && parseFloat(style.opacity || '1') > 0;
            let viewportClip = null;
            if (hasBox) {
                if (r.left < -0.5) viewportClip = 'left';
                else if (r.right > vw + 0.5) viewportClip = 'right';
                else if (r.top < -0.5) viewportClip = 'top';
                else if (r.bottom > vh + 0.5) viewportClip = 'bottom';
            }
            let contentClip = null;
            if (el.scrollWidth > el.clientWidth + 1) contentClip = 'x';
            else if (el.scrollHeight > el.clientHeight + 1) contentClip = 'y';
            return {
                tag: el.tagName.toLowerCase(),
                cls: String(el.className || '').slice(0, 140),
                text: String(el.innerText || el.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 120),
                display: style.display,
                visibility: style.visibility,
                overflowX: style.overflowX,
                overflowY: style.overflowY,
                rect: {
                    left: +r.left.toFixed(2),
                    top: +r.top.toFixed(2),
                    right: +r.right.toFixed(2),
                    bottom: +r.bottom.toFixed(2),
                    width: +r.width.toFixed(2),
                    height: +r.height.toFixed(2)
                },
                visible,
                viewportClip,
                contentClip,
                scrollWidth: el.scrollWidth,
                clientWidth: el.clientWidth,
                scrollHeight: el.scrollHeight,
                clientHeight: el.clientHeight
            };
        });
    }, selector);
}

function assertFullyVisible(item, label) {
    assert.ok(item, label + ': element not found');
    assert.equal(item.visible, true, label + ' is not visible: ' + JSON.stringify({ rect: item.rect, display: item.display, visibility: item.visibility }));
    assert.equal(item.viewportClip, null, label + ' is clipped by the viewport (' + item.viewportClip + '): ' + JSON.stringify(item.rect));
    assert.equal(item.contentClip, null, label + ' content is clipped (' + item.contentClip + '): scroll ' + item.scrollWidth + '/' + item.clientWidth + ', height ' + item.scrollHeight + '/' + item.clientHeight);
}

function overlaps(a, b) {
    return a.left < b.right - 0.5 && b.left < a.right - 0.5 && a.top < b.bottom - 0.5 && b.top < a.bottom - 0.5;
}

function assertNoOverlap(items, label) {
    for (let i = 0; i < items.length; i += 1) {
        for (let j = i + 1; j < items.length; j += 1) {
            assert.ok(!overlaps(items[i].rect, items[j].rect), label + ': "' + items[i].text + '" overlaps "' + items[j].text + '"');
        }
    }
}

function assertPageNoOverflow(m, label) {
    assert.ok(m.scrollingElement.scrollWidth <= m.scrollingElement.clientWidth + 1,
        label + ': page horizontal overflow ' + m.scrollingElement.scrollWidth + ' > ' + m.scrollingElement.clientWidth);
}

// ---------------------------------------------------------------------------
// Continue-reading card and rail entry
// ---------------------------------------------------------------------------

async function checkContinue(page, evidence) {
    await page.evaluate(() => {
        if (NEWSBLUR.reader.flags.focus_mode) {
            NEWSBLUR.reader.set_focus_mode(false, { save: false, restore: false });
        }
    });
    await page.waitForFunction(() => !document.body.classList.contains('NB-focus-mode'), null, { timeout: 10000 });
    await page.waitForFunction(() => {
        return window.NEWSBLUR && NEWSBLUR.ReaderContinue && typeof NEWSBLUR.ReaderContinue.render === 'function';
    }, null, { timeout: 10000 });
    await page.evaluate(() => window.scrollTo(0, 0));

    const cssLinks = await page.evaluate(() => Array.from(document.querySelectorAll('link[href*="r55_continue"]')).map((link) => link.getAttribute('href')));
    const userId = await page.evaluate(() => String(NEWSBLUR.Globals.user_id));
    await page.evaluate(({ key }) => {
        const record = {
            v: 1,
            user_id: String(NEWSBLUR.Globals.user_id),
            story_hash: '5:93fa4b',
            feed_id: '5',
            title: 'R54 cached fulltext A — a long title that wraps at 200% zoom',
            source: 'R54 Feed',
            content_mode: 'fulltext',
            anchor: { paragraph: 0, offset: 0 },
            saved_at: Date.now() - 60000
        };
        localStorage.setItem(key, JSON.stringify(record));
        NEWSBLUR.ReaderContinue.render();
    }, { key: 'nb-continue-reading:v1:user:' + userId });

    await page.waitForFunction(() => {
        const card = document.querySelector('#NB-continue-reading-card');
        const rail = document.querySelector('#NB-continue-reading');
        if (!card || !rail) return false;
        const cardVisible = !card.hidden && card.getClientRects().length > 0;
        // R59 phone rail intentionally shows five destinations. The
        // continue-reading entry stays in the DOM but is hidden by CSS at
        // <=768px, while the dashboard card remains the visible entry point.
        return cardVisible && !rail.hidden;
    }, null, { timeout: 15000 });
    await page.locator('#NB-continue-reading-card').scrollIntoViewIfNeeded();
    await sleep(250);

    const card = await inspect(page, '#NB-continue-reading-card');
    const parts = await inspect(page, '#NB-continue-reading-card .NB-continue-card-title, #NB-continue-reading-card .NB-continue-card-open, #NB-continue-reading-card .NB-continue-card-clear');
    const rail = await inspect(page, '#NB-continue-reading');
    const railLabel = await inspect(page, '#NB-continue-reading .NB-rail-label');
    const railMeta = await page.evaluate(() => {
        const el = document.querySelector('#NB-continue-reading');
        return el ? { href: el.getAttribute('href'), aria: el.getAttribute('aria-label'), text: String(el.innerText || '').trim() } : null;
    });
    const m = await measure(page);
    const phoneRail = await page.evaluate(() => {
        const visible = (el) => {
            const style = getComputedStyle(el);
            const rect = el.getBoundingClientRect();
            return style.display !== 'none' && style.visibility !== 'hidden' &&
                parseFloat(style.opacity || '1') > 0 && rect.width > 1 && rect.height > 1;
        };
        const rail = document.querySelector('#NB-continue-reading');
        return {
            matchMedia768: window.matchMedia('(max-width: 768px)').matches,
            visibleActions: Array.from(document.querySelectorAll('#NB-rail .NB-rail-item'))
                .filter(visible)
                .map((el) => el.getAttribute('data-rail-action')),
            continueDisplay: rail ? getComputedStyle(rail).display : null,
            continueRects: rail ? rail.getClientRects().length : -1
        };
    });

    await check('continue-reading card is visible at 200% zoom without clipping; phone rail keeps five destinations', async () => {
        assertPageNoOverflow(m, 'continue-reading');
        assert.equal(card.length, 1);
        assertFullyVisible(card[0], 'continue-reading card');
        assert.equal(card[0].scrollWidth <= card[0].clientWidth + 1, true, 'card horizontal overflow ' + card[0].scrollWidth + '/' + card[0].clientWidth);
        assert.equal(parts.length, 3);
        parts.forEach((part, index) => assertFullyVisible(part, 'continue-reading part ' + index));
        assertNoOverlap(parts, 'continue-reading card parts');
        parts.forEach((part) => {
            assert.ok(part.rect.left >= card[0].rect.left - 0.5 && part.rect.right <= card[0].rect.right + 0.5,
                'continue-reading part outside card: ' + JSON.stringify(part.rect));
        });
        assert.equal(rail.length, 1);
        assert.equal(railLabel.length, 1);
        if (m.matchMedia768) {
            assert.equal(phoneRail.matchMedia768, true);
            assert.equal(rail[0].display, 'none', 'continue-reading rail entry must be hidden by the five-destination phone rail');
            assert.equal(rail[0].visible, false, 'continue-reading rail entry is unexpectedly visible at phone width');
            assert.equal(railLabel[0].visible, false, 'continue-reading rail label is unexpectedly visible at phone width');
            assert.deepEqual(phoneRail.visibleActions, ['dashboard', 'all', 'search', 'briefs', 'saved'],
                'phone rail must show exactly the five R59 destinations');
        } else {
            assertFullyVisible(rail[0], 'continue-reading rail item');
            assert.equal(rail[0].scrollWidth <= rail[0].clientWidth + 1, true, 'rail item horizontal overflow ' + rail[0].scrollWidth + '/' + rail[0].clientWidth);
            assertFullyVisible(railLabel[0], 'continue-reading rail label');
        }
        assert.ok(railMeta && railMeta.href && railMeta.href.indexOf('story=5%3A93fa4b') !== -1, 'rail href does not target the seeded story: ' + JSON.stringify(railMeta));
        assert.ok(railMeta && /continue reading/i.test(railMeta.aria || ''), 'rail aria-label is missing: ' + JSON.stringify(railMeta));
    });

    evidence.continue = {
        viewport: m,
        css_links: cssLinks,
        card: card[0],
        parts,
        rail: rail[0],
        rail_label: railLabel[0],
        rail_meta: railMeta,
        phone_rail: phoneRail
    };
}

// ---------------------------------------------------------------------------
// Grid reader workbench
// ---------------------------------------------------------------------------

async function installWorkbenchMocks(page) {
    await page.route('**/ai/summarize**', async (route) => {
        const body = JSON.parse(route.request().postData() || '{}');
        await route.fulfill({
            status: 200,
            contentType: 'application/json',
            body: JSON.stringify({ code: 1, summary: 'MOCK SUMMARY for ' + body.story_hash, style: body.style, story_hash: body.story_hash })
        });
    });
    await page.route('**/translate/article**', async (route) => {
        const body = JSON.parse(route.request().postData() || '{}');
        await route.fulfill({
            status: 200,
            contentType: 'application/json',
            body: JSON.stringify({
                code: 1,
                job: {
                    id: 401,
                    story_hash: body.story_hash,
                    target_language: body.target_language || 'en',
                    status: 'done',
                    translated_blocks: 2,
                    total_blocks: 2,
                    result: {
                        title: 'MOCK TITLE ' + body.story_hash,
                        blocks: [
                            { id: 'b1', type: 'paragraph', text: 'ORIGINAL BLOCK ONE', translated_text: 'MOCK TRANSLATED ONE' },
                            { id: 'b2', type: 'paragraph', text: 'ORIGINAL BLOCK TWO', translated_text: 'MOCK TRANSLATED TWO' }
                        ]
                    }
                }
            })
        });
    });
    await page.route('**/translate/job/**', async (route) => {
        const body = JSON.parse(route.request().postData() || '{}');
        await route.fulfill({
            status: 200,
            contentType: 'application/json',
            body: JSON.stringify({ code: 1, job: { id: 0, story_hash: body.story_hash || '', status: 'done', result: { blocks: [] } } })
        });
    });
}

async function injectWorkbenchSource(page) {
    await page.addStyleTag({ path: path.join(ROOT, 'media/css/reader/r55_workbench.css') });
    for (const rel of [
        'media/js/newsblur/common/reader_workbench.js',
        'media/js/newsblur/common/ai_summary.js',
        'media/js/newsblur/views/translation_view.js',
        'media/js/newsblur/views/story_list_view.js',
        'media/js/newsblur/views/story_detail_view.js',
        'media/js/newsblur/views/grid_reader_view.js'
    ]) {
        await page.addScriptTag({ path: path.join(ROOT, rel) });
    }
    await page.evaluate(() => {
        if (NEWSBLUR.app.translation) {
            NEWSBLUR.app.translation.stopListening();
            NEWSBLUR.app.translation.undelegateEvents();
        }
        NEWSBLUR.app.translation = new NEWSBLUR.Views.Translation();
        const old = NEWSBLUR.app.grid_reader;
        if (old) {
            try { old.close(); } catch (error) {}
            try { old.remove(); } catch (error) {}
            if (old.$el) old.$el.remove();
        }
        const view = new NEWSBLUR.Views.GridReaderView();
        NEWSBLUR.app.grid_reader = view;
        document.body.appendChild(view.el);
    });
}

async function replaceStoryList(page) {
    await page.evaluate(() => {
        const el = document.querySelector('.NB-feed-stories');
        const old = NEWSBLUR.app.story_list;
        if (old) {
            try { old.stop_maintaining_scroll(); } catch (error) {}
            old.stopListening();
            old.undelegateEvents();
            NEWSBLUR.assets.stories.unbind(null, null, old);
        }
        NEWSBLUR.reader.$s.$feed_scroll.off('scroll');
        $('.NB-feed-stories').off('mousemove');
        $(window).off('resize.story_positions');
        NEWSBLUR.assets.stories.each(function (story) {
            if (story.story_view && story.story_view.destroy) story.story_view.destroy();
            story.story_view = null;
            story.latest_story_detail_view = null;
            story.inline_story_detail_view = null;
        });
        NEWSBLUR.app.story_list = new NEWSBLUR.Views.StoryListView({ collection: NEWSBLUR.assets.stories, el: el });
    });
}

async function openFeed(page) {
    await page.waitForFunction(() => {
        return document.querySelector('#feed_list li.feed[data-id]') || (NEWSBLUR.assets.feeds && NEWSBLUR.assets.feeds.length > 0);
    }, null, { timeout: 30000 });
    await page.evaluate((id) => NEWSBLUR.reader.open_feed(id, { force: true }), FEED_ID);
    await page.waitForFunction(() => NEWSBLUR.assets.stories.length >= 2, null, { timeout: 30000 });
    await page.waitForFunction(() => {
        const titles = Array.from(document.querySelectorAll('.NB-story-title-container .story_title'));
        return titles.some((el) => el.getClientRects().length > 0);
    }, null, { timeout: 30000 });
    await replaceStoryList(page);
}

async function switchLayout(page, layout) {
    await page.evaluate((l) => NEWSBLUR.reader.switch_story_layout(l, true), layout);
    await page.waitForFunction((l) => NEWSBLUR.reader.story_layout === l, layout, { timeout: 10000 });
}

async function storyHashes(page) {
    return page.evaluate(() => {
        const out = {};
        NEWSBLUR.assets.stories.each((story) => {
            const title = story.get('story_title') || '';
            if (title.indexOf('R54 cached fulltext A') === 0) out.A = story.get('story_hash');
            if (title.indexOf('R54 cached fulltext B') === 0) out.B = story.get('story_hash');
            if (title.indexOf('R54 cached fulltext C') === 0) out.C = story.get('story_hash');
            if (title.indexOf('R54 RSS-only layout story') === 0) out.L = story.get('story_hash');
        });
        return out;
    });
}

async function gridOpen(page, hash) {
    await page.locator('.NB-story-title-container[data-nb-story-hash="' + hash + '"] .story_title:visible').first().click();
    await page.waitForFunction((h) => {
        const gr = NEWSBLUR.app.grid_reader;
        return gr && gr.is_open() && gr.story && gr.story.get('story_hash') === h && !gr.content_loading;
    }, hash, { timeout: 15000 });
}

async function checkWorkbench(page, evidence) {
    await page.evaluate(() => window.scrollTo(0, 0));
    await installWorkbenchMocks(page);
    await injectWorkbenchSource(page);
    await openFeed(page);

    // A desktop saved split is what a 200% zoom window inherits: at phone width
    // it renders as list, and the layout menu must still be able to switch to grid.
    await page.evaluate((id) => {
        const prefs = NEWSBLUR.Preferences.view_settings || {};
        prefs[id] = Object.assign({}, prefs[id] || {}, { l: 'split' });
        NEWSBLUR.Preferences.view_settings = prefs;
    }, FEED_ID);
    await switchLayout(page, 'grid');
    await page.waitForFunction(() => NEWSBLUR.reader.story_layout === 'grid', null, { timeout: 15000 });
    evidence.zoom_grid_after_saved_split = { saved: 'split', layout: 'grid' };
    await page.waitForFunction(() => document.querySelectorAll('.NB-grid-card').length >= 2, null, { timeout: 30000 });

    const hashes = await storyHashes(page);
    assert.ok(hashes.A, 'story A hash not found; hashes=' + JSON.stringify(hashes));
    await gridOpen(page, hashes.A);
    await page.waitForSelector('.NB-grid-reader-content-toolbar .NB-reader-workbench', { state: 'visible', timeout: 15000 });
    await page.locator('.NB-grid-reader-content-toolbar .NB-reader-workbench').scrollIntoViewIfNeeded();
    await sleep(250);

    const wb = await inspect(page, '.NB-grid-reader-content-toolbar .NB-reader-workbench');
    const toolbar = await inspect(page, '.NB-grid-reader-content-toolbar');
    const buttons = await inspect(page, '.NB-grid-reader-content-toolbar .NB-reader-workbench button');
    const required = await inspect(page, '.NB-reader-workbench .NB-wb-translate-toggle, .NB-reader-workbench .NB-wb-summary-toggle, .NB-reader-workbench .NB-wb-prev, .NB-reader-workbench .NB-wb-next');
    const m = await measure(page);
    const visibleButtons = buttons.filter((button) => button.visible);

    await check('grid workbench controls are visible and do not overlap at 200% zoom', async () => {
        assertPageNoOverflow(m, 'grid workbench');
        assert.equal(wb.length, 1);
        assertFullyVisible(wb[0], 'grid workbench');
        assert.equal(wb[0].scrollWidth <= wb[0].clientWidth + 1, true, 'workbench horizontal overflow ' + wb[0].scrollWidth + '/' + wb[0].clientWidth);
        assert.ok(toolbar.length === 1, 'grid toolbar not found');
        assert.ok(visibleButtons.length >= 4, 'expected at least 4 workbench buttons, got ' + visibleButtons.length);
        assert.equal(required.length, 4, 'expected translate, summary, previous and next controls, got ' + required.length);
        required.forEach((button, index) => assertFullyVisible(button, 'required workbench button ' + index));
        visibleButtons.forEach((button, index) => assertFullyVisible(button, 'visible workbench button ' + index));
        assertNoOverlap(visibleButtons, 'workbench buttons');
        visibleButtons.forEach((button) => {
            assert.ok(button.rect.left >= wb[0].rect.left - 0.5 && button.rect.right <= wb[0].rect.right + 0.5,
                'workbench button outside workbench: ' + button.text + ' ' + JSON.stringify(button.rect));
        });
    });

    evidence.workbench = {
        viewport: m,
        hashes,
        workbench: wb[0],
        toolbar: toolbar[0],
        buttons: visibleButtons,
        required
    };
}

// ---------------------------------------------------------------------------
// Digest plan strip and receipt
// ---------------------------------------------------------------------------

function sse(events) {
    return events.map((event) => 'data: ' + JSON.stringify(event) + '\n\n').join('');
}

const DIGEST_FEED = { id: 1, title: 'Feed A', count: 3, total: 3 };
const STABLE_HASH = 'planned-r55';
const PREVIEW_MANIFEST = 'r55-preview-manifest';

function previewPayload(seq) {
    return {
        code: 1,
        output_limit: 60,
        budget_hint: '2 calls · about 1,200 tokens',
        campaign: null,
        total: 3,
        feed_count: 1,
        window_hours: 24,
        output_language: 'en',
        source_languages: [],
        source_language: 'en',
        by_language: { en: 2 },
        no_content_count: 1,
        content: {
            picked: 3, readable: 2, sent: 2, matched: 3, window_matched: 3,
            scanned: 4, language_excluded: 0, unread_excluded: 0,
            no_content: 1, insufficient_text: 0, title_only: 0,
            selected_feeds: 1, input_saved_fulltext: 2, input_rss: 0, input_truncated: 0
        },
        state: 'normal_multi',
        state_message: '',
        fast_limit: 60,
        estimated_tokens: 1200,
        estimate: {
            mode: 'full', depth: 'standard', selected_stories: 2,
            readable_stories: 2, item_limit: 60, char_limit: 24000,
            input_budget_chars: 18000, single_call: false, batches: 1,
            map_calls: 1, merge_calls: 1, single_calls: 0, calls: 2,
            input_chars: 6000, input_tokens: 1000, max_output_tokens: 400,
            max_output_tokens_per_call: 200, estimated_tokens: 1200,
            planned_count: 2, planned_ids_hash: STABLE_HASH,
            prompt_version: 'r55-p1', note: ''
        },
        sample: [],
        manifest_key: PREVIEW_MANIFEST,
        repair: null,
        parent_id: null,
        parent_revision: null,
        preview_token: 'r55-preview-token-' + seq,
        preview_expires_at: new Date(Date.now() + 3600000).toISOString(),
        preview_manifest_key: PREVIEW_MANIFEST,
        options: { scope: 'all', selected_story_hashes: [] }
    };
}

function baseLedger(id) {
    return {
        schema_version: 1,
        run_id: 'r55-run-' + id,
        logical_job_id: id,
        feature: 'ai_digest',
        input_kind: 'unread',
        owner_scope: 'ownerhash-r55',
        input_fingerprint: 'fp-' + id,
        target_language: 'en',
        model: { name: 'test-model', max_tokens: 400, max_input_chars: 18000, prompt_version: 'r55-p1' },
        plan: {
            calls: 2, map_calls: 1, merge_calls: 1, single_calls: 0, batches: 1,
            planned_count: 2, selected_stories: 2, readable_stories: 2,
            input_chars: 6000, input_tokens: 1000, max_output_tokens: 400,
            max_output_tokens_per_call: 200, estimated_tokens: 1200,
            reasoning_reserve_tokens: 0, prompt_version: 'r55-p1',
            planned_ids_hash: STABLE_HASH
        },
        actual: { attempts: 2, map: 1, merge: 0, single: 1, theme: 0, other: 0, summary: 1, chunk: 1 },
        attempts: [
            {
                attempt_id: 'a1', phase: 'single', status: 'ok', http_status: 200,
                retry_index: 0, started_at: '2026-12-24T12:00:00Z',
                ended_at: '2026-12-24T12:00:01Z', latency_ms: 1000,
                usage_source: 'provider', may_have_billed: true,
                tokens: { prompt: 120, completion: 60, total: 180, reasoning: 0 },
                error_class: ''
            },
            {
                attempt_id: 'a2', phase: 'map', status: 'ok', http_status: 200,
                retry_index: 0, started_at: '2026-12-24T12:00:02Z',
                ended_at: '2026-12-24T12:00:03Z', latency_ms: 900,
                usage_source: 'provider', may_have_billed: true,
                tokens: { prompt: 80, completion: 40, total: 120, reasoning: 0 },
                error_class: ''
            }
        ],
        tokens: {
            plan_estimated: 1200,
            reported: { prompt: 200, completion: 100, total: 300, reasoning: 0 },
            provider_estimated: { prompt: 0, completion: 0, total: 0, reasoning: 0 },
            usage_counts: { reported: 2, estimated: 0, unknown: 0 },
            unknown_cost: false,
            may_have_billed_attempts: 2
        },
        budget: {
            events: [],
            reserve_count: 2, reserve_tokens: 1600,
            settle_count: 2, settle_tokens: 1600, settle_actual_tokens: 300,
            release_count: 0, release_tokens: 0,
            deny_count: 0, unavailable_count: 0,
            unknown_count: 0, unknown_tokens: 0
        },
        cache_hit: false,
        status: 'done',
        started_at: '2026-12-24T12:00:00Z',
        finished_at: '2026-12-24T12:00:04Z'
    };
}

function digestPayload(id, ledger) {
    const options = {
        citation_audit: { occurrence_count: 4, unique_story_count: 2 },
        output_language: 'en',
        depth: 'standard'
    };
    if (ledger) options.ledger = ledger;
    return {
        id,
        status: 'done',
        overview: '',
        bullets: [
            { label: '政策', text: '利率保持不变 [[#h1]]', sources: ['h1'] },
            { label: '市场', text: '投资者保持观望', sources: ['h2'] }
        ],
        sections: [{
            feed_id: 1,
            title: 'Feed A',
            count: 2,
            line: '',
            stories: [
                { hash: 'h1', title: 'Story A', permalink: 'https://example.test/a', feed_id: 1 },
                { hash: 'h2', title: 'Story B', permalink: 'https://example.test/b', feed_id: 1 }
            ],
            citations: {
                h1: { hash: 'h1', title: 'Story A', permalink: 'https://example.test/a', feed_id: 1 },
                h2: { hash: 'h2', title: 'Story B', permalink: 'https://example.test/b', feed_id: 1 }
            }
        }],
        coverage: { matched: 3, scope_total: 3, submitted: 2, valid: 2, missing: 0, failed: 0, themes: 2 },
        feed_count: 1,
        story_count: 2,
        window_hours: 24,
        model: 'test-model',
        options,
        digest_mode: 'full'
    };
}

const DIGESTS = { 101: digestPayload(101, baseLedger(101)) };

async function installDigestMocks(page) {
    let previewSeq = 0;
    let streamSeq = 0;
    await page.route('**/chat/completions', (route) => route.fulfill({
        status: 500,
        contentType: 'application/json',
        body: JSON.stringify({ error: 'provider must not be called' })
    }));
    await page.route('**/reader/ai/digest/**', async (route) => {
        const req = route.request();
        const pathname = new URL(req.url()).pathname.replace(/\/+$/, '');
        const json = (payload, status = 200) => route.fulfill({
            status,
            contentType: 'application/json',
            body: JSON.stringify(payload)
        });
        if (pathname.endsWith('/ai/digest/feeds')) {
            return json({ code: 1, folders: [], feeds: [DIGEST_FEED], loose: [] });
        }
        if (pathname.endsWith('/ai/digest/preview/items')) {
            return json({ code: 1, items: [], feeds: [], total: 0, page: 1, page_count: 1 });
        }
        if (pathname.endsWith('/ai/digest/preview')) {
            previewSeq += 1;
            return json(previewPayload(previewSeq));
        }
        if (pathname.endsWith('/ai/digest/history')) {
            return json({ code: 1, digests: [] });
        }
        if (/\/ai\/digest\/\d+\/cancel$/.test(pathname)) {
            return json({ code: 1 });
        }
        if (/\/ai\/digest\/\d+$/.test(pathname)) {
            return json({ code: 1, digest: DIGESTS[101] });
        }
        if (pathname.endsWith('/ai/digest/stream')) {
            streamSeq += 1;
            await sleep(150);
            return route.fulfill({
                status: 200,
                contentType: 'text/event-stream',
                headers: { 'Cache-Control': 'no-cache' },
                body: sse([
                    { type: 'accepted', seq: 1, digest_id: 101, story_count: 2, feed_count: 1 },
                    { type: 'content_delta', seq: 2, text: '• 利率保持不变 [[#h1]]' },
                    { type: 'completed', seq: 3, digest: DIGESTS[101] }
                ])
            });
        }
        return json({ code: 1 });
    });
    return { previewSeq: () => previewSeq, streamSeq: () => streamSeq };
}

async function ensureDigestJs(page) {
    const hasR55 = await page.evaluate(() => {
        const proto = window.NEWSBLUR && NEWSBLUR.ReaderAIDigest && NEWSBLUR.ReaderAIDigest.prototype;
        return !!(proto && typeof proto.stable_action_id === 'function' &&
            typeof proto.receipt_numbers === 'function' && typeof proto.render_plan_strip === 'function');
    });
    if (hasR55) return false;
    await page.evaluate(() => {
        const old = window.NEWSBLUR && NEWSBLUR.app && NEWSBLUR.app.ai_digest;
        if (!old) return;
        if (typeof old.stop_stream === 'function') old.stop_stream();
        if (typeof old.stop_polling === 'function') old.stop_polling();
        if (typeof old.remove === 'function') old.remove();
        else if (old.$el) old.$el.remove();
    });
    await page.addScriptTag({ path: path.join(ROOT, 'media/js/newsblur/reader/reader_ai_digest.js') });
    await page.addStyleTag({ path: path.join(ROOT, 'media/css/reader/r55_digest_receipt.css') });
    await page.evaluate(() => {
        const view = new NEWSBLUR.ReaderAIDigest({});
        NEWSBLUR.app.ai_digest = view;
        NEWSBLUR.reader.ai_digest_view = view;
        const host = document.querySelector('.NB-digest-host') || document.body;
        host.appendChild(view.$el[0]);
    });
    return true;
}

async function checkDigest(context, worker, evidence) {
    const page = await context.newPage();
    watchPage(page, 'digest');
    await installDigestMocks(page);
    await page.goto(BASE_URL + '/digest', { waitUntil: 'domcontentloaded', timeout: 60000 });
    await page.waitForFunction(() => window.NEWSBLUR && NEWSBLUR.app && NEWSBLUR.app.ai_digest, null, { timeout: 60000 });
    const injectedDigestJs = await ensureDigestJs(page);
    await page.waitForSelector('.NB-digest-feed[data-feed="1"]', { timeout: 30000 });

    const zoom = await ensureZoom(worker, page, 'digest');
    assert.ok(zoom && Math.abs(zoom.after - ZOOM_FACTOR) < 0.001, 'digest page zoom did not apply: ' + JSON.stringify(zoom));
    await page.waitForFunction(() => window.innerWidth === 720 && window.innerHeight === 450, null, { timeout: 10000 });
    const initial = await measure(page);
    assert.equal(initial.visualViewport.scale, 1);

    await page.click('.NB-digest-feed[data-feed="1"]');
    await page.click('.NB-digest-generate');
    await page.waitForFunction(() => {
        const view = NEWSBLUR.app.ai_digest;
        return view.preview_ready && view.preview_token && !view.previewing;
    }, null, { timeout: 30000 });
    await page.evaluate(() => window.scrollTo(0, 0));

    const tabs = await inspect(page, '.NB-digest-tab');
    const generate = await inspect(page, '.NB-digest-generate');
    const previewMeasure = await measure(page);

    await check('digest preview: tabs and generate button are visible and unclipped at 200% zoom', async () => {
        assertPageNoOverflow(previewMeasure, 'digest preview');
        assert.equal(tabs.length, 2, 'expected two digest tabs');
        tabs.forEach((tab, index) => assertFullyVisible(tab, 'digest tab ' + index));
        assertNoOverlap(tabs, 'digest tabs');
        assert.equal(generate.length, 1, 'generate button not found');
        assertFullyVisible(generate[0], 'digest generate button');
        assert.match(generate[0].text, /Generate\s+2 articles\s+·\s+1 source/, 'generate button label: ' + generate[0].text);
    });

    await page.locator('.NB-digest-plan-strip').scrollIntoViewIfNeeded();
    await sleep(200);
    const plan = await inspect(page, '.NB-digest-plan-strip');
    const planSpans = await inspect(page, '.NB-digest-plan-strip > span');
    const planText = await page.locator('.NB-digest-plan-strip').innerText();
    const planMeasure = await measure(page);

    await check('digest plan strip and its spans are visible, unclipped and do not overlap at 200% zoom', async () => {
        assertPageNoOverflow(planMeasure, 'digest plan');
        assert.equal(plan.length, 1, 'plan strip not found');
        assertFullyVisible(plan[0], 'digest plan strip');
        assert.equal(plan[0].scrollWidth <= plan[0].clientWidth + 1, true, 'plan strip horizontal overflow ' + plan[0].scrollWidth + '/' + plan[0].clientWidth);
        assert.ok(planSpans.length >= 3, 'expected plan spans, got ' + planSpans.length);
        planSpans.forEach((span, index) => assertFullyVisible(span, 'digest plan span ' + index));
        assertNoOverlap(planSpans, 'digest plan spans');
        assert.match(planText, /Matched\s*3/, 'plan text: ' + planText);
        assert.match(planText, /Selected\s*2 articles\/1 source/, 'plan text: ' + planText);
        assert.match(planText, /Not processed\s*1/, 'plan text: ' + planText);
        assert.match(planText, /Est\.\s*2 requests/, 'plan text: ' + planText);
        assert.match(planText, /~1200 tokens/, 'plan text: ' + planText);
    });

    await page.click('.NB-digest-generate');
    await page.waitForFunction(() => {
        const view = NEWSBLUR.app.ai_digest;
        return !view.loading && view.result && view.result.id === 101 && document.querySelector('.NB-digest-result .NB-digest-receipt');
    }, null, { timeout: 30000 });
    await sleep(300);
    await page.evaluate(() => window.scrollTo(0, 0));
    const receiptMeasureBefore = await measure(page);
    const receiptBefore = await inspect(page, '.NB-digest-result .NB-digest-receipt');
    const scrollBefore = await page.evaluate(() => {
        const el = document.querySelector('#NB-digest-main');
        return el ? el.scrollTop : null;
    });

    await page.locator('.NB-digest-result .NB-digest-receipt').scrollIntoViewIfNeeded();
    await sleep(200);
    const scrollAfter = await page.evaluate(() => {
        const el = document.querySelector('#NB-digest-main');
        return el ? el.scrollTop : null;
    });

    const receipt = await inspect(page, '.NB-digest-result .NB-digest-receipt');
    const headline = await inspect(page, '.NB-digest-result .NB-digest-receipt-headline');
    const cost = await inspect(page, '.NB-digest-result .NB-digest-receipt-cost');
    const details = await inspect(page, '.NB-digest-result .NB-digest-receipt-details');
    const summary = await inspect(page, '.NB-digest-result .NB-digest-receipt-details > summary');
    const body = await inspect(page, '.NB-digest-result .NB-digest-receipt-body');
    const detailsOpenBefore = await page.locator('.NB-digest-result .NB-digest-receipt-details').evaluate((el) => el.open);
    const receiptMeasure = await measure(page);

    await check('digest receipt summary is visible after scrolling and the closed usage body is hidden at 200% zoom', async () => {
        assertPageNoOverflow(receiptMeasure, 'digest receipt');
        assert.equal(receiptBefore.length, 1, 'receipt not found before scrolling');
        if (receiptBefore[0].rect.top >= receiptMeasureBefore.innerHeight) {
            assert.equal(receiptBefore[0].viewportClip, 'bottom',
                'receipt below the fold must be clipped before scrolling, got ' + JSON.stringify(receiptBefore[0].rect));
            assert.ok(scrollAfter !== null && scrollBefore !== null && scrollAfter > scrollBefore,
                'receipt below the fold required scrolling: before ' + scrollBefore + ' after ' + scrollAfter);
        }
        assert.equal(receipt.length, 1, 'receipt not found');
        assertFullyVisible(receipt[0], 'digest receipt');
        assert.equal(receipt[0].scrollWidth <= receipt[0].clientWidth + 1, true, 'receipt horizontal overflow ' + receipt[0].scrollWidth + '/' + receipt[0].clientWidth);
        assert.equal(headline.length, 1, 'receipt headline not found');
        assertFullyVisible(headline[0], 'digest receipt headline');
        assert.equal(cost.length, 1, 'receipt cost not found');
        assertFullyVisible(cost[0], 'digest receipt cost');
        assert.equal(details.length, 1, 'receipt details not found');
        assertFullyVisible(details[0], 'digest receipt details');
        assert.equal(summary.length, 1, 'receipt details summary not found');
        assertFullyVisible(summary[0], 'digest receipt details summary');
        assert.equal(detailsOpenBefore, false, 'usage details must start closed');
        assert.equal(body.length, 1, 'receipt body not found');
        assert.equal(body[0].visible, false, 'closed usage details body must not be visible: ' + JSON.stringify(body[0]));
    });

    await page.locator('.NB-digest-result .NB-digest-receipt-details > summary').click();
    await page.waitForFunction(() => {
        const el = document.querySelector('.NB-digest-result .NB-digest-receipt-details');
        return el && el.open === true;
    }, null, { timeout: 5000 });
    await page.locator('.NB-digest-result .NB-digest-receipt').scrollIntoViewIfNeeded();
    await sleep(200);

    const receiptOpen = await inspect(page, '.NB-digest-result .NB-digest-receipt');
    const bodyOpen = await inspect(page, '.NB-digest-result .NB-digest-receipt-body');
    const attemptsOpen = await inspect(page, '.NB-digest-result .NB-digest-receipt-attempts');
    const detailsOpenAfter = await page.locator('.NB-digest-result .NB-digest-receipt-details').evaluate((el) => el.open);
    const openMeasure = await measure(page);
    const mainScroll = await page.evaluate(() => {
        const el = document.querySelector('#NB-digest-main');
        if (!el) return null;
        const style = getComputedStyle(el);
        return { scrollTop: el.scrollTop, scrollHeight: el.scrollHeight, clientHeight: el.clientHeight, overflowY: style.overflowY };
    });

    await check('digest usage details expand without horizontal clipping or page overflow at 200% zoom', async () => {
        assertPageNoOverflow(openMeasure, 'digest receipt open');
        assert.equal(detailsOpenAfter, true, 'usage details did not open');
        assert.equal(receiptOpen.length, 1);
        assert.equal(receiptOpen[0].visible, true, 'opened digest receipt is not visible: ' + JSON.stringify(receiptOpen[0].rect));
        assert.ok(receiptOpen[0].rect.top < openMeasure.innerHeight && receiptOpen[0].rect.bottom > 0,
            'opened digest receipt is outside the viewport: ' + JSON.stringify(receiptOpen[0].rect));
        assert.ok(receiptOpen[0].rect.left >= -0.5 && receiptOpen[0].rect.right <= openMeasure.innerWidth + 0.5,
            'opened digest receipt is horizontally clipped: ' + JSON.stringify(receiptOpen[0].rect));
        assert.equal(receiptOpen[0].scrollWidth <= receiptOpen[0].clientWidth + 1, true, 'opened receipt horizontal overflow ' + receiptOpen[0].scrollWidth + '/' + receiptOpen[0].clientWidth);
        assert.equal(receiptOpen[0].contentClip, null, 'opened receipt content is clipped: ' + receiptOpen[0].contentClip);
        assert.ok(receiptOpen[0].rect.height > receipt[0].rect.height, 'receipt did not grow after opening details');
        assert.ok(mainScroll && mainScroll.scrollHeight > mainScroll.clientHeight && ['auto', 'scroll'].includes(mainScroll.overflowY),
            'opened receipt is taller than its scroll container but the container is not vertically scrollable: ' + JSON.stringify(mainScroll));
        assert.equal(bodyOpen.length, 1, 'receipt body not found after opening');
        assert.equal(bodyOpen[0].visible, true, 'opened receipt body is not visible');
        assert.ok(bodyOpen[0].rect.left >= -0.5 && bodyOpen[0].rect.right <= openMeasure.innerWidth + 0.5,
            'opened receipt body is horizontally clipped: ' + JSON.stringify(bodyOpen[0].rect));
        assert.equal(bodyOpen[0].scrollWidth <= bodyOpen[0].clientWidth + 1, true, 'receipt body horizontal overflow ' + bodyOpen[0].scrollWidth + '/' + bodyOpen[0].clientWidth);
        assert.equal(attemptsOpen.length, 1, 'receipt attempts not found');
        assert.equal(attemptsOpen[0].visible, true, 'receipt attempts are not visible');
        assert.ok(attemptsOpen[0].rect.left >= -0.5 && attemptsOpen[0].rect.right <= openMeasure.innerWidth + 0.5,
            'receipt attempts are horizontally clipped: ' + JSON.stringify(attemptsOpen[0].rect));
        assert.equal(attemptsOpen[0].scrollWidth <= attemptsOpen[0].clientWidth + 1, true, 'receipt attempts horizontal overflow ' + attemptsOpen[0].scrollWidth + '/' + attemptsOpen[0].clientWidth);
    });

    await page.evaluate(() => {
        const main = document.querySelector('#NB-digest-main');
        if (main) main.scrollTop = 0;
        window.scrollTo(0, 0);
    });
    const mainButtons = await inspect(page, '.NB-digest-copy, .NB-digest-download, .NB-digest-regenerate, .NB-digest-generate');
    const buttonsMeasure = await measure(page);

    await check('digest main action buttons remain visible and unclipped after opening the receipt at 200% zoom', async () => {
        assertPageNoOverflow(buttonsMeasure, 'digest receipt buttons');
        assert.equal(mainButtons.length, 4, 'expected copy, download, regenerate and generate buttons, got ' + mainButtons.length);
        mainButtons.forEach((button, index) => assertFullyVisible(button, 'digest main button ' + index));
        assertNoOverlap(mainButtons, 'digest main buttons');
    });

    evidence.digest = {
        injected_digest_js: injectedDigestJs,
        zoom,
        initial_viewport: initial,
        preview: {
            viewport: previewMeasure,
            tabs,
            generate: generate[0],
            plan: plan[0],
            plan_spans: planSpans,
            plan_text: planText
        },
        receipt: {
            viewport: receiptMeasure,
            receipt: receipt[0],
            headline: headline[0],
            cost: cost[0],
            details: details[0],
            summary: summary[0],
            body_closed: body[0],
            details_open_before: detailsOpenBefore,
            details_open_after: detailsOpenAfter,
            receipt_open: receiptOpen[0],
            body_open: bodyOpen[0],
            attempts: attemptsOpen[0],
            main_buttons: mainButtons,
            buttons_viewport: buttonsMeasure
        }
    };

    await page.close();
}

async function main() {
    const profile = await fs.mkdtemp(path.join(os.tmpdir(), 'r56-zoom-profile-'));
    let context = null;
    try {
        context = await chromium.launchPersistentContext(profile, {
            executablePath: CHROME,
            headless: true,
            viewport: { width: 1440, height: 900 },
            args: [
                '--no-sandbox',
                '--disable-dev-shm-usage',
                '--load-extension=' + EXT_DIR,
                '--disable-extensions-except=' + EXT_DIR
            ],
            timeout: 60000
        });
        const home = context.pages()[0] || await context.newPage();
        watchPage(home, 'home');
        await home.goto(BASE_URL + '/', { waitUntil: 'domcontentloaded', timeout: 60000 });

        const worker = await findExtensionWorker(context);
        if (!worker) {
            blocked('helper extension service worker not loaded; CHROME_PATH must point to an extension-capable Chromium build (not headless shell)', { chrome_path: CHROME });
        }

        const extension = await worker.evaluate(() => {
            const manifest = chrome.runtime.getManifest();
            return {
                name: manifest.name,
                version: manifest.version,
                permissions: manifest.permissions || [],
                host_permissions: manifest.host_permissions || []
            };
        });
        const extensionId = worker.url().split('/')[2];

        await check('helper extension is loaded with tabs-only permission and the reader hosts', async () => {
            assert.equal(extension.name, EXTENSION_NAME);
            assert.deepEqual(extension.permissions, ['tabs']);
            assert.deepEqual([...extension.host_permissions].sort(), [
                'http://127.0.0.1/*',
                'http://localhost/*',
                'https://newsblur.uhi.site/*'
            ].sort());
        });

        await login(home);

        const zoom = await ensureZoom(worker, home, 'home');
        if (!zoom || Math.abs(zoom.after - ZOOM_FACTOR) > 0.001) {
            blocked('chrome.tabs.setZoom did not apply 200% zoom', zoom);
        }
        let layoutZoomed = true;
        try {
            await home.waitForFunction(() => window.innerWidth === 720 && window.innerHeight === 450, null, { timeout: 10000 });
        } catch (error) {
            layoutZoomed = false;
        }
        if (!layoutZoomed) {
            const current = await measure(home);
            blocked('browser zoom 2x did not produce a 720x450 layout viewport', current);
        }

        const homeMeasure = await measure(home);
        const cssProof = await home.evaluate(() => ({
            htmlZoom: getComputedStyle(document.documentElement).zoom,
            htmlTransform: getComputedStyle(document.documentElement).transform,
            bodyZoom: getComputedStyle(document.body).zoom,
            bodyTransform: getComputedStyle(document.body).transform
        }));

        await check('real browser zoom: 2x, 720x450 CSS viewport, 1440x900 layout, DPR 2, visualViewport.scale 1', async () => {
            assert.equal(homeMeasure.innerWidth, 720);
            assert.equal(homeMeasure.innerHeight, 450);
            assert.equal(homeMeasure.outerWidth, 1440);
            assert.ok(homeMeasure.outerHeight >= 900, 'headless window outerHeight must cover the 900px viewport: ' + homeMeasure.outerHeight);
            assert.equal(homeMeasure.devicePixelRatio, 2);
            assert.equal(homeMeasure.visualViewport.scale, 1);
            assert.equal(homeMeasure.matchMedia768, true);
        });

        await check('zoom is browser zoom (HostZoomMap), not a viewport override or a CSS transform', async () => {
            assert.equal(zoom.after, 2);
            assert.equal(zoom.settings.mode, 'automatic');
            assert.equal(zoom.settings.scope, 'per-origin');
            assert.ok(zoom.appliedBy === 'sw-onUpdated' || zoom.appliedBy === 'sw-test-triggered', 'unexpected zoom source: ' + zoom.appliedBy);
            assert.equal(cssProof.htmlZoom, '1', 'html CSS zoom: ' + cssProof.htmlZoom);
            assert.equal(cssProof.bodyZoom, '1', 'body CSS zoom: ' + cssProof.bodyZoom);
            assert.equal(cssProof.htmlTransform, 'none', 'html CSS transform: ' + cssProof.htmlTransform);
            assert.equal(cssProof.bodyTransform, 'none', 'body CSS transform: ' + cssProof.bodyTransform);
            assertPageNoOverflow(homeMeasure, 'home');
        });

        const evidence = {
            test: 'R56 P1-C browser 200% zoom readability',
            generated_at: new Date().toISOString(),
            base_url: BASE_URL,
            zoom_type: ZOOM_TYPE,
            zoom_factor: ZOOM_FACTOR,
            extension: {
                id: extensionId,
                name: extension.name,
                version: extension.version,
                permissions: extension.permissions,
                host_permissions: extension.host_permissions,
                service_worker: 'sw.js'
            },
            zoom,
            css_proof: cssProof,
            home_viewport: homeMeasure,
            states: {}
        };

        await checkContinue(home, evidence);
        await checkWorkbench(home, evidence);
        await checkDigest(context, worker, evidence);

        await check('no uncaught page errors', async () => {
            assert.deepEqual(errors, []);
        });

        console.log('# checks: ' + checks);
        console.log('# ZOOM_EVIDENCE ' + JSON.stringify(evidence, null, 2));
    } finally {
        if (context) {
            await context.close().catch(() => {});
        }
        await fs.rm(profile, { recursive: true, force: true }).catch(() => {});
    }
}

main().catch((error) => {
    if (error instanceof BlockedError) {
        process.exit(1);
    }
    console.error(error && error.stack ? error.stack : error);
    process.exit(1);
});
