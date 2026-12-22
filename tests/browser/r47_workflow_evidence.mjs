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
const SAVED_HASH_REQUEST = process.env.R47_SAVED_HASH || '22:baa50f';
let savedHash = SAVED_HASH_REQUEST;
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
    if (savedHash === 'first-selected') savedHash = selectedHashes[0];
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
    if (SAVED_HASH_REQUEST === 'first-saved') {
        savedHash = await page.evaluate(() => {
            const items = (window.NEWSBLUR.FulltextJobs.job && NEWSBLUR.FulltextJobs.job.items) || [];
            return (items.find((item) => item.status === 'saved') || {}).story_hash || null;
        });
        if (!savedHash) throw new Error('the batch produced no saved story to open');
    }
    await page.locator('.NB-fulltext-jobs-close-button').click();
    if ((await page.locator('.NB-fulltext-selection-filter').getAttribute('aria-pressed')) === 'true') {
        await page.locator('.NB-fulltext-selection-filter').click();
    }
    await page.waitForTimeout(300);
    const beforeOpen = await page.evaluate(() => ({
        selection_mode: document.body.classList.contains('NB-fulltext-selecting'),
        filter_pressed: document.querySelector('.NB-fulltext-selection-filter')?.getAttribute('aria-pressed') || null,
        scroll_top: document.querySelector('#story_titles')?.scrollTop ?? null,
        visible_rows: Array.from(document.querySelectorAll('.NB-story-title[data-nb-story-hash]')).filter((el) => el.offsetParent !== null).length,
    }));
    result.steps.push({ name: 'before_open_saved', at_utc: new Date().toISOString(), ...beforeOpen });

    // Open the saved story from the visible list with cached full text preferred.
    await page.evaluate(() => { NEWSBLUR.Preferences.story_fulltext_preference = 'cached'; });
    await page.waitForTimeout(500);
    await page.locator(`.NB-story-title[data-nb-story-hash="${savedHash}"]`).first().click();
    await page.waitForFunction((h) => NEWSBLUR.reader.active_story && NEWSBLUR.reader.active_story.get('story_hash') === h, savedHash, { timeout: 15000 });
    await page.waitForSelector('.NB-feed-story-content', { timeout: 30000 });
    await page.waitForFunction((h) => {
        const containers = Array.from(document.querySelectorAll(`.NB-feed-story[data-nb-story-hash="${h}"]`));
        const container = containers.find((el) => el.offsetParent !== null) || containers[0];
        const active = container?.querySelector('.NB-story-content-toolbar [aria-pressed="true"]');
        return active && /全文|Full text/.test(active.textContent || '');
    }, savedHash, { timeout: 15000 }).catch(() => {});
    await page.waitForTimeout(400);
    const saved = await page.evaluate((h) => {
        const story = NEWSBLUR.assets.get_story(h);
        const containers = Array.from(document.querySelectorAll(`.NB-feed-story[data-nb-story-hash="${h}"]`));
        const container = containers.find((el) => el.offsetParent !== null) || containers[0];
        const content = container?.querySelector('.NB-feed-story-content');
        const toolbar = container?.querySelector('.NB-story-content-toolbar');
        return {
            hash: story.get('story_hash'), title: story.get('story_title'),
            mode: toolbar?.querySelector('[aria-pressed="true"]')?.textContent.trim(),
            chars: content?.innerText.length, tables: content?.querySelectorAll('table').length,
            content_text: content ? (content.innerText || '') : null,
            containers: containers.map((el) => ({
                visible: el.offsetParent !== null,
                className: el.className,
                parent: el.parentElement ? `${el.parentElement.tagName}#${el.parentElement.id}.${el.parentElement.className}` : null,
                toolbar: !!el.querySelector('.NB-story-content-toolbar'),
                mode: el.querySelector('.NB-story-content-toolbar [aria-pressed="true"]')?.textContent.trim(),
                savedHidden: el.querySelector('.NB-story-content-saved')?.hidden,
                chars: el.querySelector('.NB-feed-story-content')?.innerText.length,
            })),
            cached: story.get('cached_fulltext'), has_original: !!story.get('original_text'),
            pref: NEWSBLUR.Preferences.story_fulltext_preference,
            title_view: !!(story.story_title_view), detail: !!(story.story_title_view && story.story_title_view.story_detail),
            detail_model_hash: story.story_title_view?.story_detail?.model?.get('story_hash') || null,
            detail_cached: story.story_title_view?.story_detail?.model?.get('cached_fulltext') || null,
            detail_mode: story.story_title_view?.story_detail?._content_mode || null,
            detail_loading: story.story_title_view?.story_detail?._content_loading ?? null,
            detail_chars: story.story_title_view?.story_detail?.$?.('.NB-feed-story-content')?.text()?.length ?? null,
        };
    }, savedHash);
    saved.content_sha256 = saved.content_text === null ? null : crypto.createHash('sha256').update(saved.content_text.replace(/\s+/g, ' ').trim()).digest('hex');
    delete saved.content_text;
    result.steps.push({ name: 'open_saved_fulltext', at_utc: new Date().toISOString(), ...saved });
    result.screenshots['saved-fulltext-1440'] = await shot('workflow-saved-fulltext', 1440, 900);

    // Light mobile sample must be captured before switching the theme.
    result.screenshots['saved-fulltext-390'] = await shot('workflow-saved-fulltext', 390, 844);
    // Dark samples of the same saved story.
    await page.evaluate(() => NEWSBLUR.reader.switch_theme('dark'));
    await settleTheme();
    result.screenshots['saved-fulltext-dark-1440'] = await shot('workflow-saved-fulltext-dark', 1440, 900);
    result.screenshots['saved-fulltext-dark-390'] = await shot('workflow-saved-fulltext-dark', 390, 844);
    await page.evaluate(() => NEWSBLUR.reader.switch_theme('light'));
    await settleTheme();

    // The split list never unmounts; returning to it must preserve filter and position.
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.waitForTimeout(300);
    const returned = await page.evaluate(() => {
        const list = document.querySelector('#story_titles');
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
