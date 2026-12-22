// R45 evidence capture: real browser views, not DOM mocks. The caller supplies
// credentials and story hashes through the environment; no credentials are
// written to the output JSON.
import { createRequire } from 'node:module';
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const BASE_URL = (process.env.R45_BASE_URL || 'http://127.0.0.1:8091').replace(/\/$/, '');
const USERNAME = process.env.R45_USERNAME || 'r37local';
const PASSWORD = process.env.R45_PASSWORD || 'R37localpass!';
const OUT = process.env.R45_EVIDENCE_DIR || 'r45-evidence/ui';
const STORIES = JSON.parse(process.env.R45_STORIES || '[{"feed":1,"hash":"1:ee0685","label":"story-b"}]');
const CHROME = process.env.CHROME_PATH || '/usr/bin/chromium';
const DARK = process.env.R45_DARK === '1';
fs.mkdirSync(OUT, { recursive: true });
const browser = await chromium.launch({ executablePath: CHROME, args: ['--no-sandbox', '--disable-dev-shm-usage'] });
const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, locale: 'zh-CN', ignoreHTTPSErrors: process.env.R45_IGNORE_HTTPS === '1' });
const page = await context.newPage();
const pageErrors = [];
page.on('pageerror', (e) => pageErrors.push(String(e)));
const sha256 = (text) => crypto.createHash('sha256').update(text || '').digest('hex');
const result = { base_url: BASE_URL, captured_at_utc: new Date().toISOString(), viewports: {}, health: {}, stories: [], page_errors: pageErrors };

async function login() {
    await page.goto(BASE_URL + '/', { waitUntil: 'domcontentloaded', timeout: 60000 });
    if (await page.locator('input[name="login-username"]').count()) {
        await page.fill('input[name="login-username"]', USERNAME);
        await page.fill('input[name="login-password"]', PASSWORD);
        await page.locator('input[name="login-password"]').press('Enter');
    }
    await page.waitForFunction(() => window.NEWSBLUR && NEWSBLUR.reader && NEWSBLUR.assets, null, { timeout: 60000 });
    await page.evaluate(() => {
        if (window.NEWSBLUR && NEWSBLUR.Preferences) NEWSBLUR.Preferences.story_fulltext_preference = 'cached';
    });
}

async function settleTheme() {
    await page.waitForFunction(() => !document.body.classList.contains('NB-theme-transitioning'), null, { timeout: 5000 }).catch(() => {});
    await page.waitForTimeout(120);
}

async function capture(name, width, height) {
    await page.setViewportSize({ width, height });
    await page.waitForTimeout(350);
    const pathName = path.join(OUT, `${name}-${width}.png`);
    await page.screenshot({ path: pathName, fullPage: false });
    const fileHash = crypto.createHash('sha256').update(fs.readFileSync(pathName)).digest('hex');
    const visible = await page.evaluate(() => {
        const gridStory = document.querySelector('.NB-grid-reader-story');
        let story = null;
        if (gridStory && gridStory.offsetParent && NEWSBLUR.app.grid_reader) {
            story = NEWSBLUR.app.grid_reader.story;
        } else if (NEWSBLUR.reader.active_story) {
            story = NEWSBLUR.reader.active_story;
        }
        return {
            visible_story_hash: story ? story.get('story_hash') : null,
            visible_story_title: story ? story.get('story_title') : null,
            visible_layout: gridStory && gridStory.offsetParent ? 'grid' : (NEWSBLUR.reader.active_story ? 'normal' : 'list'),
        };
    });
    return { width, height, path: pathName, file_sha256: fileHash, doc_width: await page.evaluate(() => document.documentElement.scrollWidth), ...visible };
}

try {
    await login();
    await page.evaluate(() => NEWSBLUR.reader.open_feed_health());
    await page.waitForSelector('.NB-feed-health-row', { timeout: 30000 });
    result.health.rows = await page.evaluate(() => Array.from(document.querySelectorAll('.NB-feed-health-row')).map((row) => ({
        feed_id: row.getAttribute('data-feed-id'),
        title: row.querySelector('.NB-feed-health-title')?.textContent?.trim() || '',
        status: row.querySelector('.NB-feed-health-status')?.textContent?.trim() || '',
        lifecycle: row.querySelector('.NB-feed-health-lifecycle')?.textContent?.trim() || '',
        outcome: row.querySelector('.NB-feed-health-outcome')?.textContent?.trim() || '',
    })));
    for (const width of [1440, 1280, 1920, 390, 320]) {
        result.viewports[`health-${width}`] = await capture('health', width, width <= 390 ? 844 : 900);
    }
    if (DARK) {
        await page.evaluate(() => NEWSBLUR.reader.switch_theme('dark'));
        await settleTheme();
        result.viewports['health-dark-390'] = await capture('health-dark', 390, 844);
        await page.evaluate(() => NEWSBLUR.reader.switch_theme('light'));
        await settleTheme();
    }
    // Page scale is a viewport transform, not browser/OS physical zoom; record
    // it separately and never label it as physical zoom.
    const client = await context.newCDPSession(page);
    await page.setViewportSize({ width: 1440, height: 900 });
    await client.send('Emulation.setPageScaleFactor', { pageScaleFactor: 2 });
    await page.waitForTimeout(300);
    result.viewports['health-page-scale-2'] = { path: path.join(OUT, 'health-page-scale-2-1440.png') };
    await page.screenshot({ path: result.viewports['health-page-scale-2'].path });
    await client.send('Emulation.setPageScaleFactor', { pageScaleFactor: 1 });
    await page.evaluate(() => { if (window.jQuery && jQuery.modal && jQuery.modal.close) jQuery.modal.close(); });
    await page.waitForTimeout(300);

    for (const story of STORIES) {
        if (await page.locator('.NB-grid-reader-open').count()) {
            await page.locator('.NB-grid-reader-close').first().click({ timeout: 5000 }).catch(() => {});
            await page.waitForTimeout(500);
        }
        // Normal reader: split layout, click the real story title. This is the
        // same reading surface a user gets from the feed page, not a mock.
        await page.evaluate((feedId) => NEWSBLUR.assets.view_setting(feedId, { layout: 'split' }), story.feed);
        await page.evaluate((feedId) => NEWSBLUR.reader.open_feed(feedId, { force: true }), story.feed);
        await page.waitForFunction((feedId) => NEWSBLUR.reader.active_feed === feedId, story.feed, { timeout: 30000 });
        await page.waitForFunction((h) => NEWSBLUR.assets.get_story(h), story.hash, { timeout: 30000 });
        const storyTitle = await page.evaluate((h) => {
            const story = NEWSBLUR.assets.get_story(h);
            return (story && (story.get('story_title') || story.get('title'))) || '';
        }, story.hash);
        if (!storyTitle) throw new Error(`story title missing: ${story.hash}`);
        const title = page.locator('a.story_title').filter({ hasText: storyTitle.slice(0, 24) }).first();
        await title.waitFor({ state: 'visible', timeout: 30000 });
        await title.click();
        await page.waitForSelector('.NB-story-content-container', { timeout: 30000 });
        await page.waitForFunction(() => {
            const lengths = Array.from(document.querySelectorAll('.NB-feed-story-content'))
                .filter((el) => el.offsetParent !== null)
                .map((el) => el.innerText.length);
            return Math.max(0, ...lengths) > 500;
        }, null, { timeout: 15000 }).catch(() => {});
        await page.waitForTimeout(500);
        await page.waitForFunction((h) => {
            return NEWSBLUR.reader.active_story && NEWSBLUR.reader.active_story.get('story_hash') === h;
        }, story.hash, { timeout: 15000 });
        const normalIdentity = await page.evaluate((h) => {
            const story = NEWSBLUR.assets.get_story(h);
            const content = document.querySelector(`.NB-feed-story[data-nb-story-hash="${h}"] .NB-feed-story-content`);
            const toolbar = document.querySelector('.NB-feed-story[data-nb-story-hash="' + h + '"] .NB-story-content-toolbar');
            if (!content) throw new Error('active story content not found: ' + h);
            return {
                story_hash: story && story.get('story_hash'),
                story_guid: story && story.get('story_guid'),
                title: story && story.get('story_title'),
                date: story && story.get('story_date'),
                content_text: content ? content.innerText : '',
                content_mode: toolbar ? (toolbar.querySelector('.NB-story-content-mode[aria-pressed="true"]')?.textContent || '') : '',
                content_chars: content ? content.innerText.length : 0,
                content_tables: content ? content.querySelectorAll('table').length : 0,
                content_html_chars: content ? content.innerHTML.length : 0,
                active_story: NEWSBLUR.reader.active_story ? NEWSBLUR.reader.active_story.get('story_hash') : null,
            };
        }, story.hash);
        if (normalIdentity.active_story !== story.hash) {
            throw new Error(`normal reader active story mismatch: ${normalIdentity.active_story} != ${story.hash}`);
        }
        normalIdentity.content_sha256 = sha256(normalIdentity.content_text);
        normalIdentity.content_normalized_sha256 = sha256(normalIdentity.content_text.replace(/\s+/g, ' ').trim());
        normalIdentity.content_normalized_chars = normalIdentity.content_text.replace(/\s+/g, ' ').trim().length;
        delete normalIdentity.content_text;
        const normalShots = {};
        for (const width of [1440, 390]) {
            normalShots[`normal-${width}`] = await capture(`story-${story.label}-normal`, width, width <= 390 ? 844 : 900);
        }
        if (DARK) {
            await page.evaluate(() => NEWSBLUR.reader.switch_theme('dark'));
            await settleTheme();
            normalShots['normal-dark-390'] = await capture(`story-${story.label}-normal-dark`, 390, 844);
            await page.evaluate(() => NEWSBLUR.reader.switch_theme('light'));
            await settleTheme();
        }
        // Grid reader: reload at desktop width, then open the feed in grid
        // layout. The 390px normal pass can leave only a small story page in
        // memory; a fresh load gives the grid its full first page.
        await page.setViewportSize({ width: 1440, height: 900 });
        await page.reload({ waitUntil: 'domcontentloaded', timeout: 60000 });
        await page.waitForFunction(() => window.NEWSBLUR && NEWSBLUR.reader && NEWSBLUR.assets, null, { timeout: 60000 });
        await page.evaluate(() => {
            if (window.NEWSBLUR && NEWSBLUR.Preferences) NEWSBLUR.Preferences.story_fulltext_preference = 'cached';
        });
        await page.evaluate((feedId) => NEWSBLUR.assets.view_setting(feedId, { layout: 'grid' }), story.feed);
        await page.evaluate((feedId) => NEWSBLUR.reader.open_feed(feedId, { force: true }), story.feed);
        await page.waitForFunction(() => document.querySelectorAll('.NB-grid-card').length > 0, null, { timeout: 30000 });
        await page.waitForFunction((h) => !!NEWSBLUR.assets.get_story(h), story.hash, { timeout: 30000 }).catch(() => {});
        const hash = await page.evaluate((h) => {
            const story = NEWSBLUR.assets.get_story(h);
            return story && story.get('story_hash');
        }, story.hash);
        if (!hash) {
            const debug = await page.evaluate(() => ({
                active_feed: NEWSBLUR.reader.active_feed,
                layout: NEWSBLUR.assets.view_setting(NEWSBLUR.reader.active_feed, 'layout'),
                hashes: NEWSBLUR.assets.stories.map((s) => s.get('story_hash')),
                cards: Array.from(document.querySelectorAll('.NB-grid-card')).length,
            }));
            throw new Error(`story not found: ${story.hash} ${JSON.stringify(debug)}`);
        }
        await page.evaluate((h) => NEWSBLUR.app.grid_reader.open(NEWSBLUR.assets.get_story(h)), hash);
        await page.waitForSelector('.NB-grid-reader-story', { timeout: 30000 });
        // The grid may paint the RSS summary first and then the cached full text
        // (or an explicit saved-text state). Measure after that terminal paint.
        await page.waitForTimeout(1000);
        const identity = await page.evaluate((h) => {
            const story = NEWSBLUR.assets.get_story(h);
            const content = document.querySelector('.NB-grid-reader-story .NB-feed-story-content');
            const toolbar = document.querySelector('.NB-grid-reader-content-toolbar');
            return {
                story_hash: story && story.get('story_hash'),
                story_guid: story && story.get('story_guid'),
                title: story && story.get('story_title'),
                date: story && story.get('story_date'),
                content_sha256: content ? null : null,
                content_text: content ? content.innerText : '',
                content_mode: toolbar ? (toolbar.querySelector('.NB-grid-reader-content-mode[aria-pressed="true"]')?.textContent || '') : '',
                content_chars: content ? content.innerText.length : 0,
                content_tables: content ? content.querySelectorAll('table').length : 0,
                content_html_chars: content ? content.innerHTML.length : 0,
                active_story: NEWSBLUR.reader.active_story ? NEWSBLUR.reader.active_story.get('story_hash') : null,
                grid_story: NEWSBLUR.app.grid_reader && NEWSBLUR.app.grid_reader.story ? NEWSBLUR.app.grid_reader.story.get('story_hash') : null,
            };
        }, hash);
        identity.content_sha256 = sha256(identity.content_text);
        identity.content_normalized_sha256 = sha256(identity.content_text.replace(/\s+/g, ' ').trim());
        identity.content_normalized_chars = identity.content_text.replace(/\s+/g, ' ').trim().length;
        delete identity.content_text;
        const shots = {};
        for (const width of [1440, 390]) {
            shots[`grid-${width}`] = await capture(`story-${story.label}-grid`, width, width <= 390 ? 844 : 900);
        }
        if (DARK) {
            await page.evaluate(() => NEWSBLUR.reader.switch_theme('dark'));
            await settleTheme();
            shots['dark-390'] = await capture(`story-${story.label}-dark`, 390, 844);
            await page.evaluate(() => NEWSBLUR.reader.switch_theme('light'));
            await settleTheme();
        }
        result.stories.push({ ...story, ...identity, normal: normalIdentity, normal_shots: normalShots, shots });
        await page.evaluate(() => { if (window.jQuery && jQuery.modal && jQuery.modal.close) jQuery.modal.close(); });
        await page.waitForTimeout(250);
    }
    fs.writeFileSync(path.join(OUT, 'ui-capture.json'), JSON.stringify(result, null, 2) + '\n');
    console.log(JSON.stringify({ stories: result.stories.length, health_rows: result.health.rows.length, viewports: Object.keys(result.viewports).length, page_errors: pageErrors }));
} finally {
    await browser.close();
}
