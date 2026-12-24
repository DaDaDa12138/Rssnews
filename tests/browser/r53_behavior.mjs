// R53: health contrast/hierarchy, full-text completion semantics, and grid
// story identity + mobile focus.  These are behavior contracts, not screenshot
// counts: the grid model and the visible DOM must agree on the story.
import { createRequire } from 'node:module';
import assert from 'node:assert/strict';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const BASE_URL = (process.env.R53_BASE_URL || process.env.R52_BASE_URL || 'http://127.0.0.1:8091').replace(/\/$/, '');
const USERNAME = process.env.R53_USERNAME || process.env.R52_USERNAME || process.env.R39_USERNAME || 'r37local';
const PASSWORD = process.env.R53_PASSWORD || process.env.R52_PASSWORD || process.env.R39_PASSWORD || 'R37localpass!';
const CHROME = process.env.CHROME_PATH || '/usr/bin/chromium';
let checks = 0;
const check = (name, fn) => { fn(); checks += 1; console.log('ok - ' + name); };

function luminance(rgb) {
    const c = rgb.map((v) => {
        v /= 255;
        return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4);
    });
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
}
function contrast(a, b) {
    const l1 = luminance(a), l2 = luminance(b);
    return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
}
function parseRgb(value) {
    const m = String(value).match(/rgba?\((\d+),\s*(\d+),\s*(\d+)/);
    assert.ok(m, 'not an rgb color: ' + value);
    return [Number(m[1]), Number(m[2]), Number(m[3])];
}
async function login(page) {
    await page.goto(BASE_URL + '/', { waitUntil: 'domcontentloaded', timeout: 60000 });
    if (await page.locator('input[name="login-username"]').count()) {
        await page.fill('input[name="login-username"]', USERNAME);
        await page.fill('input[name="login-password"]', PASSWORD);
        await page.locator('input[name="login-password"]').press('Enter');
    }
    await page.waitForFunction(() => window.NEWSBLUR && NEWSBLUR.reader, null, { timeout: 60000 });
}
async function openGrid(page) {
    await page.evaluate(() => {
        if (!NEWSBLUR.assets.stories.length) NEWSBLUR.reader.open_feed(1);
    });
    await page.waitForFunction(() => NEWSBLUR.assets.stories.length > 0, null, { timeout: 30000 });
    const opened = await page.evaluate(() => {
        const story = NEWSBLUR.assets.stories && NEWSBLUR.assets.stories.first();
        if (!story) return null;
        NEWSBLUR.app.grid_reader.open(story);
        return { hash: story.get('story_hash'), feed: story.get('story_feed_id'), title: story.get('story_title') };
    });
    assert.ok(opened && opened.hash, 'local fixture must expose a story');
    await page.waitForSelector('.NB-grid-reader-open .NB-grid-reader-story', { timeout: 10000 });
    return opened;
}

const browser = await chromium.launch({ executablePath: CHROME, args: ['--no-sandbox', '--disable-dev-shm-usage'] });
const errors = [];
try {
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, locale: 'zh-CN' });
    const page = await context.newPage();
    page.on('pageerror', (e) => errors.push(String(e)));
    await login(page);
    await page.evaluate(() => NEWSBLUR.reader.open_feed_health());
    await page.waitForSelector('.NB-feed-health-row', { timeout: 30000 });
    await page.evaluate(() => { NEWSBLUR.reader.switch_theme('dark'); NEWSBLUR.reader.load_theme(); });
    await page.waitForFunction(() => document.body.classList.contains('NB-dark'));
    // The reader animates theme colors for up to a second. Measure after the
    // transition class is gone, not at the first frame of the switch.
    await page.waitForFunction(() => !document.body.classList.contains('NB-theme-transitioning'), null, { timeout: 5000 });
    const health = await page.evaluate(() => {
        const badge = document.querySelector('.NB-feed-health-status-error');
        const recovery = document.querySelector('.NB-feed-health-recovery');
        const parse = (s) => (String(s).match(/\d+/g) || []).slice(0, 3).map(Number);
        const probe = document.createElement('span');
        probe.style.color = 'var(--nb-danger)';
        probe.style.backgroundColor = 'var(--nb-bg)';
        document.body.appendChild(probe);
        const styles = getComputedStyle(probe);
        const result = {
            badge: badge ? { color: parse(getComputedStyle(badge).color), text: badge.innerText } : null,
            recovery: recovery ? recovery.innerText : null,
            bg: parse(styles.backgroundColor),
            danger: parse(styles.color),
            pageWidth: document.documentElement.scrollWidth,
            viewport: window.innerWidth
        };
        probe.remove();
        return result;
    });
    check('health dark problem/status colors have readable contrast', () => {
        const color = health.badge ? health.badge.color : health.danger;
        assert.ok(contrast(color, health.bg) >= 4.5, JSON.stringify(health));
        if (health.badge) assert.ok(health.badge.text.length <= 30, health.badge.text);
        if (health.recovery) assert.ok(health.recovery.length > 12, 'plain recovery line is too short');
        assert.ok(health.pageWidth <= health.viewport + 1, 'health page overflows horizontally');
    });

    const fulltext = await page.evaluate(() => {
        const job = { job_id: 'r53-complete', state: 'done', items: [
            { status: 'saved', retry_class: 'saved' },
            { status: 'saved', retry_class: 'saved' },
            { status: 'saved', retry_class: 'saved' },
            { status: 'existing_fulltext', retry_class: 'saved' },
            { status: 'no_fulltext', retry_class: 'rss_no_better' }
        ] };
        return { summary: NEWSBLUR.FulltextJobs.summary(job), partition: NEWSBLUR.FulltextJobs.partition(job) };
    });
    check('5/5 settled full-text batch reads as completed, not partial', () => {
        assert.match(fulltext.summary, /已完成 5\/5/);
        assert.ok(!/部分完成/.test(fulltext.summary), fulltext.summary);
        assert.match(fulltext.summary, /保留 RSS 正文 1 篇/);
        assert.equal(Object.values(fulltext.partition).reduce((a, b) => a + b, 0), 5);
    });

    const opened = await openGrid(page);
    const identity = await page.evaluate(() => {
        const el = document.querySelector('.NB-grid-reader-open .NB-grid-reader-story');
        const title = document.querySelector('.NB-grid-reader-open .NB-feed-story-title');
        const mode = document.querySelector('.NB-grid-reader-open .NB-grid-reader-content-mode[aria-pressed="true"]');
        return {
            hash: el.getAttribute('data-story-hash'),
            feed: el.getAttribute('data-story-feed-id'),
            title: el.getAttribute('data-story-title'),
            mode: el.getAttribute('data-content-mode'),
            pressed: mode && mode.getAttribute('data-content-mode'),
            visibleTitle: title ? title.innerText : ''
        };
    });
    check('grid DOM identifies the actual story and content mode', () => {
        assert.equal(identity.hash, opened.hash);
        assert.equal(identity.feed, String(opened.feed));
        assert.equal(identity.title, opened.title);
        assert.ok(['rss', 'fulltext'].includes(identity.mode), identity.mode);
        assert.equal(identity.pressed, identity.mode);
        assert.ok(identity.visibleTitle.length > 0, 'story title is not visible');
    });
    // The fixture story may already have a cached full-text body. Switch modes
    // explicitly so the contract is that the DOM follows the selected mode,
    // not that every story starts in RSS mode.
    await page.evaluate(() => {
        const button = document.querySelector('.NB-grid-reader-open .NB-grid-reader-content-mode[data-content-mode="rss"]');
        button.click();
    });
    const switchedMode = await page.evaluate(() => {
        const el = document.querySelector('.NB-grid-reader-open .NB-grid-reader-story');
        const mode = document.querySelector('.NB-grid-reader-open .NB-grid-reader-content-mode[aria-pressed="true"]');
        return { attr: el.getAttribute('data-content-mode'), pressed: mode && mode.getAttribute('data-content-mode') };
    });
    check('grid content mode follows the visible mode control', () => {
        assert.equal(switchedMode.attr, 'rss');
        assert.equal(switchedMode.pressed, 'rss');
    });
    await page.evaluate(() => NEWSBLUR.app.grid_reader.close());
    await context.close();

    const mobile = await browser.newContext({ viewport: { width: 390, height: 844 }, locale: 'zh-CN' });
    const phone = await mobile.newPage();
    phone.on('pageerror', (e) => errors.push(String(e)));
    await login(phone);
    await openGrid(phone);
    await phone.evaluate(() => {
        if (NEWSBLUR.reader.flags.focus_mode) NEWSBLUR.reader.set_focus_mode(false, { save: false });
    });
    await phone.locator('.NB-grid-reader-open .NB-grid-reader-focus').click();
    await phone.waitForFunction(() => document.body.classList.contains('NB-focus-mode'), null, { timeout: 5000 });
    const mobileGrid = await phone.evaluate(() => {
        const panel = document.querySelector('.NB-grid-reader-open .NB-grid-reader-panel');
        const body = document.querySelector('.NB-grid-reader-open .NB-grid-reader-body');
        const rect = panel.getBoundingClientRect();
        return {
            width: rect.width, height: rect.height,
            viewport: window.innerWidth, viewportHeight: window.innerHeight,
            bodyOverflow: body ? body.scrollWidth - body.clientWidth : 0,
            docOverflow: document.documentElement.scrollWidth - window.innerWidth,
            focus: document.body.classList.contains('NB-focus-mode')
        };
    });
    check('390px grid focus is full-screen with no page overflow', () => {
        assert.ok(mobileGrid.focus, 'focus mode did not activate');
        assert.ok(mobileGrid.width >= mobileGrid.viewport - 1, JSON.stringify(mobileGrid));
        assert.ok(mobileGrid.height >= mobileGrid.viewportHeight - 1, JSON.stringify(mobileGrid));
        assert.ok(mobileGrid.docOverflow <= 1, JSON.stringify(mobileGrid));
    });
    // focus_mode is a saved account preference: leave the account in the normal
    // layout so later suites (r55 continue reading reloads this account) do not
    // come back into focus mode, where the rail is hidden by design.
    const focusSaved = phone.waitForResponse(
        (r) => r.request().method() === 'POST' && r.url().indexOf('/profile/set_preference') >= 0,
        { timeout: 8000 }
    ).catch(() => null);
    await phone.evaluate(() => NEWSBLUR.reader.set_focus_mode(false));
    await focusSaved;
    await phone.waitForFunction(() => !document.body.classList.contains('NB-focus-mode'), null, { timeout: 5000 });
    await mobile.close();
    check('R53 browser flow has no uncaught errors', () => assert.deepEqual(errors, []));
    console.log('R53 browser checks passed: ' + checks);
} finally {
    await browser.close();
}
