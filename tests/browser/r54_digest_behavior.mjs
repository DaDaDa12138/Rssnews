// R54: digest action idempotency, preview staleness, citation targets and
// zero-call history/export.  These checks drive the real reader digest page
// with synthetic digest endpoints; no provider or production request is made.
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
const check = async (name, fn) => { await fn(); checks += 1; console.log('ok - ' + name); };

async function login(page) {
    await page.goto(BASE_URL + '/', { waitUntil: 'domcontentloaded', timeout: 60000 });
    if (await page.locator('input[name="login-username"]').count()) {
        await page.fill('input[name="login-username"]', USERNAME);
        await page.fill('input[name="login-password"]', PASSWORD);
        await page.locator('input[name="login-password"]').press('Enter');
    }
    await page.waitForFunction(() => window.NEWSBLUR && NEWSBLUR.reader, null, { timeout: 60000 });
}

async function ensure_digest_js(page) {
    const has_r54 = await page.evaluate(() => {
        const proto = window.NEWSBLUR && NEWSBLUR.ReaderAIDigest && NEWSBLUR.ReaderAIDigest.prototype;
        return !!(proto && typeof proto.stable_action_id === 'function' && typeof proto.reader_story_href === 'function');
    });
    if (has_r54) return;
    await page.evaluate(() => {
        const old = window.NEWSBLUR && NEWSBLUR.app && NEWSBLUR.app.ai_digest;
        if (!old) return;
        if (typeof old.stop_stream === 'function') old.stop_stream();
        if (typeof old.stop_polling === 'function') old.stop_polling();
        if (typeof old.remove === 'function') old.remove();
        else if (old.$el) old.$el.remove();
    });
    await page.addScriptTag({
        path: path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../media/js/newsblur/reader/reader_ai_digest.js')
    });
    await page.evaluate(() => {
        const view = new NEWSBLUR.ReaderAIDigest({});
        NEWSBLUR.app.ai_digest = view;
        NEWSBLUR.reader.ai_digest_view = view;
        const host = document.querySelector('.NB-digest-host') || document.body;
        host.appendChild(view.$el[0]);
    });
}

function sse(events) {
    return events.map((event) => 'data: ' + JSON.stringify(event) + '\n\n').join('');
}

const DIGEST_FEED = { id: 1, title: 'Feed A', count: 3, total: 3 };
const PREVIEW_MANIFEST = 'r54-preview-manifest';
const STABLE_HASH = 'planned-r54';

function preview_payload(preview_seq) {
    return {
        code: 1,
        output_limit: 60,
        budget_hint: '2 calls · about 1,200 tokens',
        campaign: null,
        total: 3,
        feed_count: 1,
        window_hours: 24,
        output_language: 'en',
        source_languages: [],
        source_language: 'en',
        by_language: { en: 2 },
        no_content_count: 1,
        content: {
            picked: 3, readable: 2, sent: 2, matched: 3, window_matched: 3,
            scanned: 4, language_excluded: 0, unread_excluded: 0,
            no_content: 1, insufficient_text: 0, title_only: 0,
            selected_feeds: 1, input_saved_fulltext: 2, input_rss: 0, input_truncated: 0
        },
        state: 'normal_multi',
        state_message: '',
        fast_limit: 60,
        estimated_tokens: 1200,
        estimate: {
            mode: 'full', depth: 'standard', selected_stories: 2,
            readable_stories: 2, item_limit: 60, char_limit: 24000,
            input_budget_chars: 18000, single_call: false, batches: 1,
            map_calls: 1, merge_calls: 1, single_calls: 0, calls: 2,
            input_chars: 6000, input_tokens: 1000, max_output_tokens: 400,
            max_output_tokens_per_call: 200, estimated_tokens: 1200,
            planned_count: 2, planned_ids_hash: STABLE_HASH,
            prompt_version: 'r54-p1', note: ''
        },
        sample: [],
        manifest_key: PREVIEW_MANIFEST,
        repair: null, parent_id: null, parent_revision: null,
        preview_token: 'r54-preview-token-' + preview_seq,
        preview_expires_at: new Date(Date.now() + 3600000).toISOString(),
        preview_manifest_key: PREVIEW_MANIFEST,
        options: { scope: 'all', selected_story_hashes: [] }
    };
}

function digest_payload(id) {
    return {
        id,
        status: 'done',
        overview: '',
        bullets: [
            { label: '政策', text: '利率保持不变 [[#h1]]', sources: ['h1'] },
            { label: '市场', text: '投资者保持观望', sources: ['h2'] }
        ],
        sections: [{
            feed_id: 1,
            title: 'Feed A',
            count: 2,
            line: '',
            stories: [
                { hash: 'h1', title: 'Story A', permalink: 'https://example.test/a', feed_id: 1 },
                { hash: 'h2', title: 'Story B', permalink: 'https://example.test/b', feed_id: 1 }
            ],
            citations: {
                h1: { hash: 'h1', title: 'Story A', permalink: 'https://example.test/a', feed_id: 1 },
                h2: { hash: 'h2', title: 'Story B', permalink: 'https://example.test/b', feed_id: 1 }
            }
        }],
        coverage: { matched: 3, scope_total: 3, submitted: 2, valid: 2, missing: 0, failed: 0, themes: 2 },
        feed_count: 1,
        story_count: 2,
        window_hours: 24,
        model: 'test-model',
        options: {
            citation_audit: { occurrence_count: 2, unique_story_count: 2 },
            output_language: 'en',
            depth: 'standard'
        },
        digest_mode: 'full'
    };
}

const browser = await chromium.launch({ executablePath: CHROME, args: ['--no-sandbox', '--disable-dev-shm-usage'] });
const errors = [];
let page;
try {
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    page = await context.newPage();
    page.on('pageerror', (error) => errors.push(String(error)));
    await login(page);
    await page.evaluate(() => {
        Object.keys(localStorage)
            .filter((key) => key.indexOf('nb-digest-') === 0)
            .forEach((key) => localStorage.removeItem(key));
    });

    let preview_seq = 0;
    let stream_seq = 0;
    let stale_next_stream = false;
    const preview_requests = [];
    const stream_requests = [];
    const cancel_requests = [];
    const history_requests = [];
    const detail_requests = [];

    await page.route('**/reader/ai/digest/**', async (route) => {
        const req = route.request();
        const url = new URL(req.url());
        const pathname = url.pathname.replace(/\/+$/, '');
        let body = null;
        const raw = req.postData();
        if (raw) {
            try { body = JSON.parse(raw); } catch (error) { body = raw; }
        }
        const json = (payload, status = 200) => route.fulfill({
            status,
            contentType: 'application/json',
            body: JSON.stringify(payload)
        });

        if (pathname.endsWith('/ai/digest/feeds')) {
            return json({ code: 1, folders: [], feeds: [DIGEST_FEED], loose: [] });
        }
        if (pathname.endsWith('/ai/digest/preview/items')) {
            return json({ code: 1, items: [], feeds: [], total: 0, page: 1, page_count: 1 });
        }
        if (pathname.endsWith('/ai/digest/preview')) {
            preview_seq += 1;
            preview_requests.push(body);
            return json(preview_payload(preview_seq));
        }
        if (pathname.endsWith('/ai/digest/history')) {
            history_requests.push(body);
            return json({
                code: 1,
                digests: [{
                    id: 101, status: 'done', created_at_local: '2026-12-24 12:00',
                    feed_count: 1, story_count: 2, partial: false,
                    options: { citation_audit: { occurrence_count: 2, unique_story_count: 2 } },
                    digest_mode: 'full',
                    coverage: { matched: 3, scope_total: 3, submitted: 2, valid: 2, missing: 0, failed: 0 }
                }]
            });
        }
        if (/\/ai\/digest\/\d+\/cancel$/.test(pathname)) {
            cancel_requests.push(body);
            return json({ code: 1 });
        }
        if (/\/ai\/digest\/\d+$/.test(pathname)) {
            detail_requests.push(body);
            return json({ code: 1, digest: digest_payload(101) });
        }
        if (pathname.endsWith('/ai/digest/stream')) {
            stream_seq += 1;
            stream_requests.push(body);
            await sleep(250);
            if (stale_next_stream) {
                stale_next_stream = false;
                return route.fulfill({
                    status: 200,
                    contentType: 'text/event-stream',
                    headers: { 'Cache-Control': 'no-cache' },
                    body: sse([{
                        type: 'failed', seq: 1, digest_id: 102, stage: 'error',
                        preview_changed: true,
                        message: 'Stories changed since that preview. Preview the selection again.'
                    }])
                });
            }
            const digest = digest_payload(101);
            return route.fulfill({
                status: 200,
                contentType: 'text/event-stream',
                headers: { 'Cache-Control': 'no-cache' },
                body: sse([
                    { type: 'accepted', seq: 1, digest_id: 101, story_count: 2, feed_count: 1 },
                    { type: 'content_delta', seq: 2, text: '• 利率保持不变 [[#h1]]' },
                    { type: 'completed', seq: 3, digest }
                ])
            });
        }
        return json({ code: 1 });
    });

    await page.goto(BASE_URL + '/digest', { waitUntil: 'domcontentloaded', timeout: 60000 });
    await page.waitForFunction(() => window.NEWSBLUR && NEWSBLUR.app && NEWSBLUR.app.ai_digest, null, { timeout: 60000 });
    await ensure_digest_js(page);
    await page.waitForSelector('.NB-digest-feed[data-feed="1"]', { timeout: 30000 });

    await page.click('.NB-digest-feed[data-feed="1"]');
    await page.click('.NB-digest-generate');
    await page.waitForFunction(() => {
        const view = NEWSBLUR.app.ai_digest;
        return view.preview_ready && view.preview_token && !view.previewing;
    }, null, { timeout: 30000 });

    await check('preview shows real counts, gaps and the call upper bound', async () => {
        assert.equal(preview_requests.length, 1);
        assert.equal(stream_requests.length, 0);
        const stats = await page.evaluate(() => document.querySelector('.NB-digest-preview-stats').textContent);
        assert.match(stats, /Picked\s*3/);
        assert.match(stats, /Readable\s*2/);
        assert.match(stats, /Estimated to send\s*2/);
        assert.match(stats, /Skipped\s*1/);
        assert.match(stats, /Sources\s*1/);
        assert.match(stats, /Est\. calls\s*2/);
        const primary = await page.locator('.NB-digest-generate').innerText();
        assert.match(primary, /Generate 2 articles · 1 source/);
    });

    const stable_id = await page.evaluate(() => {
        const view = NEWSBLUR.app.ai_digest;
        return view.stable_action_id(view.selected_ids());
    });

    await page.evaluate(() => {
        const button = document.querySelector('.NB-digest-generate');
        button.click();
        button.click();
    });
    await page.waitForFunction(() => {
        const view = NEWSBLUR.app.ai_digest;
        return !view.loading && view.result && view.result.id === 101;
    }, null, { timeout: 30000 });

    await check('a rapid double click starts one paid stream with the frozen action id', async () => {
        assert.equal(stream_requests.length, 1);
        assert.equal(cancel_requests.length, 0);
        assert.equal(preview_requests.length, 1);
        assert.equal(stream_requests[0].client_job_id, stable_id);
        assert.equal(stream_requests[0].refresh, false);
    });

    await check('the completed result shows coverage, citations and both targets', async () => {
        const result_text = await page.evaluate(() => NEWSBLUR.app.ai_digest.$result.text());
        assert.match(result_text, /2 of 3 in scope summarized/);
        assert.match(result_text, /Citations 2 · 2 unique stories/);
        const state = await page.evaluate(() => NEWSBLUR.app.ai_digest.$result.find('.NB-digest-state').first().text());
        assert.equal(state, 'Completed');
        const citation = await page.evaluate(() => {
            const $a = NEWSBLUR.app.ai_digest.$result.find('a.NB-digest-citation').first();
            return { href: $a.attr('href'), text: $a.text() };
        });
        assert.equal(citation.href, 'https://example.test/a');
        assert.match(citation.text, /^\[1\]$/);
        const reader_link = await page.evaluate(() => {
            const $a = NEWSBLUR.app.ai_digest.$result.find('a.NB-digest-citation-reader').first();
            return { href: $a.attr('href'), text: $a.text() };
        });
        assert.equal(reader_link.href, '/site/1/?story=h2');
        assert.equal(reader_link.text, 'Open in reader');
    });

    await check('copy and download contain only the result text and citations', async () => {
        await page.evaluate(() => {
            window.__r54_copied = null;
            window.__r54_blob = null;
            window.__r54_download = null;
            try {
                Object.defineProperty(navigator, 'clipboard', {
                    configurable: true,
                    value: {
                        writeText: async (text) => { window.__r54_copied = text; }
                    }
                });
            } catch (error) {
                window.__r54_clipboard_error = String(error);
            }
            URL.createObjectURL = function (blob) {
                window.__r54_blob = blob;
                return 'blob:r54-test';
            };
            URL.revokeObjectURL = function () {};
            const original_click = HTMLAnchorElement.prototype.click;
            HTMLAnchorElement.prototype.click = function () {
                if (this.download) {
                    window.__r54_download = { download: this.download, href: this.href };
                    return;
                }
                return original_click.call(this);
            };
        });
        await page.locator('.NB-digest-result .NB-digest-copy:visible').click();
        await page.waitForFunction(() => typeof window.__r54_copied === 'string', null, { timeout: 10000 });
        const copied = await page.evaluate(() => window.__r54_copied);
        assert.ok(copied.includes('利率保持不变'));
        assert.ok(copied.includes('[1](https://example.test/a)'));
        assert.ok(copied.includes('[2](https://example.test/b)'));
        assert.ok(!copied.includes('Generate this brief'));
        assert.ok(!copied.includes('client_job_id'));
        assert.ok(!copied.includes('[[#'));

        await page.locator('.NB-digest-result .NB-digest-download:visible').click();
        await page.waitForFunction(() => window.__r54_download && window.__r54_download.download === 'digest-101.md', null, { timeout: 10000 });
        const downloaded = await page.evaluate(async () => window.__r54_blob ? await window.__r54_blob.text() : null);
        assert.equal(downloaded, copied);
    });

    await check('opening history renders the saved result without preview or stream calls', async () => {
        const before_preview = preview_requests.length;
        const before_stream = stream_requests.length;
        await page.click('.NB-digest-tab[data-digest-tab="history"]');
        await page.waitForSelector('.NB-digest-history-open', { timeout: 20000 });
        await page.click('.NB-digest-history-open');
        await page.waitForFunction(() => {
            const view = NEWSBLUR.app.ai_digest;
            return view.history_result && view.history_result.id === 101;
        }, null, { timeout: 20000 });
        await sleep(200);
        assert.equal(preview_requests.length, before_preview);
        assert.equal(stream_requests.length, before_stream);
        assert.equal(history_requests.length, 1);
        assert.equal(detail_requests.length, 1);
        const history_text = await page.evaluate(() => NEWSBLUR.app.ai_digest.$history_detail.text());
        assert.match(history_text, /利率保持不变/);
        assert.match(history_text, /2 of 3 in scope summarized/);
    });

    await page.click('.NB-digest-tab[data-digest-tab="new"]');
    await page.locator('.NB-digest-result .NB-digest-regenerate:visible').waitFor({ timeout: 10000 });
    await page.locator('.NB-digest-result .NB-digest-regenerate:visible').click();
    await page.waitForFunction(() => {
        const view = NEWSBLUR.app.ai_digest;
        return !view.previewing && view.preview_ready && view.regenerate_action === true;
    }, null, { timeout: 30000 });
    assert.equal(preview_requests.length, 2);

    stale_next_stream = true;
    await page.click('.NB-digest-generate');
    await page.waitForFunction(() => {
        const view = NEWSBLUR.app.ai_digest;
        const status = document.querySelector('.NB-digest-preview-status');
        return !view.loading && view.preview_ready === false && status &&
            status.textContent.indexOf('Stories changed since that preview') !== -1;
    }, null, { timeout: 30000 });

    await check('explicit regenerate uses a new action id and refresh', async () => {
        assert.equal(stream_requests.length, 2);
        assert.equal(stream_requests[1].refresh, true);
        assert.notEqual(stream_requests[1].client_job_id, stable_id);
        assert.equal(stream_requests[1].client_job_id.length > 8, true);
    });

    await check('a stale submit asks for a fresh preview instead of widening the scope', async () => {
        assert.equal(preview_requests.length, 2, 'stale submit must not trigger an automatic preview');
        assert.equal(stream_requests.length, 2);
        assert.equal(await page.evaluate(() => NEWSBLUR.app.ai_digest.preview_ready), false);
        const label = await page.locator('.NB-digest-generate').innerText();
        assert.match(label, /Preview selection/);
        const status = await page.locator('.NB-digest-preview-status').innerText();
        assert.match(status, /Stories changed since that preview/);
    });

    await context.close();
    await check('no page errors', async () => assert.deepEqual(errors, []));
    console.log('r54 digest behavior: ' + checks + ' checks passed');
} finally {
    await browser.close();
}
