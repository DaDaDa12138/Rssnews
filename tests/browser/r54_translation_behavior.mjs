// R54: translation context ownership.  These checks exercise the real
// Translation view with a synthetic A/B reader fixture and a held fake
// network.  The point is not that a string exists in the source; it is that
// every callback is bound to the story/request that created it.
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import assert from 'node:assert/strict';

const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');

const BASE_URL = (process.env.R54_BASE_URL || process.env.R53_BASE_URL || process.env.R52_BASE_URL || 'http://127.0.0.1:8091').replace(/\/$/, '');
const USERNAME = process.env.R54_USERNAME || process.env.R53_USERNAME || process.env.R39_USERNAME || 'r37local';
const PASSWORD = process.env.R54_PASSWORD || process.env.R53_PASSWORD || process.env.R39_PASSWORD || 'R37localpass!';
const CHROME = process.env.CHROME_PATH || '/usr/bin/chromium';
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
let checks = 0;
const check = (name, fn) => { fn(); checks += 1; console.log('ok - ' + name); };

async function login(page) {
    await page.goto(BASE_URL + '/', { waitUntil: 'domcontentloaded', timeout: 60000 });
    if (await page.locator('input[name="login-username"]').count()) {
        await page.fill('input[name="login-username"]', USERNAME);
        await page.fill('input[name="login-password"]', PASSWORD);
        await page.locator('input[name="login-password"]').press('Enter');
    }
    await page.waitForFunction(() => window.NEWSBLUR && NEWSBLUR.reader, null, { timeout: 60000 });
    await page.waitForFunction(() => NEWSBLUR.app && NEWSBLUR.app.translation, null, { timeout: 30000 });
    // CI serves the rebuilt common bundle.  A local dev stack may still be
    // serving an older collected bundle; load the source view explicitly so
    // the behavior contract always runs against the checked-in JS.
    const hasR54 = await page.evaluate(() => typeof NEWSBLUR.app.translation._current_owner_hash === 'function');
    if (!hasR54) {
        await page.evaluate(() => {
            const old = NEWSBLUR.app.translation;
            if (old) {
                old.stopListening();
                old.undelegateEvents();
            }
        });
        await page.addScriptTag({ path: path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../media/js/newsblur/views/translation_view.js') });
        await page.evaluate(() => { NEWSBLUR.app.translation = new NEWSBLUR.Views.Translation(); });
    }
}

const browser = await chromium.launch({ executablePath: CHROME, args: ['--no-sandbox', '--disable-dev-shm-usage'] });
const errors = [];
let page;
try {
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    page = await context.newPage();
    page.on('pageerror', (e) => errors.push(String(e)));
    await login(page);

    const requests = [];
    let requestSeq = 0;
    const targetLanguage = await page.evaluate(() => document.documentElement.lang || 'en');
    await page.route('**/reader/translate/**', async (route) => {
        const req = route.request();
        const url = new URL(req.url());
        requests.push({
            seq: ++requestSeq,
            method: req.method(),
            path: url.pathname,
            body: req.postData() || '',
            headers: req.headers(),
            route,
            claimed: false,
            responded: false
        });
        // Intentionally leave the request pending until the test responds.
    });

    async function waitForRequest(predicate, timeout = 8000) {
        const start = Date.now();
        while (Date.now() - start < timeout) {
            const found = requests.find((entry) => !entry.claimed && predicate(entry));
            if (found) {
                found.claimed = true;
                return found;
            }
            await sleep(25);
        }
        throw new Error('timed out waiting for translation request; seen=' +
            JSON.stringify(requests.map((entry) => entry.method + ' ' + entry.path)));
    }

    async function respond(entry, payload, status = 200) {
        assert.equal(entry.responded, false, 'request already answered: ' + entry.method + ' ' + entry.path);
        entry.responded = true;
        await entry.route.fulfill({
            status,
            contentType: 'application/json',
            body: JSON.stringify(payload)
        });
    }

    async function respondError(entry, status = 500, body = 'server error') {
        assert.equal(entry.responded, false, 'request already answered: ' + entry.method + ' ' + entry.path);
        entry.responded = true;
        await entry.route.fulfill({ status, contentType: 'text/plain', body });
    }

    async function resetPage() {
        await page.evaluate(() => {
            const T = NEWSBLUR.app.translation;
            Object.keys(T.states || {}).forEach((hash) => T._stop_poll(T.states[hash]));
            T.states = {};
            T.active_hash = null;
            T.request_seq = 0;
            const grid = NEWSBLUR.app.grid_reader;
            if (grid) {
                if (grid.is_open && grid.is_open()) grid.close();
                grid.story = null;
            }
            document.querySelectorAll('.NB-feed-story.NB-selected').forEach((el) => el.classList.remove('NB-selected'));
            const fixtures = document.getElementById('r54-fixtures');
            if (fixtures) fixtures.remove();
            let style = document.getElementById('r54-fixtures-style');
            if (!style) {
                style = document.createElement('style');
                style.id = 'r54-fixtures-style';
                style.textContent = '#r54-fixtures { position:fixed !important; top:0; left:0; z-index:2147483647; background:#fff; width:900px; max-height:90vh; overflow:auto; } #r54-fixtures .NB-feed-story, #r54-fixtures .NB-feed-story-content { display:block !important; visibility:visible !important; }';
                document.head.appendChild(style);
            }
            const box = document.createElement('div');
            box.id = 'r54-fixtures';
            document.body.appendChild(box);
            window.__r54Stories = {};
            if (!window.__r54OriginalGetByHash) {
                window.__r54OriginalGetByHash = NEWSBLUR.assets.stories.get_by_story_hash;
            }
            const original = window.__r54OriginalGetByHash;
            NEWSBLUR.assets.stories.get_by_story_hash = function (hash) {
                return (window.__r54Stories && window.__r54Stories[hash]) || original.call(this, hash);
            };
            T.render_button_state();
        });
    }

    async function buildFixture(options) {
        await page.evaluate((opts) => {
            const root = document.createElement('li');
            root.className = 'NB-feed-story' + (opts.selected ? ' NB-selected' : '');
            root.setAttribute('data-nb-story-id', opts.hash);
            root.setAttribute('data-nb-story-hash', opts.noHash ? '' : opts.hash);
            if (opts.noHash) root.removeAttribute('data-nb-story-hash');
            root.style.display = 'block';
            root.style.position = 'relative';
            const wrapper = document.createElement('div');
            wrapper.className = 'NB-story-content-wrapper';
            const content = document.createElement('div');
            content.className = 'NB-feed-story-content';
            content.innerHTML = opts.content;
            wrapper.appendChild(content);
            root.appendChild(wrapper);
            if (opts.summaryHash) {
                const summary = document.createElement('div');
                summary.className = 'NB-ai-summary';
                summary.setAttribute('data-story-hash', opts.summaryHash);
                root.appendChild(summary);
            }
            const button = document.createElement('button');
            button.type = 'button';
            button.className = 'NB-story-translate';
            const label = document.createElement('span');
            label.className = 'NB-story-translate-label';
            label.textContent = 'Translate';
            button.appendChild(label);
            root.appendChild(button);
            const mobile = document.createElement('button');
            mobile.type = 'button';
            mobile.className = 'NB-story-mobile-translate';
            mobile.textContent = 'Translate';
            root.appendChild(mobile);
            document.getElementById('r54-fixtures').appendChild(root);

            const story = new Backbone.Model({
                story_hash: opts.hash,
                story_feed_id: 42,
                story_title: opts.label,
                selected: !!opts.selected
            });
            story.story_content = function () { return opts.content; };
            story.story_view = {
                el: root,
                _content_generation: 1,
                _content_loading: false,
                _is_destroyed: false,
                _content_mode: 'rss'
            };
            window.__r54Stories[opts.hash] = story;
            NEWSBLUR.app.translation.render_button_state();
        }, options);
    }

    async function selectFixture(hash) {
        await page.evaluate((target) => {
            document.querySelectorAll('#r54-fixtures .NB-feed-story').forEach((el) => {
                const selected = el.getAttribute('data-nb-story-id') === target;
                el.classList.toggle('NB-selected', selected);
            });
            Object.keys(window.__r54Stories || {}).forEach((key) => {
                window.__r54Stories[key].set('selected', key === target);
            });
            NEWSBLUR.app.translation.render_button_state();
        }, hash);
    }

    async function snapshot(hash) {
        return await page.evaluate((target) => {
            const root = document.querySelector('#r54-fixtures .NB-feed-story[data-nb-story-id="' + target + '"]');
            if (!root) return null;
            const content = root.querySelector('.NB-feed-story-content');
            const button = root.querySelector('.NB-story-translate');
            const mobile = root.querySelector('.NB-story-mobile-translate');
            const label = button.querySelector('.NB-story-translate-label');
            const error = content.querySelector('.NB-ai-translation-error');
            const progress = content.querySelector('.NB-ai-translation-progress');
            return {
                html: content.innerHTML,
                text: content.innerText,
                translation: content.querySelectorAll('.NB-ai-translation').length,
                error: error ? error.innerText : '',
                errorClass: error ? error.className : '',
                progress: progress ? progress.innerText : '',
                ariaPressed: button.getAttribute('aria-pressed'),
                ariaBusy: button.getAttribute('aria-busy'),
                label: label ? label.innerText : '',
                loadingClass: button.classList.contains('NB-loading'),
                activeClass: button.classList.contains('NB-active'),
                mobilePressed: mobile.getAttribute('aria-pressed'),
                mobileBusy: mobile.getAttribute('aria-busy'),
                mobileLabel: mobile.getAttribute('aria-label')
            };
        }, hash);
    }

    async function clickTranslate(hash) {
        await page.locator('#r54-fixtures .NB-feed-story[data-nb-story-id="' + hash + '"] .NB-story-translate').click();
    }

    function block(id, type, text, translated, extra) {
        return Object.assign({ id, type, text, translated_text: translated }, extra || {});
    }

    function pendingJob(id, hash, counts) {
        const c = counts || {};
        return {
            id,
            story_hash: hash,
            target_language: targetLanguage,
            status: c.status || 'pending',
            total_blocks: c.total === undefined ? 1 : c.total,
            translated_blocks: c.translated === undefined ? 0 : c.translated,
            failed_blocks: 0,
            result: c.result
        };
    }

    function doneJob(id, hash, blocks, status = 'done') {
        return {
            id,
            story_hash: hash,
            target_language: targetLanguage,
            status,
            total_blocks: blocks.length,
            translated_blocks: blocks.filter((b) => b.translated_text).length,
            failed_blocks: blocks.filter((b) => !b.translated_text && b.type !== 'code').length,
            result: {
                title: 'Translated title',
                source_title: 'Source title',
                target_language: targetLanguage,
                blocks
            }
        };
    }

    async function waitForTranslation(hash) {
        await page.waitForFunction((target) => {
            const root = document.querySelector('#r54-fixtures .NB-feed-story[data-nb-story-id="' + target + '"]');
            return !!(root && root.querySelector('.NB-ai-translation'));
        }, hash, { timeout: 6000 });
    }

    async function setupAB() {
        await resetPage();
        await buildFixture({ hash: 'r54-a', label: 'A', selected: false, summaryHash: 'r54-a', content: '<p id="src-A">Source A</p>' });
        await buildFixture({ hash: 'r54-b', label: 'B', selected: true, summaryHash: 'r54-b', content: '<p id="src-B">Source B</p>' });
    }

    // ---------------------------------------------------------------------
    // 1. B is selected even though A is earlier in the DOM and owns an old
    //    summary.  Clicking B must create exactly one job for B, render B,
    //    and leave A alone.  Restore/show-translation must not call the API.
    // ---------------------------------------------------------------------
    await setupAB();
    let mark = requests.length;
    await clickTranslate('r54-b');
    const postB = await waitForRequest((e) => e.method === 'POST' && e.path.endsWith('/translate/article'));
    check('translate POST is for the selected B and carries CSRF', () => {
        assert.equal(JSON.parse(postB.body).story_hash, 'r54-b');
        assert.ok(postB.headers['x-csrftoken'], 'missing X-CSRFToken');
    });
    await respond(postB, { code: 1, job_id: 101, job: pendingJob(101, 'r54-b') });
    const pollB = await waitForRequest((e) => e.method === 'GET' && e.path === '/reader/translate/job/101');
    await respond(pollB, { code: 1, job: doneJob(101, 'r54-b', [block('b1', 'paragraph', 'Source B', 'Translated B')]) });
    await waitForTranslation('r54-b');
    const bDone = await snapshot('r54-b');
    const aBefore = await snapshot('r54-a');
    check('B renders its own translation and A is untouched', () => {
        assert.equal(bDone.translation, 1);
        assert.match(bDone.text, /Translated B/);
        assert.equal(bDone.ariaPressed, 'true');
        assert.equal(bDone.label, 'Show original');
        assert.equal(bDone.loadingClass, false);
        assert.equal(aBefore.translation, 0);
        assert.equal(aBefore.text.trim(), 'Source A');
        assert.ok(!/Translated B/.test(aBefore.text));
    });
    mark = requests.length;
    await clickTranslate('r54-b');
    await page.waitForFunction(() => {
        const content = document.querySelector('#r54-fixtures .NB-feed-story[data-nb-story-id="r54-b"] .NB-feed-story-content');
        return content && /Source B/.test(content.innerText) && !content.querySelector('.NB-ai-translation');
    }, null, { timeout: 5000 });
    await clickTranslate('r54-b');
    await waitForTranslation('r54-b');
    check('restore and show-translation reuse the cached job with zero network', () => {
        assert.equal(requests.slice(mark).length, 0);
        assert.equal(requests.slice(0, mark).filter((e) => e.path.endsWith('/translate/article')).length, 1);
    });

    // ---------------------------------------------------------------------
    // 2. Missing identity and conflicting selection fail closed: no POST,
    //    no provider, visible transition message.
    // ---------------------------------------------------------------------
    await resetPage();
    await buildFixture({ hash: 'r54-nohash', label: 'NoHash', selected: true, noHash: true, summaryHash: 'r54-nohash', content: '<p>No hash body</p>' });
    mark = requests.length;
    await clickTranslate('r54-nohash');
    await sleep(300);
    let noHashSnap = await snapshot('r54-nohash');
    check('missing story hash sends zero POST and shows transition message', () => {
        assert.equal(requests.slice(mark).filter((e) => e.method === 'POST').length, 0);
        assert.equal(noHashSnap.translation, 0);
        assert.match(noHashSnap.error, /正在切换文章，请稍后重试/);
    });

    await resetPage();
    await buildFixture({ hash: 'r54-a', label: 'A', selected: true, summaryHash: 'r54-a', content: '<p>Source A</p>' });
    await buildFixture({ hash: 'r54-b', label: 'B', selected: true, summaryHash: 'r54-b', content: '<p>Source B</p>' });
    mark = requests.length;
    await clickTranslate('r54-b');
    await sleep(300);
    const conflictSnap = await snapshot('r54-b');
    check('two selected roots send zero POST and fail closed', () => {
        assert.equal(requests.slice(mark).filter((e) => e.method === 'POST').length, 0);
        assert.equal(conflictSnap.translation, 0);
        assert.match(conflictSnap.error, /正在切换文章，请稍后重试/);
    });

    // ---------------------------------------------------------------------
    // 3. Late responses for A after switching to B must not touch B (or A).
    // ---------------------------------------------------------------------
    async function delayedSuccessCase() {
        await setupAB();
        await selectFixture('r54-a');
        await clickTranslate('r54-a');
        const post = await waitForRequest((e) => e.method === 'POST' && e.path.endsWith('/translate/article'));
        assert.equal(JSON.parse(post.body).story_hash, 'r54-a');
        await selectFixture('r54-b');
        const before = await snapshot('r54-b');
        await respond(post, { code: 1, job_id: 201, job: doneJob(201, 'r54-a', [block('b1', 'paragraph', 'Source A', 'Late A')]) });
        await sleep(350);
        const after = await snapshot('r54-b');
        const a = await snapshot('r54-a');
        check('late A success leaves B DOM/aria/loading unchanged', () => {
            assert.deepEqual(after, before);
            assert.equal(a.translation, 0);
            assert.ok(!/Late A/.test(a.text));
        });
    }
    await delayedSuccessCase();

    async function delayedErrorCase() {
        await setupAB();
        await selectFixture('r54-a');
        await clickTranslate('r54-a');
        const post = await waitForRequest((e) => e.method === 'POST' && e.path.endsWith('/translate/article'));
        await selectFixture('r54-b');
        const before = await snapshot('r54-b');
        await respondError(post, 500);
        await sleep(350);
        const after = await snapshot('r54-b');
        const a = await snapshot('r54-a');
        check('late A network error leaves B unchanged', () => {
            assert.deepEqual(after, before);
            assert.equal(a.error, '');
            assert.equal(a.translation, 0);
        });
    }
    await delayedErrorCase();

    async function delayedPollCase() {
        await setupAB();
        await selectFixture('r54-a');
        await clickTranslate('r54-a');
        const post = await waitForRequest((e) => e.method === 'POST' && e.path.endsWith('/translate/article'));
        await respond(post, { code: 1, job_id: 211, job: pendingJob(211, 'r54-a') });
        const poll = await waitForRequest((e) => e.method === 'GET' && e.path === '/reader/translate/job/211');
        await selectFixture('r54-b');
        const before = await snapshot('r54-b');
        await respond(poll, { code: 1, job: doneJob(211, 'r54-a', [block('b1', 'paragraph', 'Source A', 'Late poll A')]) });
        await sleep(350);
        const after = await snapshot('r54-b');
        const a = await snapshot('r54-a');
        check('late A poll completion leaves B unchanged', () => {
            assert.deepEqual(after, before);
            assert.equal(a.translation, 0);
        });
    }
    await delayedPollCase();

    async function delayedRetryCase() {
        await resetPage();
        await buildFixture({ hash: 'r54-a', label: 'A', selected: true, summaryHash: 'r54-a', content: '<p>Source A</p>' });
        await buildFixture({ hash: 'r54-b', label: 'B', selected: false, summaryHash: 'r54-b', content: '<p>Source B</p>' });
        await clickTranslate('r54-a');
        const post = await waitForRequest((e) => e.method === 'POST' && e.path.endsWith('/translate/article'));
        const partialBlocks = [
            block('b1', 'paragraph', 'Source A', 'A one'),
            block('b2', 'paragraph', 'Second A', '')
        ];
        await respond(post, { code: 1, job_id: 221, job: doneJob(221, 'r54-a', partialBlocks, 'partial') });
        await page.waitForFunction(() => {
            const root = document.querySelector('#r54-fixtures .NB-feed-story[data-nb-story-id="r54-a"]');
            return !!(root && root.querySelector('.NB-ai-translation-retry'));
        }, null, { timeout: 6000 });
        const partialBefore = await snapshot('r54-a');
        await page.locator('#r54-fixtures .NB-feed-story[data-nb-story-id="r54-a"] .NB-ai-translation-retry').click();
        const retry = await waitForRequest((e) => e.method === 'POST' && e.path === '/reader/translate/job/221/retry');
        await selectFixture('r54-b');
        const before = await snapshot('r54-b');
        await respond(retry, { code: 1, job_id: 221, job: pendingJob(221, 'r54-a', { total: 2, translated: 1 }) });
        await sleep(350);
        const after = await snapshot('r54-b');
        const partialAfter = await snapshot('r54-a');
        check('late A retry response leaves B unchanged and A partial intact', () => {
            assert.deepEqual(after, before);
            assert.equal(partialAfter.translation, 1);
            assert.match(partialAfter.text, /A one/);
            assert.match(partialAfter.text, /Second A/);
            assert.ok(partialAfter.html.includes('NB-ai-translation-retry'));
        });
    }
    await delayedRetryCase();

    async function delayedCancelCase() {
        await resetPage();
        await buildFixture({ hash: 'r54-a', label: 'A', selected: true, summaryHash: 'r54-a', content: '<p>Source A</p>' });
        await buildFixture({ hash: 'r54-b', label: 'B', selected: false, summaryHash: 'r54-b', content: '<p>Source B</p>' });
        await clickTranslate('r54-a');
        const post = await waitForRequest((e) => e.method === 'POST' && e.path.endsWith('/translate/article'));
        await respond(post, { code: 1, job_id: 231, job: pendingJob(231, 'r54-a', { total: 2, translated: 0 }) });
        const poll = await waitForRequest((e) => e.method === 'GET' && e.path === '/reader/translate/job/231');
        await respond(poll, { code: 1, job: pendingJob(231, 'r54-a', { total: 2, translated: 0, status: 'running' }) });
        await page.waitForFunction(() => {
            const root = document.querySelector('#r54-fixtures .NB-feed-story[data-nb-story-id="r54-a"]');
            return !!(root && root.querySelector('.NB-ai-translation-progress .NB-ai-translation-cancel'));
        }, null, { timeout: 6000 });
        await page.locator('#r54-fixtures .NB-feed-story[data-nb-story-id="r54-a"] .NB-ai-translation-progress .NB-ai-translation-cancel').click();
        const cancel = await waitForRequest((e) => e.method === 'POST' && e.path === '/reader/translate/job/231/cancel');
        await selectFixture('r54-b');
        const before = await snapshot('r54-b');
        await respond(cancel, { code: 1, job_id: 231, job: pendingJob(231, 'r54-a', { total: 2, translated: 0, status: 'cancelled' }) });
        await sleep(350);
        const after = await snapshot('r54-b');
        const a = await snapshot('r54-a');
        check('late A cancel response leaves B unchanged and A progress intact', () => {
            assert.deepEqual(after, before);
            assert.match(a.progress, /Translating/);
            assert.equal(a.translation, 0);
        });
    }
    await delayedCancelCase();

    // ---------------------------------------------------------------------
    // 4. Server responses that do not match the captured job are dropped.
    // ---------------------------------------------------------------------
    await resetPage();
    await buildFixture({ hash: 'r54-b', label: 'B', selected: true, summaryHash: 'r54-b', content: '<p>Source B</p>' });
    await clickTranslate('r54-b');
    const postMismatch = await waitForRequest((e) => e.method === 'POST' && e.path.endsWith('/translate/article'));
    await respond(postMismatch, { code: 1, job_id: 301, job: doneJob(999, 'r54-b', [block('b1', 'paragraph', 'Source B', 'Wrong id')]) });
    await sleep(300);
    let mismatchSnap = await snapshot('r54-b');
    check('POST response whose job.id disagrees with job_id is dropped', () => {
        assert.equal(mismatchSnap.translation, 0);
        assert.equal(mismatchSnap.error, '');
        assert.equal(mismatchSnap.loadingClass, false);
        assert.ok(!/Wrong id/.test(mismatchSnap.text));
    });

    await resetPage();
    await buildFixture({ hash: 'r54-b', label: 'B', selected: true, summaryHash: 'r54-b', content: '<p>Source B</p>' });
    await clickTranslate('r54-b');
    const postWrongStory = await waitForRequest((e) => e.method === 'POST' && e.path.endsWith('/translate/article'));
    await respond(postWrongStory, { code: 1, job_id: 302, job: doneJob(302, 'r54-other', [block('b1', 'paragraph', 'Other', 'Other story')]) });
    await sleep(300);
    mismatchSnap = await snapshot('r54-b');
    check('POST response for another story_hash is dropped', () => {
        assert.equal(mismatchSnap.translation, 0);
        assert.equal(mismatchSnap.error, '');
        assert.equal(mismatchSnap.loadingClass, false);
        assert.ok(!/Other story/.test(mismatchSnap.text));
    });

    await resetPage();
    await buildFixture({ hash: 'r54-b', label: 'B', selected: true, summaryHash: 'r54-b', content: '<p>Source B</p>' });
    await clickTranslate('r54-b');
    const postForPoll = await waitForRequest((e) => e.method === 'POST' && e.path.endsWith('/translate/article'));
    await respond(postForPoll, { code: 1, job_id: 311, job: pendingJob(311, 'r54-b') });
    const wrongPoll = await waitForRequest((e) => e.method === 'GET' && e.path === '/reader/translate/job/311');
    await respond(wrongPoll, { code: 1, job: doneJob(999, 'r54-b', [block('b1', 'paragraph', 'Source B', 'Wrong poll id')]) });
    await sleep(350);
    mismatchSnap = await snapshot('r54-b');
    check('poll response for a different job id is dropped and polling continues', () => {
        assert.equal(mismatchSnap.translation, 0);
        assert.equal(mismatchSnap.error, '');
        assert.ok(!/Wrong poll id/.test(mismatchSnap.text));
    });

    // ---------------------------------------------------------------------
    // 5. Semantic table grouping, bilingual tables, safe links/images, and
    //    no block elements nested inside paragraphs/headings/quotes.
    // ---------------------------------------------------------------------
    await resetPage();
    await buildFixture({ hash: 'r54-b', label: 'B', selected: true, summaryHash: 'r54-b', content: '<p>Source B</p>' });
    await clickTranslate('r54-b');
    const postTable = await waitForRequest((e) => e.method === 'POST' && e.path.endsWith('/translate/article'));
    const tableBlocks = [
        block('b1', 'paragraph', 'Intro', 'Intro 译'),
        block('b2', 'table_row', 'Name | Value', '名称 | 数值', { cells: ['Name', 'Value'], header_cells: [true, true] }),
        block('b3', 'table_row', 'A | 1', '甲 | 1', { cells: ['A', '1'] }),
        block('b4', 'paragraph', 'Outro', 'Outro 译', {
            links: [
                { href: 'javascript:alert(1)', text: 'bad' },
                { href: 'https://example.invalid/x', text: 'good' }
            ],
            images: [
                { src: 'data:image/png;base64,AAA', alt: 'bad image' },
                { src: 'https://example.invalid/i.png', alt: 'good image' }
            ]
        })
    ];
    await respond(postTable, { code: 1, job_id: 401, job: doneJob(401, 'r54-b', tableBlocks) });
    await waitForTranslation('r54-b');
    const tableInfo = await page.evaluate(() => {
        const root = document.querySelector('#r54-fixtures .NB-feed-story[data-nb-story-id="r54-b"]');
        const content = root.querySelector('.NB-feed-story-content');
        const table = content.querySelector('table.NB-ai-translation-table');
        const wrap = content.querySelector('.NB-ai-translation-table-wrap');
        return {
            tables: content.querySelectorAll('table').length,
            wraps: content.querySelectorAll('.NB-ai-translation-table-wrap').length,
            theadRows: table ? table.querySelectorAll('thead tr').length : 0,
            th: table ? table.querySelectorAll('thead th').length : 0,
            tbodyRows: table ? table.querySelectorAll('tbody tr').length : 0,
            headerTexts: table ? Array.from(table.querySelectorAll('thead th')).map((el) => el.innerText) : [],
            bodyTexts: table ? Array.from(table.querySelectorAll('tbody td')).map((el) => el.innerText) : [],
            scope: table && table.querySelector('thead th') ? table.querySelector('thead th').getAttribute('scope') : '',
            wrapRole: wrap ? wrap.getAttribute('role') : '',
            wrapTabindex: wrap ? wrap.getAttribute('tabindex') : '',
            nestedBlockInParagraph: content.querySelectorAll('p > div, p > figure, p > h1, p > h2, p > h3, p > h4, p > h5, p > h6, p > blockquote, p > table, h2 > div, h3 > div, blockquote > div').length,
            links: Array.from(content.querySelectorAll('a')).map((el) => el.getAttribute('href')),
            linkRels: Array.from(content.querySelectorAll('a')).map((el) => el.getAttribute('rel')),
            figures: content.querySelectorAll('figure.NB-ai-translation-figure').length,
            images: Array.from(content.querySelectorAll('figure.NB-ai-translation-figure img')).map((el) => el.getAttribute('src'))
        };
    });
    check('consecutive table rows become one semantic table; links/images are protocol-filtered', () => {
        assert.equal(tableInfo.tables, 1);
        assert.equal(tableInfo.wraps, 1);
        assert.equal(tableInfo.theadRows, 1);
        assert.equal(tableInfo.th, 2);
        assert.equal(tableInfo.tbodyRows, 1);
        assert.deepEqual(tableInfo.headerTexts, ['名称', '数值']);
        assert.deepEqual(tableInfo.bodyTexts, ['甲', '1']);
        assert.equal(tableInfo.scope, 'col');
        assert.equal(tableInfo.wrapRole, 'region');
        assert.equal(tableInfo.wrapTabindex, '0');
        assert.equal(tableInfo.nestedBlockInParagraph, 0);
        assert.deepEqual(tableInfo.links, ['https://example.invalid/x']);
        assert.ok(tableInfo.linkRels.every((rel) => /noopener/.test(rel) && /noreferrer/.test(rel)));
        assert.deepEqual(tableInfo.images, ['https://example.invalid/i.png']);
        assert.equal(tableInfo.figures, 1);
    });
    await page.locator('#r54-fixtures .NB-feed-story[data-nb-story-id="r54-b"] .NB-ai-translation-mode[data-mode="bilingual"]').click();
    await page.waitForFunction(() => {
        const root = document.querySelector('#r54-fixtures .NB-feed-story[data-nb-story-id="r54-b"]');
        const button = root && root.querySelector('.NB-ai-translation-mode[data-mode="bilingual"]');
        return !!(button && button.getAttribute('aria-pressed') === 'true');
    }, null, { timeout: 5000 });
    const bilingualInfo = await page.evaluate(() => {
        const root = document.querySelector('#r54-fixtures .NB-feed-story[data-nb-story-id="r54-b"]');
        const content = root.querySelector('.NB-feed-story-content');
        return {
            tables: content.querySelectorAll('table').length,
            cellOriginals: content.querySelectorAll('th .NB-ai-translation-original, td .NB-ai-translation-original').length,
            tableOriginals: Array.from(content.querySelectorAll('table .NB-ai-translation-original')).map((el) => el.innerText),
            paragraphOriginal: content.querySelector('.NB-ai-translation-block .NB-ai-translation-original') ? content.querySelector('.NB-ai-translation-block .NB-ai-translation-original').innerText : '',
            nested: content.querySelectorAll('p > .NB-ai-translation-original, h2 > .NB-ai-translation-original, blockquote > .NB-ai-translation-original').length,
            pressed: content.querySelector('.NB-ai-translation-mode[data-mode="bilingual"]').getAttribute('aria-pressed')
        };
    });
    check('bilingual mode supports table cells without illegal block nesting', () => {
        assert.equal(bilingualInfo.tables, 1);
        assert.equal(bilingualInfo.cellOriginals, 4);
        assert.deepEqual(bilingualInfo.tableOriginals, ['Name', 'Value', 'A', '1']);
        assert.equal(bilingualInfo.paragraphOriginal, 'Intro');
        assert.equal(bilingualInfo.nested, 0);
        assert.equal(bilingualInfo.pressed, 'true');
    });

    // ---------------------------------------------------------------------
    // 6. Partial job: missing block is marked, retry fills only the missing
    //    block, and the retry response is matched to the same job.
    // ---------------------------------------------------------------------
    await resetPage();
    await buildFixture({ hash: 'r54-b', label: 'B', selected: true, summaryHash: 'r54-b', content: '<p>Source B</p>' });
    await clickTranslate('r54-b');
    const postPartial = await waitForRequest((e) => e.method === 'POST' && e.path.endsWith('/translate/article'));
    const partial = [
        block('b1', 'paragraph', 'One', '一'),
        block('b2', 'paragraph', 'Two', '')
    ];
    await respond(postPartial, { code: 1, job_id: 501, job: doneJob(501, 'r54-b', partial, 'partial') });
    await page.waitForFunction(() => {
        const root = document.querySelector('#r54-fixtures .NB-feed-story[data-nb-story-id="r54-b"]');
        return !!(root && root.querySelector('.NB-ai-translation-warning') && root.querySelector('.NB-ai-translation-missing') && root.querySelector('.NB-ai-translation-retry'));
    }, null, { timeout: 6000 });
    const partialInfo = await page.evaluate(() => {
        const root = document.querySelector('#r54-fixtures .NB-feed-story[data-nb-story-id="r54-b"]');
        const content = root.querySelector('.NB-feed-story-content');
        return {
            missing: content.querySelectorAll('.NB-ai-translation-missing').length,
            warning: content.querySelector('.NB-ai-translation-warning').innerText,
            retry: content.querySelector('.NB-ai-translation-retry').innerText
        };
    });
    mark = requests.length;
    await page.locator('#r54-fixtures .NB-feed-story[data-nb-story-id="r54-b"] .NB-ai-translation-retry').click();
    const retryReq = await waitForRequest((e) => e.method === 'POST' && e.path === '/reader/translate/job/501/retry');
    await respond(retryReq, { code: 1, job_id: 501, job: pendingJob(501, 'r54-b', { total: 2, translated: 1 }) });
    const retryPoll = await waitForRequest((e) => e.method === 'GET' && e.path === '/reader/translate/job/501');
    await respond(retryPoll, { code: 1, job: doneJob(501, 'r54-b', [block('b1', 'paragraph', 'One', '一'), block('b2', 'paragraph', 'Two', '二')]) });
    await page.waitForFunction(() => {
        const root = document.querySelector('#r54-fixtures .NB-feed-story[data-nb-story-id="r54-b"]');
        const content = root && root.querySelector('.NB-feed-story-content');
        return !!(content && /二/.test(content.innerText) && !content.querySelector('.NB-ai-translation-missing'));
    }, null, { timeout: 6000 });
    check('partial marks missing blocks and retry completes only the same job', () => {
        assert.equal(partialInfo.missing, 1);
        assert.match(partialInfo.warning, /Some blocks could not be translated/);
        assert.match(partialInfo.retry, /Retry missing blocks/);
        assert.equal(requests.slice(mark).filter((e) => e.path === '/reader/translate/job/501/retry').length, 1);
        assert.equal(requests.slice(mark).filter((e) => e.path === '/reader/translate/article').length, 0);
    });

    // ---------------------------------------------------------------------
    // 7. A -> B -> A must not reuse the old A epoch.  The first A response is
    //    dropped; the second A request renders.
    // ---------------------------------------------------------------------
    await setupAB();
    await selectFixture('r54-a');
    await clickTranslate('r54-a');
    const postA1 = await waitForRequest((e) => e.method === 'POST' && e.path.endsWith('/translate/article'));
    await selectFixture('r54-b');
    await selectFixture('r54-a');
    await clickTranslate('r54-a');
    const postA2 = await waitForRequest((e) => e.method === 'POST' && e.path.endsWith('/translate/article'));
    check('A -> B -> A creates a fresh request for A', () => {
        assert.notEqual(postA1.seq, postA2.seq);
        assert.equal(JSON.parse(postA2.body).story_hash, 'r54-a');
    });
    await respond(postA1, { code: 1, job_id: 601, job: doneJob(601, 'r54-a', [block('b1', 'paragraph', 'Source A', 'Old A')]) });
    await sleep(300);
    let aRapid = await snapshot('r54-a');
    check('old A response is dropped after A -> B -> A', () => {
        assert.equal(aRapid.translation, 0);
        assert.ok(!/Old A/.test(aRapid.text));
    });
    await respond(postA2, { code: 1, job_id: 602, job: doneJob(602, 'r54-a', [block('b1', 'paragraph', 'Source A', 'New A')]) });
    await waitForTranslation('r54-a');
    aRapid = await snapshot('r54-a');
    const bRapid = await snapshot('r54-b');
    check('new A response renders only the new job and B stays original', () => {
        assert.match(aRapid.text, /New A/);
        assert.ok(!/Old A/.test(aRapid.text));
        assert.equal(bRapid.translation, 0);
        assert.equal(bRapid.text.trim(), 'Source B');
    });

    await context.close();
    check('no page errors', () => assert.deepEqual(errors, []));
    console.log('r54 translation behavior: ' + checks + ' checks passed');
} finally {
    await browser.close();
}
