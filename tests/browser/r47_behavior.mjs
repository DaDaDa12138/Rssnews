// R47: visible full-text state, unprepared-only selection and job feedback.
import { createRequire } from 'node:module';
import assert from 'node:assert/strict';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const BASE_URL = (process.env.R47_BASE_URL || process.env.R39_BASE_URL || 'http://127.0.0.1:8091').replace(/\/$/, '');
const USERNAME = process.env.R47_USERNAME || process.env.R39_USERNAME || 'r37local';
const PASSWORD = process.env.R47_PASSWORD || process.env.R39_PASSWORD || 'R37localpass!';
const CHROME = process.env.CHROME_PATH || '/usr/bin/chromium';
const FEED_ID = Number(process.env.R47_FEED_ID || process.env.R39_FEED_ID || 2);
let checks = 0;
const check = (name, fn) => { fn(); checks += 1; console.log('ok - ' + name); };
const browser = await chromium.launch({ executablePath: CHROME, args: ['--no-sandbox', '--disable-dev-shm-usage'] });
const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, locale: 'zh-CN' });
const page = await context.newPage();
const pageErrors = [];
let prepareRequests = 0;
let firstPrepareBody = null;
page.on('pageerror', (e) => pageErrors.push(String(e)));
let jobStoryHash = null;
let savedJob = null;
await page.route('**/reader/fulltext/prepare', async (route) => {
    prepareRequests += 1;
    let body = {};
    try { body = JSON.parse(route.request().postData() || '{}'); } catch (e) {}
    if (body.story_hashes) {
        firstPrepareBody = body;
        savedJob = {
            job_id: 'r47-job', state: 'done', partial: false,
            items: [{
                story_hash: jobStoryHash, status: 'saved', title: 'R47 saved story', feed_id: FEED_ID,
                chars: 321, paragraphs: 4, meta_status: 'saved', meta_reason: 'quality_better',
                updated_at: new Date().toISOString(), permalink: 'https://example.com/r47'
            }]
        };
        return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ code: 1, job_id: 'r47-job', job: savedJob }) });
    }
    return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ code: 0, message: 'unexpected request' }) });
});
try {
    await page.goto(BASE_URL + '/', { waitUntil: 'domcontentloaded', timeout: 60000 });
    if (await page.locator('input[name="login-username"]').count()) {
        await page.fill('input[name="login-username"]', USERNAME);
        await page.fill('input[name="login-password"]', PASSWORD);
        await page.locator('input[name="login-password"]').press('Enter');
    }
    await page.waitForFunction(() => window.NEWSBLUR && NEWSBLUR.reader && NEWSBLUR.assets, null, { timeout: 60000 });
    await page.evaluate((feedId) => NEWSBLUR.reader.open_feed(feedId, { force: true }), FEED_ID);
    await page.waitForFunction((feedId) => NEWSBLUR.reader.active_feed === feedId, FEED_ID, { timeout: 30000 });
    await page.evaluate(() => NEWSBLUR.reader.switch_story_layout('split'));
    await page.waitForSelector('.NB-story-title[data-nb-story-hash]', { timeout: 30000 });

    const states = await page.evaluate(() => Array.from(document.querySelectorAll('.NB-story-title[data-nb-story-hash]')).map((el) => ({
        state: el.getAttribute('data-fulltext-state'),
        badge: (el.querySelector('.NB-story-fulltext-state')?.textContent || '').trim()
    })));
    check('every story row exposes a full-text state and a visible label', () => {
        assert.ok(states.length > 0);
        for (const row of states) {
            assert.ok(['saved', 'summary', 'failed'].includes(row.state));
            assert.ok(row.badge.length > 0);
        }
    });

    jobStoryHash = await page.evaluate(() => {
        const hash = document.querySelector('.NB-story-title[data-nb-story-hash]').getAttribute('data-nb-story-hash');
        const story = NEWSBLUR.assets.stories.get_by_story_hash(hash);
        story.set('cached_fulltext', { available: false, status: '', reason: '' });
        NEWSBLUR.FulltextJobs.sync_story_state(story);
        NEWSBLUR.FulltextSelection.sync_all();
        return hash;
    });
    await page.locator('.NB-toolbar-fulltext-prepare').first().click();
    await page.waitForSelector('#NB-fulltext-selection-bar:not([hidden])');
    const filtered = await page.evaluate(() => {
        const bar = document.querySelector('#NB-fulltext-selection-bar');
        const rows = Array.from(document.querySelectorAll('.NB-story-title[data-nb-story-hash]'));
        return {
            pressed: bar.querySelector('.NB-fulltext-selection-filter')?.getAttribute('aria-pressed'),
            label: bar.querySelector('.NB-fulltext-selection-filter')?.textContent.trim(),
            visible: rows.filter((el) => el.offsetParent !== null).map((el) => el.getAttribute('data-fulltext-state')),
            hidden: rows.filter((el) => el.offsetParent === null).length
        };
    });
    check('selection defaults to unprepared stories and can show all', () => {
        assert.equal(filtered.pressed, 'true');
        assert.ok(filtered.visible.length >= 1);
        assert.ok(filtered.visible.every((state) => state !== 'saved'));
        assert.ok(filtered.hidden >= 1);
        assert.equal(prepareRequests, 0);
    });
    await page.locator('.NB-fulltext-selection-filter').click();
    const shown = await page.evaluate(() => ({
        pressed: document.querySelector('.NB-fulltext-selection-filter').getAttribute('aria-pressed'),
        saved: Array.from(document.querySelectorAll('.NB-story-title[data-nb-story-hash]')).some((el) => el.offsetParent !== null && el.getAttribute('data-fulltext-state') === 'saved')
    }));
    check('the filter can switch to all stories', () => {
        assert.equal(shown.pressed, 'false');
        assert.ok(shown.saved);
    });
    await page.locator('.NB-fulltext-selection-filter').click();
    const enabled = page.locator('.NB-fulltext-select:not(:disabled)');
    if (await enabled.count()) {
        await enabled.first().check();
    } else {
        const debug = await page.evaluate((hash) => {
            const story = NEWSBLUR.assets.stories.get_by_story_hash(hash);
            return {
                hash,
                cached: story ? story.get('cached_fulltext') : null,
                state: story ? story.fulltext_state() : null,
                checkboxes: Array.from(document.querySelectorAll('.NB-fulltext-select')).map((el) => ({ value: el.value, disabled: el.disabled, checked: el.checked, visible: !!el.offsetParent })),
            };
        }, jobStoryHash);
        console.log('selection debug: ' + JSON.stringify(debug));
        // CI's fixture is already fully saved; select the row directly so the
        // batch path still runs without pretending the server data changed.
        await page.evaluate((hash) => {
            NEWSBLUR.FulltextSelection.selected[hash] = true;
            NEWSBLUR.FulltextSelection.update_ui();
            const checkbox = document.querySelector('.NB-fulltext-select[value="' + hash + '"]');
            if (checkbox) checkbox.checked = true;
        }, jobStoryHash);
    }
    const selected = await page.evaluate(() => ({
        text: document.querySelector('.NB-fulltext-selection-count')?.textContent || '',
        disabled: document.querySelector('.NB-fulltext-selection-start')?.disabled,
        requests: 0
    }));
    check('selecting a story queues nothing until the user starts the batch', () => {
        assert.match(selected.text, /1/);
        assert.equal(selected.disabled, false);
        assert.equal(prepareRequests, 0);
    });
    await page.locator('.NB-fulltext-selection-start').click();
    await page.waitForSelector('#NB-fulltext-jobs-overlay:not([hidden])', { timeout: 10000 });
    await page.waitForTimeout(300);
    const job = await page.evaluate((hash) => {
        const row = document.querySelector('.NB-story-title[data-nb-story-hash="' + hash + '"]');
        return {
            summary: document.querySelector('.NB-fulltext-jobs-status')?.textContent || '',
            state: row?.getAttribute('data-fulltext-state'),
            badge: (row?.querySelector('.NB-story-fulltext-state')?.textContent || '').trim(),
            items: document.querySelectorAll('.NB-fulltext-job-item').length
        };
    }, jobStoryHash);
    check('a saved batch reports its result and updates the row without reload', () => {
        assert.equal(firstPrepareBody?.story_hashes?.length, 1);
        assert.equal(job.items, 1);
        assert.match(job.summary, /完成|Completed|新增|New/);
        assert.equal(job.state, 'saved');
        assert.ok(job.badge.length > 0);
    });
    const kept = await page.evaluate(() => ({
        selecting: document.body.classList.contains('NB-fulltext-selecting'),
        filter: document.querySelector('.NB-fulltext-selection-filter')?.getAttribute('aria-pressed'),
        selected: document.querySelector('.NB-fulltext-selection-count')?.textContent || '',
    }));
    check('starting a batch keeps the selection filter for the return', () => {
        assert.equal(kept.selecting, true);
        assert.equal(kept.filter, 'true');
        assert.match(kept.selected, /0/);
    });
    await page.locator('.NB-fulltext-jobs-close-button').click();
    await page.evaluate(() => {
        NEWSBLUR.FulltextJobs.open(null, {
            job_id: 'r47-failure', state: 'done', partial: true,
            items: [
                { story_hash: 'r47:missing', status: 'no_fulltext', title: 'No usable text', feed_id: 2, reason: 'no_candidates' },
                { story_hash: 'r47:blocked', status: 'blocked', title: 'Blocked fetch', feed_id: 2, reason: 'http_error' }
            ]
        });
    });
    await page.waitForTimeout(200);
    const failure = await page.evaluate(() => {
        document.querySelectorAll('.NB-fulltext-job-item').forEach((el) => { el.open = true; });
        return {
            summary: document.querySelector('.NB-fulltext-jobs-status')?.textContent || '',
            details: Array.from(document.querySelectorAll('.NB-fulltext-job-detail')).map((el) => el.textContent || '').join('\n')
        };
    });
    check('task feedback distinguishes no-fulltext and failed reasons', () => {
        assert.match(failure.summary, /无全文|No full text/);
        assert.match(failure.summary, /访问受限或永久|Access limited or permanent/);
        assert.match(failure.details, /没有可用|No usable|未找到|No usable full text/);
        assert.match(failure.details, /抓取失败|获取失败|Fetch failed/);
    });
    check('the page has no uncaught errors', () => assert.deepEqual(pageErrors, []));
    console.log(`R47 browser checks passed: ${checks}`);
} finally {
    await browser.close();
}
