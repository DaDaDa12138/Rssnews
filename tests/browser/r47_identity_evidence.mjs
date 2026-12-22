// R47 identity evidence: one current story, one visible DOM scope, one
// screenshot sample. Normal and grid readers are compared by a structural
// projection, not by whole-page text or wrapper HTML.
import { createRequire } from 'node:module';
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const BASE_URL = (process.env.R47_BASE_URL || 'http://127.0.0.1:8091').replace(/\/$/, '');
const USERNAME = process.env.R47_USERNAME || 'r37local';
const PASSWORD = process.env.R47_PASSWORD || 'R37localpass!';
const OUT = process.env.R47_EVIDENCE_DIR || 'r47-evidence/identity';
const STORIES = JSON.parse(process.env.R47_STORIES || '[]');
const CHROME = process.env.CHROME_PATH || '/usr/bin/chromium';
const IGNORE_HTTPS = process.env.R47_IGNORE_HTTPS === '1';
fs.mkdirSync(OUT, { recursive: true });
const sha256 = (text) => crypto.createHash('sha256').update(text || '').digest('hex');
const browser = await chromium.launch({ executablePath: CHROME, args: ['--no-sandbox', '--disable-dev-shm-usage'] });
const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, locale: 'zh-CN', ignoreHTTPSErrors: IGNORE_HTTPS });
const page = await context.newPage();
const pageErrors = [];
page.on('pageerror', (e) => pageErrors.push(String(e)));
const result = { base_url: BASE_URL, captured_at_utc: new Date().toISOString(), stories: [], page_errors: pageErrors };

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
    await page.waitForFunction(() => !document.body.classList.contains('NB-theme-transitioning'), null, { timeout: 8000 }).catch(() => {});
    await page.waitForTimeout(150);
}

async function themeState() {
    return page.evaluate(() => {
        const body = document.body;
        const root = getComputedStyle(document.documentElement);
        const content = document.querySelector('.NB-feed-story-content');
        const cs = content ? getComputedStyle(content) : null;
        return {
            body_dark: body.classList.contains('NB-dark'),
            html_background: root.backgroundColor,
            body_background: getComputedStyle(body).backgroundColor,
            content_color: cs ? cs.color : null,
            content_background: cs ? cs.backgroundColor : null,
            theme_preference: window.NEWSBLUR && NEWSBLUR.Preferences ? NEWSBLUR.Preferences.theme : null,
        };
    });
}

async function capture(name, width, height) {
    await page.setViewportSize({ width, height });
    await page.waitForTimeout(350);
    const file = path.join(OUT, `${name}-${width}.png`);
    await page.screenshot({ path: file, fullPage: false });
    return { width, height, path: file, file_sha256: crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex') };
}

async function projection(selector, expectedHash) {
    const raw = await page.evaluate(({ selector, expectedHash }) => {
        const content = document.querySelector(selector);
        if (!content) throw new Error('visible content not found: ' + selector);
        const norm = (s) => (s || '').replace(/\s+/g, ' ').trim();
        const visibleStory = window.NEWSBLUR.app.grid_reader && document.querySelector('.NB-grid-reader-story')
            ? window.NEWSBLUR.app.grid_reader.story
            : window.NEWSBLUR.reader.active_story;
        return {
            story_hash: visibleStory ? visibleStory.get('story_hash') : null,
            story_guid: visibleStory ? visibleStory.get('story_guid') : null,
            story_title: visibleStory ? visibleStory.get('story_title') : null,
            expected_hash: expectedHash,
            content_text: norm(content.innerText),
            paragraphs: Array.from(content.querySelectorAll('p')).map((el) => norm(el.innerText)).filter(Boolean),
            tables: Array.from(content.querySelectorAll('table')).map((table) => Array.from(table.rows).map((row) => Array.from(row.cells).map((cell) => norm(cell.innerText)))),
            images: Array.from(content.querySelectorAll('img')).map((img) => ({ src: img.getAttribute('src') || '', alt: img.getAttribute('alt') || '' })),
            links: Array.from(content.querySelectorAll('a')).map((a) => ({ href: a.getAttribute('href') || '', text: norm(a.innerText) })),
            content_chars: norm(content.innerText).length,
            content_html_chars: content.innerHTML.length,
            content_tables: content.querySelectorAll('table').length,
            content_mode: (() => {
                const toolbar = content.closest('.NB-feed-story')?.querySelector('.NB-story-content-toolbar') ||
                    content.closest('.NB-grid-reader-story')?.parentElement?.querySelector('.NB-grid-reader-content-toolbar') ||
                    document.querySelector('.NB-grid-reader-content-toolbar');
                if (!toolbar) return null;
                const active = toolbar.querySelector('[aria-pressed="true"]');
                return active ? active.textContent.trim() : null;
            })(),
        };
    }, { selector, expectedHash });
    const projectionText = JSON.stringify({
        story_hash: raw.story_hash, title: raw.story_title, text: raw.content_text,
        paragraphs: raw.paragraphs, tables: raw.tables, images: raw.images, links: raw.links,
    });
    raw.content_normalized_sha256 = sha256(projectionText);
    raw.paragraphs_sha256 = sha256(JSON.stringify(raw.paragraphs));
    raw.tables_sha256 = sha256(JSON.stringify(raw.tables));
    raw.images_sha256 = sha256(JSON.stringify(raw.images));
    raw.links_sha256 = sha256(JSON.stringify(raw.links));
    return raw;
}

async function normalSample(story, mode) {
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.waitForFunction((feedId) => NEWSBLUR.assets && NEWSBLUR.assets.get_feed && NEWSBLUR.assets.get_feed(feedId), story.feed, { timeout: 30000 }).catch(() => {});
    await page.evaluate((feedId) => NEWSBLUR.assets.view_setting(feedId, { layout: 'split' }), story.feed);
    await page.evaluate((feedId) => NEWSBLUR.reader.open_feed(feedId, { force: true }), story.feed);
    await page.waitForFunction((feedId) => NEWSBLUR.reader.active_feed === feedId, story.feed, { timeout: 30000 });
    await page.waitForFunction((h) => !!NEWSBLUR.assets.get_story(h), story.hash, { timeout: 30000 });
    await page.evaluate(() => NEWSBLUR.reader.switch_theme('light'));
    await settleTheme();
    await page.waitForFunction(() => !document.body.classList.contains('NB-dark'), null, { timeout: 8000 });
    await page.waitForTimeout(1500);
    const title = await page.evaluate((h) => {
        const s = NEWSBLUR.assets.get_story(h);
        return s ? (s.get('story_title') || s.get('title') || '') : '';
    }, story.hash);
    await page.locator('a.story_title').filter({ hasText: title.slice(0, 24) }).first().click();
    await page.waitForFunction((h) => NEWSBLUR.reader.active_story && NEWSBLUR.reader.active_story.get('story_hash') === h, story.hash, { timeout: 15000 });
    await page.waitForTimeout(500);
    if (story.mode !== 'summary') {
        const saved = page.locator(`.NB-feed-story[data-nb-story-hash="${story.hash}"] .NB-story-content-saved`);
        if (await saved.count() && await saved.first().isVisible()) {
            await saved.first().click();
            await page.waitForFunction(() => {
                const tb = document.querySelector('.NB-story-content-toolbar');
                return tb && tb.querySelector('[data-content-mode="fulltext"][aria-pressed="true"]');
            }, null, { timeout: 8000 }).catch(() => {});
            await page.waitForTimeout(300);
        }
    }
    const selector = `.NB-feed-story[data-nb-story-hash="${story.hash}"] .NB-feed-story-content`;
    const data = await projection(selector, story.hash);
    const shots = {};
    shots['normal-1440'] = await capture(`story-${story.label}-normal`, 1440, 900);
    shots['normal-390'] = await capture(`story-${story.label}-normal`, 390, 844);
    await page.evaluate(() => NEWSBLUR.reader.switch_theme('dark'));
    await settleTheme();
    shots['normal-dark-1440'] = await capture(`story-${story.label}-normal-dark`, 1440, 900);
    const dark = await themeState();
    shots['normal-dark-390'] = await capture(`story-${story.label}-normal-dark`, 390, 844);
    await page.evaluate(() => NEWSBLUR.reader.switch_theme('light'));
    await settleTheme();
    return { ...data, mode, shots, theme: dark };
}

async function gridSample(story) {
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.reload({ waitUntil: 'domcontentloaded', timeout: 60000 });
    await page.waitForFunction(() => window.NEWSBLUR && NEWSBLUR.reader && NEWSBLUR.assets, null, { timeout: 60000 });
    await page.evaluate(() => {
        if (window.NEWSBLUR && NEWSBLUR.Preferences) NEWSBLUR.Preferences.story_fulltext_preference = 'cached';
    });
    await page.evaluate((feedId) => NEWSBLUR.assets.view_setting(feedId, { layout: 'grid' }), story.feed);
    await page.evaluate((feedId) => NEWSBLUR.reader.open_feed(feedId, { force: true }), story.feed);
    await page.waitForFunction(() => document.querySelectorAll('.NB-grid-card').length > 0, null, { timeout: 30000 });
    await page.waitForFunction((h) => !!NEWSBLUR.assets.get_story(h), story.hash, { timeout: 30000 });
    await page.evaluate((h) => NEWSBLUR.app.grid_reader.open(NEWSBLUR.assets.get_story(h)), story.hash);
    await page.waitForSelector('.NB-grid-reader-story', { timeout: 30000 });
    await page.waitForTimeout(1200);
    if (story.mode !== 'summary') {
        const saved = page.locator('.NB-grid-reader-saved-fulltext');
        if (await saved.count() && await saved.first().isVisible()) {
            await saved.first().click();
            await page.waitForFunction(() => {
                const tb = document.querySelector('.NB-grid-reader-content-toolbar');
                return tb && tb.querySelector('[data-content-mode="fulltext"][aria-pressed="true"]');
            }, null, { timeout: 8000 }).catch(() => {});
            await page.waitForTimeout(300);
        }
    }
    const data = await projection('.NB-grid-reader-story .NB-feed-story-content', story.hash);
    const shots = {};
    shots['grid-1440'] = await capture(`story-${story.label}-grid`, 1440, 900);
    shots['grid-390'] = await capture(`story-${story.label}-grid`, 390, 844);
    await page.evaluate(() => NEWSBLUR.reader.switch_theme('dark'));
    await settleTheme();
    shots['grid-dark-1440'] = await capture(`story-${story.label}-grid-dark`, 1440, 900);
    const dark = await themeState();
    shots['grid-dark-390'] = await capture(`story-${story.label}-grid-dark`, 390, 844);
    await page.evaluate(() => NEWSBLUR.reader.switch_theme('light'));
    await settleTheme();
    return { ...data, shots, theme: dark };
}

function compare(normal, grid) {
    const keys = ['story_hash', 'story_title', 'content_text', 'paragraphs', 'tables', 'images', 'links', 'content_mode'];
    const differences = [];
    for (const key of keys) {
        if (JSON.stringify(normal[key]) !== JSON.stringify(grid[key])) {
            differences.push({
                field: key,
                normal_chars: typeof normal[key] === 'string' ? normal[key].length : null,
                grid_chars: typeof grid[key] === 'string' ? grid[key].length : null,
                normal_sha256: sha256(JSON.stringify(normal[key])),
                grid_sha256: sha256(JSON.stringify(grid[key])),
            });
        }
    }
    return { equal: differences.length === 0, differences };
}

try {
    await login();
    for (const story of STORIES) {
        if (await page.locator('.NB-grid-reader-close').count()) {
            await page.locator('.NB-grid-reader-close').first().click().catch(() => {});
            await page.waitForTimeout(300);
        }
        const normal = await normalSample(story, 'normal');
        const grid = await gridSample(story);
        const item = {
            feed: story.feed, label: story.label, requested_hash: story.hash,
            normal, grid, comparison: compare(normal, grid),
        };
        result.stories.push(item);
        console.log(`${story.label}: normal=${normal.content_chars} grid=${grid.content_chars} equal=${item.comparison.equal} modes=${normal.content_mode}/${grid.content_mode}`);
    }
    fs.writeFileSync(path.join(OUT, 'identity.json'), JSON.stringify(result, null, 2));
    console.log('identity evidence written to ' + path.join(OUT, 'identity.json'));
} finally {
    await browser.close();
}
