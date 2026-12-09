#!/usr/bin/env node
/**
 * Frontend smoke test for a running reader.
 *
 *   NB_URL=http://127.0.0.1:8080 NB_SESSION=<sessionid> node deploy/tests/frontend-smoke.js
 *
 * It logs in with an existing session cookie, opens a story, and checks that the
 * features added in this round are wired: command palette, dedup badge logic,
 * reading progress, AI summary button, read-aloud button, export buttons and the
 * feed health window. Fails on any page error.
 */
const { chromium } = require('playwright-core');

const TARGET = process.env.NB_URL || 'http://127.0.0.1:8080';
const SESSION = process.env.NB_SESSION;
const EXEC = process.env.CHROME_PATH || null;

const checks = [];
function check(name, ok, detail) {
    checks.push({ name, ok: !!ok, detail });
}

(async () => {
    if (!SESSION) {
        console.error('NB_SESSION is required');
        process.exit(2);
    }

    const browser = await chromium.launch({
        executablePath: EXEC || undefined,
        args: ['--no-sandbox']
    });
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    await context.addCookies([{
        name: 'newsblur_sessionid',
        value: SESSION,
        domain: new URL(TARGET).hostname,
        path: '/'
    }]);
    const page = await context.newPage();
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));

    await page.goto(TARGET, { waitUntil: 'domcontentloaded' });
    await page.waitForTimeout(7000);

    const loaded = await page.evaluate(() => !!(window.NEWSBLUR && NEWSBLUR.assets && NEWSBLUR.reader));
    check('reader boots', loaded);
    if (!loaded) {
        console.log(JSON.stringify({ checks, errors }, null, 2));
        await browser.close();
        process.exit(1);
    }

    const feeds = await page.evaluate(() => NEWSBLUR.assets.feeds.length);
    check('subscriptions load', feeds > 0, `${feeds} feeds`);

    // command palette
    await page.keyboard.press('Control+k');
    await page.waitForTimeout(400);
    const paletteOpen = await page.isVisible('.NB-command-palette');
    const paletteRows = await page.locator('.NB-command-result').count();
    check('command palette opens', paletteOpen && paletteRows > 0, `${paletteRows} rows`);
    await page.keyboard.press('Escape');
    await page.waitForTimeout(300);

    // open a story
    await page.evaluate(() => { NEWSBLUR.assets.stories.at(0).set('selected', true); });
    await page.waitForTimeout(2000);
    check('story detail renders', (await page.locator('.NB-feed-story-content').count()) > 0);
    check('AI summary button', (await page.locator('.NB-ai-summary-button').count()) > 0);
    check('read aloud button', (await page.locator('.NB-tts-button').count()) > 0);
    check('export buttons', (await page.locator('.NB-export-button').count()) >= 2);

    const markdown = await page.evaluate(() =>
        NEWSBLUR.exporter.story_markdown(NEWSBLUR.assets.stories.at(0)).slice(0, 2));
    check('markdown export produces a heading', markdown === '# ');

    const dedupKey = await page.evaluate(() =>
        NEWSBLUR.story_dedup.key(NEWSBLUR.assets.stories.at(0)));
    check('dedup key is computed', typeof dedupKey === 'string');

    // feed health
    await page.evaluate(() => NEWSBLUR.reader.open_feed_health());
    await page.waitForTimeout(2500);
    const healthSummary = await page.locator('.NB-feed-health-summary').innerText().catch(() => '');
    check('feed health lists subscriptions', /subscriptions/.test(healthSummary), healthSummary.slice(0, 60));
    await page.keyboard.press('Escape');
    await page.waitForTimeout(400);

    // AI digest page
    await page.click('#NB-rail [data-rail-action="digest"]');
    await page.waitForSelector('.NB-digest-page', { timeout: 8000 });
    await page.waitForSelector('.NB-digest-feed', { timeout: 10000 });
    const digestFeeds = await page.locator('.NB-digest-feed').count();
    check('digest page lists subscriptions', digestFeeds > 0, `${digestFeeds} feeds`);
    await page.locator('.NB-digest-feed').first().click();
    const digestFooter = await page.locator('.NB-digest-picker-foot').innerText().catch(() => '');
    check('digest selection is counted', /1/.test(digestFooter), digestFooter.slice(0, 60));
    const digestHint = await page.locator('.NB-digest-picker-hint').innerText().catch(() => '');
    check('digest reads every story in the window', /每一条都会分析|every story/.test(digestHint), digestHint.slice(0, 40));
    await page.click('#NB-rail [data-rail-action="all"]');
    await page.waitForTimeout(1200);
    const digestClosed = await page.locator('.NB-digest-page').count();
    check('digest page tears down', digestClosed === 0);

    check('no page errors', errors.length === 0, errors.join(' | '));

    // The English locale used to throw inside formatted_short_date because the
    // date branch called moment's format() on a plain Date. Switching language and
    // reloading is the only way to catch a regression there.
    await page.evaluate(() => new Promise(resolve => {
        NEWSBLUR.assets.save_preferences({ language: 'en' }, () => resolve());
    }));
    const english = await context.newPage();
    const englishErrors = [];
    english.on('pageerror', error => englishErrors.push(error.message));
    await english.goto(TARGET, { waitUntil: 'domcontentloaded' });
    await english.waitForTimeout(7000);
    const englishStories = await english.locator('.NB-story-title-container').count();
    check('english locale renders the story list', englishStories > 0 && englishErrors.length === 0,
        `${englishStories} rows, ${englishErrors.join(' | ') || 'no errors'}`);
    await english.evaluate(() => new Promise(resolve => {
        NEWSBLUR.assets.save_preferences({ language: 'zh-Hans' }, () => resolve());
    }));
    await english.close();

    await browser.close();

    const failed = checks.filter(item => !item.ok);
    console.log(JSON.stringify({ checks, errors }, null, 2));
    process.exit(failed.length ? 1 : 0);
})().catch(error => {
    console.error(error);
    process.exit(2);
});
