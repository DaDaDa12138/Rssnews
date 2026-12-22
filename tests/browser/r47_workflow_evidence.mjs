// R47 production workflow evidence: real user, real feed, real bounded job.
// No request interception: the job below is the server's actual queue.
import { createRequire } from 'node:module';
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const BASE_URL = (process.env.R47_BASE_URL || 'http://127.0.0.1:8091').replace(/\/$/, '');
const USERNAME = process.env.R47_USERNAME || 'r37local';
const PASSWORD = process.env.R47_PASSWORD || 'R37localpass!';
const OUT = process.env.R47_EVIDENCE_DIR || 'r47-evidence/workflow';
const FEED_ID = Number(process.env.R47_FEED_ID || 22);
const SAVED_HASH = process.env.R47_SAVED_HASH || '22:baa50f';
const MAX_SELECT = Number(process.env.R47_MAX_SELECT || 5);
const CHROME = process.env.CHROME_PATH || '/usr/bin/chromium';
fs.mkdirSync(OUT, { recursive: true });
const browser = await chromium.launch({ executablePath: CHROME, args: ['--no-sandbox', '--disable-dev-shm-usage'] });
const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, locale: 'zh-CN', ignoreHTTPSErrors: process.env.R47_IGNORE_HTTPS === '1' });
const page = await context.newPage();
const pageErrors = [];
page.on('pageerror', (e) => pageErrors.push(String(e)));
const result = { base_url: BASE_URL, captured_at_utc: new Date().toISOString(), steps: [], page_errors: pageErrors };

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

async function shot(name, width = 1440, height = 900) {
    await page.setViewportSize({ width, height });
    await page.waitForTimeout(300);
    const file = path.join(OUT, `${name}-${width}.png`);
    await page.screenshot({ path: file, fullPage: false });
    return { width, height, path: file, sha256: crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex') };
}

async function rows() {
    return page.evaluate(() => Array.from(document.querySelectorAll('.NB-story-title[data-nb-story-hash]')).map((el) => ({
        hash: el.getAttribute('data-nb-story-hash'),
        state: el.getAttribute('data-fulltext-state'),
        badge: (el.querySelector('.NB-story-fulltext-state')?.textContent || '').trim(),
        visible: !!el.offsetParent,
    })));
}

try {
    await login();
    await page.evaluate((feedId) => {
        NEWSBLUR.assets.view_setting(feedId, { layout: 'split' });
        NEWSBLUR.reader.open_feed(feedId, { force: true });
    }, FEED_ID);
    await page.waitForFunction((feedId) => NEWSBLUR.reader.active_feed === feedId, FEED_ID, { timeout: 30000 });
    await page.waitForSelector('.NB-story-title[data-nb-story-hash]', { timeout: 30000 });
    await page.waitForTimeout(800);
    const initial = await rows();
    result.steps.push({ name: 'initial_story_states', at_utc: new Date().toISOString(), rows: initial, counts: {
        saved: initial.filter((r) => r.state === 'saved').length,
        summary: initial.filter((r) => r.state === 'summary').length,
        failed: initial.filter((r) => r.state === 'failed').length,
    }});
    result.screenshots = { 'initial-1440': await shot('workflow-initial', 1440, 900) };

    await page.locator('.NB-toolbar-fulltext-prepare').first().click();
    await page.waitForSelector('#NB-fulltext-selection-bar:not([hidden])', { timeout: 10000 });
    const filterBefore = await page.evaluate(() => {
        const bar = document.querySelector('#NB-fulltext-selection-bar');
        const all = Array.from(document.querySelectorAll('.NB-story-title[data-nb-story-hash]'));
        return {
            pressed: bar.querySelector('.NB-fulltext-selection-filter')?.getAttribute('aria-pressed'),
            label: bar.querySelector('.NB-fulltext-selection-filter')?.textContent.trim(),
            visible_states: all.filter((el) => el.offsetParent !== null).map((el) => el.getAttribute('data-fulltext-state')),
            hidden: all.filter((el) => el.offsetParent === null).length,
            visible_hashes: all.filter((el) => el.offsetParent !== null).map((el) => el.getAttribute('data-nb-story-hash')),
        };
    });
    result.steps.push({ name: 'selection_default_unprepared_filter', at_utc: new Date().toISOString(), ...filterBefore });
    result.screenshots['selection-filter-1440'] = await shot('workflow-selection-filter', 1440, 900);

    const enabled = page.locator('.NB-fulltext-select:not(:disabled)');
    const enabledCount = await enabled.count();
    const selectedHashes = [];
    for (let i = 0; i < Math.min(MAX_SELECT, enabledCount); i += 1) {
        const cb = enabled.nth(i);
        const hash = await cb.getAttribute('value');
        if (hash && !selectedHashes.includes(hash)) {
            await cb.check();
            selectedHashes.push(hash);
        }
    }
    result.steps.push({ name: 'select_unprepared_batch', at_utc: new Date().toISOString(), selected_hashes: selectedHashes, count: selectedHashes.length, start_disabled: await page.locator('.NB-fulltext-selection-start').isDisabled() });
    result.screenshots['selected-1440'] = await shot('workflow-selected', 1440, 900);

    await page.locator('.NB-fulltext-selection-start').click();
    await page.waitForSelector('#NB-fulltext-jobs-overlay:not([hidden])', { timeout: 15000 });
    const jobStart = new Date().toISOString();
    await page.waitForFunction(() => {
        const status = document.querySelector('.NB-fulltext-jobs-status')?.textContent || '';
        return /完成|Completed|失败|Failed/.test(status) && document.querySelectorAll('.NB-fulltext-job-item').length > 0;
    }, null, { timeout: 240000 });
    const job = await page.evaluate(() => ({
        summary: document.querySelector('.NB-fulltext-jobs-status')?.textContent || '',
        items: Array.from(document.querySelectorAll('.NB-fulltext-job-item')).map((el) => ({
            text: (el.innerText || '').slice(0, 400),
            status: el.getAttribute('data-status') || el.className,
        })),
        states: Array.from(document.querySelectorAll('.NB-story-title[data-nb-story-hash]')).map((el) => ({
            hash: el.getAttribute('data-nb-story-hash'),
            state: el.getAttribute('data-fulltext-state'),
            badge: (el.querySelector('.NB-story-fulltext-state')?.textContent || '').trim(),
        })),
    }));
    result.steps.push({ name: 'job_terminal', started_at_utc: jobStart, at_utc: new Date().toISOString(), ...job });
    result.screenshots['job-terminal-1440'] = await shot('workflow-job-terminal', 1440, 900);
    await page.locator('.NB-fulltext-jobs-close-button').click();
    // The job kept selection mode and its filter. Switch to all so the saved
    // row is visible, then record the position before opening it.
    if ((await page.locator('.NB-fulltext-selection-filter').getAttribute('aria-pressed')) === 'true') {
        await page.locator('.NB-fulltext-selection-filter').click();
    }
    await page.evaluate(() => {
        const list = document.querySelector('.NB-storytitles');
        if (list) list.scrollTop = 160;
    });
    await page.waitForTimeout(200);
    const beforeOpen = await page.evaluate(() => ({
        selection_mode: document.body.classList.contains('NB-fulltext-selecting'),
        filter_pressed: document.querySelector('.NB-fulltext-selection-filter')?.getAttribute('aria-pressed') || null,
        scroll_top: document.querySelector('.NB-storytitles')?.scrollTop ?? null,
        visible_rows: Array.from(document.querySelectorAll('.NB-story-title[data-nb-story-hash]')).filter((el) => el.offsetParent !== null).length,
    }));
    result.steps.push({ name: 'before_open_saved', at_utc: new Date().toISOString(), ...beforeOpen });

    // Open the saved story's real cached full text in the normal reader.
    await page.locator(`.NB-story-title[data-nb-story-hash="${SAVED_HASH}"]`).first().click();
    await page.waitForFunction((h) => NEWSBLUR.reader.active_story && NEWSBLUR.reader.active_story.get('story_hash') === h, SAVED_HASH, { timeout: 15000 });
    await page.waitForSelector('.NB-feed-story-content', { timeout: 30000 });
    await page.waitForTimeout(800);
    const savedButton = page.locator('.NB-story-content-saved');
    if (await savedButton.count() && await savedButton.first().isVisible()) await savedButton.first().click();
    await page.waitForTimeout(1000);
    const saved = await page.evaluate((h) => {
        const story = NEWSBLUR.assets.get_story(h);
        const content = document.querySelector(`.NB-feed-story[data-nb-story-hash="${h}"] .NB-feed-story-content`);
        const toolbar = document.querySelector(`.NB-feed-story[data-nb-story-hash="${h}"] .NB-story-content-toolbar`);
        return {
            hash: story.get('story_hash'), title: story.get('story_title'),
            mode: toolbar?.querySelector('[aria-pressed="true"]')?.textContent.trim(),
            chars: content?.innerText.length, tables: content?.querySelectorAll('table').length,
            content_text: content ? (content.innerText || '') : null,
        };
    }, SAVED_HASH);
    saved.content_sha256 = saved.content_text === null ? null : crypto.createHash('sha256').update(saved.content_text.replace(/\s+/g, ' ').trim()).digest('hex');
    delete saved.content_text;
    result.steps.push({ name: 'open_saved_fulltext', at_utc: new Date().toISOString(), ...saved });
    result.screenshots['saved-fulltext-1440'] = await shot('workflow-saved-fulltext', 1440, 900);

    // Dark and mobile samples of the same saved story.
    await page.evaluate(() => NEWSBLUR.reader.switch_theme('dark'));
    await settleTheme();
    result.screenshots['saved-fulltext-dark-1440'] = await shot('workflow-saved-fulltext-dark', 1440, 900);
    result.screenshots['saved-fulltext-390'] = await shot('workflow-saved-fulltext', 390, 844);
    result.screenshots['saved-fulltext-dark-390'] = await shot('workflow-saved-fulltext-dark', 390, 844);
    await page.evaluate(() => NEWSBLUR.reader.switch_theme('light'));
    await settleTheme();

    // The split list never unmounts; returning to it must preserve filter and position.
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.waitForTimeout(300);
    const returned = await page.evaluate(() => {
        const list = document.querySelector('.NB-storytitles');
        return {
            selection_mode: document.body.classList.contains('NB-fulltext-selecting'),
            filter_pressed: document.querySelector('.NB-fulltext-selection-filter')?.getAttribute('aria-pressed') || null,
            visible_rows: Array.from(document.querySelectorAll('.NB-story-title[data-nb-story-hash]')).filter((el) => el.offsetParent !== null).length,
            scroll_top: list ? list.scrollTop : null,
            active_story: NEWSBLUR.reader.active_story ? NEWSBLUR.reader.active_story.get('story_hash') : null,
        };
    });
    result.steps.push({ name: 'return_to_list', at_utc: new Date().toISOString(), ...returned });
    result.screenshots['returned-1440'] = await shot('workflow-returned', 1440, 900);

    fs.writeFileSync(path.join(OUT, 'workflow.json'), JSON.stringify(result, null, 2));
    console.log('workflow evidence written to ' + path.join(OUT, 'workflow.json'));
    console.log(JSON.stringify({ selected: selectedHashes.length, job_summary: job.summary, saved_mode: saved.mode, saved_chars: saved.chars }));
} finally {
    await browser.close();
}
