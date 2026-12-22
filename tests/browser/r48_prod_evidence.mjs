// R48 production evidence: real probe, real feeds, real full-text jobs.
// No request interception. The screenshot/identity/contrast records are for
// private delivery and contain hashes/counts rather than full article text.
import { createRequire } from 'node:module';
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const BASE_URL = (process.env.R48_BASE_URL || 'http://127.0.0.1:8091').replace(/\/$/, '');
const USERNAME = process.env.R48_USERNAME || 'r37local';
const PASSWORD = process.env.R48_PASSWORD || 'R37localpass!';
const STAGE = process.env.R48_STAGE || 'false';
const OUT = process.env.R48_EVIDENCE_DIR || ('r48-evidence/' + STAGE);
const CHROME = process.env.CHROME_PATH || '/usr/bin/chromium';
fs.mkdirSync(OUT, { recursive: true });
const browser = await chromium.launch({ executablePath: CHROME, args: ['--no-sandbox', '--disable-dev-shm-usage'] });
const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, locale: 'zh-CN', ignoreHTTPSErrors: process.env.R48_IGNORE_HTTPS === '1' });
const page = await context.newPage();
const pageErrors = [];
const jobRequests = [];
page.on('pageerror', (e) => pageErrors.push(String(e)));
page.on('request', (req) => {
    if (req.url().includes('/reader/fulltext/prepare') && req.method() === 'POST') {
        try { jobRequests.push(JSON.parse(req.postData() || '{}')); } catch (e) { jobRequests.push({ parse_error: true }); }
    }
});
const result = { stage: STAGE, base_url: BASE_URL, captured_at_utc: new Date().toISOString(), steps: [], screenshots: [], page_errors: pageErrors };
const sha = (buf) => crypto.createHash('sha256').update(buf).digest('hex');
const textSha = (text) => text === null || text === undefined ? null : sha(Buffer.from(String(text).replace(/\s+/g, ' ').trim()));

async function login() {
    await page.goto(BASE_URL + '/', { waitUntil: 'domcontentloaded', timeout: 60000 });
    if (await page.locator('input[name="login-username"]').count()) {
        await page.fill('input[name="login-username"]', USERNAME);
        await page.fill('input[name="login-password"]', PASSWORD);
        await page.locator('input[name="login-password"]').press('Enter');
    }
    await page.waitForFunction(() => window.NEWSBLUR && NEWSBLUR.reader && NEWSBLUR.assets, null, { timeout: 60000 });
}

async function settleTheme() {
    await page.waitForFunction(() => !document.body.classList.contains('NB-theme-transitioning'), null, { timeout: 8000 }).catch(() => {});
    await page.waitForTimeout(250);
}

async function setTheme(theme) {
    await page.evaluate((t) => NEWSBLUR.reader.switch_theme(t), theme);
    await settleTheme();
}

async function shot(name, width, height, meta = {}) {
    await page.setViewportSize({ width, height });
    await page.waitForTimeout(350);
    const file = path.join(OUT, `${name}-${width}.png`);
    await page.screenshot({ path: file, fullPage: false });
    const entry = {
        name, path: file, width, height, sha256: sha(fs.readFileSync(file)),
        captured_at_utc: new Date().toISOString(), theme: await page.evaluate(() => document.body.classList.contains('NB-dark') ? 'dark' : 'light'),
        ...meta
    };
    result.screenshots.push(entry);
    return entry;
}

async function openFeed(feedId, layout = 'split') {
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.evaluate(({ feedId, layout }) => {
        NEWSBLUR.assets.view_setting(feedId, { layout });
        NEWSBLUR.reader.open_feed(feedId, { force: true });
    }, { feedId, layout });
    await page.waitForFunction((id) => NEWSBLUR.reader.active_feed === id, feedId, { timeout: 30000 });
    await page.waitForSelector('.NB-story-title[data-nb-story-hash]', { timeout: 30000 });
    await page.waitForTimeout(700);
}

async function openStory(hash) {
    await page.evaluate(() => { NEWSBLUR.Preferences.story_fulltext_preference = 'cached'; });
    await page.waitForTimeout(800);
    await page.locator(`.NB-story-title[data-nb-story-hash="${hash}"]`).first().click();
    await page.waitForFunction((h) => NEWSBLUR.reader.active_story && NEWSBLUR.reader.active_story.get('story_hash') === h, hash, { timeout: 20000 });
    await page.waitForTimeout(600);
}

async function readerState(hash, scope) {
    const raw = await page.evaluate(({ hash, scope }) => {
        const story = NEWSBLUR.assets.get_story(hash);
        const containers = Array.from(document.querySelectorAll(`.NB-feed-story[data-nb-story-hash="${hash}"]`));
        const container = containers.find((el) => el.offsetParent !== null) || containers[0];
        const content = scope === 'grid'
            ? document.querySelector('.NB-grid-reader-story .NB-feed-story-content')
            : container?.querySelector('.NB-feed-story-content');
        const toolbar = scope === 'grid'
            ? document.querySelector('.NB-grid-reader-content-toolbar')
            : container?.querySelector('.NB-story-content-toolbar');
        const activeMode = toolbar?.querySelector('[aria-pressed="true"]')?.textContent.trim() || '';
        const paragraphs = content ? Array.from(content.querySelectorAll('p')).map((p) => (p.innerText || '').replace(/\s+/g, ' ').trim()).filter(Boolean) : [];
        const tableText = content ? Array.from(content.querySelectorAll('table')).map((t) => (t.innerText || '').replace(/\s+/g, ' ').trim()) : [];
        const links = content ? Array.from(content.querySelectorAll('a')).map((a) => a.getAttribute('href') || '') : [];
        const images = content ? Array.from(content.querySelectorAll('img')).map((img) => ({
            src: img.getAttribute('src') || '', rendered: img.complete && img.naturalWidth > 0, width: img.naturalWidth, height: img.naturalHeight
        })) : [];
        const original = Array.from(document.querySelectorAll('a')).find((a) => /原文|Original/.test(a.textContent || '') || /NB-story-original/.test(a.className));
        return {
            hash: story.get('story_hash'), title: story.get('story_title'), mode: activeMode,
            cached: story.get('cached_fulltext') || null, has_original: !!story.get('original_text'),
            toolbar_text: (toolbar?.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 500),
            content_chars: content ? (content.innerText || '').length : 0,
            content_html_chars: content ? content.innerHTML.length : 0,
            paragraphs: paragraphs.length, paragraph_list: paragraphs,
            tables: tableText.length, table_list: tableText,
            links: links.length, link_urls: links,
            images: images.length, images_loaded: images.filter((x) => x.rendered).length,
            image_srcs: images.map((x) => x.src),
            original_href: original ? (original.getAttribute('href') || '') : null,
            visible: !!content && content.offsetParent !== null,
            list_horizontal_overflow: document.documentElement.scrollWidth > document.documentElement.clientWidth,
            body_text: content ? (content.innerText || null) : null,
        };
    }, { hash, scope });
    raw.link_hash = textSha((raw.link_urls || []).join('\n'));
    raw.image_hash = textSha((raw.image_srcs || []).join('\n'));
    raw.paragraph_sha256 = textSha((raw.paragraph_list || []).join('\n'));
    raw.table_sha256 = textSha((raw.table_list || []).join('\n'));
    raw.body_sha256 = textSha(raw.body_text);
    delete raw.paragraph_list;
    delete raw.table_list;
    delete raw.link_urls;
    delete raw.image_srcs;
    delete raw.body_text;
    return raw;
}

function normalizeState(state) {
    return state;
}

async function contrast(hash, scope) {
    return page.evaluate(({ hash, scope }) => {
        const parse = (value) => {
            const m = String(value || '').match(/rgba?\(([^)]+)\)/);
            if (!m) return null;
            const p = m[1].split(',').map((x) => parseFloat(x.trim()));
            return { r: p[0], g: p[1], b: p[2], a: p.length > 3 ? p[3] : 1 };
        };
        const lum = (rgb) => {
            const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
            return 0.2126 * f(rgb.r) + 0.7152 * f(rgb.g) + 0.0722 * f(rgb.b);
        };
        const ratio = (a, b) => { const x = lum(a), y = lum(b); return ((Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05)); };
        const effectiveBg = (el) => {
            let node = el;
            while (node && node.nodeType === 1) {
                const bg = parse(getComputedStyle(node).backgroundColor);
                if (bg && bg.a > 0.01) return bg.a >= 0.99 ? bg : { ...bg, a: bg.a };
                node = node.parentElement;
            }
            return { r: 255, g: 255, b: 255, a: 1 };
        };
        const measure = (label, el) => {
            if (!el || !el.offsetParent) return null;
            const style = getComputedStyle(el);
            const fg = parse(style.color), bg = effectiveBg(el);
            if (!fg) return null;
            const r = ratio(fg, bg);
            const px = parseFloat(style.fontSize) || 0;
            const bold = parseInt(style.fontWeight, 10) >= 700 || style.fontWeight === 'bold';
            return { label, ratio: Math.round(r * 100) / 100, font_px: px, bold,
                     required: (px >= 24 || (px >= 18.66 && bold)) ? 3 : 4.5,
                     fg: style.color, bg: getComputedStyle(el).backgroundColor };
        };
        let root = document;
        if (scope === 'grid') {
            root = document.querySelector('.NB-grid-reader-story') || document;
        } else {
            const container = Array.from(document.querySelectorAll(`.NB-feed-story[data-nb-story-hash="${hash}"]`)).find((el) => el.offsetParent !== null);
            root = container || document;
        }
        const candidates = [
            ['paragraph', root.querySelector('.NB-feed-story-content p, .NB-grid-reader-content p')],
            ['content', root.querySelector('.NB-feed-story-content, .NB-grid-reader-content')],
            ['toolbar', root.querySelector('.NB-story-content-toolbar, .NB-grid-reader-content-toolbar')],
            ['status', root.querySelector('.NB-story-content-status, .NB-grid-reader-content-status')],
            ['title', root.querySelector('.NB-story-title a, .NB-grid-reader-title')],
        ];
        return candidates.map(([label, el]) => measure(label, el)).filter(Boolean);
    }, { hash, scope });
}

async function openSelectionAndSelect(feedId, wanted, maxSelect = 5, showAll = false) {
    await openFeed(feedId, 'split');
    await page.locator('.NB-toolbar-fulltext-prepare').first().click();
    await page.waitForSelector('#NB-fulltext-selection-bar:not([hidden])', { timeout: 10000 });
    await page.waitForTimeout(300);
    result.default_filter = await page.evaluate(() => {
        const rows = Array.from(document.querySelectorAll('.NB-story-title[data-nb-story-hash]'));
        const visible = rows.filter((el) => el.offsetParent !== null && el.closest('.NB-feed-story')?.offsetParent !== null);
        const states = {};
        for (const el of visible) states[el.getAttribute('data-fulltext-state') || 'none'] = (states[el.getAttribute('data-fulltext-state') || 'none'] || 0) + 1;
        return {
            feed: NEWSBLUR.reader.active_feed,
            filter_pressed: document.querySelector('.NB-fulltext-selection-filter')?.getAttribute('aria-pressed') || null,
            rows_total: rows.length,
            rows_visible: visible.length,
            visible_states: states,
            enabled_checkboxes: document.querySelectorAll('.NB-fulltext-select:not(:disabled)').length,
        };
    });
    if (process.env.R48_FILTER_SHOT === '1') {
        await shot('default-filter', 1440, 900, { mode: 'selection-default', feed: feedId });
    }
    if (showAll && (await page.locator('.NB-fulltext-selection-filter').getAttribute('aria-pressed')) === 'true') {
        await page.locator('.NB-fulltext-selection-filter').click();
        await page.waitForTimeout(300);
    }
    const selected = [];
    if (wanted) {
        for (const hash of wanted) {
            const cb = page.locator(`.NB-fulltext-select[value="${hash}"]:not(:disabled)`);
            if (await cb.count()) { await cb.first().check(); selected.push(hash); }
        }
    } else {
        const enabled = page.locator('.NB-fulltext-select:not(:disabled)');
        const n = Math.min(maxSelect, await enabled.count());
        for (let i = 0; i < n; i += 1) {
            const cb = enabled.nth(i);
            const hash = await cb.getAttribute('value');
            await cb.check();
            if (hash) selected.push(hash);
        }
    }
    return selected;
}

async function startJobAndWait() {
    const before = jobRequests.length;
    await page.locator('.NB-fulltext-selection-start').click();
    await page.waitForSelector('#NB-fulltext-jobs-overlay:not([hidden])', { timeout: 15000 });
    await page.waitForFunction(() => {
        const job = window.NEWSBLUR && NEWSBLUR.FulltextJobs && NEWSBLUR.FulltextJobs.job;
        return job && !['queued', 'running'].includes(job.state) && (job.items || []).length > 0;
    }, null, { timeout: 300000 });
    await page.waitForTimeout(500);
    const job = await page.evaluate(() => ({
        summary: document.querySelector('.NB-fulltext-jobs-status')?.textContent || '',
        items: Array.from(document.querySelectorAll('.NB-fulltext-job-item')).map((el) => ({
            text: (el.innerText || '').replace(/\s+/g, ' ').slice(0, 500),
            status: el.getAttribute('data-status') || (el.className.match(/NB-fulltext-job-[\w-]+/) || [''])[0],
        })),
        model_items: (window.NEWSBLUR.FulltextJobs.job && NEWSBLUR.FulltextJobs.job.items) || [],
    }));
    return { job, request: jobRequests[before] || null };
}

try {
    await login();
    await setTheme('light');
    if (STAGE === 'false') {
        const hash = process.env.R48_FALSE_HASH || '11:1de09c';
        await openFeed(11, 'split');
        const rows = await page.evaluate((h) => {
            const el = document.querySelector(`.NB-story-title[data-nb-story-hash="${h}"]`);
            return el ? { state: el.getAttribute('data-fulltext-state'), badge: (el.querySelector('.NB-story-fulltext-state')?.textContent || '').trim() } : null;
        }, hash);
        result.steps.push({ name: 'list_after_cleanup', rows, hash });
        await openStory(hash);
        const state = normalizeState(await readerState(hash, 'split'));
        result.steps.push({ name: 'opened_after_cleanup', state, contrast: await contrast(hash, 'split') });
        result.primary = state;
        await shot('false-rss', 1440, 900, { hash, mode: state.mode });
        await shot('false-rss', 390, 844, { hash, mode: state.mode });
        await shot('false-rss', 1280, 800, { hash, mode: state.mode });
        await shot('false-rss', 1920, 1000, { hash, mode: state.mode });
        await shot('false-rss', 320, 700, { hash, mode: state.mode });
        await setTheme('dark');
        await shot('false-rss-dark', 1440, 900, { hash, mode: state.mode });
        await shot('false-rss-dark', 390, 844, { hash, mode: state.mode });
        await shot('false-rss-dark', 320, 700, { hash, mode: state.mode });
    } else if (STAGE === 'normal') {
        const wanted = (process.env.R48_NORMAL_HASHES || '1:7a602a').split(',').filter(Boolean);
        const selected = await openSelectionAndSelect(1, wanted, 1);
        result.selected = selected;
        const { job, request } = await startJobAndWait();
        result.steps.push({ name: 'normal_job', request, job, job_requests: jobRequests.slice() });
        const saved = (job.model_items || []).find((i) => i.status === 'saved') || (job.model_items || []).find((i) => i.status === 'existing_fulltext');
        if (!saved) throw new Error('normal job produced no readable full text');
        result.saved_hash = saved.story_hash;
        await page.locator('.NB-fulltext-jobs-close-button').click();
        await page.waitForTimeout(300);
        result.steps.push({ name: 'return_to_list', state: await page.evaluate(() => ({
            filter_pressed: document.querySelector('.NB-fulltext-selection-filter')?.getAttribute('aria-pressed') || null,
            selected_count: document.querySelector('.NB-fulltext-selection-count')?.textContent?.trim() || null,
            selection_mode: document.body.classList.contains('NB-fulltext-selecting'),
            scroll_top: document.querySelector('#story_titles')?.scrollTop ?? null,
            active_story: NEWSBLUR.reader.active_story ? NEWSBLUR.reader.active_story.get('story_hash') : null,
        })) });
        await shot('return-filter', 1440, 900, { mode: 'selection-filter' });
        await shot('return-filter', 390, 844, { mode: 'selection-filter' });
        await page.setViewportSize({ width: 1440, height: 900 });
        await page.waitForTimeout(200);
        if ((await page.locator('.NB-fulltext-selection-filter').getAttribute('aria-pressed')) === 'true') {
            await page.locator('.NB-fulltext-selection-filter').click();
            await page.waitForTimeout(300);
        }
        if (await page.locator('.NB-fulltext-selection-exit').count()) {
            await page.locator('.NB-fulltext-selection-exit').click();
            await page.waitForTimeout(300);
        }
        await page.waitForTimeout(800);
        await openFeed(1, 'split');
        await page.waitForTimeout(800);
        await page.evaluate(() => { if (NEWSBLUR.Preferences) NEWSBLUR.Preferences.story_fulltext_preference = 'cached'; });
        await openStory(saved.story_hash);
        result.saved_control_clicked = await page.evaluate((h) => {
            const c = document.querySelector(`.NB-feed-story[data-nb-story-hash="${h}"] .NB-story-content-saved`);
            if (!c || c.hidden || c.disabled) return false;
            c.click();
            return true;
        }, saved.story_hash);
        await page.waitForTimeout(1500);
        result.normal_debug = await page.evaluate((h) => {
            const s = NEWSBLUR.assets.get_story(h);
            const act = NEWSBLUR.reader.active_story;
            const containers = Array.from(document.querySelectorAll(`.NB-feed-story[data-nb-story-hash="${h}"]`));
            return {
                orig: !!s.get('original_text'), active_orig: !!act?.get('original_text'),
                active_same: act === s, view_mode: s.story_view?._content_mode, loading: s.story_view?._content_loading,
                selected: s.get('selected'), selection_mode: document.body.classList.contains('NB-fulltext-selecting'),
                containers: containers.map((el) => ({ visible: el.offsetParent !== null, mode: el.querySelector('.NB-story-content-toolbar [aria-pressed="true"]')?.textContent, savedHidden: el.querySelector('.NB-story-content-saved')?.hidden })),
                status: document.querySelector('.NB-story-content-status:not([hidden])')?.textContent || '',
            };
        }, saved.story_hash);
        await page.waitForFunction((h) => {
            const c = document.querySelector(`.NB-feed-story[data-nb-story-hash="${h}"]`);
            return c && /全文|Full text/.test(c.querySelector('.NB-story-content-toolbar [aria-pressed="true"]')?.textContent || '');
        }, saved.story_hash, { timeout: 20000 }).catch(() => {});
        await page.waitForTimeout(500);
        const normal = normalizeState(await readerState(saved.story_hash, 'split'));
        normal.contrast = await contrast(saved.story_hash, 'split');
        result.steps.push({ name: 'normal_saved', state: normal });
        await shot('normal-fulltext', 1440, 900, { hash: saved.story_hash, mode: normal.mode });
        await shot('normal-fulltext', 390, 844, { hash: saved.story_hash, mode: normal.mode });
        await shot('normal-fulltext', 1280, 800, { hash: saved.story_hash, mode: normal.mode });
        await shot('normal-fulltext', 1920, 1000, { hash: saved.story_hash, mode: normal.mode });
        await shot('normal-fulltext', 320, 700, { hash: saved.story_hash, mode: normal.mode });
        await setTheme('dark');
        const normalDark = await contrast(saved.story_hash, 'split');
        result.steps.push({ name: 'normal_saved_dark_contrast', contrast: normalDark });
        await shot('normal-fulltext-dark', 1440, 900, { hash: saved.story_hash, mode: normal.mode });
        await shot('normal-fulltext-dark', 390, 844, { hash: saved.story_hash, mode: normal.mode });
        await shot('normal-fulltext-dark', 320, 700, { hash: saved.story_hash, mode: normal.mode });
        await setTheme('light');

        // Grid reader on the same story and viewport.
        await page.setViewportSize({ width: 1440, height: 900 });
        await page.reload({ waitUntil: 'domcontentloaded', timeout: 60000 });
        await page.waitForFunction(() => window.NEWSBLUR && NEWSBLUR.reader && NEWSBLUR.assets, null, { timeout: 60000 });
        await page.evaluate(() => { if (NEWSBLUR.Preferences) NEWSBLUR.Preferences.story_fulltext_preference = 'cached'; });
        await page.evaluate((feedId) => NEWSBLUR.assets.view_setting(feedId, { layout: 'grid' }), 1);
        await page.evaluate((feedId) => NEWSBLUR.reader.open_feed(feedId, { force: true }), 1);
        await page.waitForFunction(() => document.querySelectorAll('.NB-grid-card').length > 0, null, { timeout: 30000 });
        await page.waitForFunction((h) => !!NEWSBLUR.assets.get_story(h), saved.story_hash, { timeout: 30000 });
        await page.evaluate((h) => NEWSBLUR.app.grid_reader.open(NEWSBLUR.assets.get_story(h)), saved.story_hash);
        await page.waitForSelector('.NB-grid-reader-story', { timeout: 30000 });
        await page.waitForTimeout(1000);
        if (await page.locator('.NB-grid-reader-saved-fulltext').count() && await page.locator('.NB-grid-reader-saved-fulltext').first().isVisible()) {
            await page.locator('.NB-grid-reader-saved-fulltext').first().click();
        }
        await page.waitForFunction((h) => {
            const story = NEWSBLUR.app.grid_reader && NEWSBLUR.app.grid_reader.story;
            const toolbar = document.querySelector('.NB-grid-reader-content-toolbar');
            return story && story.get('story_hash') === h && toolbar &&
                /全文|Full text/.test(toolbar.querySelector('[aria-pressed="true"]')?.textContent || '');
        }, saved.story_hash, { timeout: 20000 }).catch(() => {});
        await page.waitForTimeout(700);
        const grid = normalizeState(await readerState(saved.story_hash, 'grid'));
        grid.contrast = await contrast(saved.story_hash, 'grid');
        result.steps.push({ name: 'grid_saved', state: grid });
        result.comparison = {
            paragraph_equal: normal.paragraph_sha256 === grid.paragraph_sha256,
            table_equal: normal.table_sha256 === grid.table_sha256,
            link_equal: normal.link_hash === grid.link_hash,
            image_equal: normal.image_hash === grid.image_hash,
            normal_counts: { paragraphs: normal.paragraphs, tables: normal.tables, links: normal.links, images: normal.images },
            grid_counts: { paragraphs: grid.paragraphs, tables: grid.tables, links: grid.links, images: grid.images },
            global_horizontal_overflow: { normal: normal.list_horizontal_overflow, grid: grid.list_horizontal_overflow },
        };
        await shot('grid-fulltext', 1440, 900, { hash: saved.story_hash, mode: grid.mode });
        await shot('grid-fulltext', 1280, 800, { hash: saved.story_hash, mode: grid.mode });
        await shot('grid-fulltext', 1920, 1000, { hash: saved.story_hash, mode: grid.mode });
        await shot('grid-fulltext', 390, 844, { hash: saved.story_hash, mode: grid.mode });
        await shot('grid-fulltext', 320, 700, { hash: saved.story_hash, mode: grid.mode });
        await setTheme('dark');
        result.steps.push({ name: 'grid_saved_dark_contrast', contrast: await contrast(saved.story_hash, 'grid') });
        await shot('grid-fulltext-dark', 1440, 900, { hash: saved.story_hash, mode: grid.mode });
        await shot('grid-fulltext-dark', 390, 844, { hash: saved.story_hash, mode: grid.mode });
        await shot('grid-fulltext-dark', 320, 700, { hash: saved.story_hash, mode: grid.mode });
    } else if (STAGE === 'filter') {
        const feedId = Number(process.env.R48_MIXED_FEED || 15);
        result.selected = await openSelectionAndSelect(feedId, [], 0, false);
        result.selection_rects = [];
        for (const [width, height] of [[1440, 900], [390, 844], [320, 700]]) {
            await page.setViewportSize({ width, height });
            await page.waitForTimeout(150);
            result.selection_rects.push(await page.evaluate(() => {
                const bar = document.querySelector('#NB-fulltext-selection-bar');
                const r = bar ? bar.getBoundingClientRect() : null;
                return {
                    viewport: [window.innerWidth, window.innerHeight],
                    bar_left: r?.left, bar_right: r?.right, bar_width: r?.width,
                    bar_horizontal_overflow: r ? (r.left < 0 || r.right > window.innerWidth) : null,
                    page_horizontal_overflow: document.documentElement.scrollWidth > document.documentElement.clientWidth,
                };
            }));
        }
        await shot('default-filter', 1440, 900, { mode: 'selection-default', feed: feedId });
        await shot('default-filter', 390, 844, { mode: 'selection-default', feed: feedId });
        await shot('default-filter', 320, 700, { mode: 'selection-default', feed: feedId });
    } else if (STAGE === 'mixed') {
        const wanted = (process.env.R48_MIXED_HASHES || '').split(',').filter(Boolean);
        const selected = await openSelectionAndSelect(Number(process.env.R48_MIXED_FEED || 15), wanted.length ? wanted : null, 5, true);
        result.selected = selected;
        const { job, request } = await startJobAndWait();
        result.steps.push({ name: 'mixed_job', request, job, job_requests: jobRequests.slice() });
        result.mixed_items = job.model_items || [];
        const first_saved = (job.model_items || []).find((i) => i.status === 'saved' || i.status === 'existing_fulltext');
        if (first_saved) result.saved_hash = first_saved.story_hash;
        await shot('mixed-result', 1440, 900, { mode: 'job-overlay' });
        await shot('mixed-result', 390, 844, { mode: 'job-overlay' });
        await shot('mixed-result', 320, 700, { mode: 'job-overlay' });
        result.overlay_rects = [];
        for (const [width, height] of [[1440, 900], [390, 844], [320, 700]]) {
            await page.setViewportSize({ width, height });
            await page.waitForTimeout(150);
            result.overlay_rects.push(await page.evaluate(() => {
                const el = document.querySelector('.NB-fulltext-jobs-dialog');
                const r = el ? el.getBoundingClientRect() : null;
                return { viewport: [window.innerWidth, window.innerHeight], left: r?.left, right: r?.right, top: r?.top, bottom: r?.bottom, width: r?.width, height: r?.height, horizontal_overflow: r ? (r.left < 0 || r.right > window.innerWidth) : null };
            }));
        }
        await page.setViewportSize({ width: 1440, height: 900 });
        await page.waitForTimeout(200);
        await page.evaluate(() => { window.confirm = () => true; });
        await page.waitForTimeout(12000);
        const beforeRetry = jobRequests.length;
        if (await page.locator('.NB-fulltext-jobs-retry-all').count()) {
            await page.locator('.NB-fulltext-jobs-retry-all').first().click();
            await page.waitForTimeout(700);
            result.retry_request = jobRequests[beforeRetry] || null;
            await page.waitForFunction(() => {
                const job = window.NEWSBLUR && NEWSBLUR.FulltextJobs && NEWSBLUR.FulltextJobs.job;
                return job && !['queued', 'running'].includes(job.state) && (job.items || []).length > 0;
            }, null, { timeout: 240000 }).catch(() => {});
            await page.waitForTimeout(500);
            result.retry_status = await page.locator('.NB-fulltext-jobs-status').innerText().catch(() => '');
            result.retry_items_snapshot = await page.evaluate(() => (window.NEWSBLUR.FulltextJobs.job && NEWSBLUR.FulltextJobs.job.items) || []);
            result.steps.push({ name: 'retry_failed', retry_request: result.retry_request, retry_status: result.retry_status });
            await shot('mixed-retry', 1440, 900, { mode: 'job-overlay' });
            await shot('mixed-retry', 390, 844, { mode: 'job-overlay' });
            await shot('mixed-retry', 320, 700, { mode: 'job-overlay' });
        } else {
            result.steps.push({ name: 'retry_failed', note: 'no retry button visible' });
        }
        if (first_saved) {
            await page.locator('.NB-fulltext-jobs-close-button').click();
            await page.waitForTimeout(300);
            if (await page.locator('.NB-fulltext-selection-exit').count()) {
                await page.locator('.NB-fulltext-selection-exit').click();
                await page.waitForTimeout(300);
            }
            await openStory(first_saved.story_hash);
            const state = normalizeState(await readerState(first_saved.story_hash, 'split'));
            result.steps.push({ name: 'open_saved_from_mixed', state });
            await shot('mixed-saved-fulltext', 1440, 900, { hash: first_saved.story_hash, mode: state.mode });
        }
    } else {
        throw new Error('unknown R48_STAGE');
    }
    result.job_requests = jobRequests;
    fs.writeFileSync(path.join(OUT, STAGE + '.json'), JSON.stringify(result, null, 2));
    console.log('wrote ' + path.join(OUT, STAGE + '.json'));
    console.log(JSON.stringify({ stage: STAGE, selected: result.selected, saved: result.saved_hash, screenshots: result.screenshots.length, errors: pageErrors.length, comparison: result.comparison || null }, null, 2));
} finally {
    await browser.close();
}
