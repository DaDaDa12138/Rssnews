// R55-A: continuous reading workbench behaviour.
//
// Covers the three layouts (grid / split / focus): the toolbar workbench in the
// grid overlay and in the story content toolbar, explicit story identity on
// every control, translation original/translated/bilingual, AI summary only on
// an explicit click, prev/next with real boundaries, focus entry/exit, the
// scroll-drift fix (grid A -> split keeps A until a real wheel gesture) and
// stale callbacks that must not touch the current story.
//
// Run against the local rssnews stack:
//   NODE_PATH=/opt/dsh-projects/rssnews/.tools/node_modules \
//     node tests/browser/r55_workbench_behavior.mjs
//
// Source injection mirrors r54_reader_behavior.mjs: the script injects the
// files under review after login and rebuilds the three app views, so the test
// does not depend on a compiled bundle. AI/translation endpoints are mocked
// with page.route (CI runs with AI_ENABLED/TRANSLATE_ENABLED off).
import { createRequire } from 'node:module';
import assert from 'node:assert/strict';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const BASE_URL = (process.env.R55_BASE_URL || process.env.R54_BASE_URL || 'http://127.0.0.1:8091').replace(/\/$/, '');
const USERNAME = process.env.R55_USERNAME || process.env.R54_USERNAME || 'r54reader';
const PASSWORD = process.env.R55_PASSWORD || process.env.R54_PASSWORD || 'r54-reader-password';
const FEED_ID = Number(process.env.R55_FEED_ID || process.env.R54_FEED_ID || 0) || null;
const CHROME = process.env.CHROME_PATH || '/usr/bin/chromium';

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

// The story list element only exists once a feed is open, so replace the list
// view after open_feed and keep the live element (Backbone remove() would
// detach it).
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
        // Old detail views share their root element with the story; the fresh
        // StoryListView empties .NB-feed-stories (jQuery cleanData) so they must
        // be destroyed and rebuilt instead of being reused without handlers.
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

async function selectedHashes(page) {
    return page.evaluate(() => NEWSBLUR.assets.stories.filter((s) => s.get('selected')).map((s) => s.get('story_hash')));
}

async function gridOpen(page, hash) {
    await page.locator('.NB-story-title-container[data-nb-story-hash="' + hash + '"] .story_title:visible').first().click();
    await page.waitForFunction((h) => {
        const gr = NEWSBLUR.app.grid_reader;
        return gr && gr.is_open() && gr.story && gr.story.get('story_hash') === h && !gr.content_loading;
    }, hash, { timeout: 15000 });
}

async function gridWaitStory(page, hash) {
    await page.waitForFunction((h) => {
        const gr = NEWSBLUR.app.grid_reader;
        return gr && gr.is_open() && gr.story && gr.story.get('story_hash') === h && !gr.content_loading;
    }, hash, { timeout: 15000 });
}

async function waitSplitSelected(page, hash) {
    await page.waitForFunction((h) => {
        const s = NEWSBLUR.assets.stories.filter((x) => x.get('selected'));
        return s.length === 1 && s[0].get('story_hash') === h;
    }, hash, { timeout: 15000 });
}

async function gridState(page) {
    return page.evaluate(() => {
        const gr = NEWSBLUR.app.grid_reader;
        const toolbar = document.querySelector('.NB-grid-reader-content-toolbar');
        const wb = toolbar && toolbar.querySelector('.NB-reader-workbench');
        return {
            open: gr.is_open(),
            story_hash: gr.story && gr.story.get('story_hash'),
            detail_hash: gr.detail_view && gr.detail_view.model.get('story_hash'),
            toolbar_hash: toolbar && toolbar.getAttribute('data-nb-toolbar-story-hash'),
            toolbar_generation: toolbar && toolbar.getAttribute('data-nb-toolbar-generation'),
            view_generation: gr.detail_view && String(gr.detail_view._content_generation),
            toggle_text: wb && wb.querySelector('.NB-wb-translate-toggle').textContent,
            toggle_pressed: wb && wb.querySelector('.NB-wb-translate-toggle').getAttribute('aria-pressed'),
            summary_expanded: wb && wb.querySelector('.NB-wb-summary-toggle').getAttribute('aria-expanded'),
            modes_disabled: wb ? Array.from(wb.querySelectorAll('.NB-wb-translation-mode')).map((b) => b.disabled) : [],
            prev_disabled: wb && wb.querySelector('.NB-wb-prev').disabled,
            next_disabled: wb && wb.querySelector('.NB-wb-next').disabled,
            header_feed_display: gr.detail_view ? getComputedStyle(gr.detail_view.el.querySelector('.NB-feed-story-header-feed')).display : null,
            has_translation: !!document.querySelector('.NB-grid-reader-story .NB-ai-translation'),
            has_original_blocks: document.querySelectorAll('.NB-grid-reader-story .NB-ai-translation-original').length,
            summary_text: (document.querySelector('.NB-grid-reader-story .NB-ai-summary-body') || {}).textContent || '',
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
        // focus_mode is a persisted account preference: normalise it so the
        // toggle tests below start from "off" regardless of an earlier run.
        const initialFocus = await page.evaluate(() => {
            const on = !!NEWSBLUR.reader.flags.focus_mode;
            if (on) NEWSBLUR.reader.set_focus_mode(false, { save: false, restore: false });
            return on;
        });
        await page.waitForFunction(() => !document.body.classList.contains('NB-focus-mode'), null, { timeout: 5000 });
        const h = await hashes(page);
        assert.ok(h.A && h.B && h.C && h.L, 'r54 fixtures missing: ' + JSON.stringify(h));

        // ---------- grid ----------
        await switchLayout(page, 'grid');
        await page.waitForFunction(() => document.querySelectorAll('.NB-grid-card').length >= 2, null, { timeout: 30000 });
        await gridOpen(page, h.A);

        let gs = await gridState(page);
        ok('grid workbench toolbar is bound to the opened story', () => {
            assert.equal(gs.open, true);
            assert.equal(gs.toolbar_hash, h.A);
            assert.equal(gs.toolbar_generation, gs.view_generation);
            assert.equal(gs.toggle_text, 'Translate');
            assert.equal(gs.toggle_pressed, 'false');
            assert.deepEqual(gs.modes_disabled, [true, true, true]);
            assert.equal(gs.summary_expanded, 'false');
            assert.equal(gs.prev_disabled, true, 'first story: prev must be disabled');
            assert.equal(gs.next_disabled, false, 'first story: next must be enabled');
            assert.equal(gs.header_feed_display, 'none', 'grid.css keeps the duplicate feed header hidden');
        });
        const headerActions = await page.evaluate(() => {
            const vis = (el) => !!el && el.getClientRects().length > 0;
            const save = document.querySelector('.NB-grid-reader-save');
            const original = document.querySelector('.NB-grid-reader-original');
            const train = document.querySelector('.NB-grid-reader-train');
            return { save: vis(save), train: vis(train), original: vis(original), original_href: original && original.getAttribute('href') };
        });
        ok('grid keeps save / train / open-original reachable', () => {
            assert.equal(headerActions.save, true);
            assert.equal(headerActions.train, true);
            assert.equal(headerActions.original, true);
            assert.ok(headerActions.original_href, 'original link carries an href');
        });
        ok('no AI request before an explicit click', () => {
            assert.equal(mock.aiCalls.length, 0);
            assert.equal(mock.translateCalls.length, 0);
        });

        // translation: explicit click -> translated -> bilingual -> original -> toggle back
        await page.locator('.NB-grid-reader-content-toolbar .NB-wb-translate-toggle').click();
        await page.waitForSelector('.NB-grid-reader-story .NB-ai-translation', { timeout: 10000 });
        gs = await gridState(page);
        ok('grid Translate calls the job endpoint with the bound story', () => {
            assert.equal(mock.translateCalls.length, 1);
            assert.equal(mock.translateCalls[0].story_hash, h.A);
            assert.equal(gs.toggle_text, 'Show original');
            assert.equal(gs.toggle_pressed, 'true');
            assert.equal(gs.has_translation, true);
        });
        await page.locator('.NB-grid-reader-content-toolbar .NB-wb-translation-mode[data-mode="bilingual"]').click();
        await page.waitForFunction(() => document.querySelectorAll('.NB-grid-reader-story .NB-ai-translation-original').length > 0, null, { timeout: 5000 });
        ok('grid Bilingual shows the original blocks next to the translation', () => {});
        const bilingual_pressed = await page.evaluate(() => document.querySelector('.NB-wb-translation-mode[data-mode="bilingual"]').getAttribute('aria-pressed'));
        ok('grid Bilingual is pressed and translated text is present', () => {
            assert.equal(bilingual_pressed, 'true');
        });
        await page.locator('.NB-grid-reader-content-toolbar .NB-wb-translation-mode[data-mode="original"]').click();
        await page.waitForFunction(() => !document.querySelector('.NB-grid-reader-story .NB-ai-translation'), null, { timeout: 5000 });
        gs = await gridState(page);
        ok('grid Original restores the source and offers the cached translation', () => {
            assert.equal(gs.has_translation, false);
            assert.equal(gs.toggle_text, 'Show translation');
            assert.equal(mock.translateCalls.length, 1, 'no second request for a cached translation');
        });
        await page.locator('.NB-grid-reader-content-toolbar .NB-wb-translate-toggle').click();
        await page.waitForSelector('.NB-grid-reader-story .NB-ai-translation', { timeout: 5000 });
        ok('grid Show translation re-renders without a new request', () => {
            assert.equal(mock.translateCalls.length, 1);
        });

        // summary: explicit click only
        await page.locator('.NB-grid-reader-content-toolbar .NB-wb-summary-toggle').click();
        await page.waitForFunction((h) => {
            const body = document.querySelector('.NB-grid-reader-story .NB-ai-summary-body');
            return body && body.textContent.indexOf('MOCK SUMMARY for ' + h) >= 0;
        }, h.A, { timeout: 10000 });
        gs = await gridState(page);
        ok('grid AI summary runs on an explicit click and shows the summary', () => {
            assert.equal(mock.aiCalls.length, 1);
            assert.equal(mock.aiCalls[0].story_hash, h.A);
            assert.equal(gs.summary_expanded, 'true');
            assert.ok(gs.summary_text.indexOf('MOCK SUMMARY for ' + h.A) >= 0, gs.summary_text);
        });
        await page.locator('.NB-grid-reader-content-toolbar .NB-wb-summary-toggle').click();
        gs = await gridState(page);
        ok('grid AI summary collapses without a second request', () => {
            assert.equal(gs.summary_expanded, 'false');
            assert.equal(mock.aiCalls.length, 1);
        });

        // prev/next and identity-bound state
        await page.locator('.NB-grid-reader-content-toolbar .NB-wb-next').click();
        await gridWaitStory(page, h.B);
        gs = await gridState(page);
        ok('grid Next moves to the next story and re-binds the toolbar', () => {
            assert.equal(gs.toolbar_hash, h.B);
            assert.equal(gs.toggle_text, 'Translate', 'story B has no translation state');
            assert.equal(gs.summary_expanded, 'false');
            assert.equal(gs.prev_disabled, false);
        });
        await page.locator('.NB-grid-reader-content-toolbar .NB-wb-next').click();
        await gridWaitStory(page, h.C);
        await page.locator('.NB-grid-reader-content-toolbar .NB-wb-next').click();
        await gridWaitStory(page, h.L);
        gs = await gridState(page);
        ok('grid Next is disabled at the last story', () => {
            assert.equal(gs.next_disabled, true);
            assert.equal(gs.prev_disabled, false);
        });
        await page.locator('.NB-grid-reader-content-toolbar .NB-wb-prev').click();
        await gridWaitStory(page, h.C);
        await page.locator('.NB-grid-reader-content-toolbar .NB-wb-prev').click();
        await gridWaitStory(page, h.B);
        await page.locator('.NB-grid-reader-content-toolbar .NB-wb-prev').click();
        await gridWaitStory(page, h.A);
        gs = await gridState(page);
        ok('grid Prev walks back to the first story and disables Prev', () => {
            assert.equal(gs.story_hash, h.A);
            assert.equal(gs.prev_disabled, true);
        });

        // stale toolbar context is refused
        const stale = await page.evaluate(() => {
            const tb = document.querySelector('.NB-grid-reader-content-toolbar');
            const btn = tb.querySelector('.NB-wb-translate-toggle');
            tb.setAttribute('data-nb-toolbar-story-hash', 'stale:hash');
            const ctx = NEWSBLUR.reader_workbench.resolve_context($(btn));
            return { error: ctx.error || null };
        });
        ok('toolbar context with a mismatched story hash is refused', () => {
            assert.equal(stale.error, 'stale_toolbar');
        });
        const before = mock.translateCalls.length;
        await page.evaluate(() => document.querySelector('.NB-grid-reader-content-toolbar .NB-wb-translate-toggle').click());
        await page.waitForTimeout(300);
        ok('clicking a stale toolbar does not translate anything', () => {
            assert.equal(mock.translateCalls.length, before);
        });
        await page.evaluate(() => {
            const gr = NEWSBLUR.app.grid_reader;
            const tb = document.querySelector('.NB-grid-reader-content-toolbar');
            tb.setAttribute('data-nb-toolbar-story-hash', gr.story.get('story_hash'));
            NEWSBLUR.reader_workbench.sync_all();
        });

        // grid focus mode: toolbar stays visible, exit reachable
        await page.locator('.NB-grid-reader-content-toolbar .NB-grid-reader-focus').click();
        await page.waitForFunction(() => document.body.classList.contains('NB-focus-mode'), null, { timeout: 5000 });
        const focusGrid = await page.evaluate(() => {
            const wb = document.querySelector('.NB-grid-reader-content-toolbar .NB-reader-workbench');
            const exit = document.querySelector('.NB-focus-exit');
            return {
                wb_visible: !!wb && wb.getClientRects().length > 0,
                exit_visible: !!exit && exit.getClientRects().length > 0,
                taskbar_hidden: getComputedStyle(document.querySelector('.NB-taskbar-container')).display === 'none',
            };
        });
        ok('grid focus mode keeps the workbench visible and offers an exit', () => {
            assert.equal(focusGrid.wb_visible, true);
            assert.equal(focusGrid.exit_visible, true);
            assert.equal(focusGrid.taskbar_hidden, true);
        });
        await page.locator('.NB-focus-exit').click();
        await page.waitForFunction(() => !document.body.classList.contains('NB-focus-mode'), null, { timeout: 5000 });
        const gridStillOpen = await page.evaluate(() => NEWSBLUR.app.grid_reader.is_open());
        ok('grid focus exit is clickable above the overlay and keeps the reader open', () => {
            assert.equal(gridStillOpen, true);
        });
        const wbVisibleAfterFocus = await page.locator('.NB-grid-reader-content-toolbar .NB-reader-workbench').isVisible();
        ok('grid focus exit returns to the normal toolbar', () => {
            assert.equal(wbVisibleAfterFocus, true);
        });

        // stale AI callback: request on A, switch to B before it lands
        mock.aiDelay = 800;
        await page.locator('.NB-grid-reader-content-toolbar .NB-wb-summary-toggle').click();
        await page.waitForTimeout(80);
        await page.evaluate(() => NEWSBLUR.app.grid_reader.open_next());
        await gridWaitStory(page, h.B);
        await page.waitForTimeout(1100);
        const staleAi = await page.evaluate(() => {
            const gr = NEWSBLUR.app.grid_reader;
            const panel = gr.detail_view.$el.find('.NB-ai-summary');
            return {
                story_hash: gr.story.get('story_hash'),
                button_active: panel.find('.NB-ai-summary-button').hasClass('NB-active'),
                body_text: panel.find('.NB-ai-summary-body').text(),
                cache: Object.keys(NEWSBLUR.ai_summary.CACHE),
            };
        });
        mock.aiDelay = 0;
        ok('a late AI summary response for story A does not touch story B', () => {
            assert.equal(staleAi.story_hash, h.B);
            assert.equal(staleAi.button_active, false);
            assert.ok(staleAi.body_text.indexOf('MOCK SUMMARY') < 0, staleAi.body_text);
            assert.ok(staleAi.cache.some((k) => k.indexOf(h.A) === 0), 'A should still be cached');
        });

        // stale translation callback: request on B, switch to C before it lands
        mock.translateDelay = 800;
        await page.locator('.NB-grid-reader-content-toolbar .NB-wb-translate-toggle').click();
        await page.waitForTimeout(80);
        await page.evaluate(() => NEWSBLUR.app.grid_reader.open_next());
        await gridWaitStory(page, h.C);
        await page.waitForTimeout(1100);
        const staleTr = await page.evaluate(() => {
            const gr = NEWSBLUR.app.grid_reader;
            return {
                story_hash: gr.story.get('story_hash'),
                has_translation: !!gr.detail_view.$el.find('.NB-ai-translation').length,
                toggle_text: document.querySelector('.NB-grid-reader-content-toolbar .NB-wb-translate-toggle').textContent,
                content: gr.detail_view.$el.find('.NB-feed-story-content').text().slice(0, 80),
            };
        });
        mock.translateDelay = 0;
        ok('a late translation response for story B does not touch story C', () => {
            assert.equal(staleTr.story_hash, h.C);
            assert.equal(staleTr.has_translation, false);
            assert.equal(staleTr.toggle_text, 'Translate');
        });

        // ---------- drift fix: grid A -> split keeps A ----------
        await page.evaluate(() => NEWSBLUR.app.grid_reader.close());
        await page.waitForFunction(() => !NEWSBLUR.app.grid_reader.is_open(), null, { timeout: 5000 });
        await gridOpen(page, h.A);
        await switchLayout(page, 'split');
        await page.waitForFunction(() => !NEWSBLUR.app.grid_reader.is_open(), null, { timeout: 5000 });
        await waitSplitSelected(page, h.A);
        await page.waitForTimeout(1200);
        let sel = await selectedHashes(page);
        const activeAfterSplit = await page.evaluate(() => NEWSBLUR.reader.active_story && NEWSBLUR.reader.active_story.get('story_hash'));
        ok('grid A -> split: the grid overlay closes and A stays selected', () => {
            assert.deepEqual(sel, [h.A]);
            assert.equal(activeAfterSplit, h.A);
        });

        // programmatic scroll + mouse hover over another story must not steal A
        const boxFeed = await page.evaluate(() => {
            const el = document.querySelector('.NB-feed-stories-container');
            const r = el.getBoundingClientRect();
            return { x: r.left + r.width / 2, y: r.top + r.height / 2, top: r.top, height: r.height };
        });
        await page.evaluate(() => {
            const el = document.querySelector('.NB-feed-stories-container');
            el.scrollTop = el.scrollHeight;
        });
        await page.mouse.move(boxFeed.x, boxFeed.y);
        await page.waitForTimeout(900);
        sel = await selectedHashes(page);
        ok('programmatic scroll + hover does not override the explicit target', () => {
            assert.deepEqual(sel, [h.A]);
        });

        // a real user wheel gesture may follow the scroll position
        await page.mouse.wheel(0, 600);
        await page.waitForFunction((h) => {
            const s = NEWSBLUR.assets.stories.filter((x) => x.get('selected'));
            return s.length === 1 && s[0].get('story_hash') !== h;
        }, h.A, { timeout: 10000 });
        sel = await selectedHashes(page);
        ok('a real wheel gesture lets the feed list follow the scroll position', () => {
            assert.equal(sel.length, 1);
            assert.notEqual(sel[0], h.A);
        });

        // ---------- split toolbar ----------
        // click A's title explicitly to get a deterministic target
        await page.locator('.NB-story-title-container[data-nb-story-hash="' + h.A + '"] .story_title:visible').first().click();
        await waitSplitSelected(page, h.A);
        await page.waitForFunction((h) => {
            const root = document.querySelector('.NB-feed-story[data-nb-story-hash="' + h + '"]');
            return root && root.querySelector('.NB-story-content-toolbar .NB-reader-workbench');
        }, h.A, { timeout: 15000 });
        const splitInfo = await page.evaluate((h) => {
            const root = document.querySelector('.NB-feed-story[data-nb-story-hash="' + h + '"]');
            const tb = root.querySelector('.NB-story-content-toolbar');
            const wb = tb.querySelector('.NB-reader-workbench');
            const view = root.__nb_view || null;
            return {
                toolbar_hash: tb.getAttribute('data-nb-toolbar-story-hash'),
                wb_visible: !!wb && wb.getClientRects().length > 0,
                toggle_text: wb.querySelector('.NB-wb-translate-toggle').textContent,
                summary_expanded: wb.querySelector('.NB-wb-summary-toggle').getAttribute('aria-expanded'),
                prev_disabled: wb.querySelector('.NB-wb-prev').disabled,
                next_disabled: wb.querySelector('.NB-wb-next').disabled,
                workbench_count: document.querySelectorAll('.NB-feed-story .NB-reader-workbench').length,
            };
        }, h.A);
        ok('split story toolbar carries a workbench bound to its own story', () => {
            assert.equal(splitInfo.toolbar_hash, h.A);
            assert.equal(splitInfo.wb_visible, true);
            assert.equal(splitInfo.toggle_text, 'Translate');
            assert.equal(splitInfo.summary_expanded, 'false');
            assert.equal(splitInfo.prev_disabled, true, 'A is the first story');
            assert.equal(splitInfo.next_disabled, false);
            assert.ok(splitInfo.workbench_count >= 2, 'each rendered story gets a workbench');
        });

        // split translation via workbench, then the legacy .NB-story-translate
        const trBefore = mock.translateCalls.length;
        await page.locator('.NB-feed-story[data-nb-story-hash="' + h.A + '"] .NB-wb-translate-toggle').click();
        await page.waitForFunction((h) => {
            const root = document.querySelector('.NB-feed-story[data-nb-story-hash="' + h + '"]');
            return root && root.querySelector('.NB-ai-translation');
        }, h.A, { timeout: 10000 });
        ok('split Translate renders the translation for the selected story', () => {
            assert.equal(mock.translateCalls.length, trBefore + 1);
            assert.equal(mock.translateCalls[mock.translateCalls.length - 1].story_hash, h.A);
        });
        await page.locator('.NB-feed-story[data-nb-story-hash="' + h.A + '"] .NB-story-translate').click();
        await page.waitForFunction((h) => {
            const root = document.querySelector('.NB-feed-story[data-nb-story-hash="' + h + '"]');
            return root && !root.querySelector('.NB-ai-translation');
        }, h.A, { timeout: 5000 });
        ok('the legacy .NB-story-translate button still restores the original', () => {
            assert.equal(mock.translateCalls.length, trBefore + 1);
        });
        await page.locator('.NB-feed-story[data-nb-story-hash="' + h.A + '"] .NB-story-translate').click();
        await page.waitForFunction((h) => {
            const root = document.querySelector('.NB-feed-story[data-nb-story-hash="' + h + '"]');
            return root && root.querySelector('.NB-ai-translation');
        }, h.A, { timeout: 5000 });
        ok('the legacy .NB-story-translate button re-shows the cached translation', () => {
            assert.equal(mock.translateCalls.length, trBefore + 1);
        });

        // mobile translate button (phone layout) still works
        const mobileRes = await page.evaluate((h) => {
            const root = document.querySelector('.NB-feed-story[data-nb-story-hash="' + h + '"]');
            const btn = root && root.querySelector('.NB-story-mobile-translate');
            if (!btn) return { found: false };
            btn.click();
            return { found: true };
        }, h.A);
        await page.waitForTimeout(400);
        const mobileAfter = await page.evaluate((h) => {
            const root = document.querySelector('.NB-feed-story[data-nb-story-hash="' + h + '"]');
            return { has_translation: !!root.querySelector('.NB-ai-translation') };
        }, h.A);
        ok('the legacy .NB-story-mobile-translate button toggles the translation', () => {
            assert.equal(mobileRes.found, true);
            assert.equal(mobileAfter.has_translation, false, 'mobile button toggled to original');
        });
        // back to translated for the mode tests
        await page.locator('.NB-feed-story[data-nb-story-hash="' + h.A + '"] .NB-wb-translate-toggle').click();
        await page.waitForFunction((h) => {
            const root = document.querySelector('.NB-feed-story[data-nb-story-hash="' + h + '"]');
            return root && root.querySelector('.NB-ai-translation');
        }, h.A, { timeout: 5000 });

        // split modes
        await page.locator('.NB-feed-story[data-nb-story-hash="' + h.A + '"] .NB-wb-translation-mode[data-mode="bilingual"]').click();
        await page.waitForFunction((h) => {
            const root = document.querySelector('.NB-feed-story[data-nb-story-hash="' + h + '"]');
            return root && root.querySelectorAll('.NB-ai-translation-original').length > 0;
        }, h.A, { timeout: 5000 });
        const splitMode = await page.evaluate((h) => {
            const root = document.querySelector('.NB-feed-story[data-nb-story-hash="' + h + '"]');
            const pressed = {};
            root.querySelectorAll('.NB-wb-translation-mode').forEach((b) => { pressed[b.getAttribute('data-mode')] = b.getAttribute('aria-pressed'); });
            return pressed;
        }, h.A);
        ok('split Bilingual mode is reflected in aria-pressed', () => {
            assert.deepEqual(splitMode, { original: 'false', translated: 'false', bilingual: 'true' });
        });

        // split summary: drop the grid-step cache so the click must issue a request
        await page.evaluate((h) => {
            Object.keys(NEWSBLUR.ai_summary.CACHE).forEach((k) => {
                if (k.indexOf(h + ':') === 0) delete NEWSBLUR.ai_summary.CACHE[k];
            });
        }, h.A);
        const aiBefore = mock.aiCalls.length;
        await page.locator('.NB-feed-story[data-nb-story-hash="' + h.A + '"] .NB-wb-summary-toggle').click();
        await page.waitForFunction((h) => {
            const root = document.querySelector('.NB-feed-story[data-nb-story-hash="' + h + '"]');
            const body = root && root.querySelector('.NB-ai-summary-body');
            return body && body.textContent.indexOf('MOCK SUMMARY for ' + h) >= 0;
        }, h.A, { timeout: 10000 });
        ok('split AI summary only fires after the explicit click', () => {
            assert.equal(mock.aiCalls.length, aiBefore + 1);
            assert.equal(mock.aiCalls[mock.aiCalls.length - 1].story_hash, h.A);
        });

        // split prev/next boundaries through NEWSBLUR.reader.show_next_story
        await page.locator('.NB-feed-story[data-nb-story-hash="' + h.A + '"] .NB-wb-next').focus();
        await page.keyboard.press('Enter');
        await waitSplitSelected(page, h.B);
        ok('split Next selects the next story in feed order (keyboard Enter)', () => {});
        await page.locator('.NB-story-title-container[data-nb-story-hash="' + h.L + '"] .story_title:visible').first().click();
        await waitSplitSelected(page, h.L);
        await page.waitForFunction((h) => {
            const root = document.querySelector('.NB-feed-story[data-nb-story-hash="' + h + '"]');
            return root && root.querySelector('.NB-wb-next');
        }, h.L, { timeout: 10000 });
        const lastNav = await page.evaluate((h) => {
            const root = document.querySelector('.NB-feed-story[data-nb-story-hash="' + h + '"]');
            return { next: root.querySelector('.NB-wb-next').disabled, prev: root.querySelector('.NB-wb-prev').disabled };
        }, h.L);
        ok('split Next is disabled at the last story', () => {
            assert.equal(lastNav.next, true);
            assert.equal(lastNav.prev, false);
        });
        await page.locator('.NB-feed-story[data-nb-story-hash="' + h.L + '"] .NB-wb-prev').click();
        await waitSplitSelected(page, h.C);
        ok('split Prev selects the previous story', () => {});

        // split focus: toolbar remains visible and focus exit is reachable
        await page.locator('.NB-feed-story[data-nb-story-hash="' + h.C + '"] .NB-story-content-focus').click();
        await page.waitForFunction(() => document.body.classList.contains('NB-focus-mode'), null, { timeout: 5000 });
        const focusSplit = await page.evaluate((h) => {
            const root = document.querySelector('.NB-feed-story[data-nb-story-hash="' + h + '"]');
            const wb = root && root.querySelector('.NB-reader-workbench');
            const exit = document.querySelector('.NB-focus-exit');
            return {
                wb_visible: !!wb && wb.getClientRects().length > 0,
                exit_visible: !!exit && exit.getClientRects().length > 0,
            };
        }, h.C);
        ok('split focus mode keeps the workbench and the exit visible', () => {
            assert.equal(focusSplit.wb_visible, true);
            assert.equal(focusSplit.exit_visible, true);
        });
        await page.locator('.NB-focus-exit').click();
        await page.waitForFunction(() => !document.body.classList.contains('NB-focus-mode'), null, { timeout: 5000 });
        ok('split focus exit returns to normal reading', () => {});

        // ---------- narrow viewport ----------
        await page.setViewportSize({ width: 360, height: 800 });
        await page.waitForTimeout(700);
        const narrow = await page.evaluate((h) => {
            const root = document.querySelector('.NB-feed-story[data-nb-story-hash="' + h + '"]');
            const wb = root && root.querySelector('.NB-reader-workbench');
            if (!wb) return { found: false };
            const style = getComputedStyle(wb);
            const core = wb.querySelector('.NB-wb-translate-toggle');
            const summary = wb.querySelector('.NB-wb-summary-toggle');
            const next = wb.querySelector('.NB-wb-next');
            wb.scrollLeft = wb.scrollWidth;
            const nextRect = next.getBoundingClientRect();
            const coreRect = core.getBoundingClientRect();
            const content = root.querySelector('.NB-feed-story-content').getBoundingClientRect();
            return {
                found: true,
                overflowX: style.overflowX,
                page_scroll_width: document.documentElement.scrollWidth,
                inner_width: window.innerWidth,
                core_visible: coreRect.width > 0 && coreRect.left >= -1 && coreRect.right <= window.innerWidth + 1,
                next_reachable: nextRect.width > 0 && nextRect.right <= window.innerWidth + 1,
                content_width: content.width,
                wb_width: wb.getBoundingClientRect().width,
                wb_scroll_width: wb.scrollWidth,
            };
        }, h.C);
        ok('narrow 360px: workbench scrolls inside itself, page has no horizontal overflow', () => {
            assert.equal(narrow.found, true);
            assert.equal(narrow.overflowX, 'auto');
            assert.ok(narrow.page_scroll_width <= narrow.inner_width + 1, 'page overflow: ' + narrow.page_scroll_width + ' vs ' + narrow.inner_width);
            assert.equal(narrow.core_visible, true);
            assert.equal(narrow.next_reachable, true);
        });
        ok('narrow 360px: the reading column keeps its width', () => {
            assert.ok(narrow.content_width >= 260, 'content width ' + narrow.content_width);
            assert.ok(narrow.wb_width <= narrow.inner_width);
        });
        await page.setViewportSize({ width: 1440, height: 900 });
        await page.waitForTimeout(400);

        ok('no page errors were raised', () => {
            assert.deepEqual(pageErrors, []);
        });

        console.log('R55 workbench behaviour: ' + checks + ' checks passed');
    } finally {
        await browser.close();
    }
}

main().catch((err) => {
    console.error(err && err.stack ? err.stack : err);
    process.exit(1);
});
