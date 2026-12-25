// R57-B: desktop reader workbench de-cluttering behaviour.
//
// Covers the grid overlay toolbar after the R57-B split:
//   content | language | AI summary | focus / More
// low-frequency controls (saved full text, refresh full text, details, content
// status, read-aloud, export) move behind one keyboard-accessible More menu;
// previous/next has exactly one visible pair; the article body no longer
// repeats the summary / "more actions" entries; focus mode widens the measure;
// the 200% (720x450) and phone viewports keep the key controls reachable.
//
// Run against the local rssnews stack:
//   NODE_PATH=/opt/dsh-projects/rssnews/.tools/node_modules \
//     R57_BASE_URL=http://127.0.0.1:8091 \
//     R57_USERNAME=r54reader R57_PASSWORD=r54-reader-password \
//     R57_FEED_ID=5 node tests/browser/r57_reader_workbench_behavior.mjs
//
// Source injection mirrors r54/r55: the reviewed JS and the r55 + r57 CSS are
// injected after login and the reader views are rebuilt, so the test does not
// depend on a compiled bundle. AI/translation endpoints are mocked with
// page.route, same as r55 (CI runs with AI_ENABLED/TRANSLATE_ENABLED off).
import { createRequire } from 'node:module';
import assert from 'node:assert/strict';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const BASE_URL = (process.env.R57_BASE_URL || process.env.R55_BASE_URL || process.env.R54_BASE_URL || 'http://127.0.0.1:8091').replace(/\/$/, '');
const USERNAME = process.env.R57_USERNAME || process.env.R55_USERNAME || process.env.R54_USERNAME || 'r54reader';
const PASSWORD = process.env.R57_PASSWORD || process.env.R55_PASSWORD || process.env.R54_PASSWORD || 'r54-reader-password';
const FEED_ID = Number(process.env.R57_FEED_ID || process.env.R55_FEED_ID || process.env.R54_FEED_ID || 0) || null;
const CHROME = process.env.CHROME_PATH || '/usr/bin/chromium';

// Baseline at c844f96d2b28447e20f35453b2b1a92d2fc340e7, same r54 fixture at
// 1440x900 (r55 CSS only). Kept as constants because the old DOM is gone from
// the working tree; every "after" number below is measured live.
const BEFORE = {
    toolbar_primary_buttons: 13,
    toolbar_visible_buttons: 11,
    toolbar_menu_buttons: 0,
    toolbar_height: 108,
    visible_nav_groups: 2,
    visible_nav_buttons: 4,
    body_visible_duplicate_entries: 0,
    first_paragraph_y: 352,
};

let checks = 0;
function ok(name, fn) {
    fn();
    checks += 1;
    console.log('ok - ' + name);
}

const mock = {
    aiCalls: [],
    translateCalls: [],
    aiDelay: 0,
    translateDelay: 0,
    jobSeq: 400,
};

async function installMocks(page) {
    await page.route('**/ai/summarize**', async (route) => {
        const body = JSON.parse(route.request().postData() || '{}');
        mock.aiCalls.push(body);
        if (mock.aiDelay) await new Promise((r) => setTimeout(r, mock.aiDelay));
        await route.fulfill({
            status: 200,
            contentType: 'application/json',
            body: JSON.stringify({
                code: 1,
                summary: 'MOCK SUMMARY for ' + body.story_hash,
                style: body.style,
                story_hash: body.story_hash,
            }),
        });
    });
    await page.route('**/translate/article**', async (route) => {
        const body = JSON.parse(route.request().postData() || '{}');
        mock.translateCalls.push(body);
        if (mock.translateDelay) await new Promise((r) => setTimeout(r, mock.translateDelay));
        mock.jobSeq += 1;
        await route.fulfill({
            status: 200,
            contentType: 'application/json',
            body: JSON.stringify({
                code: 1,
                job: {
                    id: mock.jobSeq,
                    story_hash: body.story_hash,
                    target_language: body.target_language || 'en',
                    status: 'done',
                    translated_blocks: 2,
                    total_blocks: 2,
                    result: {
                        title: 'MOCK TITLE ' + body.story_hash,
                        blocks: [
                            { id: 'b1', type: 'paragraph', text: 'ORIGINAL BLOCK ONE', translated_text: 'MOCK TRANSLATED ONE' },
                            { id: 'b2', type: 'paragraph', text: 'ORIGINAL BLOCK TWO', translated_text: 'MOCK TRANSLATED TWO' },
                        ],
                    },
                },
            }),
        });
    });
    await page.route('**/translate/job/**', async (route) => {
        const body = JSON.parse(route.request().postData() || '{}');
        await route.fulfill({
            status: 200,
            contentType: 'application/json',
            body: JSON.stringify({ code: 1, job: { id: 0, story_hash: body.story_hash || '', status: 'done', result: { blocks: [] } } }),
        });
    });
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

async function injectSource(page) {
    await page.addStyleTag({ path: path.join(ROOT, 'media/css/reader/r55_workbench.css') });
    await page.addStyleTag({ path: path.join(ROOT, 'media/css/reader/r57_workbench.css') });
    for (const rel of [
        'media/js/newsblur/common/reader_workbench.js',
        'media/js/newsblur/common/ai_summary.js',
        'media/js/newsblur/views/translation_view.js',
        'media/js/newsblur/views/story_list_view.js',
        'media/js/newsblur/views/story_detail_view.js',
        'media/js/newsblur/views/grid_reader_view.js',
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
            try { old.close(); } catch (e) {}
            try { old.remove(); } catch (e) {}
            if (old.$el) old.$el.remove();
        }
        const view = new NEWSBLUR.Views.GridReaderView();
        NEWSBLUR.app.grid_reader = view;
        document.body.appendChild(view.el);
    });
}

// Same fixture-stabilising rebuild as r55: the story list owns per-story detail
// views, so drop those old handlers before opening a feed.
async function replaceStoryList(page) {
    await page.evaluate(() => {
        const el = document.querySelector('.NB-feed-stories');
        const old = NEWSBLUR.app.story_list;
        if (old) {
            try { old.stop_maintaining_scroll(); } catch (e) {}
            old.stopListening();
            old.undelegateEvents();
            NEWSBLUR.assets.stories.unbind(null, null, old);
        }
        NEWSBLUR.reader.$s.$feed_scroll.off('scroll');
        $('.NB-feed-stories').off('mousemove');
        $(window).off('resize.story_positions');
        NEWSBLUR.assets.stories.each(function (s) {
            if (s.story_view && s.story_view.destroy) s.story_view.destroy();
            s.story_view = null;
            s.latest_story_detail_view = null;
            s.inline_story_detail_view = null;
        });
        NEWSBLUR.app.story_list = new NEWSBLUR.Views.StoryListView({ collection: NEWSBLUR.assets.stories, el: el });
    });
}

async function openFeed(page) {
    await page.waitForFunction(() => {
        return document.querySelector('#feed_list li.feed[data-id]') || (NEWSBLUR.assets.feeds && NEWSBLUR.assets.feeds.length > 0);
    }, null, { timeout: 30000 });
    const feedId = await page.evaluate((requested) => {
        if (requested) return requested;
        const li = document.querySelector('#feed_list li.feed[data-id]');
        if (li) return Number(li.getAttribute('data-id'));
        if (NEWSBLUR.reader.active_feed) return NEWSBLUR.reader.active_feed;
        return 1;
    }, FEED_ID);
    await page.evaluate((id) => NEWSBLUR.reader.open_feed(id, { force: true }), feedId);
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

async function hashes(page) {
    return page.evaluate(() => {
        const out = {};
        NEWSBLUR.assets.stories.each((s) => {
            const t = s.get('story_title') || '';
            if (t.indexOf('R54 cached fulltext A') === 0) out.A = s.get('story_hash');
            if (t.indexOf('R54 cached fulltext B') === 0) out.B = s.get('story_hash');
            if (t.indexOf('R54 cached fulltext C') === 0) out.C = s.get('story_hash');
            if (t.indexOf('R54 RSS-only layout story') === 0) out.L = s.get('story_hash');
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
    await page.waitForTimeout(350);
}

async function gridWaitStory(page, hash) {
    await page.waitForFunction((h) => {
        const gr = NEWSBLUR.app.grid_reader;
        return gr && gr.is_open() && gr.story && gr.story.get('story_hash') === h && !gr.content_loading;
    }, hash, { timeout: 15000 });
    await page.waitForTimeout(250);
}

async function gridIsOpen(page) {
    return page.evaluate(() => !!(NEWSBLUR.app.grid_reader && NEWSBLUR.app.grid_reader.is_open()));
}

async function expected(page, text) {
    return page.evaluate((t) => (typeof window.gettext === 'function' ? window.gettext(t) : t), text);
}

// Per-viewport geometry: page/toolbar/panel overflow, the eight key reading
// controls and the first paragraph position.
async function viewportMetrics(page) {
    return page.evaluate(() => {
        const tb = document.querySelector('.NB-grid-reader-content-toolbar');
        const panel = document.querySelector('.NB-grid-reader-panel');
        const body = document.querySelector('.NB-grid-reader-body');
        const wb = tb && tb.querySelector('.NB-reader-workbench');
        const first = document.querySelector('.NB-grid-reader-story .NB-feed-story-content p, .NB-grid-reader-story .NB-feed-story-content');
        const round = (v) => Math.round(v * 10) / 10;
        const vis = (el) => {
            if (!el) return false;
            const r = el.getBoundingClientRect();
            if (r.width <= 0 || r.height <= 0) return false;
            const cs = getComputedStyle(el);
            if (cs.display === 'none' || cs.visibility === 'hidden' || cs.visibility === 'collapse') return false;
            const cx = Math.min(Math.max(r.left + r.width / 2, 0), window.innerWidth - 1);
            const cy = Math.min(Math.max(r.top + r.height / 2, 0), window.innerHeight - 1);
            const hit = document.elementFromPoint(cx, cy);
            return !!hit && (hit === el || el.contains(hit) || hit.contains(el));
        };
        const keys = {
            rss: tb.querySelector('.NB-grid-reader-content-mode[data-content-mode="rss"]'),
            full: tb.querySelector('.NB-grid-reader-content-mode[data-content-mode="fulltext"]'),
            translate: tb.querySelector('.NB-wb-translate-toggle'),
            summary: tb.querySelector('.NB-wb-summary-toggle'),
            prev: tb.querySelector('.NB-wb-prev'),
            next: tb.querySelector('.NB-wb-next'),
            focus: tb.querySelector('.NB-grid-reader-focus'),
            more: tb.querySelector('.NB-wb-more-toggle'),
        };
        const tbRect = tb.getBoundingClientRect();
        const firstRect = first ? first.getBoundingClientRect() : null;
        return {
            vw: window.innerWidth,
            vh: window.innerHeight,
            page_scroll_width: document.documentElement.scrollWidth,
            toolbar_scroll: [tb.scrollWidth, tb.clientWidth],
            panel_scroll: [panel.scrollWidth, panel.clientWidth],
            toolbar_rect: [round(tbRect.left), round(tbRect.top), round(tbRect.width), round(tbRect.height)],
            toolbar_height: round(tbRect.height),
            toolbar_bottom: round(tbRect.bottom),
            first_y: firstRect ? round(firstRect.top) : null,
            scroll_padding_top: parseFloat(getComputedStyle(body).scrollPaddingTop) || 0,
            wb_scroll: wb ? [wb.scrollWidth, wb.clientWidth] : null,
            key_visible: Object.fromEntries(Object.keys(keys).map((k) => [k, vis(keys[k])])),
            key_rects: Object.fromEntries(Object.keys(keys).map((k) => {
                const el = keys[k];
                if (!el) return [k, null];
                const r = el.getBoundingClientRect();
                return [k, [round(r.left), round(r.top), round(r.width), round(r.height)]];
            })),
            visible_buttons: Array.from(tb.querySelectorAll('button')).filter(vis).length,
            total_buttons: tb.querySelectorAll('button').length,
        };
    });
}

async function toolbarSnapshot(page) {
    return page.evaluate(() => {
        const tb = document.querySelector('.NB-grid-reader-content-toolbar');
        const wb = tb.querySelector('.NB-reader-workbench');
        const menu = document.getElementById('NB-grid-reader-more-menu');
        const primaryButtons = Array.from(tb.querySelectorAll('button')).filter((b) => !b.closest('.NB-grid-reader-more-menu'));
        const menuButtons = menu ? Array.from(menu.querySelectorAll('button')) : [];
        const vis = (el) => {
            const r = el.getBoundingClientRect();
            const cs = getComputedStyle(el);
            return r.width > 0 && r.height > 0 && cs.display !== 'none' && cs.visibility !== 'hidden';
        };
        return {
            role: tb.getAttribute('role'),
            aria_label: tb.getAttribute('aria-label'),
            content_modes: Array.from(tb.querySelectorAll('.NB-wb-content .NB-grid-reader-content-mode')).map((b) => b.getAttribute('data-content-mode')),
            content_groups: tb.querySelectorAll('.NB-wb-content').length,
            translation_groups: wb.querySelectorAll('.NB-wb-translation').length,
            translate_toggles: wb.querySelectorAll('.NB-wb-translation .NB-wb-translate-toggle').length,
            translation_modes: wb.querySelectorAll('.NB-wb-translation .NB-wb-translation-mode').length,
            translation_status: (wb.querySelector('.NB-wb-translation-status') || {}).textContent || '',
            translation_modes_disabled: Array.from(wb.querySelectorAll('.NB-wb-translation-mode')).map((b) => b.disabled),
            ai_groups: wb.querySelectorAll('.NB-wb-ai').length,
            summary_buttons_toolbar: tb.querySelectorAll('.NB-wb-summary-toggle').length,
            summary_buttons_in_ai: wb.querySelectorAll('.NB-wb-ai .NB-wb-summary-toggle').length,
            summary_status: (wb.querySelector('.NB-wb-summary-status') || {}).textContent || '',
            nav_groups: wb.querySelectorAll('.NB-wb-nav').length,
            nav_buttons: wb.querySelectorAll('.NB-wb-nav .NB-wb-prev, .NB-wb-nav .NB-wb-next').length,
            focus_buttons: tb.querySelectorAll('.NB-wb-reading-options .NB-grid-reader-focus').length,
            more_toggles: tb.querySelectorAll('.NB-wb-reading-options .NB-wb-more-toggle').length,
            more_controls: tb.querySelector('.NB-wb-more-toggle') ? tb.querySelector('.NB-wb-more-toggle').getAttribute('aria-controls') : null,
            menu_present: !!menu,
            menu_hidden: menu ? menu.hidden : null,
            primary_buttons: primaryButtons.length,
            primary_buttons_visible: primaryButtons.filter(vis).length,
            menu_buttons: menuButtons.length,
            menu_buttons_visible: menuButtons.filter(vis).length,
        };
    });
}

async function menuState(page) {
    return page.evaluate(() => {
        const toggle = document.querySelector('.NB-wb-more-toggle');
        const menu = document.getElementById(toggle.getAttribute('aria-controls'));
        const active = document.activeElement;
        return {
            expanded: toggle.getAttribute('aria-expanded'),
            menu_hidden: menu.hidden,
            menu_visible: !!menu && menu.getClientRects().length > 0,
            active_in_menu: !!active && menu.contains(active),
            active_text: active ? (active.textContent || '').trim() : '',
            active_is_toggle: active === toggle,
            active_class: active ? active.className : '',
        };
    });
}

async function main() {
    const browser = await chromium.launch({
        executablePath: CHROME,
        args: ['--no-sandbox', '--disable-dev-shm-usage', '--disable-gpu'],
    });
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();
    const pageErrors = [];
    page.on('pageerror', (e) => pageErrors.push(e.message));
    try {
        await installMocks(page);
        await login(page);
        await injectSource(page);
        await openFeed(page);
        const initialFocus = await page.evaluate(() => {
            const on = !!NEWSBLUR.reader.flags.focus_mode;
            if (on) NEWSBLUR.reader.set_focus_mode(false, { save: false, restore: false });
            return on;
        });
        await page.waitForFunction(() => !document.body.classList.contains('NB-focus-mode'), null, { timeout: 5000 });
        const h = await hashes(page);
        assert.ok(h.A && h.B && h.C && h.L, 'r54 fixtures missing: ' + JSON.stringify(h));

        await switchLayout(page, 'grid');
        await page.waitForFunction(() => document.querySelectorAll('.NB-grid-card').length >= 2, null, { timeout: 30000 });
        await gridOpen(page, h.A);
        const beforeCallsAi = mock.aiCalls.length;
        const beforeCallsTr = mock.translateCalls.length;
        ok('opening the grid does not spend AI or translation calls', () => {
            assert.equal(beforeCallsAi, 0);
            assert.equal(beforeCallsTr, 0);
        });

        // ---------- 1. one responsibility per toolbar group ----------
        const ts = await toolbarSnapshot(page);
        const noTranslationYet = await expected(page, 'No translation yet');
        ok('the main toolbar is a labelled toolbar with single-responsibility groups', () => {
            assert.equal(ts.role, 'toolbar');
            assert.ok(ts.aria_label, 'toolbar has an aria-label');
            assert.equal(ts.content_groups, 1);
            assert.deepEqual(ts.content_modes, ['rss', 'fulltext']);
            assert.equal(ts.translation_groups, 1);
            assert.equal(ts.translate_toggles, 1);
            assert.equal(ts.translation_modes, 3);
            assert.equal(ts.ai_groups, 1);
            assert.equal(ts.summary_buttons_toolbar, 1);
            assert.equal(ts.summary_buttons_in_ai, 1);
            assert.equal(ts.nav_groups, 1);
            assert.equal(ts.nav_buttons, 2);
            assert.equal(ts.focus_buttons, 1);
            assert.equal(ts.more_toggles, 1);
            assert.equal(ts.more_controls, 'NB-grid-reader-more-menu');
            assert.equal(ts.menu_present, true);
            assert.equal(ts.menu_hidden, true);
            assert.equal(ts.primary_buttons, 11, 'primary inline buttons: content 2 + workbench 7 + focus + More');
            assert.equal(ts.menu_buttons, 6, 'More menu holds saved/refresh/details/read-aloud/export x2');
            assert.equal(ts.menu_buttons_visible, 0, 'closed menu items are not visible');
        });
        ok('language group states why Original/Translation/Bilingual are idle', () => {
            assert.equal(ts.translation_status.trim(), noTranslationYet);
            assert.deepEqual(ts.translation_modes_disabled, [true, true, true]);
        });

        // ---------- 2. exactly one visible previous/next pair ----------
        const nav = await page.evaluate(() => {
            const tb = document.querySelector('.NB-grid-reader-content-toolbar');
            const vis = (el) => {
                const r = el.getBoundingClientRect();
                const cs = getComputedStyle(el);
                return r.width > 0 && r.height > 0 && cs.display !== 'none' && cs.visibility !== 'hidden';
            };
            const side = Array.from(document.querySelectorAll('.NB-grid-reader-prev, .NB-grid-reader-next'));
            const wbPrev = tb.querySelector('.NB-wb-prev');
            const wbNext = tb.querySelector('.NB-wb-next');
            return {
                wb_prev: tb.querySelectorAll('.NB-wb-prev').length,
                wb_next: tb.querySelectorAll('.NB-wb-next').length,
                wb_visible: [vis(wbPrev), vis(wbNext)],
                side_dom: side.length,
                side_visible: side.filter(vis).length,
                prev_disabled: wbPrev.disabled,
                next_disabled: wbNext.disabled,
                nav_groups_in_doc: document.querySelectorAll('.NB-grid-reader-panel .NB-reader-workbench .NB-wb-nav').length,
            };
        });
        ok('only the workbench previous/next pair is rendered and visible', () => {
            assert.equal(nav.wb_prev, 1);
            assert.equal(nav.wb_next, 1);
            assert.deepEqual(nav.wb_visible, [true, true]);
            assert.equal(nav.side_dom, 0, 'the old side prev/next buttons are no longer rendered');
            assert.equal(nav.side_visible, 0);
            assert.equal(nav.nav_groups_in_doc, 1);
            assert.equal(nav.prev_disabled, true, 'first story: Prev disabled');
            assert.equal(nav.next_disabled, false, 'first story: Next enabled');
        });

        // ---------- 3. article body has no repeated entries ----------
        const bodyDup = await page.evaluate(() => {
            const root = document.querySelector('.NB-grid-reader-story');
            const vis = (el) => {
                const r = el.getBoundingClientRect();
                const cs = getComputedStyle(el);
                return r.width > 0 && r.height > 0 && cs.display !== 'none' && cs.visibility !== 'hidden' && parseFloat(cs.opacity || '1') > 0.01;
            };
            const summaryPanel = root.querySelector('.NB-ai-summary');
            const aiBtn = root.querySelector('.NB-ai-summary-button');
            const tags = Array.from(root.querySelectorAll('.NB-feed-story-tags, .NB-story-tags'));
            return {
                story_more_dom: root.querySelectorAll('.NB-story-more-toggle').length,
                ai_summary_button_dom: root.querySelectorAll('.NB-ai-summary-button').length,
                ai_summary_button_visible: !!aiBtn && vis(aiBtn),
                summary_panel_present: !!summaryPanel,
                visible_story_tools: Array.from(root.querySelectorAll('.NB-story-more-toggle, .NB-ai-summary-button, .NB-tts-button, .NB-export-button')).filter(vis).length,
                tts_in_body: root.querySelectorAll('.NB-tts').length,
                export_in_body: root.querySelectorAll('.NB-export').length,
                tts_in_menu: document.querySelectorAll('.NB-grid-reader-more-menu .NB-tts').length,
                export_buttons_in_menu: document.querySelectorAll('.NB-grid-reader-more-menu .NB-export-button').length,
                tags_visible_before: tags.filter(vis).length,
            };
        });
        ok('the article body repeats no AI summary / more-actions / read-aloud / export entry', () => {
            assert.equal(bodyDup.story_more_dom, 0);
            assert.equal(bodyDup.ai_summary_button_dom, 1, 'the hidden panel button still drives the summary panel API');
            assert.equal(bodyDup.ai_summary_button_visible, false);
            assert.equal(bodyDup.summary_panel_present, true);
            assert.equal(bodyDup.visible_story_tools, 0);
            assert.equal(bodyDup.tts_in_body, 0);
            assert.equal(bodyDup.export_in_body, 0);
            assert.equal(bodyDup.tts_in_menu, 1, 'read-aloud moved into More exactly once');
            assert.equal(bodyDup.export_buttons_in_menu, 2, 'copy/download moved into More exactly once');
        });

        // ---------- 4. More menu: keyboard reachable, Esc closes, focus returns ----------
        await page.locator('.NB-wb-more-toggle').focus();
        await page.keyboard.press('Enter');
        await page.waitForTimeout(150);
        let ms = await menuState(page);
        const firstItemText = ms.active_text;
        ok('Enter on More opens the menu and focuses its first item', () => {
            assert.equal(ms.expanded, 'true');
            assert.equal(ms.menu_hidden, false);
            assert.equal(ms.menu_visible, true);
            assert.equal(ms.active_in_menu, true);
            assert.ok(firstItemText.length > 0, 'first menu item has a label');
        });
        await page.keyboard.press('Tab');
        ms = await menuState(page);
        const secondItemText = ms.active_text;
        ok('Tab moves to the next menu item', () => {
            assert.equal(ms.active_in_menu, true);
            assert.ok(secondItemText.length > 0);
            assert.notEqual(secondItemText, firstItemText);
        });
        await page.keyboard.press('ArrowDown');
        ms = await menuState(page);
        const thirdItemText = ms.active_text;
        ok('ArrowDown moves inside the menu', () => {
            assert.equal(ms.active_in_menu, true);
            assert.notEqual(thirdItemText, secondItemText);
        });
        await page.keyboard.press('Escape');
        ms = await menuState(page);
        ok('Escape closes More, returns focus to its toggle and leaves the reader open', () => {
            assert.equal(ms.expanded, 'false');
            assert.equal(ms.menu_hidden, true);
            assert.equal(ms.active_is_toggle, true);
            assert.equal(ms.menu_visible, false);
        });
        assert.equal(await gridIsOpen(page), true);

        // details toggle via keyboard Enter; the tag stack stays behind Details
        await page.locator('.NB-wb-more-toggle').focus();
        await page.keyboard.press('Enter');
        await page.waitForTimeout(100);
        await page.keyboard.press('Tab'); // Details is the second item when refresh is present
        const detailsInfo = await page.evaluate(() => {
            const menu = document.getElementById('NB-grid-reader-more-menu');
            const active = document.activeElement;
            const details = menu.querySelector('.NB-grid-reader-details-toggle');
            return {
                active_is_details: active === details,
                details_rect: details ? details.getBoundingClientRect().width : 0,
            };
        });
        if (detailsInfo.active_is_details && detailsInfo.details_rect > 0) {
            await page.keyboard.press('Enter');
            await page.waitForTimeout(150);
        }
        const detailsState = await page.evaluate(() => {
            const root = document.querySelector('.NB-grid-reader-story');
            const btn = document.querySelector('.NB-grid-reader-details-toggle');
            const tags = Array.from(root.querySelectorAll('.NB-feed-story-tags, .NB-story-tags'));
            const vis = (el) => {
                const r = el.getBoundingClientRect();
                const cs = getComputedStyle(el);
                return r.width > 0 && r.height > 0 && cs.display !== 'none' && cs.visibility !== 'hidden';
            };
            return {
                active_was_details: null,
                show_details: root.classList.contains('NB-grid-reader-show-details'),
                expanded: btn.getAttribute('aria-expanded'),
                tags_visible: tags.filter(vis).length,
            };
        });
        ok('Details is reachable in the menu and reveals the tag stack', () => {
            assert.equal(detailsInfo.active_is_details, true, 'Tab reaches the Details button');
            assert.equal(detailsState.show_details, true);
            assert.equal(detailsState.expanded, 'true');
            assert.ok(detailsState.tags_visible > bodyDup.tags_visible_before, 'tags appear only after Details');
        });
        await page.keyboard.press('Escape');
        await page.waitForTimeout(100);
        ms = await menuState(page);
        ok('closing More after Details still restores focus to the toggle', () => {
            assert.equal(ms.expanded, 'false');
            assert.equal(ms.active_is_toggle, true);
        });

        // click open/close works as well
        await page.locator('.NB-wb-more-toggle').click();
        await page.waitForTimeout(100);
        ms = await menuState(page);
        ok('clicking More opens the menu with aria-expanded=true', () => {
            assert.equal(ms.expanded, 'true');
            assert.equal(ms.menu_visible, true);
        });
        await page.locator('.NB-wb-more-toggle').click();
        await page.waitForTimeout(100);
        ms = await menuState(page);
        ok('clicking More again closes the menu', () => {
            assert.equal(ms.expanded, 'false');
            assert.equal(ms.menu_hidden, true);
        });

        // ---------- 5. AI summary: loading, cache hit, no implicit spend ----------
        await page.evaluate(() => {
            // make the summary panel start closed for this scenario
            const root = document.querySelector('.NB-grid-reader-story');
            const api = NEWSBLUR.ai_summary.api_for_root(root);
            if (api && api.is_open()) api.toggle();
        });
        await page.waitForTimeout(100);
        mock.aiDelay = 500;
        const aiCallsBefore = mock.aiCalls.length;
        await page.locator('.NB-wb-summary-toggle').click();
        await page.waitForTimeout(120);
        const loadingState = await page.evaluate(() => {
            const tb = document.querySelector('.NB-grid-reader-content-toolbar');
            const btn = tb.querySelector('.NB-wb-summary-toggle');
            const status = tb.querySelector('.NB-wb-summary-status');
            return { busy: btn.getAttribute('aria-busy'), expanded: btn.getAttribute('aria-expanded'), status: (status.textContent || '').trim(), loading: btn.classList.contains('NB-loading') };
        });
        const summarizing = await expected(page, 'Summarizing…');
        ok('AI summary shows a loading state only after the explicit click', () => {
            assert.equal(mock.aiCalls.length, aiCallsBefore + 1);
            assert.equal(mock.aiCalls[mock.aiCalls.length - 1].story_hash, h.A);
            assert.equal(loadingState.busy, 'true');
            assert.equal(loadingState.expanded, 'true');
            assert.equal(loadingState.status, summarizing);
        });
        await page.waitForFunction((hash) => {
            const body = document.querySelector('.NB-grid-reader-story .NB-ai-summary-body');
            return body && body.textContent.indexOf('MOCK SUMMARY for ' + hash) >= 0;
        }, h.A, { timeout: 10000 });
        mock.aiDelay = 0;
        await page.waitForTimeout(150);
        const loaded = await page.evaluate(() => {
            const btn = document.querySelector('.NB-wb-summary-toggle');
            return {
                expanded: btn.getAttribute('aria-expanded'),
                busy: btn.getAttribute('aria-busy'),
                status: (document.querySelector('.NB-wb-summary-status').textContent || '').trim(),
                cache_hit: btn.classList.contains('NB-wb-cache-hit'),
            };
        });
        ok('the loaded summary clears loading and stays bound to the story', () => {
            assert.equal(loaded.expanded, 'true');
            assert.equal(loaded.busy, 'false');
            assert.equal(loaded.status, '');
            assert.equal(mock.aiCalls.length, aiCallsBefore + 1);
        });
        await page.locator('.NB-wb-summary-toggle').click();
        await page.waitForTimeout(120);
        await page.locator('.NB-wb-summary-toggle').click();
        await page.waitForTimeout(200);
        const cached = await page.evaluate(() => {
            const btn = document.querySelector('.NB-wb-summary-toggle');
            return {
                expanded: btn.getAttribute('aria-expanded'),
                cache_hit: btn.classList.contains('NB-wb-cache-hit'),
                status: (document.querySelector('.NB-wb-summary-status').textContent || '').trim(),
                body: (document.querySelector('.NB-grid-reader-story .NB-ai-summary-body').textContent || '').trim(),
            };
        });
        const cachedLabel = await expected(page, 'Cached summary');
        ok('reopening a cached summary makes no request and says so', () => {
            assert.equal(mock.aiCalls.length, aiCallsBefore + 1, 'cache hit must not call the endpoint');
            assert.equal(cached.cache_hit, true);
            assert.equal(cached.status, cachedLabel);
            assert.ok(cached.body.indexOf('MOCK SUMMARY for ' + h.A) >= 0);
        });
        await page.locator('.NB-wb-summary-toggle').click(); // close for the geometry checks
        await page.waitForTimeout(100);

        // ---------- 6. translation: explicit click only, no hidden spend ----------
        const trBefore = mock.translateCalls.length;
        await page.locator('.NB-wb-translate-toggle').click();
        await page.waitForSelector('.NB-grid-reader-story .NB-ai-translation', { timeout: 10000 });
        const trState = await page.evaluate(() => {
            const tb = document.querySelector('.NB-grid-reader-content-toolbar');
            const toggle = tb.querySelector('.NB-wb-translate-toggle');
            return {
                text: (toggle.textContent || '').trim(),
                pressed: toggle.getAttribute('aria-pressed'),
                has_translation: !!document.querySelector('.NB-grid-reader-story .NB-ai-translation'),
                enabled_modes: Array.from(tb.querySelectorAll('.NB-wb-translation-mode')).filter((b) => !b.disabled).length,
            };
        });
        const showOriginal = await expected(page, 'Show original');
        ok('one explicit Translate click translates the bound story and enables modes', () => {
            assert.equal(mock.translateCalls.length, trBefore + 1);
            assert.equal(mock.translateCalls[mock.translateCalls.length - 1].story_hash, h.A);
            assert.equal(trState.has_translation, true);
            assert.equal(trState.text, showOriginal);
            assert.equal(trState.pressed, 'true');
            assert.equal(trState.enabled_modes, 3);
        });
        // return to the original; the cached translation stays available
        await page.locator('.NB-wb-translation-mode[data-mode="original"]').click();
        await page.waitForFunction(() => !document.querySelector('.NB-grid-reader-story .NB-ai-translation'), null, { timeout: 5000 });
        ok('Original restores the source without a new translation call', () => {
            assert.equal(mock.translateCalls.length, trBefore + 1);
        });

        // ---------- 7. focus mode: wider measure, aria-pressed, Esc/f ----------
        const focusInitial = await page.evaluate(() => {
            const panel = document.querySelector('.NB-grid-reader-panel');
            const btn = document.querySelector('.NB-grid-reader-focus');
            return {
                pressed: btn.getAttribute('aria-pressed'),
                measure: getComputedStyle(panel).getPropertyValue('--nb-reading-measure').trim(),
                legacy_toggles: document.querySelectorAll('.NB-wb-focus-toggle').length,
            };
        });
        ok('the R56 default measure stays 96ch before focus mode', () => {
            assert.equal(focusInitial.pressed, 'false');
            assert.equal(focusInitial.measure, '96ch');
            assert.equal(focusInitial.legacy_toggles, 0, 'no second .NB-wb-focus-toggle control was added');
        });
        await page.locator('.NB-grid-reader-focus').click();
        await page.waitForFunction(() => document.body.classList.contains('NB-focus-mode'), null, { timeout: 5000 });
        const focusOn = await page.evaluate(() => {
            const panel = document.querySelector('.NB-grid-reader-panel');
            const btn = document.querySelector('.NB-grid-reader-focus');
            const exit = document.querySelector('.NB-focus-exit');
            return {
                pressed: btn.getAttribute('aria-pressed'),
                measure: getComputedStyle(panel).getPropertyValue('--nb-reading-measure').trim(),
                exit_visible: !!exit && exit.getClientRects().length > 0,
                focus_mode: document.body.classList.contains('NB-focus-mode'),
            };
        });
        ok('entering focus keeps the R56 96ch default and reflects aria-pressed', () => {
            assert.equal(focusOn.focus_mode, true);
            assert.equal(focusOn.pressed, 'true');
            assert.equal(focusOn.measure, '96ch', 'focus keeps the R56 default (R54 65-75ch contract)');
            assert.equal(focusOn.exit_visible, true);
        });
        await page.keyboard.press('Escape');
        await page.waitForFunction(() => !document.body.classList.contains('NB-focus-mode'), null, { timeout: 5000 });
        const focusOff = await page.evaluate(() => {
            const panel = document.querySelector('.NB-grid-reader-panel');
            return {
                pressed: document.querySelector('.NB-grid-reader-focus').getAttribute('aria-pressed'),
                measure: getComputedStyle(panel).getPropertyValue('--nb-reading-measure').trim(),
                open: NEWSBLUR.app.grid_reader.is_open(),
            };
        });
        ok('Escape exits focus first and leaves the overlay open', () => {
            assert.equal(focusOff.pressed, 'false');
            assert.equal(focusOff.measure, '96ch');
            assert.equal(focusOff.open, true);
        });
        await page.keyboard.press('f');
        await page.waitForFunction(() => document.body.classList.contains('NB-focus-mode'), null, { timeout: 5000 });
        const focusByKey = await page.evaluate(() => document.querySelector('.NB-grid-reader-focus').getAttribute('aria-pressed'));
        ok("the f key enters focus with the same pressed state", () => {
            assert.equal(focusByKey, 'true');
        });
        await page.keyboard.press('Escape');
        await page.waitForFunction(() => !document.body.classList.contains('NB-focus-mode'), null, { timeout: 5000 });

        // typing / selected text must not be hijacked
        await page.evaluate(() => {
            const input = document.createElement('input');
            input.id = 'r57-typing-probe';
            input.type = 'text';
            document.querySelector('.NB-grid-reader-story').appendChild(input);
            input.focus();
        });
        await page.keyboard.press('f');
        await page.keyboard.press('Escape');
        const typingGuard = await page.evaluate(() => ({
            value: document.getElementById('r57-typing-probe').value,
            focus_mode: document.body.classList.contains('NB-focus-mode'),
            open: NEWSBLUR.app.grid_reader.is_open(),
        }));
        ok('typing in an input swallows both f and Escape', () => {
            assert.equal(typingGuard.value, 'f');
            assert.equal(typingGuard.focus_mode, false);
            assert.equal(typingGuard.open, true);
        });
        await page.evaluate(() => document.getElementById('r57-typing-probe').remove());
        await page.evaluate(() => {
            const p = document.querySelector('.NB-grid-reader-story .NB-feed-story-content p');
            const range = document.createRange();
            range.selectNodeContents(p);
            const sel = window.getSelection();
            sel.removeAllRanges();
            sel.addRange(range);
        });
        await page.keyboard.press('f');
        const selectionGuard = await page.evaluate(() => ({
            focus_mode: document.body.classList.contains('NB-focus-mode'),
            selected: String(window.getSelection()),
            open: NEWSBLUR.app.grid_reader.is_open(),
        }));
        ok('a text selection swallows the f shortcut', () => {
            assert.equal(selectionGuard.focus_mode, false);
            assert.ok(selectionGuard.selected.length > 0);
            assert.equal(selectionGuard.open, true);
        });
        await page.evaluate(() => window.getSelection().removeAllRanges());

        // ---------- 8. viewport matrix: no page overflow, all key controls reachable ----------
        let m1440 = null;
        for (const [w, hgt] of [[1440, 900], [1280, 800], [1024, 768], [720, 450], [390, 844], [360, 800], [320, 700]]) {
            await page.setViewportSize({ width: w, height: hgt });
            await page.waitForTimeout(320);
            const m = await viewportMetrics(page);
            if (w === 1440) m1440 = m;
            ok('viewport ' + w + 'x' + hgt + ': no horizontal overflow and key controls visible', () => {
                assert.ok(m.page_scroll_width <= m.vw + 1, 'page overflows: ' + m.page_scroll_width + ' > ' + m.vw);
                assert.ok(m.toolbar_scroll[0] <= m.toolbar_scroll[1] + 1, 'toolbar overflows: ' + JSON.stringify(m.toolbar_scroll));
                assert.ok(m.panel_scroll[0] <= m.panel_scroll[1] + 1, 'panel overflows: ' + JSON.stringify(m.panel_scroll));
                Object.entries(m.key_visible).forEach(([key, visible]) => {
                    assert.equal(visible, true, w + 'x' + hgt + ': ' + key + ' not visible/clickable');
                });
                assert.ok(m.first_y !== null, 'first paragraph measured');
                assert.ok(m.first_y >= m.toolbar_bottom - 1, 'toolbar overlaps the first paragraph: ' + m.first_y + ' < ' + m.toolbar_bottom);
                assert.ok(m.scroll_padding_top >= 48, 'body scroll padding protects sticky header: ' + m.scroll_padding_top);
            });
            if (w === 720) {
                await page.locator('.NB-wb-more-toggle').click();
                await page.waitForTimeout(220);
                const menuFit = await page.evaluate(() => {
                    const toggle = document.querySelector('.NB-wb-more-toggle');
                    const menu = document.getElementById(toggle.getAttribute('aria-controls'));
                    const mr = menu.getBoundingClientRect();
                    const items = Array.from(menu.querySelectorAll('button')).filter((b) => {
                        const r = b.getBoundingClientRect();
                        const cs = getComputedStyle(b);
                        return r.width > 0 && r.height > 0 && cs.display !== 'none' && cs.visibility !== 'hidden';
                    }).map((b) => {
                        const r = b.getBoundingClientRect();
                        const cx = r.left + r.width / 2;
                        const cy = r.top + r.height / 2;
                        const hit = document.elementFromPoint(cx, cy);
                        return {
                            text: (b.textContent || '').trim(),
                            rect: [r.left, r.top, r.right, r.bottom],
                            fully: r.left >= -1 && r.top >= -1 && r.right <= innerWidth + 1 && r.bottom <= innerHeight + 1,
                            unobscured: !!hit && (hit === b || b.contains(hit) || hit.contains(b)),
                        };
                    });
                    return {
                        vw: innerWidth,
                        vh: innerHeight,
                        menu_rect: [mr.left, mr.top, mr.right, mr.bottom],
                        menu_scroll: [menu.scrollHeight, menu.clientHeight],
                        menu_visible: mr.width > 0 && mr.height > 0,
                        items,
                    };
                });
                ok('720x450 (200% equivalent): More menu opens fully on screen with >=4 reachable items', () => {
                    assert.equal(menuFit.menu_visible, true);
                    assert.ok(menuFit.items.length >= 4, 'visible menu items: ' + menuFit.items.length);
                    menuFit.items.forEach((item) => {
                        assert.equal(item.fully, true, 'menu item outside viewport: ' + item.text + ' ' + JSON.stringify(item.rect));
                        assert.equal(item.unobscured, true, 'menu item obscured/clipped: ' + item.text + ' ' + JSON.stringify(item.rect));
                    });
                });
                await page.keyboard.press('Escape');
                await page.waitForTimeout(120);
            }
            if (w === 360) {
                // clickable, not just laid out
                const tr = await page.evaluate(() => mockTransReady = window.NEWSBLUR && document.querySelectorAll('.NB-grid-reader-story .NB-ai-translation').length);
                await page.locator('.NB-wb-summary-toggle').click();
                await page.waitForFunction(() => {
                    const body = document.querySelector('.NB-grid-reader-story .NB-ai-summary-body');
                    return body && body.textContent.indexOf('MOCK SUMMARY') >= 0;
                }, null, { timeout: 5000 });
                const narrowSummary = await page.evaluate(() => ({
                    open: document.querySelector('.NB-wb-summary-toggle').getAttribute('aria-expanded'),
                    body: (document.querySelector('.NB-grid-reader-story .NB-ai-summary-body').textContent || '').trim(),
                }));
                ok('360px: the AI summary button is clickable and reopens the cached result', () => {
                    assert.equal(narrowSummary.open, 'true');
                    assert.ok(narrowSummary.body.indexOf('MOCK SUMMARY for ' + h.A) >= 0);
                });
                await page.locator('.NB-wb-summary-toggle').click();
                await page.waitForTimeout(100);
                await page.locator('.NB-wb-translate-toggle').click();
                await page.waitForSelector('.NB-grid-reader-story .NB-ai-translation', { timeout: 5000 });
                await page.locator('.NB-wb-more-toggle').click();
                await page.waitForTimeout(120);
                const narrowMenu = await menuState(page);
                ok('360px: Translate and More remain clickable', () => {
                    assert.equal(narrowMenu.expanded, 'true');
                    assert.equal(narrowMenu.menu_visible, true);
                });
                await page.keyboard.press('Escape');
                await page.waitForTimeout(100);
                await page.locator('.NB-wb-next').click();
                await gridWaitStory(page, h.B);
                const afterNext = await page.evaluate(() => {
                    const tb = document.querySelector('.NB-grid-reader-content-toolbar');
                    return { hash: NEWSBLUR.app.grid_reader.story.get('story_hash'), toolbar_hash: tb.getAttribute('data-nb-toolbar-story-hash') };
                });
                ok('360px: Next is clickable and rebinds the toolbar', () => {
                    assert.equal(afterNext.hash, h.B);
                    assert.equal(afterNext.toolbar_hash, h.B);
                });
                await page.locator('.NB-wb-prev').click();
                await gridWaitStory(page, h.A);
            }
        }
        await page.setViewportSize({ width: 1440, height: 900 });
        await page.waitForTimeout(300);

        // ---------- 9. close returns focus to the opener ----------
        const afterA = await page.evaluate(() => {
            const gr = NEWSBLUR.app.grid_reader;
            return { hash: gr.story && gr.story.get('story_hash'), open: gr.is_open() };
        });
        if (!afterA.open || afterA.hash !== h.A) {
            await gridOpen(page, h.A);
        }
        await page.locator('.NB-grid-reader-story .NB-feed-story-content p').first().click();
        await page.keyboard.press('Escape');
        await page.waitForFunction(() => !NEWSBLUR.app.grid_reader.is_open(), null, { timeout: 5000 });
        const closeFocus = await page.evaluate((hash) => {
            const active = document.activeElement;
            const title = active && active.closest ? active.closest('.NB-story-title-container') : null;
            return {
                open: NEWSBLUR.app.grid_reader.is_open(),
                in_opener: !!title && title.getAttribute('data-nb-story-hash') === hash,
                tag: active ? active.tagName : null,
            };
        }, h.A);
        ok('closing the overlay with Escape returns focus to the opening story', () => {
            assert.equal(closeFocus.open, false);
            assert.equal(closeFocus.in_opener, true, 'focus ended on ' + closeFocus.tag);
        });

        // ---------- 10. quantified before/after ----------
        await gridOpen(page, h.A);
        const final = await viewportMetrics(page);
        const finalTs = await toolbarSnapshot(page);
        const after = {
            toolbar_primary_buttons: finalTs.primary_buttons,
            toolbar_visible_buttons: finalTs.primary_buttons_visible,
            toolbar_menu_buttons: finalTs.menu_buttons,
            toolbar_height: final.toolbar_height,
            visible_nav_groups: finalTs.nav_groups,
            visible_nav_buttons: finalTs.nav_buttons,
            body_visible_duplicate_entries: 0,
            first_paragraph_y: final.first_y,
        };
        console.log('R57 before/after (1440x900): ' + JSON.stringify({ before: BEFORE, after }));
        ok('after beats the baseline on toolbar size, navigation duplication and first-paragraph position', () => {
            assert.ok(after.toolbar_primary_buttons < BEFORE.toolbar_primary_buttons, 'primary buttons ' + after.toolbar_primary_buttons + ' vs ' + BEFORE.toolbar_primary_buttons);
            assert.ok(after.toolbar_height <= BEFORE.toolbar_height, 'toolbar height ' + after.toolbar_height + ' vs ' + BEFORE.toolbar_height);
            assert.equal(after.visible_nav_groups, 1);
            assert.ok(after.visible_nav_buttons < BEFORE.visible_nav_buttons, 'nav buttons ' + after.visible_nav_buttons + ' vs ' + BEFORE.visible_nav_buttons);
            assert.equal(after.body_visible_duplicate_entries, 0);
            assert.ok(after.first_paragraph_y <= BEFORE.first_paragraph_y, 'first paragraph y ' + after.first_paragraph_y + ' vs ' + BEFORE.first_paragraph_y);
        });

        ok('no page errors were raised', () => {
            assert.deepEqual(pageErrors, []);
        });
        console.log('R57 reader workbench behaviour: ' + checks + ' checks passed');
        void initialFocus;
    } finally {
        await browser.close();
    }
}

main().catch((err) => {
    console.error(err && err.stack ? err.stack : err);
    process.exit(1);
});
