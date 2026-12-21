// R39 browser behavior checks: semantic grid tables and cached-fulltext races.
// Uses playwright-core (the repo intentionally ships no node_modules); run with
// NODE_PATH pointing at a directory containing playwright-core and CHROME_PATH
// pointing at a Chromium/Chrome binary.
import { createRequire } from 'node:module';
import assert from 'node:assert/strict';
import fs from 'node:fs';

const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');

const BASE_URL = (process.env.R39_BASE_URL || 'http://127.0.0.1:8091').replace(/\/$/, '');
const USERNAME = process.env.R39_USERNAME || 'r37local';
const PASSWORD = process.env.R39_PASSWORD || 'R37localpass!';
const CHROME = process.env.CHROME_PATH || process.env.CHROME_BIN || '/usr/bin/chromium';
const SHOT = process.env.R39_SHOT || '';
const FEED_ID = Number(process.env.R39_FEED_ID || 1);
const GUID_A = process.env.R39_GUID_A || 'r38-complex-layout';
const GUID_B = process.env.R39_GUID_B || 'r37-local-0';
const GUID_C = process.env.R39_GUID_C || 'r37-local-1';

let checks = 0;
const check = (name, fn) => {
    fn();
    checks += 1;
    console.log('ok - ' + name);
};

const browser = await chromium.launch({
    executablePath: CHROME,
    args: ['--no-sandbox', '--disable-dev-shm-usage'],
});
const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
const page = await context.newPage();
const pageErrors = [];
page.on('pageerror', (error) => pageErrors.push(String(error)));

try {
    await page.goto(BASE_URL + '/', { waitUntil: 'domcontentloaded', timeout: 60000 });
    if (await page.locator('input[name="login-username"]').count()) {
        await page.fill('input[name="login-username"]', USERNAME);
        await page.fill('input[name="login-password"]', PASSWORD);
        await page.getByRole('button', { name: 'Log In' }).click();
    }
    await page.waitForFunction(
        () => window.NEWSBLUR && NEWSBLUR.reader && NEWSBLUR.assets,
        null,
        { timeout: 60000 }
    );

    await page.evaluate((feedId) => NEWSBLUR.reader.open_feed(feedId, { force: true }), FEED_ID);
    await page.waitForFunction((feedId) => NEWSBLUR.reader.active_feed === feedId, FEED_ID, { timeout: 30000 });
    await page.evaluate(() => NEWSBLUR.reader.switch_story_layout('grid'));
    await page.waitForFunction(() => document.querySelectorAll('.NB-grid-card').length > 0, null, { timeout: 30000 });
    const storyHashes = await page.evaluate(({ guidA, guidB, guidC }) => {
        const byGuid = (guid) => {
            const story = NEWSBLUR.assets.stories.find((item) => item.get('story_guid') === guid || item.get('id') === guid);
            return story && story.get('story_hash');
        };
        return { a: byGuid(guidA), b: byGuid(guidB), c: byGuid(guidC) };
    }, { guidA: GUID_A, guidB: GUID_B, guidC: GUID_C });
    assert.ok(storyHashes.a && storyHashes.b && storyHashes.c, JSON.stringify(storyHashes));
    await page.evaluate((hash) => NEWSBLUR.app.grid_reader.open(NEWSBLUR.assets.get_story(hash)), storyHashes.a);
    await page.waitForSelector('.NB-grid-reader-story', { timeout: 30000 });
    // The local account prefers cached full text; switch to the RSS body so the
    // complex fixture tables are rendered.
    await page.click('.NB-grid-reader-content-mode[data-content-mode="rss"]');
    await page.waitForFunction(() => document.querySelectorAll('.NB-grid-reader-story table').length >= 6, null, { timeout: 30000 });

    const desktop = await page.evaluate(() => {
        const content = document.querySelector('.NB-grid-reader-story .NB-feed-story-content');
        const tables = [...document.querySelectorAll('.NB-grid-reader-story table')];
        return {
            docSW: document.documentElement.scrollWidth,
            inner: innerWidth,
            contentCW: content.clientWidth,
            contentSW: content.scrollWidth,
            stacked: tables.filter((t) => t.classList.contains('NB-grid-table-stacked')).length,
            nestedStacked: document.querySelectorAll('.NB-grid-table-stacked .NB-grid-table-stacked').length,
            labels: [...document.querySelectorAll('.NB-grid-reader-story [data-label]')].map((e) => e.getAttribute('data-label')),
            captions: tables.map((t) => t.caption && t.caption.textContent.trim()).filter(Boolean),
        };
    });
    check('desktop grid body has no horizontal overflow', () => {
        assert.equal(desktop.docSW, desktop.inner);
        assert.equal(desktop.contentSW, desktop.contentCW);
    });
    check('desktop complex tables stack with semantic labels and no nested stacking', () => {
        assert.ok(desktop.stacked >= 2, JSON.stringify(desktop));
        assert.equal(desktop.nestedStacked, 0);
        assert.ok(desktop.labels.includes('Person / Name'), JSON.stringify(desktop.labels));
        assert.ok(desktop.labels.includes('Metrics / Score'), JSON.stringify(desktop.labels));
        assert.ok(desktop.captions.includes('R39 multi-level header'), JSON.stringify(desktop.captions));
    });

    for (const width of [390, 720]) {
        await page.setViewportSize({ width, height: width === 390 ? 844 : 450 });
        await page.waitForTimeout(350);
        const small = await page.evaluate(() => {
            const content = document.querySelector('.NB-grid-reader-story .NB-feed-story-content');
            const tables = [...document.querySelectorAll('.NB-grid-reader-story table')];
            return {
                docSW: document.documentElement.scrollWidth,
                inner: innerWidth,
                contentCW: content.clientWidth,
                contentSW: content.scrollWidth,
                stacked: tables.filter((t) => t.classList.contains('NB-grid-table-stacked')).length,
                nestedStacked: document.querySelectorAll('.NB-grid-table-stacked .NB-grid-table-stacked').length,
                labels: [...document.querySelectorAll('.NB-grid-reader-story [data-label]')].map((e) => e.getAttribute('data-label')),
                headerlessLabels: [...document.querySelectorAll('#r39-headerless [data-label]')].map((e) => e.getAttribute('data-label')),
            };
        });
        check(`${width}px grid body has no horizontal overflow`, () => {
            assert.equal(small.docSW, small.inner);
            assert.equal(small.contentSW, small.contentCW);
        });
        check(`${width}px keeps nested tables unstacked`, () => {
            assert.equal(small.nestedStacked, 0);
            assert.ok(small.stacked >= (width === 390 ? 3 : 2), JSON.stringify(small));
        });
        if (width === 390) {
            check('390px headerless table has no invented labels', () => {
                assert.equal(small.headerlessLabels.length, 0, JSON.stringify(small.headerlessLabels));
                assert.ok(small.labels.includes('Person / Name'));
            });
        }
    }

    if (SHOT) {
        await page.screenshot({ path: SHOT, fullPage: false });
    }

    // Cached-fulltext race: delay A and B differently, open A -> B -> A.
    await page.setViewportSize({ width: 390, height: 844 });
    await page.evaluate(() => NEWSBLUR.app.grid_reader.close());
    const delays = { [storyHashes.a]: 1400, [storyHashes.b]: 150, [storyHashes.c]: 500 };
    await page.route('**/rss_feeds/original_text**', async (route) => {
        const url = new URL(route.request().url());
        const hash = url.searchParams.get('story_hash') || '';
        await new Promise((resolve) => setTimeout(resolve, delays[hash] || 0));
        try { await route.continue(); } catch (error) { /* page moved on */ }
    });
    await page.evaluate((hashes) => {
        for (const hash of hashes) {
            const story = NEWSBLUR.assets.get_story(hash);
            story.unset('original_text');
            story.set('cached_fulltext', {
                available: true,
                status: 'saved',
                reason: 'quality_better',
                fetched_at: '2026-12-21T01:57:35.000000',
                quality: { paragraphs: 2, chars: 120 },
            });
        }
    }, [storyHashes.a, storyHashes.b, storyHashes.c]);
    await page.evaluate((hash) => NEWSBLUR.app.grid_reader.open(NEWSBLUR.assets.get_story(hash)), storyHashes.a);
    await page.waitForTimeout(100);
    await page.evaluate((hash) => NEWSBLUR.app.grid_reader.open(NEWSBLUR.assets.get_story(hash)), storyHashes.b);
    await page.waitForTimeout(100);
    await page.evaluate((hash) => NEWSBLUR.app.grid_reader.open(NEWSBLUR.assets.get_story(hash)), storyHashes.a);
    await page.waitForTimeout(2200);
    const race = await page.evaluate(() => ({
        hash: NEWSBLUR.app.grid_reader.story && NEWSBLUR.app.grid_reader.story.get('story_hash'),
        status: document.querySelector('.NB-grid-reader-content-status')?.textContent || '',
        content: document.querySelector('.NB-grid-reader-story .NB-feed-story-content')?.textContent || '',
    }));
    check('A -> B -> A leaves A content, not B or a permanent Loading', () => {
        assert.equal(race.hash, storyHashes.a);
        assert.ok(race.content.includes('SAVED_FULLTEXT_' + storyHashes.a), race.content.slice(0, 200));
        assert.ok(!race.content.includes('SAVED_FULLTEXT_' + storyHashes.b));
        assert.doesNotMatch(race.status, /Loading saved full text/);
    });

    // Mode switch: a delayed cached response must not overwrite RSS after the
    // reader has switched back to RSS.
    await page.evaluate((hash) => NEWSBLUR.app.grid_reader.open(NEWSBLUR.assets.get_story(hash)), storyHashes.c);
    await page.waitForTimeout(60);
    await page.click('.NB-grid-reader-content-mode[data-content-mode="rss"]');
    await page.waitForTimeout(1000);
    const switched = await page.evaluate(() => ({
        status: document.querySelector('.NB-grid-reader-content-status')?.textContent || '',
        content: document.querySelector('.NB-grid-reader-story .NB-feed-story-content')?.textContent || '',
    }));
    check('delayed cached response does not overwrite an RSS mode switch', () => {
        assert.ok(!switched.content.includes('SAVED_FULLTEXT_' + storyHashes.c));
        assert.doesNotMatch(switched.status, /Loading saved full text/);
    });

    check('no uncaught page errors', () => {
        assert.equal(pageErrors.length, 0, pageErrors.join('\n'));
    });
    console.log(`${checks} checks passed`);
} finally {
    await browser.close();
}
