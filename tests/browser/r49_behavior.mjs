// R49: the visible article must be the active story, even after a batch or
// phone/desktop layout change leaves more than one row selected.
import { createRequire } from 'node:module';
import assert from 'node:assert/strict';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const BASE_URL = (process.env.R49_BASE_URL || process.env.R39_BASE_URL || 'http://127.0.0.1:8091').replace(/\/$/, '');
const USERNAME = process.env.R49_USERNAME || process.env.R39_USERNAME || 'r37local';
const PASSWORD = process.env.R49_PASSWORD || process.env.R39_PASSWORD || 'R37localpass!';
const CHROME = process.env.CHROME_PATH || '/usr/bin/chromium';
const FEED_ID = Number(process.env.R49_FEED_ID || process.env.R39_FEED_ID || 2);
let checks = 0;
const check = (name, fn) => { fn(); checks += 1; console.log('ok - ' + name); };
const browser = await chromium.launch({ executablePath: CHROME, args: ['--no-sandbox', '--disable-dev-shm-usage'] });
const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, locale: 'zh-CN' });
const page = await context.newPage();
const pageErrors = [];
page.on('pageerror', (e) => pageErrors.push(String(e)));
const state = () => page.evaluate(() => {
    const active = NEWSBLUR.reader.active_story && NEWSBLUR.reader.active_story.get('story_hash');
    const visible = Array.from(document.querySelectorAll('.NB-feed-story'))
        .filter((el) => el.offsetParent !== null)
        .map((el) => ({
            hash: el.getAttribute('data-nb-story-hash'),
            title: (el.querySelector('.NB-story-title') || el.querySelector('.NB-feed-story-title') || {}).textContent || '',
            content: (el.querySelector('.NB-feed-story-content') || {}).innerText || ''
        }));
    return { active, visible, selected: NEWSBLUR.assets.stories.filter((s) => s.get('selected')).map((s) => s.get('story_hash')) };
});
try {
    await page.goto(BASE_URL + '/', { waitUntil: 'domcontentloaded', timeout: 60000 });
    if (await page.locator('input[name="login-username"]').count()) {
        await page.fill('input[name="login-username"]', USERNAME);
        await page.fill('input[name="login-password"]', PASSWORD);
        await page.locator('input[name="login-password"]').press('Enter');
    }
    await page.waitForFunction(() => window.NEWSBLUR && NEWSBLUR.reader && NEWSBLUR.assets, null, { timeout: 60000 });
    await page.evaluate(() => NEWSBLUR.assets.preference('feed_view_single_story', true));
    await page.evaluate((feedId) => NEWSBLUR.reader.open_feed(feedId, { force: true }), FEED_ID);
    await page.waitForFunction((feedId) => NEWSBLUR.reader.active_feed === feedId, FEED_ID, { timeout: 30000 });
    await page.waitForSelector('.NB-story-title[data-nb-story-hash]', { timeout: 30000 });
    await page.waitForTimeout(800);
    const hashes = await page.evaluate(() => NEWSBLUR.assets.stories.map((s) => s.get('story_hash')));
    assert.ok(hashes.length >= 2, 'feed needs two stories for identity test');
    const first = hashes[0];
    const second = hashes[1];
    await page.locator(`.NB-story-title[data-nb-story-hash="${first}"]`).first().click();
    await page.waitForTimeout(500);

    // Reproduce a batch selection that still has two rows selected. The second
    // row is the authoritative article being read.
    await page.evaluate(({ first, second }) => {
        const a = NEWSBLUR.assets.get_story(first);
        const b = NEWSBLUR.assets.get_story(second);
        a.set('selected', true, { silent: true });
        b.set('selected', true, { silent: true });
        NEWSBLUR.assets.stories.active_story = b;
        NEWSBLUR.reader.active_story = b;
    }, { first, second });
    await page.evaluate(() => NEWSBLUR.app.story_list.show_only_selected_story());
    await page.waitForTimeout(300);
    let current = await state();
    check('active story wins over the first selected row', () => {
        assert.equal(current.active, second);
        assert.equal(current.visible.length, 1);
        assert.equal(current.visible[0].hash, second);
    });
    const secondTitle = await page.evaluate((hash) => {
        const story = NEWSBLUR.assets.get_story(hash);
        return (story.get('story_title') || '').slice(0, 40);
    }, second);
    check('visible title belongs to the active model', () => {
        assert.ok(secondTitle.length > 0, 'fixture story needs a title');
        assert.ok(current.visible[0].title.includes(secondTitle), `visible title ${current.visible[0].title} should include ${secondTitle}`);
    });

    await page.evaluate(() => NEWSBLUR.reader.toggle_focus_mode(false));
    await page.waitForTimeout(300);
    const focus = await page.evaluate(() => {
        const button = document.querySelector('.NB-story-content-toolbar .NB-story-content-focus');
        if (!button) return { exists: false };
        button.click();
        const on = document.body.classList.contains('NB-focus-mode');
        const pressed = button.getAttribute('aria-pressed');
        button.click();
        return { exists: true, on, pressed, off: !document.body.classList.contains('NB-focus-mode'),
                 pressedOff: button.getAttribute('aria-pressed') };
    });
    check('the normal reader exposes a visible focus-reading control', () => {
        assert.equal(focus.exists, true);
        assert.equal(focus.on, true);
        assert.equal(focus.pressed, 'true');
        assert.equal(focus.off, true);
        assert.equal(focus.pressedOff, 'false');
    });

    await page.evaluate(() => NEWSBLUR.reader.toggle_focus_mode(false));
    await page.waitForTimeout(200);
    await page.evaluate((hash) => NEWSBLUR.app.grid_reader.open(NEWSBLUR.assets.get_story(hash)), second);
    await page.waitForSelector('.NB-grid-reader-focus', { timeout: 15000 });
    const gridFocus = await page.evaluate(() => {
        const button = document.querySelector('.NB-grid-reader-focus');
        button.click();
        const on = document.body.classList.contains('NB-focus-mode');
        const pressed = button.getAttribute('aria-pressed');
        button.click();
        return { on, pressed, off: !document.body.classList.contains('NB-focus-mode'),
                 pressedOff: button.getAttribute('aria-pressed') };
    });
    check('the grid reader exposes the same visible focus-reading control', () => {
        assert.equal(gridFocus.on, true);
        assert.equal(gridFocus.pressed, 'true');
        assert.equal(gridFocus.off, true);
        assert.equal(gridFocus.pressedOff, 'false');
    });
    await page.evaluate(() => NEWSBLUR.app.grid_reader.close());

    const selected = await page.evaluate(({ first, second }) => {
        const a = NEWSBLUR.assets.get_story(first);
        const b = NEWSBLUR.assets.get_story(second);
        a.set('selected', true, { silent: true });
        b.set('selected', true, { silent: true });
        NEWSBLUR.assets.stories.deselect_other_stories(b);
        return NEWSBLUR.assets.stories.filter((s) => s.get('selected')).map((s) => s.get('story_hash'));
    }, { first, second });
    check('selecting one story clears every other selection', () => {
        assert.deepEqual(selected, [second]);
    });

    await page.evaluate(({ first, second }) => {
        const a = NEWSBLUR.assets.get_story(first);
        const b = NEWSBLUR.assets.get_story(second);
        a.set('selected', true, { silent: true });
        b.set('selected', true, { silent: true });
        NEWSBLUR.assets.stories.active_story = b;
        NEWSBLUR.reader.active_story = b;
    }, { first, second });
    await page.setViewportSize({ width: 390, height: 844 });
    await page.waitForTimeout(700);
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.waitForTimeout(900);
    current = await state();
    check('phone-to-desktop layout keeps the active article visible', () => {
        assert.equal(current.active, second);
        assert.equal(current.visible.length, 1);
        assert.equal(current.visible[0].hash, second);
        assert.ok(current.visible[0].title.includes(secondTitle));
    });
    const afterResizeFocus = await page.evaluate(() => {
        const active = NEWSBLUR.reader.active_story;
        const view = active && active.story_view;
        const button = view && view.$el.find('.NB-story-content-focus')[0];
        if (!button) return { exists: false };
        button.click();
        const on = document.body.classList.contains('NB-focus-mode');
        const pressed = button.getAttribute('aria-pressed');
        button.click();
        return { exists: true, destroyed: !!view._is_destroyed, on, pressed,
                 off: !document.body.classList.contains('NB-focus-mode'),
                 pressedOff: button.getAttribute('aria-pressed') };
    });
    check('phone-to-desktop rebuild keeps a live focus control on the active view', () => {
        assert.equal(afterResizeFocus.exists, true);
        assert.equal(afterResizeFocus.destroyed, false);
        assert.equal(afterResizeFocus.on, true);
        assert.equal(afterResizeFocus.pressed, 'true');
        assert.equal(afterResizeFocus.off, true);
        assert.equal(afterResizeFocus.pressedOff, 'false');
    });
    const layoutWithoutView = await page.evaluate(() => {
        const active = NEWSBLUR.reader.active_story;
        if (!active) return { skipped: true };
        delete active.story_view;
        try {
            NEWSBLUR.reader.switch_story_layout('split', true);
            return { skipped: false, threw: false, active: active.get('story_hash') };
        } catch (e) {
            return { skipped: false, threw: true, error: String(e) };
        }
    });
    check('layout rebuild tolerates an active story without a live detail view', () => {
        assert.equal(layoutWithoutView.threw, false);
    });
    check('the page has no uncaught errors', () => assert.deepEqual(pageErrors, []));
    console.log(`R49 browser checks passed: ${checks}`);
} finally {
    await browser.close();
}
