// R48: saved full text survives a failed refresh, and retry offers only failed items.
import { createRequire } from 'node:module';
import assert from 'node:assert/strict';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const BASE_URL = (process.env.R48_BASE_URL || process.env.R39_BASE_URL || 'http://127.0.0.1:8091').replace(/\/$/, '');
const USERNAME = process.env.R48_USERNAME || process.env.R39_USERNAME || 'r37local';
const PASSWORD = process.env.R48_PASSWORD || process.env.R39_PASSWORD || 'R37localpass!';
const CHROME = process.env.CHROME_PATH || '/usr/bin/chromium';
const FEED_ID = Number(process.env.R48_FEED_ID || process.env.R39_FEED_ID || 2);
let checks = 0;
const check = (name, fn) => { fn(); checks += 1; console.log('ok - ' + name); };
const browser = await chromium.launch({ executablePath: CHROME, args: ['--no-sandbox', '--disable-dev-shm-usage'] });
const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, locale: 'zh-CN' });
const page = await context.newPage();
const pageErrors = [];
let retryBody = null;
page.on('pageerror', (e) => pageErrors.push(String(e)));
await page.route('**/reader/fulltext/prepare', async (route) => {
    let body = {};
    try { body = JSON.parse(route.request().postData() || '{}'); } catch (e) {}
    if (body.story_hashes) {
        retryBody = body;
        return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({
            code: 1, job_id: 'r48-retry', job: {
                job_id: 'r48-retry', state: 'done', partial: false,
                items: body.story_hashes.map((hash) => ({
                    story_hash: hash, status: 'blocked', reason: 'http_error', feed_id: FEED_ID,
                    updated_at: new Date().toISOString()
                }))
            }
        }) });
    }
    return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ code: 0 }) });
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
    await page.waitForSelector('.NB-story-title[data-nb-story-hash]', { timeout: 30000 });

    const preserved = await page.evaluate(() => {
        const hash = document.querySelector('.NB-story-title[data-nb-story-hash]').getAttribute('data-nb-story-hash');
        const story = NEWSBLUR.assets.stories.get_by_story_hash(hash);
        story.set('cached_fulltext', {
            available: true, status: 'saved', reason: 'quality_better',
            fetched_at: '2026-12-22T12:00:00Z', quality: { chars: 900, paragraphs: 5, score: 1200 }
        });
        NEWSBLUR.FulltextJobs.apply_job({ items: [{
            story_hash: hash, status: 'no_fulltext', reason: 'no_candidates',
            meta_reason: 'no_candidates', updated_at: '2026-12-22T13:00:00Z'
        }] });
        const cached = story.get('cached_fulltext');
        return { hash, available: cached.available, status: cached.status, reason: cached.reason,
                 refresh_failed: cached.refresh_failed, chars: cached.quality.chars,
                 state: story.fulltext_state().key };
    });
    check('a failed refresh preserves the saved full-text copy', () => {
        assert.equal(preserved.available, true);
        assert.equal(preserved.status, 'saved');
        assert.equal(preserved.reason, 'quality_better');
        assert.equal(preserved.refresh_failed, 'no_candidates');
        assert.equal(preserved.chars, 900);
        assert.equal(preserved.state, 'saved');
    });

    const noBetter = await page.evaluate(() => {
        const hash = document.querySelector('.NB-story-title[data-nb-story-hash]').getAttribute('data-nb-story-hash');
        const story = NEWSBLUR.assets.stories.get_by_story_hash(hash);
        story.set('cached_fulltext', { available: false, status: 'failed', reason: 'quality_not_better' });
        const state = story.fulltext_state();
        let status = '';
        const view = story.story_view;
        if (view && view.rss_content_status_label) {
            view._content_mode = 'rss';
            view.set_content_status(view.rss_content_status_label());
            status = view.$('.NB-story-content-status').text();
        }
        return { key: state.key, label: state.label, title: state.title, status };
    });
    check('a no-better candidate reads as RSS content, not a failure', () => {
        assert.equal(noBetter.key, 'summary');
        assert.match(noBetter.title, /更好|better/i);
        assert.match(noBetter.status, /未找到|no better/i);
    });

    await page.evaluate(() => {
        document.querySelectorAll('.NB-fulltext-jobs-close-button, .NB-fulltext-jobs-close').forEach((el) => el.click());
        window.confirm = () => true;
        NEWSBLUR.FulltextJobs.open(null, {
            job_id: 'r48-failed-job', state: 'done', partial: true,
            items: [
                { story_hash: 'r48:blocked', status: 'blocked', reason: 'http_error', title: 'Blocked', feed_id: 2 },
                { story_hash: 'r48:empty', status: 'no_fulltext', reason: 'no_candidates', title: 'Empty', feed_id: 2 },
                { story_hash: 'r48:nobetter', status: 'no_fulltext', reason: 'quality_not_better', title: 'No better', feed_id: 2 },
                { story_hash: 'r48:noaccess', status: 'blocked', reason: 'access_blocked', title: 'No access', feed_id: 2 },
                { story_hash: 'r48:saved', status: 'saved', reason: 'quality_better', title: 'Saved', feed_id: 2 }
            ]
        });
    });
    await page.waitForSelector('#NB-fulltext-jobs-overlay:not([hidden])');
    const buttons = await page.evaluate(() => ({
        retryAll: document.querySelectorAll('.NB-fulltext-jobs-retry-all').length,
        retryItems: document.querySelectorAll('.NB-fulltext-job-retry').length,
        text: document.querySelector('.NB-fulltext-jobs-retry-all')?.textContent || '',
        savedRetry: Array.from(document.querySelectorAll('.NB-fulltext-job-item')).map((el) => ({
            status: el.className,
            text: (el.innerText || '').replace(/\s+/g, ' '),
            retry: !!el.querySelector('.NB-fulltext-job-retry')
        }))
    }));
    check('retry controls appear only for failed or unattempted items', () => {
        assert.equal(buttons.retryAll, 1);
        assert.equal(buttons.retryItems, 2);
        assert.match(buttons.text, /2/);
        const saved = buttons.savedRetry.find((row) => /saved/.test(row.status));
        assert.equal(saved.retry, false);
        const noBetter = buttons.savedRetry.find((row) => /no_fulltext/.test(row.status) && /No better/.test(row.text || ''));
        assert.equal(noBetter ? noBetter.retry : false, false);
    });
    await page.locator('.NB-fulltext-jobs-retry-all').click();
    await page.waitForTimeout(300);
    check('retrying a failed batch sends only those story hashes', () => {
        assert.deepEqual((retryBody?.story_hashes || []).sort(), ['r48:blocked', 'r48:empty']);
    });
    check('the page has no uncaught errors', () => assert.deepEqual(pageErrors, []));
    console.log(`R48 browser checks passed: ${checks}`);
} finally {
    await browser.close();
}
