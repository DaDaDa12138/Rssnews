// R52: human recovery line, mutually-exclusive full-text summary, and a real
// grid focus layout change (not just a pressed button).
import { createRequire } from 'node:module';
import assert from 'node:assert/strict';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const BASE_URL = (process.env.R52_BASE_URL || process.env.R51_BASE_URL || process.env.R39_BASE_URL || 'http://127.0.0.1:8091').replace(/\/$/, '');
const USERNAME = process.env.R52_USERNAME || process.env.R51_USERNAME || process.env.R39_USERNAME || 'r37local';
const PASSWORD = process.env.R52_PASSWORD || process.env.R51_PASSWORD || process.env.R39_PASSWORD || 'R37localpass!';
const CHROME = process.env.CHROME_PATH || '/usr/bin/chromium';
let checks = 0;
const check = (name, fn) => { fn(); checks += 1; console.log('ok - ' + name); };
const browser = await chromium.launch({ executablePath: CHROME, args: ['--no-sandbox', '--disable-dev-shm-usage'] });
const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, locale: 'zh-CN' });
const page = await context.newPage();
const pageErrors = [];
page.on('pageerror', (e) => pageErrors.push(String(e)));
try {
    await page.goto(BASE_URL + '/', { waitUntil: 'domcontentloaded', timeout: 60000 });
    if (await page.locator('input[name="login-username"]').count()) {
        await page.fill('input[name="login-username"]', USERNAME);
        await page.fill('input[name="login-password"]', PASSWORD);
        await page.locator('input[name="login-password"]').press('Enter');
    }
    await page.waitForFunction(() => window.NEWSBLUR && NEWSBLUR.reader, null, { timeout: 60000 });
    await page.evaluate(() => NEWSBLUR.reader.open_feed_health());
    await page.waitForSelector('.NB-feed-health-row', { timeout: 30000 });
    const recovery = await page.locator('.NB-feed-health-row .NB-feed-health-recovery').first().innerText();
    check('health row gives a plain-language next step', () => {
        assert.ok(recovery.length > 12, recovery);
    });
    const fulltext = await page.evaluate(() => {
        const job = { job_id: 'r52-partition', state: 'done', items: [
            { status: 'saved', retry_class: 'saved' },
            { status: 'existing_fulltext', retry_class: 'saved' },
            { status: 'no_fulltext', retry_class: 'rss_no_better' },
            { status: 'blocked', retry_class: 'permanent' },
            { status: 'no_fulltext', retry_class: 'unknown' }
        ] };
        const p = NEWSBLUR.FulltextJobs.partition(job);
        const total = Object.values(p).reduce((a, b) => a + b, 0);
        return { p, total, summary: NEWSBLUR.FulltextJobs.summary(job) };
    });
    check('full-text summary partitions every item exactly once', () => {
        assert.equal(fulltext.total, 5);
        assert.equal(fulltext.p.saved, 1);
        assert.equal(fulltext.p.existing_fulltext, 1);
        assert.equal(fulltext.p.rss_no_better, 1);
        assert.equal(fulltext.p.blocked, 1);
        assert.equal(fulltext.p.unknown, 1);
    });
    await page.evaluate(() => {
        const story = NEWSBLUR.assets.stories.first();
        if (story) {
            NEWSBLUR.app.grid_reader.open(story);
            return;
        }
        // Local fixture may have no stories. Render the same overlay chrome so
        // the focus layout CSS is still exercised without fabricating a story.
        NEWSBLUR.app.grid_reader.render_chrome({
            get: function () { return ''; },
            formatted_short_date: function () { return ''; }
        });
        NEWSBLUR.app.grid_reader.$el.addClass('NB-grid-reader-open');
    });
    await page.waitForSelector('.NB-grid-reader-open .NB-grid-reader-panel', { timeout: 10000 });
    const focus = await page.evaluate(() => {
        const panel = document.querySelector('.NB-grid-reader-open .NB-grid-reader-panel');
        const before = panel.getBoundingClientRect().width;
        document.body.classList.add('NB-focus-mode');
        const after = panel.getBoundingClientRect().width;
        document.body.classList.remove('NB-focus-mode');
        return { before, after };
    });
    check('grid focus gives the reader a larger panel', () => {
        assert.ok(focus, 'grid reader panel missing');
        assert.ok(focus.after > focus.before + 100, JSON.stringify(focus));
    });
    await page.evaluate(() => NEWSBLUR.app.grid_reader.close());
    check('the health page has no uncaught errors', () => assert.deepEqual(pageErrors, []));
    console.log('R52 browser checks passed: ' + checks);
} finally {
    await browser.close();
}
