// R57 real browser zoom behavior contract.
//
// This test must run against a real Chromium/Chrome build that can load the
// helper extension. It uses chrome.tabs.setZoom (the browser zoom API), never
// CSS zoom/transform, a shrunken viewport, or deviceScaleFactor emulation.
//
// At each zoom level it records:
//   devicePixelRatio, innerWidth/innerHeight, outerWidth/outerHeight,
//   visualViewport.scale, CSS-zoom/transform proof,
//   dom_present / rendered / intersects_viewport / fully_in_view /
//   unobscured (elementFromPoint) / reachable_after_scroll,
//   before/after scrollTop and the element rect.
//
// A rect whose top is below window.innerHeight is never reported as in_view:
// see r57_viewport_metrics.assertViewportTruth.
//
// Required evidence is written to R57_EVIDENCE_DIR (default ./r57-evidence):
//   r57-zoom-evidence.json plus screenshots for each phase and zoom level.

import { createRequire } from 'node:module';
import assert from 'node:assert/strict';
import path from 'node:path';
import fs from 'node:fs/promises';
import os from 'node:os';
import { fileURLToPath } from 'node:url';
import {
    measurePage,
    measureElements,
    scrollReach,
    assertViewportTruth,
    assertNoOverlap
} from './r57_viewport_metrics.mjs';

const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const EXT_DIR = path.join(ROOT, 'tests', 'browser', 'r57_zoom_extension');
const BASE_URL = (process.env.R57_BASE_URL || process.env.R56_BASE_URL || process.env.R55_BASE_URL ||
    process.env.R54_BASE_URL || 'http://127.0.0.1:8091').replace(/\/$/, '');
const USERNAME = process.env.R57_USERNAME || process.env.R56_USERNAME || process.env.R55_USERNAME ||
    process.env.R54_USERNAME || 'r54reader';
const PASSWORD = process.env.R57_PASSWORD || process.env.R56_PASSWORD || process.env.R55_PASSWORD ||
    process.env.R54_PASSWORD || 'r54-reader-password';
const FEED_ID = Number(process.env.R57_FEED_ID || process.env.R56_FEED_ID || process.env.R55_FEED_ID ||
    process.env.R54_FEED_ID || 0) || 5;
const CHROME = process.env.CHROME_PATH || '/usr/bin/chromium';
const EXTENSION_NAME = 'R57 Zoom Control';
const EVIDENCE_DIR = path.resolve(process.env.R57_EVIDENCE_DIR || path.join(ROOT, 'r57-evidence'));
const VIEWPORT = { width: 1440, height: 900 };
const ZOOM_LEVELS = String(process.env.R57_ZOOM_LEVELS || '1,1.25,1.5,2')
    .split(',').map((value) => Number(value.trim())).filter((value) => value > 0);
const ZOOM_TYPE = 'browser-zoom (chrome.tabs.setZoom / HostZoomMap)';
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

let checks = 0;
const checkLog = [];
const pageErrors = [];
const evidence = {
    test: 'r57_zoom_behavior',
    zoom_type: ZOOM_TYPE,
    extension: EXTENSION_NAME,
    chrome_path: CHROME,
    base_url: BASE_URL,
    viewport: VIEWPORT,
    levels: ZOOM_LEVELS,
    browser: {},
    phases: {},
    checks: checkLog,
    page_errors: pageErrors
};

class BlockedError extends Error {}
function blocked(reason, detail) {
    const suffix = detail === undefined ? '' : ': ' + JSON.stringify(detail);
    console.error('BLOCKED - r57_zoom_behavior: ' + reason + suffix);
    throw new BlockedError(reason + suffix);
}

async function check(name, fn) {
    try {
        await fn();
    } catch (error) {
        checkLog.push({ name, ok: false, error: String(error && error.message ? error.message : error) });
        console.error('not ok ' + (checks + 1) + ' - ' + name);
        throw error;
    }
    checks += 1;
    checkLog.push({ name, ok: true });
    console.log('ok ' + checks + ' - ' + name);
}

function watchPage(page, label) {
    page.on('pageerror', (error) => {
        pageErrors.push({ phase: label, error: String(error) });
    });
}

function pct(zoom) {
    return Math.round(zoom * 100) + '%';
}

async function findExtensionWorker(context) {
    const deadline = Date.now() + 12000;
    while (Date.now() < deadline) {
        for (const worker of context.serviceWorkers()) {
            try {
                const name = await worker.evaluate(() => chrome.runtime.getManifest().name);
                if (name === EXTENSION_NAME) return worker;
            } catch (error) {
                // The MV3 worker may be starting or stopping; try again.
            }
        }
        await sleep(250);
    }
    return null;
}

async function applyZoom(context, page, zoom, label) {
    const worker = await findExtensionWorker(context);
    if (!worker) {
        blocked('helper extension service worker not loaded; CHROME_PATH must point to an extension-capable Chromium build (not headless shell)', {
            chrome_path: CHROME,
            extension: EXTENSION_NAME,
            url: page.url()
        });
    }
    // pushState changes page.url(); read the live URL immediately before the
    // worker query so the tab lookup cannot use a stale URL.
    const url = await page.evaluate(() => location.href);
    const result = await worker.evaluate(async ({ url, zoom }) => {
        const tabs = await chrome.tabs.query({});
        const tab = tabs.find((item) => item.url === url);
        if (!tab) {
            return { error: 'tab-not-found', url, tabs: tabs.map((item) => item.url) };
        }
        const before = await chrome.tabs.getZoom(tab.id);
        await chrome.tabs.setZoom(tab.id, zoom);
        let after = before;
        for (let i = 0; i < 60; i += 1) {
            after = await chrome.tabs.getZoom(tab.id);
            if (Math.abs(after - zoom) < 0.001) break;
            await new Promise((resolve) => setTimeout(resolve, 100));
        }
        const settings = await chrome.tabs.getZoomSettings(tab.id);
        return { tabId: tab.id, url: tab.url, before, after, settings, appliedBy: 'test-triggered chrome.tabs.setZoom' };
    }, { url, zoom });
    if (result.error) {
        blocked('could not locate the page tab for browser zoom: ' + result.error, result);
    }
    if (Math.abs(result.after - zoom) > 0.001) {
        blocked('chrome.tabs.setZoom did not apply ' + zoom + 'x zoom', result);
    }
    const expected = { width: Math.round(VIEWPORT.width / zoom), height: Math.round(VIEWPORT.height / zoom) };
    try {
        await page.waitForFunction(({ width, height, z }) => {
            return Math.abs(window.innerWidth - width) <= 1 &&
                Math.abs(window.innerHeight - height) <= 1 &&
                Math.abs(window.devicePixelRatio - z) < 0.02;
        }, { width: expected.width, height: expected.height, z: zoom }, { timeout: 15000 });
    } catch (error) {
        const current = await measurePage(page);
        blocked('browser zoom did not produce the expected layout viewport', {
            zoom: result,
            expected,
            current
        });
    }
    result.label = label;
    result.expected = expected;
    return result;
}

function assertZoomMetrics(m, zoom, baseline, label) {
    const expectedWidth = Math.round(VIEWPORT.width / zoom);
    const expectedHeight = Math.round(VIEWPORT.height / zoom);
    assert.ok(Math.abs(m.innerWidth - expectedWidth) <= 1,
        label + ': innerWidth ' + m.innerWidth + ' != ' + expectedWidth);
    assert.ok(Math.abs(m.innerHeight - expectedHeight) <= 1,
        label + ': innerHeight ' + m.innerHeight + ' != ' + expectedHeight);
    assert.ok(Math.abs(m.devicePixelRatio - zoom) < 0.02,
        label + ': devicePixelRatio ' + m.devicePixelRatio + ' != zoom ' + zoom);
    assert.ok(m.visualViewport, label + ': visualViewport missing');
    assert.equal(m.visualViewport.scale, 1, label + ': visualViewport.scale must stay 1 (not pinch zoom)');
    assert.equal(m.css_proof.html_zoom, '1', label + ': html computed zoom must stay 1, got ' + m.css_proof.html_zoom);
    assert.equal(m.css_proof.body_zoom, '1', label + ': body computed zoom must stay 1, got ' + m.css_proof.body_zoom);
    assert.equal(m.css_proof.html_transform, 'none', label + ': html transform must stay none');
    assert.equal(m.css_proof.body_transform, 'none', label + ': body transform must stay none');
    assert.ok(m.scrollingElement.scrollWidth <= m.scrollingElement.clientWidth + 1,
        label + ': page horizontal overflow ' + m.scrollingElement.scrollWidth + ' > ' + m.scrollingElement.clientWidth);
    if (baseline) {
        assert.equal(m.outerWidth, baseline.outerWidth,
            label + ': outerWidth changed from ' + baseline.outerWidth + ' to ' + m.outerWidth +
            ' (browser zoom must not resize the outer window)');
        assert.equal(m.outerHeight, baseline.outerHeight,
            label + ': outerHeight changed from ' + baseline.outerHeight + ' to ' + m.outerHeight +
            ' (browser zoom must not resize the outer window)');
    }
}

async function measureAll(page, selectors, label) {
    const out = {};
    for (const [name, selector] of Object.entries(selectors)) {
        const measured = await measureElements(page, selector);
        for (const element of measured.elements) {
            assertViewportTruth(element, label + ' ' + name + '[' + element.index + ']');
        }
        out[name] = measured;
    }
    return out;
}

function first(measured, label) {
    assert.ok(measured && measured.elements && measured.elements.length > 0, label + ': element not found');
    return measured.elements[0];
}

function assertFullyVisible(element, label) {
    assert.ok(element, label + ': element missing');
    assert.equal(element.rendered, true, label + ' is not rendered: ' + JSON.stringify(element.rect));
    assert.equal(element.intersects_viewport, true, label + ' does not intersect the viewport: ' + JSON.stringify(element.rect));
    assert.equal(element.fully_in_view, true, label + ' is clipped by the viewport: ' + JSON.stringify(element.rect));
    assert.equal(element.unobscured, true, label + ' is obscured by another element: ' + JSON.stringify(element.hit_tests));
}

function assertReachable(scroll, label) {
    assert.equal(scroll.dom_present, true, label + ': element not in DOM');
    assert.equal(scroll.reachable_after_scroll, true,
        label + ': not reachable after scrolling: ' + JSON.stringify({
            initial: scroll.initial && scroll.initial.rect,
            after: scroll.after && scroll.after.rect,
            hit_tests: scroll.after && scroll.after.hit_tests
        }));
    assert.ok(Array.isArray(scroll.before_scroll) && scroll.before_scroll.length > 0, label + ': before scroll snapshot missing');
    assert.ok(Array.isArray(scroll.after_scroll) && scroll.after_scroll.length > 0, label + ': after scroll snapshot missing');
    assert.ok(scroll.after && scroll.after.fully_in_view, label + ': after scroll the element is not fully in view: ' +
        JSON.stringify(scroll.after && scroll.after.rect));
}

function scrollMoved(scroll) {
    const before = scroll.before_scroll || [];
    const after = scroll.after_scroll || [];
    for (let i = 0; i < before.length; i += 1) {
        const next = after.find((item) => item.target === before[i].target);
        if (!next) continue;
        if (Math.abs((next.scrollTop || 0) - (before[i].scrollTop || 0)) > 0.5) return true;
        if (Math.abs((next.scrollLeft || 0) - (before[i].scrollLeft || 0)) > 0.5) return true;
    }
    return false;
}

async function resetScroll(page) {
    await page.evaluate(() => {
        window.scrollTo(0, 0);
        for (const selector of ['#NB-splash', '#NB-digest-main', '.NB-grid-reader-body']) {
            const el = document.querySelector(selector);
            if (el) el.scrollTop = 0;
        }
    });
}

async function snap(page, name) {
    const file = path.join(EVIDENCE_DIR, name);
    await page.screenshot({ path: file, fullPage: false });
    return path.relative(ROOT, file);
}

async function login(page) {
    await page.goto(BASE_URL + '/', { waitUntil: 'domcontentloaded', timeout: 60000 });
    if (await page.locator('input[name="login-username"]').count()) {
        await page.fill('input[name="login-username"]', USERNAME);
        await page.fill('input[name="login-password"]', PASSWORD);
        await page.locator('input[name="login-password"]').press('Enter');
    }
    await page.waitForFunction(() => {
        return window.NEWSBLUR && NEWSBLUR.reader && NEWSBLUR.assets &&
            NEWSBLUR.Globals && NEWSBLUR.Globals.user_id;
    }, null, { timeout: 60000 });
}

// ---------------------------------------------------------------------------
// Phase 1: continue-reading card and rail entry on the reader home page
// ---------------------------------------------------------------------------

const CONTINUE_SELECTORS = {
    card: '#NB-continue-reading-card',
    card_parts: '#NB-continue-reading-card .NB-continue-card-title, ' +
        '#NB-continue-reading-card .NB-continue-card-open, ' +
        '#NB-continue-reading-card .NB-continue-card-clear',
    rail: '#NB-continue-reading',
    rail_label: '#NB-continue-reading .NB-rail-label'
};

async function runContinuePhase(context) {
    const page = await context.newPage();
    watchPage(page, 'continue');
    await login(page);
    await page.waitForFunction(() => {
        return window.NEWSBLUR && NEWSBLUR.ReaderContinue && typeof NEWSBLUR.ReaderContinue.render === 'function';
    }, null, { timeout: 15000 });

    const record = await page.evaluate(({ feedId }) => {
        let hash = null;
        let feed = String(feedId);
        NEWSBLUR.assets.stories.each((story) => {
            const title = story.get('story_title') || '';
            if (title.indexOf('R54 cached fulltext A') === 0) {
                hash = story.get('story_hash');
                feed = String(hash).split(':')[0];
            }
        });
        if (!hash) hash = String(feedId) + ':93fa4b';
        const rec = {
            v: 1,
            user_id: String(NEWSBLUR.Globals.user_id),
            story_hash: hash,
            feed_id: feed,
            title: 'R54 cached fulltext A — a long title that wraps at 200% zoom',
            source: 'R54 Feed',
            content_mode: 'fulltext',
            anchor: { paragraph: 0, offset: 0 },
            saved_at: Date.now() - 60000
        };
        localStorage.setItem('nb-continue-reading:v1:user:' + String(NEWSBLUR.Globals.user_id), JSON.stringify(rec));
        NEWSBLUR.ReaderContinue.render();
        return rec;
    }, { feedId: FEED_ID });

    await page.waitForFunction(() => {
        const card = document.querySelector('#NB-continue-reading-card');
        const rail = document.querySelector('#NB-continue-reading');
        if (!card || !rail) return false;
        const cardVisible = !card.hidden && card.getClientRects().length > 0;
        const railVisible = getComputedStyle(rail).display !== 'none' && rail.getClientRects().length > 0;
        return cardVisible && railVisible;
    }, null, { timeout: 15000 });
    await sleep(300);

    evidence.phases.continue = { record, levels: [] };
    let baseline = null;
    for (const zoom of ZOOM_LEVELS) {
        const zoomResult = await applyZoom(context, page, zoom, 'continue');
        await resetScroll(page);
        const m = await measurePage(page);
        if (!baseline) baseline = m;
        assertZoomMetrics(m, zoom, baseline, 'continue ' + pct(zoom));
        const elements = await measureAll(page, CONTINUE_SELECTORS, 'continue ' + pct(zoom));
        const card = first(elements.card, 'continue card');
        const rail = first(elements.rail, 'continue rail');
        const parts = elements.card_parts.elements;
        const railLabel = first(elements.rail_label, 'continue rail label');
        const railMeta = await page.evaluate(() => {
            const el = document.querySelector('#NB-continue-reading');
            return el ? { href: el.getAttribute('href'), aria: el.getAttribute('aria-label'), text: String(el.innerText || '').trim() } : null;
        });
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
        const shot = await snap(page, 'continue-' + pct(zoom) + '.png');
        const cardScroll = await scrollReach(page, '#NB-continue-reading-card', 0);
        const railScroll = await scrollReach(page, '#NB-continue-reading', 0);
        await resetScroll(page);
        if (zoom === ZOOM_LEVELS[ZOOM_LEVELS.length - 1]) {
            await page.locator('#NB-continue-reading-card').scrollIntoViewIfNeeded();
            await sleep(150);
            await snap(page, 'continue-' + pct(zoom) + '-card.png');
            await resetScroll(page);
        }
        evidence.phases.continue.levels.push({
            zoom,
            zoom_result: zoomResult,
            viewport: m,
            elements,
            rail_meta: railMeta,
            phone_rail: phoneRail,
            card_scroll: cardScroll,
            rail_scroll: railScroll,
            screenshot: shot
        });

        await check('continue reading at ' + pct(zoom) + ' zoom: card is reachable and unobscured; rail matches desktop or five-destination phone contract', async () => {
            assert.equal(card.dom_present, true, 'continue card not in DOM');
            assert.equal(card.rendered, true, 'continue card is not rendered');
            assert.equal(parts.length, 3, 'expected three continue-card parts, got ' + parts.length);
            parts.forEach((part, index) => assert.equal(part.rendered, true, 'continue card part ' + index + ' is not rendered'));
            assert.equal(card.scrollWidth <= card.clientWidth + 1, true,
                'continue card horizontal overflow ' + card.scrollWidth + '/' + card.clientWidth);
            assert.ok(railMeta && railMeta.href && railMeta.href.indexOf(record.story_hash.replace(':', '%3A')) !== -1,
                'rail href does not target the seeded story: ' + JSON.stringify(railMeta));
            assert.ok(railMeta && /continue reading/i.test(railMeta.aria || ''),
                'rail aria-label is missing: ' + JSON.stringify(railMeta));
            if (m.matchMedia768) {
                assert.equal(phoneRail.matchMedia768, true);
                assert.equal(rail.dom_present, true, 'continue rail not in DOM');
                assert.equal(rail.rendered, false, 'continue rail must be hidden by the five-destination phone rail');
                assert.equal(rail.display, 'none', 'continue rail display must be none at phone width');
                assert.equal(railLabel.rendered, false, 'continue rail label must be hidden by the five-destination phone rail');
                assert.equal(railScroll.reachable_after_scroll, false,
                    'hidden continue rail must not be scroll-reachable at phone width');
                assert.deepEqual(phoneRail.visibleActions, ['dashboard', 'all', 'search', 'briefs', 'saved'],
                    'phone rail must show exactly the five R59 destinations');
            } else {
                assert.equal(rail.rendered, true, 'continue rail is not rendered');
                assert.equal(rail.scrollWidth <= rail.clientWidth + 1, true,
                    'continue rail horizontal overflow ' + rail.scrollWidth + '/' + rail.clientWidth);
                assert.equal(railLabel.rendered, true, 'continue rail label is not rendered');
                assert.equal(rail.intersects_viewport, true, 'continue rail does not intersect the viewport: ' + JSON.stringify(rail.rect));
                assert.equal(rail.fully_in_view, true, 'continue rail is clipped: ' + JSON.stringify(rail.rect));
                assert.equal(rail.unobscured, true, 'continue rail is obscured: ' + JSON.stringify(rail.hit_tests));
                assertReachable(railScroll, 'continue rail at ' + pct(zoom));
            }
            if (card.rect.top >= m.innerHeight) {
                assert.equal(card.intersects_viewport, false,
                    'card top ' + card.rect.top + ' is below viewport height ' + m.innerHeight + ' but intersects_viewport is true');
            }
            assertReachable(cardScroll, 'continue card at ' + pct(zoom));
            if (!card.intersects_viewport) {
                assert.equal(scrollMoved(cardScroll), true,
                    'card was outside the viewport and became reachable without any scrollTop change');
            }
        });
    }
    await page.close();
}

// ---------------------------------------------------------------------------
// Phase 2: grid overlay toolbar, navigation and toolbar actions
// ---------------------------------------------------------------------------

const GRID_SELECTORS = {
    panel: '.NB-grid-reader-panel',
    actions: '.NB-grid-reader-actions',
    close: '.NB-grid-reader-close',
    toolbar: '.NB-grid-reader-content-toolbar',
    workbench: '.NB-grid-reader-content-toolbar .NB-reader-workbench',
    buttons: '.NB-grid-reader-content-toolbar button',
    focus: '.NB-grid-reader-focus',
    more_toggle: '.NB-wb-more-toggle.NB-grid-reader-more-toggle',
    prev: '.NB-wb-prev',
    next: '.NB-wb-next',
    body: '.NB-grid-reader-body',
    more_menu: '.NB-grid-reader-more-menu'
};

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

async function openFeed(page) {
    await page.waitForFunction(() => {
        return document.querySelector('#feed_list li.feed[data-id]') ||
            (NEWSBLUR.assets.feeds && NEWSBLUR.assets.feeds.length > 0);
    }, null, { timeout: 30000 });
    await page.evaluate((id) => NEWSBLUR.reader.open_feed(id, { force: true }), FEED_ID);
    await page.waitForFunction(() => NEWSBLUR.assets.stories.length >= 2, null, { timeout: 30000 });
    await page.waitForFunction(() => {
        const titles = Array.from(document.querySelectorAll('.NB-story-title-container .story_title'));
        return titles.some((el) => el.getClientRects().length > 0);
    }, null, { timeout: 30000 });
}

async function switchLayout(page, layout) {
    await page.evaluate((l) => NEWSBLUR.reader.switch_story_layout(l, true), layout);
    await page.waitForFunction((l) => NEWSBLUR.reader.story_layout === l, layout, { timeout: 10000 });
}

async function ensureGrid(page) {
    const layout = await page.evaluate(() => NEWSBLUR.reader.story_layout);
    if (layout !== 'grid') await switchLayout(page, 'grid');
    await page.waitForFunction(() => document.querySelectorAll('.NB-grid-card').length >= 2, null, { timeout: 30000 });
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
    }, hash, { timeout: 20000 });
    await page.waitForSelector('.NB-grid-reader-content-toolbar .NB-reader-workbench', { state: 'visible', timeout: 15000 });
    await page.waitForFunction(() => {
        const panel = document.querySelector('.NB-grid-reader-panel');
        return panel && parseFloat(getComputedStyle(panel).opacity || '0') >= 0.99;
    }, null, { timeout: 10000 }).catch(() => {});
    await sleep(300);
}

async function gridClose(page) {
    await page.locator('.NB-grid-reader-close').click();
    await page.waitForFunction(() => {
        const gr = NEWSBLUR.app.grid_reader;
        return !gr || !gr.is_open();
    }, null, { timeout: 10000 });
    await sleep(200);
}

async function runGridPhase(context) {
    const page = await context.newPage();
    watchPage(page, 'grid');
    await login(page);
    await installWorkbenchMocks(page);
    await openFeed(page);
    await ensureGrid(page);
    const hashes = await storyHashes(page);
    assert.ok(hashes.A, 'story A hash not found; hashes=' + JSON.stringify(hashes));

    evidence.phases.grid = { feed_id: FEED_ID, hashes, levels: [] };
    let baseline = null;
    for (const zoom of ZOOM_LEVELS) {
        const zoomResult = await applyZoom(context, page, zoom, 'grid');
        await resetScroll(page);
        await ensureGrid(page);
        const hash = await page.evaluate(() => {
            let found = null;
            NEWSBLUR.assets.stories.each((story) => {
                if ((story.get('story_title') || '').indexOf('R54 cached fulltext A') === 0) found = story.get('story_hash');
            });
            return found;
        });
        assert.ok(hash, 'story A hash missing before opening grid at ' + pct(zoom));
        await gridOpen(page, hash);

        const m = await measurePage(page);
        if (!baseline) baseline = m;
        assertZoomMetrics(m, zoom, baseline, 'grid ' + pct(zoom));
        const elements = await measureAll(page, GRID_SELECTORS, 'grid ' + pct(zoom));
        const panel = first(elements.panel, 'grid panel');
        const actions = first(elements.actions, 'grid actions');
        const close = first(elements.close, 'grid close');
        const toolbar = first(elements.toolbar, 'grid toolbar');
        const workbench = first(elements.workbench, 'grid workbench');
        const focus = first(elements.focus, 'grid focus');
        const moreToggle = first(elements.more_toggle, 'grid more toggle');
        const prev = first(elements.prev, 'grid prev');
        const next = first(elements.next, 'grid next');
        const body = first(elements.body, 'grid body');
        const moreMenuBefore = first(elements.more_menu, 'grid more menu');
        const visibleButtons = elements.buttons.elements.filter((button) => button.rendered);
        const shot = await snap(page, 'grid-' + pct(zoom) + '.png');

        evidence.phases.grid.levels.push({
            zoom,
            zoom_result: zoomResult,
            viewport: m,
            elements,
            visible_buttons: visibleButtons,
            screenshot: shot
        });

        await check('grid overlay at ' + pct(zoom) + ' zoom: panel, toolbar, navigation and visible buttons are in view and unobscured', async () => {
            assertFullyVisible(panel, 'grid panel');
            assertFullyVisible(actions, 'grid actions');
            assertFullyVisible(close, 'grid close');
            assertFullyVisible(toolbar, 'grid toolbar');
            assertFullyVisible(workbench, 'grid workbench');
            assertFullyVisible(focus, 'grid focus reading button');
            assertFullyVisible(moreToggle, 'grid more toggle');
            assertFullyVisible(prev, 'grid previous button');
            assertFullyVisible(next, 'grid next button');
            assert.equal(body.rendered, true, 'grid body is not rendered');
            assert.equal(body.intersects_viewport, true, 'grid body does not intersect the viewport');
            assert.equal(body.fully_in_view, true, 'grid body is clipped: ' + JSON.stringify(body.rect));
            assert.equal(panel.scrollWidth <= panel.clientWidth + 1, true,
                'grid panel horizontal overflow ' + panel.scrollWidth + '/' + panel.clientWidth);
            assert.equal(toolbar.scrollWidth <= toolbar.clientWidth + 1, true,
                'grid toolbar horizontal overflow ' + toolbar.scrollWidth + '/' + toolbar.clientWidth);
            assert.ok(visibleButtons.length >= 8, 'expected at least 8 visible toolbar buttons, got ' + visibleButtons.length);
            visibleButtons.forEach((button, index) => {
                assertFullyVisible(button, 'grid visible button ' + index + ' (' + button.text + ')');
                assert.ok(button.rect.left >= toolbar.rect.left - 0.5 && button.rect.right <= toolbar.rect.right + 0.5,
                    'grid button outside toolbar: ' + button.text + ' ' + JSON.stringify(button.rect));
            });
            assertNoOverlap(visibleButtons, 'grid visible toolbar buttons');
            assert.equal(moreMenuBefore.dom_present, true, 'grid more menu is not in DOM');
            assert.equal(moreMenuBefore.rendered, false, 'grid more menu must start hidden');
        });

        if (zoom === ZOOM_LEVELS[ZOOM_LEVELS.length - 1]) {
            const focusBefore = await page.locator('.NB-grid-reader-focus').getAttribute('aria-pressed');
            await page.locator('.NB-grid-reader-focus').click();
            await page.waitForFunction(() => {
                const el = document.querySelector('.NB-grid-reader-focus');
                return el && el.getAttribute('aria-pressed') === 'true';
            }, null, { timeout: 5000 });
            const focusAfter = await page.locator('.NB-grid-reader-focus').getAttribute('aria-pressed');
            await page.locator('.NB-grid-reader-focus').click();
            await page.waitForFunction(() => {
                const el = document.querySelector('.NB-grid-reader-focus');
                return el && el.getAttribute('aria-pressed') === 'false';
            }, null, { timeout: 5000 });
            const focusRestored = await page.locator('.NB-grid-reader-focus').getAttribute('aria-pressed');

            await page.locator('.NB-wb-more-toggle').click();
            await page.waitForFunction(() => {
                const menu = document.querySelector('.NB-grid-reader-more-menu');
                return menu && !menu.hidden && menu.getClientRects().length > 0;
            }, null, { timeout: 5000 });
            await sleep(250);
            const menuOpen = await measureElements(page, '.NB-grid-reader-more-menu');
            const menuButtons = await measureElements(page, '.NB-grid-reader-more-menu button');
            const detailsToggle = await measureElements(page, '.NB-grid-reader-details-toggle');
            for (const el of menuOpen.elements) assertViewportTruth(el, 'grid more menu open');
            for (const el of menuButtons.elements) assertViewportTruth(el, 'grid more menu button');
            for (const el of detailsToggle.elements) assertViewportTruth(el, 'grid details toggle');
            const menuOpenElement = first(menuOpen, 'grid more menu open');
            const menuVisibleButtons = menuButtons.elements.filter((button) => button.rendered);
            const detailsElement = first(detailsToggle, 'grid details toggle');
            const moreShot = await snap(page, 'grid-' + pct(zoom) + '-more.png');

            await page.locator('.NB-wb-more-toggle').click();
            await page.waitForFunction(() => {
                const menu = document.querySelector('.NB-grid-reader-more-menu');
                return !menu || menu.hidden;
            }, null, { timeout: 5000 });

            const beforeHash = await page.evaluate(() => NEWSBLUR.app.grid_reader.story.get('story_hash'));
            const nextEnabled = await page.locator('.NB-wb-next').isEnabled();
            const prevDisabledBefore = await page.locator('.NB-wb-prev').isDisabled();
            await page.locator('.NB-wb-next').click();
            await page.waitForFunction((h) => {
                const gr = NEWSBLUR.app.grid_reader;
                return gr && gr.story && gr.story.get('story_hash') !== h && !gr.content_loading;
            }, beforeHash, { timeout: 20000 });
            const afterNextHash = await page.evaluate(() => NEWSBLUR.app.grid_reader.story.get('story_hash'));
            await page.locator('.NB-wb-prev').click();
            await page.waitForFunction((h) => {
                const gr = NEWSBLUR.app.grid_reader;
                return gr && gr.story && gr.story.get('story_hash') === h && !gr.content_loading;
            }, beforeHash, { timeout: 20000 });
            const restoredHash = await page.evaluate(() => NEWSBLUR.app.grid_reader.story.get('story_hash'));
            await sleep(250);

            const actionsEvidence = {
                focus_before: focusBefore,
                focus_after: focusAfter,
                focus_restored: focusRestored,
                more_menu_open: menuOpen,
                more_menu_buttons: menuButtons,
                details_toggle: detailsToggle,
                more_menu_screenshot: moreShot,
                nav: {
                    before: beforeHash,
                    after_next: afterNextHash,
                    restored: restoredHash,
                    next_enabled: nextEnabled,
                    prev_disabled_before: prevDisabledBefore
                }
            };
            evidence.phases.grid.levels[evidence.phases.grid.levels.length - 1].actions = actionsEvidence;

            await check('grid overlay at ' + pct(zoom) + ' zoom: focus toggle, more menu and prev/next navigation are clickable', async () => {
                assert.equal(focusBefore, 'false', 'focus reading must start unpressed');
                assert.equal(focusAfter, 'true', 'focus reading click did not set aria-pressed=true');
                assert.equal(focusRestored, 'false', 'second focus reading click did not restore aria-pressed=false');
                assertFullyVisible(menuOpenElement, 'grid more menu');
                assert.ok(menuVisibleButtons.length >= 4,
                    'expected at least 4 visible more-menu buttons, got ' + menuVisibleButtons.length);
                menuVisibleButtons.forEach((button, index) => {
                    assertFullyVisible(button, 'grid more-menu button ' + index + ' (' + button.text + ')');
                });
                assertFullyVisible(detailsElement, 'grid details toggle');
                assert.equal(nextEnabled, true, 'next story button is disabled on story A');
                assert.equal(prevDisabledBefore, true, 'prev story button must start disabled on story A');
                assert.notEqual(afterNextHash, beforeHash, 'next story click did not change the story hash');
                assert.equal(restoredHash, beforeHash, 'prev story click did not restore story A');
            });
        }

        await gridClose(page);
    }
    await page.close();
}

// ---------------------------------------------------------------------------
// Phase 3: /digest receipt, plan strip and main actions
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

const DIGEST_SELECTORS = {
    tabs: '.NB-digest-tab',
    generate: '.NB-digest-generate',
    plan: '.NB-digest-plan-strip',
    receipt: '.NB-digest-result .NB-digest-receipt',
    headline: '.NB-digest-result .NB-digest-receipt-headline',
    cost: '.NB-digest-result .NB-digest-receipt-cost',
    details: '.NB-digest-result .NB-digest-receipt-details',
    summary: '.NB-digest-result .NB-digest-receipt-details > summary',
    body: '.NB-digest-result .NB-digest-receipt-body',
    attempts: '.NB-digest-result .NB-digest-receipt-attempts',
    main_buttons: '.NB-digest-copy, .NB-digest-download, .NB-digest-regenerate, .NB-digest-generate',
    main: '#NB-digest-main'
};

async function runDigestPhase(context) {
    const page = await context.newPage();
    watchPage(page, 'digest');
    await installDigestMocks(page);
    await page.goto(BASE_URL + '/digest', { waitUntil: 'domcontentloaded', timeout: 60000 });
    await page.waitForFunction(() => window.NEWSBLUR && NEWSBLUR.app && NEWSBLUR.app.ai_digest, null, { timeout: 60000 });
    const hasReceiptMethods = await page.evaluate(() => {
        const proto = window.NEWSBLUR && NEWSBLUR.ReaderAIDigest && NEWSBLUR.ReaderAIDigest.prototype;
        return !!(proto && typeof proto.stable_action_id === 'function' &&
            typeof proto.receipt_numbers === 'function' && typeof proto.render_plan_strip === 'function');
    });
    assert.equal(hasReceiptMethods, true,
        'served /digest bundle lacks R55/R57 receipt methods; candidate image must ship the built assets');
    await page.waitForSelector('.NB-digest-feed[data-feed="1"]', { timeout: 30000 });

    let baseline = null;
    const zoomOne = await applyZoom(context, page, 1, 'digest');
    baseline = await measurePage(page);
    assertZoomMetrics(baseline, 1, null, 'digest 100%');

    // Preview at 200%: the plan strip was the R56 false in_view offender.
    const zoomTwo = await applyZoom(context, page, 2, 'digest preview');
    const previewMeasure = await measurePage(page);
    assertZoomMetrics(previewMeasure, 2, baseline, 'digest preview 200%');
    await page.click('.NB-digest-feed[data-feed="1"]');
    await page.click('.NB-digest-generate');
    await page.waitForFunction(() => {
        const view = NEWSBLUR.app.ai_digest;
        return view.preview_ready && view.preview_token && !view.previewing;
    }, null, { timeout: 30000 });
    await page.waitForSelector('.NB-digest-plan-strip', { timeout: 15000 });
    await resetScroll(page);
    const previewElements = await measureAll(page, {
        tabs: DIGEST_SELECTORS.tabs,
        generate: DIGEST_SELECTORS.generate,
        plan: DIGEST_SELECTORS.plan
    }, 'digest preview 200%');
    const previewPlan = first(previewElements.plan, 'digest plan');
    const previewTabs = previewElements.tabs.elements;
    const previewGenerate = first(previewElements.generate, 'digest generate');
    const previewShot = await snap(page, 'digest-preview-200.png');
    const planScroll = await scrollReach(page, '.NB-digest-plan-strip', 0);
    await resetScroll(page);

    evidence.phases.digest = {
        levels: [],
        preview_200: {
            zoom: 2,
            zoom_result: zoomTwo,
            viewport: previewMeasure,
            elements: previewElements,
            plan_scroll: planScroll,
            screenshot: previewShot
        }
    };

    await check('digest preview at 200% zoom: plan strip below the fold is not falsely in_view and is scroll-reachable', async () => {
        assert.equal(previewTabs.length, 2, 'expected two digest tabs, got ' + previewTabs.length);
        previewTabs.forEach((tab, index) => assertFullyVisible(tab, 'digest preview tab ' + index));
        assertFullyVisible(previewGenerate, 'digest generate button');
        assert.equal(previewPlan.dom_present, true, 'digest plan strip not in DOM');
        assert.equal(previewPlan.rendered, true, 'digest plan strip is not rendered');
        if (previewPlan.rect.top >= previewMeasure.innerHeight) {
            assert.equal(previewPlan.intersects_viewport, false,
                'plan strip top ' + previewPlan.rect.top + ' is below viewport height ' + previewMeasure.innerHeight +
                ' but intersects_viewport is true');
        }
        assertReachable(planScroll, 'digest plan strip at 200%');
        if (!previewPlan.intersects_viewport) {
            assert.equal(scrollMoved(planScroll), true,
                'plan strip was outside the viewport and became reachable without any scrollTop change');
        }
    });

    // Generate at 200% so the result receipt is produced in the same zoom state.
    await page.click('.NB-digest-generate');
    await page.waitForFunction(() => {
        const view = NEWSBLUR.app.ai_digest;
        return !view.loading && view.result && view.result.id === 101 &&
            document.querySelector('.NB-digest-result .NB-digest-receipt');
    }, null, { timeout: 30000 });
    await sleep(300);

    for (const zoom of ZOOM_LEVELS) {
        const zoomResult = await applyZoom(context, page, zoom, 'digest');
        await resetScroll(page);
        const m = await measurePage(page);
        assertZoomMetrics(m, zoom, baseline, 'digest ' + pct(zoom));
        const elements = await measureAll(page, DIGEST_SELECTORS, 'digest ' + pct(zoom));
        const tabs = elements.tabs.elements;
        const generate = first(elements.generate, 'digest generate');
        const receipt = first(elements.receipt, 'digest receipt');
        const headline = first(elements.headline, 'digest receipt headline');
        const cost = first(elements.cost, 'digest receipt cost');
        const details = first(elements.details, 'digest receipt details');
        const summary = first(elements.summary, 'digest receipt summary');
        const body = first(elements.body, 'digest receipt body');
        const attempts = first(elements.attempts, 'digest receipt attempts');
        const mainButtons = elements.main_buttons.elements;
        const shot = await snap(page, 'digest-' + pct(zoom) + '.png');
        const receiptScroll = await scrollReach(page, '.NB-digest-result .NB-digest-receipt', 0);
        const summaryScroll = await scrollReach(page, '.NB-digest-result .NB-digest-receipt-details > summary', 0);
        await resetScroll(page);

        const level = {
            zoom,
            zoom_result: zoomResult,
            viewport: m,
            elements,
            receipt_scroll: receiptScroll,
            summary_scroll: summaryScroll,
            screenshot: shot
        };

        if (zoom === ZOOM_LEVELS[ZOOM_LEVELS.length - 1]) {
            await page.locator('.NB-digest-result .NB-digest-receipt-details > summary').scrollIntoViewIfNeeded();
            await sleep(150);
            await page.locator('.NB-digest-result .NB-digest-receipt-details > summary').click();
            await page.waitForFunction(() => {
                const el = document.querySelector('.NB-digest-result .NB-digest-receipt-details');
                return el && el.open === true;
            }, null, { timeout: 5000 });
            await sleep(200);
            const receiptOpen = await measureElements(page, '.NB-digest-result .NB-digest-receipt');
            const bodyOpen = await measureElements(page, '.NB-digest-result .NB-digest-receipt-body');
            const attemptsOpen = await measureElements(page, '.NB-digest-result .NB-digest-receipt-attempts');
            for (const el of receiptOpen.elements) assertViewportTruth(el, 'digest receipt open');
            for (const el of bodyOpen.elements) assertViewportTruth(el, 'digest receipt body open');
            for (const el of attemptsOpen.elements) assertViewportTruth(el, 'digest receipt attempts open');
            const receiptOpenEl = first(receiptOpen, 'digest receipt open');
            const bodyOpenEl = first(bodyOpen, 'digest receipt body open');
            const attemptsOpenEl = first(attemptsOpen, 'digest receipt attempts open');
            const detailsShot = await snap(page, 'digest-' + pct(zoom) + '-details.png');
            const bodyScroll = await scrollReach(page, '.NB-digest-result .NB-digest-receipt-body', 0);
            const attemptsScroll = await scrollReach(page, '.NB-digest-result .NB-digest-receipt-attempts', 0);
            await resetScroll(page);
            const buttonsMeasure = await measureElements(page, DIGEST_SELECTORS.main_buttons);
            for (const el of buttonsMeasure.elements) assertViewportTruth(el, 'digest main button');
            const buttons = buttonsMeasure.elements;
            const buttonsShot = await snap(page, 'digest-' + pct(zoom) + '-buttons.png');
            const detailsOpen = await page.locator('.NB-digest-result .NB-digest-receipt-details').evaluate((el) => el.open);
            level.details = {
                open: detailsOpen,
                receipt_open: receiptOpen,
                body_open: bodyOpen,
                attempts_open: attemptsOpen,
                body_scroll: bodyScroll,
                attempts_scroll: attemptsScroll,
                main_buttons: buttonsMeasure,
                main_buttons_screenshot: buttonsShot,
                details_screenshot: detailsShot
            };

            await check('digest receipt at ' + pct(zoom) + ' zoom: closed receipt is scroll-reachable, details body/attempts are reachable, main actions are unobscured', async () => {
                assert.equal(detailsOpen, true, 'digest details did not open');
                assert.equal(receiptOpenEl.intersects_viewport, true, 'opened receipt is outside the viewport');
                assert.equal(receiptOpenEl.rect.left >= -0.5 && receiptOpenEl.rect.right <= m.innerWidth + 0.5, true,
                    'opened receipt is horizontally clipped: ' + JSON.stringify(receiptOpenEl.rect));
                assert.equal(receiptOpenEl.content_clipped_x, false,
                    'opened receipt horizontal overflow ' + receiptOpenEl.scrollWidth + '/' + receiptOpenEl.clientWidth);
                assert.equal(bodyOpenEl.rendered, true, 'opened receipt body is not rendered');
                assert.equal(attemptsOpenEl.rendered, true, 'opened receipt attempts are not rendered');
                assertReachable(bodyScroll, 'digest receipt body at ' + pct(zoom));
                assertReachable(attemptsScroll, 'digest receipt attempts at ' + pct(zoom));
                assert.equal(buttons.length, 4, 'expected copy, download, regenerate and generate buttons, got ' + buttons.length);
                buttons.forEach((button, index) => assertFullyVisible(button, 'digest main button ' + index + ' (' + button.text + ')'));
                assertNoOverlap(buttons, 'digest main buttons');
            });
        }

        evidence.phases.digest.levels.push(level);

        await check('digest receipt at ' + pct(zoom) + ' zoom: geometry truth, receipt headline/cost visible after scroll, no false in_view', async () => {
            assert.equal(tabs.length, 2, 'expected two digest tabs, got ' + tabs.length);
            tabs.forEach((tab, index) => assertFullyVisible(tab, 'digest tab ' + index));
            assertFullyVisible(generate, 'digest generate button');
            assert.equal(receipt.dom_present, true, 'digest receipt not in DOM');
            assert.equal(receipt.rendered, true, 'digest receipt is not rendered');
            assert.equal(headline.rendered, true, 'digest receipt headline is not rendered');
            assert.equal(cost.rendered, true, 'digest receipt cost is not rendered');
            assert.equal(details.rendered, true, 'digest receipt details are not rendered');
            assert.equal(summary.rendered, true, 'digest receipt summary is not rendered');
            if (receipt.rect.top >= m.innerHeight) {
                assert.equal(receipt.intersects_viewport, false,
                    'receipt top ' + receipt.rect.top + ' is below viewport height ' + m.innerHeight +
                    ' but intersects_viewport is true');
            }
            assertReachable(receiptScroll, 'digest receipt at ' + pct(zoom));
            assertReachable(summaryScroll, 'digest receipt summary at ' + pct(zoom));
            assert.equal(receiptScroll.after.intersects_viewport, true, 'receipt does not intersect viewport after scroll');
            assert.equal(receiptScroll.after.unobscured, true, 'receipt is obscured after scroll: ' +
                JSON.stringify(receiptScroll.after.hit_tests));
            if (!receipt.intersects_viewport) {
                assert.equal(scrollMoved(receiptScroll), true,
                    'receipt was outside the viewport and became reachable without any scrollTop change');
            }
            if (body.rendered) {
                // The details body is only visible after opening; record but do not
                // require it before the user expands the receipt.
                assert.equal(body.dom_present, true, 'digest receipt body not in DOM');
            }
        });
    }
    await page.close();
}

// ---------------------------------------------------------------------------
// Main
// ---------------------------------------------------------------------------

async function writeEvidence() {
    await fs.mkdir(EVIDENCE_DIR, { recursive: true });
    evidence.checks = checkLog;
    evidence.finished_at = new Date().toISOString();
    await fs.writeFile(path.join(EVIDENCE_DIR, 'r57-zoom-evidence.json'), JSON.stringify(evidence, null, 2));
}

async function main() {
    await fs.mkdir(EVIDENCE_DIR, { recursive: true });
    const profile = await fs.mkdtemp(path.join(os.tmpdir(), 'r57-zoom-profile-'));
    let context = null;
    try {
        context = await chromium.launchPersistentContext(profile, {
            executablePath: CHROME,
            headless: true,
            viewport: VIEWPORT,
            args: [
                '--no-sandbox',
                '--disable-dev-shm-usage',
                '--load-extension=' + EXT_DIR,
                '--disable-extensions-except=' + EXT_DIR
            ],
            timeout: 60000
        });
        const worker = await findExtensionWorker(context);
        if (!worker) {
            blocked('helper extension service worker not loaded; CHROME_PATH must point to an extension-capable Chromium build (not headless shell)', {
                chrome_path: CHROME,
                extension: EXTENSION_NAME,
                extension_dir: EXT_DIR
            });
        }
        const uaPage = await context.newPage();
        const userAgent = await uaPage.evaluate(() => navigator.userAgent).catch(() => null);
        let browserVersion = null;
        try {
            const cdp = await context.newCDPSession(uaPage);
            const versionInfo = await cdp.send('Browser.getVersion');
            browserVersion = (versionInfo.product || '') + (versionInfo.revision ? ' ' + versionInfo.revision : '');
        } catch (error) {
            browserVersion = null;
        }
        await uaPage.close();
        evidence.browser = {
            version: browserVersion,
            executable_path: CHROME,
            user_agent: userAgent,
            extension_worker: true
        };
        await runContinuePhase(context);
        await runGridPhase(context);
        await runDigestPhase(context);
        console.log('# checks: ' + checks);
        console.log('# executed=' + checks + ' failed=0 skipped=0 not_run=0');
        console.log('# ZOOM_EVIDENCE_FILE ' + path.join(EVIDENCE_DIR, 'r57-zoom-evidence.json'));
    } catch (error) {
        evidence.error = String(error && error.stack ? error.stack : error);
        if (!(error instanceof BlockedError)) {
            console.error(error && error.stack ? error.stack : String(error));
        }
        console.error('# checks: ' + checks);
        console.error('# executed=' + checks + ' failed=1 skipped=0 not_run=0');
        process.exitCode = 1;
    } finally {
        if (context) await context.close().catch(() => {});
        await fs.rm(profile, { recursive: true, force: true }).catch(() => {});
        evidence.page_errors = pageErrors;
        await writeEvidence().catch((error) => console.error('evidence write failed: ' + error));
    }
}

main().catch((error) => {
    console.error(error && error.stack ? error.stack : String(error));
    process.exitCode = 1;
});
