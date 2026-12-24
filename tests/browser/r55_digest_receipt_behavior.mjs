// R55-C: digest usage transparency. Drives the real reader digest page with
// synthetic digest endpoints; no provider or production request is made.
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import assert from 'node:assert/strict';

const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');

const BASE_URL = (process.env.R55_BASE_URL || process.env.R54_BASE_URL || 'http://127.0.0.1:8091').replace(/\/$/, '');
const USERNAME = process.env.R55_USERNAME || process.env.R54_USERNAME || process.env.R39_USERNAME || 'r37local';
const PASSWORD = process.env.R55_PASSWORD || process.env.R54_PASSWORD || process.env.R39_PASSWORD || 'R37localpass!';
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
    const has_r55 = await page.evaluate(() => {
        const proto = window.NEWSBLUR && NEWSBLUR.ReaderAIDigest && NEWSBLUR.ReaderAIDigest.prototype;
        return !!(proto && typeof proto.stable_action_id === 'function' &&
            typeof proto.receipt_numbers === 'function' && typeof proto.render_plan_strip === 'function');
    });
    if (has_r55) return;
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
    await page.addStyleTag({
        path: path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../media/css/reader/r55_digest_receipt.css')
    });
    await page.evaluate(() => {
        const view = new NEWSBLUR.ReaderAIDigest({});
        NEWSBLUR.app.ai_digest = view;
        NEWSBLUR.reader.ai_digest_view = view;
        const host = document.querySelector('.NB-digest-host') || document.body;
        host.appendChild(view.$el[0]);
    });
}

async function install_request_probe(page) {
    await page.evaluate(() => {
        window.__r55_xhr = [];
        window.__r55_fetch = [];
        const original_open = XMLHttpRequest.prototype.open;
        XMLHttpRequest.prototype.open = function (method, url) {
            window.__r55_xhr.push(String(url));
            return original_open.apply(this, arguments);
        };
        const original_fetch = window.fetch;
        if (original_fetch) {
            window.fetch = function (input) {
                window.__r55_fetch.push(String(input && input.url ? input.url : input));
                return original_fetch.apply(this, arguments);
            };
        }
    });
}

function sse(events) {
    return events.map((event) => 'data: ' + JSON.stringify(event) + '\n\n').join('');
}

const DIGEST_FEED = { id: 1, title: 'Feed A', count: 3, total: 3 };
const PREVIEW_MANIFEST = 'r55-preview-manifest';
const STABLE_HASH = 'planned-r55';
const OWNER_SCOPE = 'ownerhash-r55';

function preview_payload(preview_seq, options = {}) {
    const payload = {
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
            prompt_version: 'r55-p1', note: ''
        },
        sample: [],
        manifest_key: PREVIEW_MANIFEST,
        repair: null, parent_id: null, parent_revision: null,
        preview_token: 'r55-preview-token-' + preview_seq,
        preview_expires_at: new Date(Date.now() + 3600000).toISOString(),
        preview_manifest_key: PREVIEW_MANIFEST,
        options: { scope: 'all', selected_story_hashes: [] }
    };
    if (options.no_estimate) {
        payload.estimate = {};
        payload.estimated_tokens = 0;
    }
    if (options.budget) {
        payload.campaign = {
            user_id: 1, jobs: 10, attempts: 0, tokens: 0,
            limits: { jobs: 10, attempts: 1000, tokens: 1000000 }
        };
    }
    return payload;
}

function base_ledger(id, overrides = {}) {
    const ledger = {
        schema_version: 1,
        run_id: 'r55-run-' + id,
        logical_job_id: id,
        feature: 'ai_digest',
        input_kind: 'unread',
        owner_scope: OWNER_SCOPE,
        input_fingerprint: 'fp-' + id,
        target_language: 'en',
        model: {
            name: 'test-model', max_tokens: 400, max_input_chars: 18000,
            prompt_version: 'r55-p1'
        },
        plan: {
            calls: 2, map_calls: 1, merge_calls: 1, single_calls: 0, batches: 1,
            planned_count: 2, selected_stories: 2, readable_stories: 2,
            input_chars: 6000, input_tokens: 1000, max_output_tokens: 400,
            max_output_tokens_per_call: 200, estimated_tokens: 1200,
            reasoning_reserve_tokens: 0, prompt_version: 'r55-p1',
            planned_ids_hash: STABLE_HASH
        },
        actual: {
            attempts: 2, map: 1, merge: 0, single: 1, theme: 0, other: 0,
            summary: 1, chunk: 1
        },
        attempts: [
            {
                attempt_id: 'a1', phase: 'single', status: 'ok', http_status: 200,
                retry_index: 0, started_at: '2026-12-24T12:00:00Z',
                ended_at: '2026-12-24T12:00:01Z', latency_ms: 1000,
                usage_source: 'provider', may_have_billed: true,
                tokens: { prompt: 120, completion: 60, total: 180, reasoning: 0 },
                error_class: ''
            },
            {
                attempt_id: 'a2', phase: 'map', status: 'ok', http_status: 200,
                retry_index: 0, started_at: '2026-12-24T12:00:02Z',
                ended_at: '2026-12-24T12:00:03Z', latency_ms: 900,
                usage_source: 'provider', may_have_billed: true,
                tokens: { prompt: 80, completion: 40, total: 120, reasoning: 0 },
                error_class: ''
            }
        ],
        tokens: {
            plan_estimated: 1200,
            reported: { prompt: 200, completion: 100, total: 300, reasoning: 0 },
            provider_estimated: { prompt: 0, completion: 0, total: 0, reasoning: 0 },
            usage_counts: { reported: 2, estimated: 0, unknown: 0 },
            unknown_cost: false,
            may_have_billed_attempts: 2
        },
        budget: {
            events: [],
            reserve_count: 2, reserve_tokens: 1600,
            settle_count: 2, settle_tokens: 1600, settle_actual_tokens: 300,
            release_count: 0, release_tokens: 0,
            deny_count: 0, unavailable_count: 0,
            unknown_count: 0, unknown_tokens: 0
        },
        cache_hit: false,
        status: 'done',
        started_at: '2026-12-24T12:00:00Z',
        finished_at: '2026-12-24T12:00:04Z'
    };
    return Object.assign(ledger, overrides);
}

function legacy_ledger(id) {
    return base_ledger(id, {
        actual: { attempts: 0, map: 0, merge: 0, single: 0, theme: 0, other: 0, summary: 0, chunk: 0 },
        attempts: [],
        tokens: {
            plan_estimated: 1200,
            reported: { prompt: 0, completion: 0, total: 0, reasoning: 0 },
            provider_estimated: { prompt: 0, completion: 0, total: 0, reasoning: 0 },
            usage_counts: { reported: 0, estimated: 0, unknown: 0 },
            unknown_cost: false,
            may_have_billed_attempts: 0
        },
        budget: {
            events: [], reserve_count: 0, reserve_tokens: 0, settle_count: 0,
            settle_tokens: 0, settle_actual_tokens: 0, release_count: 0,
            release_tokens: 0, deny_count: 0, unavailable_count: 0,
            unknown_count: 0, unknown_tokens: 0
        },
        cache_hit: true
    });
}

function unknown_ledger(id) {
    return base_ledger(id, {
        actual: { attempts: 1, map: 0, merge: 0, single: 1, theme: 0, other: 0, summary: 1, chunk: 0 },
        attempts: [{
            attempt_id: 'u1', phase: 'single', status: 'ok', http_status: 200,
            retry_index: 0, started_at: '2026-12-24T12:00:00Z',
            ended_at: '2026-12-24T12:00:01Z', latency_ms: 1000,
            usage_source: 'unknown', may_have_billed: true,
            tokens: { prompt: 0, completion: 0, total: 0, reasoning: 0 },
            error_class: ''
        }],
        tokens: {
            plan_estimated: 1200,
            reported: { prompt: 0, completion: 0, total: 0, reasoning: 0 },
            provider_estimated: { prompt: 0, completion: 0, total: 0, reasoning: 0 },
            usage_counts: { reported: 0, estimated: 0, unknown: 1 },
            unknown_cost: true,
            may_have_billed_attempts: 1
        },
        budget: {
            events: [], reserve_count: 1, reserve_tokens: 800, settle_count: 0,
            settle_tokens: 0, settle_actual_tokens: 0, release_count: 0,
            release_tokens: 0, deny_count: 0, unavailable_count: 0,
            unknown_count: 1, unknown_tokens: 800
        }
    });
}

function digest_payload(id, ledger) {
    const options = {
        citation_audit: { occurrence_count: 4, unique_story_count: 2 },
        output_language: 'en',
        depth: 'standard'
    };
    if (ledger) options.ledger = ledger;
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
        options,
        digest_mode: 'full'
    };
}

const DIGESTS = {
    101: digest_payload(101, base_ledger(101)),
    102: digest_payload(102, null),
    103: digest_payload(103, legacy_ledger(103)),
    104: digest_payload(104, unknown_ledger(104))
};
const HISTORY_ROWS = [
    {
        id: 101, status: 'done', created_at_local: '2026-12-24 12:00',
        feed_count: 1, story_count: 2, partial: false, digest_mode: 'full',
        coverage: DIGESTS[101].coverage,
        has_ledger: true,
        ledger_summary: {
            run_id: 'r55-run-101', status: 'done', actual_requests: 2,
            cache_hit: false, reported_tokens: 300, reported_known: true,
            unknown_cost: false
        }
    },
    {
        id: 102, status: 'done', created_at_local: '2026-12-24 11:00',
        feed_count: 1, story_count: 2, partial: false, digest_mode: 'full',
        coverage: DIGESTS[102].coverage,
        has_ledger: false, ledger_summary: null
    },
    {
        id: 103, status: 'done', created_at_local: '2026-12-24 10:00',
        feed_count: 1, story_count: 2, partial: false, digest_mode: 'full',
        coverage: DIGESTS[103].coverage,
        has_ledger: true,
        ledger_summary: {
            run_id: 'r55-run-103', status: 'done', actual_requests: 0,
            cache_hit: true, reported_tokens: 0, reported_known: true,
            unknown_cost: false
        }
    },
    {
        id: 104, status: 'done', created_at_local: '2026-12-24 09:00',
        feed_count: 1, story_count: 2, partial: false, digest_mode: 'full',
        coverage: DIGESTS[104].coverage,
        has_ledger: true,
        ledger_summary: {
            run_id: 'r55-run-104', status: 'done', actual_requests: 1,
            cache_hit: false, reported_tokens: null, reported_known: false,
            unknown_cost: true
        }
    }
];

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
    let next_no_estimate = false;
    let next_budget = false;
    const preview_requests = [];
    const stream_requests = [];
    const history_requests = [];
    const detail_requests = [];
    const provider_requests = [];
    await page.route('**/chat/completions', async (route) => {
        provider_requests.push(route.request().url());
        return route.fulfill({
            status: 500,
            contentType: 'application/json',
            body: JSON.stringify({ error: 'provider must not be called' })
        });
    });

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
            const options = { no_estimate: next_no_estimate, budget: next_budget };
            next_no_estimate = false;
            next_budget = false;
            return json(preview_payload(preview_seq, options));
        }
        if (pathname.endsWith('/ai/digest/history')) {
            history_requests.push(body);
            return json({ code: 1, digests: HISTORY_ROWS });
        }
        if (/\/ai\/digest\/\d+\/cancel$/.test(pathname)) {
            return json({ code: 1 });
        }
        if (/\/ai\/digest\/\d+$/.test(pathname)) {
            const id = Number(pathname.match(/(\d+)$/)[1]);
            detail_requests.push(id);
            if (id === 999) {
                return json({ code: -1, message: 'that digest is not available' });
            }
            return json({ code: 1, digest: DIGESTS[id] });
        }
        if (pathname.endsWith('/ai/digest/stream')) {
            stream_seq += 1;
            stream_requests.push(body);
            await sleep(150);
            const digest = DIGESTS[101];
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
    await install_request_probe(page);
    await page.waitForSelector('.NB-digest-feed[data-feed="1"]', { timeout: 30000 });

    await page.click('.NB-digest-feed[data-feed="1"]');
    await page.click('.NB-digest-generate');
    await page.waitForFunction(() => {
        const view = NEWSBLUR.app.ai_digest;
        return view.preview_ready && view.preview_token && !view.previewing;
    }, null, { timeout: 30000 });

    await check('preview separates matched scope from the current plan', async () => {
        assert.equal(preview_requests.length, 1);
        assert.equal(stream_requests.length, 0);
        const plan = await page.evaluate(() => {
            const el = document.querySelector('.NB-digest-plan-strip');
            return {
                text: el.textContent,
                state: el.getAttribute('data-plan-state'),
                matched: el.getAttribute('data-matched'),
                selected: el.getAttribute('data-selected'),
                sources: el.getAttribute('data-sources'),
                not_processed: el.getAttribute('data-not-processed'),
                calls: el.getAttribute('data-calls'),
                tokens: el.getAttribute('data-tokens'),
                fingerprint: el.getAttribute('data-fingerprint')
            };
        });
        assert.equal(plan.state, 'ready');
        assert.match(plan.text, /Matched\s*3/);
        assert.match(plan.text, /Selected\s*2 articles\/1 source/);
        assert.match(plan.text, /Not processed\s*1/);
        assert.match(plan.text, /Est\.\s*2 requests/);
        assert.match(plan.text, /~1200 tokens/);
        assert.equal(plan.matched, '3');
        assert.equal(plan.selected, '2');
        assert.equal(plan.sources, '1');
        assert.equal(plan.not_processed, '1');
        assert.equal(plan.calls, '2');
        assert.equal(plan.tokens, '1200');
        const stable = await page.evaluate(() => {
            const view = NEWSBLUR.app.ai_digest;
            return view.stable_action_id(view.selected_ids());
        });
        assert.equal(plan.fingerprint, stable);
        const primary = await page.locator('.NB-digest-generate').innerText();
        assert.match(primary, /Generate 2 articles · 1 source/);
    });

    await check('an empty selected scope is not an error', async () => {
        const before = preview_requests.length;
        await page.evaluate(() => {
            const view = NEWSBLUR.app.ai_digest;
            view.preview_scope = 'selected';
            view.preview_scope_selected = {};
            view.preview();
        });
        await page.waitForSelector('.NB-digest-preview-empty', { timeout: 10000 });
        assert.equal(preview_requests.length, before, 'no server request for an empty selection');
        const empty_text = await page.locator('.NB-digest-preview-empty').innerText();
        assert.match(empty_text, /Select articles to include/);
        const status_class = await page.locator('.NB-digest-preview-status').getAttribute('class');
        assert.ok(!status_class.includes('NB-error'));
        const status = await page.locator('.NB-digest-preview-status').innerText();
        assert.match(status, /Nothing selected yet/);
        const label = await page.locator('.NB-digest-generate').innerText();
        assert.match(label, /Preview selection/);
        await page.evaluate(() => {
            const view = NEWSBLUR.app.ai_digest;
            view.preview_scope = 'all';
            view.preview_scope_selected = {};
        });
        await page.click('.NB-digest-generate');
        await page.waitForFunction(() => {
            const view = NEWSBLUR.app.ai_digest;
            return view.preview_ready && view.preview_token && !view.previewing;
        }, null, { timeout: 30000 });
    });

    await check('a preview without an estimate requires a fresh preview', async () => {
        const before = preview_requests.length;
        next_no_estimate = true;
        await page.evaluate(() => NEWSBLUR.app.ai_digest.preview());
        await page.waitForFunction(() => {
            const view = NEWSBLUR.app.ai_digest;
            return !view.previewing && view.preview_ready && view.preview_payload &&
                !view.preview_payload.estimate.calls;
        }, null, { timeout: 30000 });
        assert.equal(preview_requests.length, before + 1);
        const state = await page.locator('.NB-digest-plan-strip').getAttribute('data-plan-state');
        assert.equal(state, 'unestimated');
        assert.match(await page.locator('.NB-digest-generate').innerText(), /Preview selection/);
        await page.click('.NB-digest-generate');
        await page.waitForFunction(() => {
            const view = NEWSBLUR.app.ai_digest;
            const status = document.querySelector('.NB-digest-preview-status');
            return view.preview_ready === false && status &&
                status.textContent.indexOf('The plan estimate is missing') !== -1;
        }, null, { timeout: 30000 });
        assert.equal(stream_requests.length, 0, 'missing estimate must not start a run');
        await page.click('.NB-digest-generate');
        await page.waitForFunction(() => {
            const view = NEWSBLUR.app.ai_digest;
            return view.preview_ready && view.preview_token && !view.previewing;
        }, null, { timeout: 30000 });
    });

    await check('an exhausted budget disables generation without losing the preview', async () => {
        next_budget = true;
        await page.evaluate(() => NEWSBLUR.app.ai_digest.preview());
        await page.waitForFunction(() => {
            const view = NEWSBLUR.app.ai_digest;
            return !view.previewing && view.preview_payload && view.preview_payload.campaign;
        }, null, { timeout: 30000 });
        const plan = await page.evaluate(() => {
            const el = document.querySelector('.NB-digest-plan-strip');
            return { state: el.getAttribute('data-plan-state'), text: el.textContent };
        });
        assert.equal(plan.state, 'budget');
        assert.match(plan.text, /Budget insufficient for this preview/);
        assert.match(plan.text, /the job limit is reached/);
        assert.equal(await page.locator('.NB-digest-generate').isDisabled(), true);
        assert.match(await page.locator('.NB-digest-generate').innerText(), /Budget insufficient/);
        await page.evaluate(() => NEWSBLUR.app.ai_digest.preview());
        await page.waitForFunction(() => {
            const view = NEWSBLUR.app.ai_digest;
            return view.preview_ready && view.preview_token && !view.previewing &&
                document.querySelector('.NB-digest-plan-strip').getAttribute('data-plan-state') === 'ready';
        }, null, { timeout: 30000 });
    });

    await check('an expired preview asks for a new preview instead of submitting', async () => {
        const before = stream_requests.length;
        await page.evaluate(() => {
            NEWSBLUR.app.ai_digest.preview_expires_at = new Date(Date.now() - 1000).toISOString();
        });
        await page.click('.NB-digest-generate');
        await page.waitForFunction(() => {
            const view = NEWSBLUR.app.ai_digest;
            const status = document.querySelector('.NB-digest-preview-status');
            return view.preview_ready === false && status &&
                status.textContent.indexOf('Preview expired') !== -1;
        }, null, { timeout: 30000 });
        assert.equal(stream_requests.length, before);
        assert.match(await page.locator('.NB-digest-generate').innerText(), /Preview selection/);
        await page.click('.NB-digest-generate');
        await page.waitForFunction(() => {
            const view = NEWSBLUR.app.ai_digest;
            return view.preview_ready && view.preview_token && !view.previewing;
        }, null, { timeout: 30000 });
    });

    const stable_id = await page.evaluate(() => {
        const view = NEWSBLUR.app.ai_digest;
        return view.stable_action_id(view.selected_ids());
    });
    const plan_fingerprint = await page.locator('.NB-digest-plan-strip').getAttribute('data-fingerprint');
    assert.equal(plan_fingerprint, stable_id);

    await page.evaluate(() => {
        const button = document.querySelector('.NB-digest-generate');
        button.click();
        button.click();
    });
    await page.waitForFunction(() => {
        const view = NEWSBLUR.app.ai_digest;
        return !view.loading && view.result && view.result.id === 101;
    }, null, { timeout: 30000 });

    await check('the submit carries the same plan fingerprint and one paid stream', async () => {
        assert.equal(stream_requests.length, 1);
        assert.equal(stream_requests[0].client_job_id, plan_fingerprint);
        assert.equal(stream_requests[0].refresh, false);
        assert.equal(provider_requests.length, 0);
    });

    await check('the completed receipt reports distinct attempts and provider tokens', async () => {
        const receipt = await page.evaluate(() => {
            const el = document.querySelector('.NB-digest-result .NB-digest-receipt');
            return {
                has_ledger: el.getAttribute('data-has-ledger'),
                run_id: el.getAttribute('data-run-id'),
                logical_job_id: el.getAttribute('data-logical-job-id'),
                owner_scope: el.getAttribute('data-owner-scope'),
                actual_requests: el.getAttribute('data-actual-requests'),
                reported_tokens: el.getAttribute('data-reported-tokens'),
                cache_hit: el.getAttribute('data-cache-hit'),
                unknown_cost: el.getAttribute('data-unknown-cost'),
                headline: el.querySelector('.NB-digest-receipt-headline').textContent,
                cost: el.querySelector('.NB-digest-receipt-cost').textContent,
                text: el.textContent
            };
        });
        assert.equal(receipt.has_ledger, 'true');
        assert.equal(receipt.run_id, 'r55-run-101');
        assert.equal(receipt.logical_job_id, '101');
        assert.equal(receipt.owner_scope, OWNER_SCOPE);
        assert.equal(receipt.actual_requests, '2');
        assert.equal(receipt.reported_tokens, '300');
        assert.equal(receipt.cache_hit, 'false');
        assert.equal(receipt.unknown_cost, 'false');
        assert.equal(receipt.headline, 'Completed 2/3 articles · Actual 2 requests · 300 tokens');
        assert.equal(receipt.cost, 'Cost unknown — token counts are not a currency price.');
        assert.match(receipt.text, /Plan estimate: 2 requests · 1200 tokens/);
        assert.match(receipt.text, /Provider-reported tokens: 300 \(prompt 200 · completion 100 · reasoning 0\)/);
        assert.match(receipt.text, /Cache hit: no\./);
        assert.match(receipt.text, /Attempts by usage source: reported 2 · estimated 0 · unreported 0/);
        assert.match(receipt.text, /Distinct provider attempts: 2 \(single 1 · map 1 · merge 0 · theme 0 · other 0; summary and chunk are subsets, not extra requests\)/);
        assert.match(receipt.text, /Receipt status: done/);
        assert.match(receipt.text, /Coverage: 2 of 3 summarized · 2 submitted · 2 themes/);
        assert.match(receipt.text, /Citations: 4 occurrences · 2 unique articles/);
        assert.match(receipt.text, /Budget: 2 reserved \(1600 tokens\) · 2 settled \(reserved 1600 → actual 300 tokens\) · 0 released \(0 tokens\) · 0 denied · 0 unavailable · 0 unknown \(0 tokens\)/);
        assert.match(receipt.text, /Receipt: run r55-run-101 · job #101 · owner scope ownerhash-r55/);
        assert.match(receipt.text, /Receipt model: test-model \(prompt r55-p1\)/);
        const result_text = await page.evaluate(() => NEWSBLUR.app.ai_digest.$result.text());
        assert.match(result_text, /Citations 4 · 2 unique stories/);
    });

    await check('the receipt details expand and list both provider attempts', async () => {
        const details = page.locator('.NB-digest-result .NB-digest-receipt-details');
        assert.equal(await details.evaluate((el) => el.open), false);
        await details.locator('summary').click();
        assert.equal(await details.evaluate((el) => el.open), true);
        const body = await details.locator('.NB-digest-receipt-body').innerText();
        assert.match(body, /Distinct provider attempts: 2/);
        assert.match(body, /Citations: 4 occurrences · 2 unique articles/);
        const attempts = await page.locator('.NB-digest-result .NB-digest-receipt-attempts li').allInnerTexts();
        assert.equal(attempts.length, 2);
        assert.match(attempts[0], /single · ok · HTTP 200 · provider · 180 tokens/);
        assert.match(attempts[1], /map · ok · HTTP 200 · provider · 120 tokens/);
    });

    await check('history rows show compact receipt badges without a new provider call', async () => {
        const before_preview = preview_requests.length;
        const before_stream = stream_requests.length;
        await page.click('.NB-digest-tab[data-digest-tab="history"]');
        await page.waitForSelector('.NB-digest-history-row[data-id="101"]', { timeout: 20000 });
        const badges = await page.evaluate(() => {
            const rows = {};
            document.querySelectorAll('.NB-digest-history-row').forEach((row) => {
                const badge = row.querySelector('.NB-digest-history-receipt');
                rows[row.getAttribute('data-id')] = badge ? badge.textContent : null;
            });
            return rows;
        });
        assert.equal(badges['101'], 'Actual 2 requests · 300 tokens');
        assert.equal(badges['102'], 'No usage recorded');
        assert.equal(badges['103'], 'Cache hit · 0 requests');
        assert.equal(badges['104'], 'Actual 1 requests · tokens unknown');
        assert.equal(preview_requests.length, before_preview);
        assert.equal(stream_requests.length, before_stream);
        assert.equal(provider_requests.length, 0);
    });

    const active_receipt = await page.evaluate(() => document.querySelector('.NB-digest-result .NB-digest-receipt').textContent);

    await check('history detail shows the same receipt and survives theme switching', async () => {
        await page.click('.NB-digest-history-row[data-id="101"] .NB-digest-history-open');
        await page.waitForFunction(() => {
            const view = NEWSBLUR.app.ai_digest;
            return view.history_result && view.history_result.id === 101;
        }, null, { timeout: 20000 });
        const history_receipt = await page.evaluate(() => {
            const el = document.querySelector('.NB-digest-history-detail-view .NB-digest-receipt');
            return {
                text: el.textContent,
                headline: el.querySelector('.NB-digest-receipt-headline').textContent,
                run_id: el.getAttribute('data-run-id'),
                owner_scope: el.getAttribute('data-owner-scope')
            };
        });
        assert.equal(history_receipt.text, active_receipt);
        assert.equal(history_receipt.headline, 'Completed 2/3 articles · Actual 2 requests · 300 tokens');
        assert.equal(history_receipt.run_id, 'r55-run-101');
        assert.equal(history_receipt.owner_scope, OWNER_SCOPE);
        await page.evaluate(() => document.body.classList.add('NB-dark'));
        const dark_receipt = await page.evaluate(() => {
            const el = document.querySelector('.NB-digest-history-detail-view .NB-digest-receipt');
            return { text: el.textContent, headline: el.querySelector('.NB-digest-receipt-headline').textContent };
        });
        assert.equal(dark_receipt.text, history_receipt.text);
        assert.equal(dark_receipt.headline, history_receipt.headline);
        await page.evaluate(() => document.body.classList.remove('NB-dark'));
    });

    await check('copy and download carry the same receipt markdown', async () => {
        await page.evaluate(() => {
            window.__r55_copied = null;
            window.__r55_blob = null;
            window.__r55_download = null;
            window.__r55_clipboard_error = null;
            try {
                Object.defineProperty(navigator, 'clipboard', {
                    configurable: true,
                    value: {
                        writeText: async (text) => { window.__r55_copied = text; }
                    }
                });
            } catch (error) {
                window.__r55_clipboard_error = String(error);
            }
            URL.createObjectURL = function (blob) {
                window.__r55_blob = blob;
                return 'blob:r55-test';
            };
            URL.revokeObjectURL = function () {};
            const original_click = HTMLAnchorElement.prototype.click;
            HTMLAnchorElement.prototype.click = function () {
                if (this.download) {
                    window.__r55_download = { download: this.download, href: this.href };
                    return;
                }
                return original_click.call(this);
            };
        });
        await page.locator('.NB-digest-history-detail-view .NB-digest-copy:visible').click();
        await page.waitForFunction(() => typeof window.__r55_copied === 'string', null, { timeout: 10000 });
        assert.equal(await page.evaluate(() => window.__r55_clipboard_error), null);
        const copied = await page.evaluate(() => window.__r55_copied);
        assert.ok(copied.includes('**Usage:** Completed 2/3 articles · Actual 2 requests · 300 tokens'));
        assert.ok(copied.includes('- Provider-reported tokens: 300 (prompt 200 · completion 100 · reasoning 0)'));
        assert.ok(copied.includes('- Citations: 4 occurrences · 2 unique articles'));
        assert.ok(copied.includes('- Cost unknown — token counts are not a currency price.'));
        assert.ok(!copied.includes('client_job_id'));
        assert.ok(!copied.includes('[[#'));

        await page.locator('.NB-digest-history-detail-view .NB-digest-download:visible').click();
        await page.waitForFunction(() => window.__r55_download && window.__r55_download.download === 'digest-101.md', null, { timeout: 10000 });
        const downloaded = await page.evaluate(async () => window.__r55_blob ? await window.__r55_blob.text() : null);
        assert.equal(downloaded, copied);
    });

    await check('a page reload keeps the same persisted receipt', async () => {
        await page.reload({ waitUntil: 'domcontentloaded', timeout: 60000 });
        await page.waitForFunction(() => window.NEWSBLUR && NEWSBLUR.app && NEWSBLUR.app.ai_digest, null, { timeout: 60000 });
        await ensure_digest_js(page);
        await install_request_probe(page);
        await page.click('.NB-digest-tab[data-digest-tab="history"]');
        await page.waitForSelector('.NB-digest-history-row[data-id="101"]', { timeout: 20000 });
        await page.click('.NB-digest-history-row[data-id="101"] .NB-digest-history-open');
        await page.waitForFunction(() => {
            const view = NEWSBLUR.app.ai_digest;
            return view.history_result && view.history_result.id === 101;
        }, null, { timeout: 20000 });
        const reloaded_receipt = await page.evaluate(() => {
            const el = document.querySelector('.NB-digest-history-detail-view .NB-digest-receipt');
            return { text: el.textContent, run_id: el.getAttribute('data-run-id') };
        });
        assert.equal(reloaded_receipt.text, active_receipt);
        assert.equal(reloaded_receipt.run_id, 'r55-run-101');
        assert.equal(provider_requests.length, 0);
    });

    await page.click('.NB-digest-history-back');
    await page.waitForSelector('.NB-digest-history-row[data-id="102"]', { timeout: 10000 });

    await check('legacy history without a receipt keeps its result and coverage', async () => {
        await page.click('.NB-digest-history-row[data-id="102"] .NB-digest-history-open');
        await page.waitForFunction(() => {
            const view = NEWSBLUR.app.ai_digest;
            return view.history_result && view.history_result.id === 102;
        }, null, { timeout: 20000 });
        const missing = await page.evaluate(() => {
            const el = document.querySelector('.NB-digest-history-detail-view .NB-digest-receipt-missing');
            const detail = document.querySelector('.NB-digest-history-detail-view');
            return {
                exists: !!el,
                text: el ? el.textContent : '',
                coverage: !!detail.querySelector('.NB-digest-coverage-details'),
                detail_text: detail.textContent
            };
        });
        assert.equal(missing.exists, true);
        assert.match(missing.text, /No usage was recorded for this run\./);
        assert.match(missing.text, /The saved result and coverage below are still available\./);
        assert.equal(missing.coverage, true);
        assert.match(missing.detail_text, /利率保持不变/);
        assert.match(missing.detail_text, /2 of 3 in scope summarized/);
        assert.equal(await page.locator('.NB-digest-history-detail-view .NB-digest-receipt[data-has-ledger="true"]').count(), 0);
    });

    await page.click('.NB-digest-history-back');
    await page.waitForSelector('.NB-digest-history-row[data-id="104"]', { timeout: 10000 });

    await check('missing usage reports are explicit and never shown as zero tokens', async () => {
        await page.click('.NB-digest-history-row[data-id="104"] .NB-digest-history-open');
        await page.waitForFunction(() => {
            const view = NEWSBLUR.app.ai_digest;
            return view.history_result && view.history_result.id === 104;
        }, null, { timeout: 20000 });
        const receipt = await page.evaluate(() => {
            const el = document.querySelector('.NB-digest-history-detail-view .NB-digest-receipt');
            return {
                headline: el.querySelector('.NB-digest-receipt-headline').textContent,
                cost: el.querySelector('.NB-digest-receipt-cost').textContent,
                text: el.textContent,
                reported_tokens: el.getAttribute('data-reported-tokens'),
                unknown_cost: el.getAttribute('data-unknown-cost')
            };
        });
        assert.equal(receipt.headline, 'Completed 2/3 articles · Actual 1 requests · tokens unknown');
        assert.equal(receipt.reported_tokens, '');
        assert.equal(receipt.unknown_cost, 'true');
        assert.match(receipt.text, /Provider-reported tokens: unknown — no usage report was recorded\./);
        assert.match(receipt.text, /Attempts by usage source: reported 0 · estimated 0 · unreported 1/);
        assert.match(receipt.cost, /Some usage was not reported/);
        assert.match(receipt.cost, /Cost unknown — token counts are not a currency price\./);
        assert.match(receipt.text, /0 settled \(reserved 0 → actual 0 tokens\)/);
        assert.match(receipt.text, /1 unknown \(800 tokens\)/);
    });

    await page.click('.NB-digest-history-back');
    await page.waitForSelector('.NB-digest-history-row[data-id="103"]', { timeout: 10000 });

    await check('a cache hit records zero provider requests and zero reported tokens', async () => {
        await page.click('.NB-digest-history-row[data-id="103"] .NB-digest-history-open');
        await page.waitForFunction(() => {
            const view = NEWSBLUR.app.ai_digest;
            return view.history_result && view.history_result.id === 103;
        }, null, { timeout: 20000 });
        const receipt = await page.evaluate(() => {
            const el = document.querySelector('.NB-digest-history-detail-view .NB-digest-receipt');
            return {
                headline: el.querySelector('.NB-digest-receipt-headline').textContent,
                text: el.textContent,
                actual_requests: el.getAttribute('data-actual-requests'),
                cache_hit: el.getAttribute('data-cache-hit')
            };
        });
        assert.equal(receipt.actual_requests, '0');
        assert.equal(receipt.cache_hit, 'true');
        assert.equal(receipt.headline, 'Completed 2/3 articles · Actual 0 requests · 0 tokens');
        assert.match(receipt.text, /Cache hit: yes — no provider request was made\./);
        assert.match(receipt.text, /Provider-reported tokens: 0 \(prompt 0 · completion 0 · reasoning 0\)/);
    });

    await check('a foreign digest id is rejected and the read path makes no provider calls', async () => {
        const before_preview = preview_requests.length;
        const before_stream = stream_requests.length;
        const before_details = detail_requests.length;
        await page.evaluate(() => NEWSBLUR.app.ai_digest.open_history_item(999));
        await page.waitForFunction(() => {
            const view = NEWSBLUR.app.ai_digest;
            const el = view.$history.find('.NB-digest-empty');
            return el.length && el.text().indexOf('That digest is not available.') !== -1;
        }, null, { timeout: 20000 });
        assert.equal(detail_requests.length, before_details + 1);
        assert.equal(preview_requests.length, before_preview);
        assert.equal(stream_requests.length, before_stream);
        assert.equal(provider_requests.length, 0);
        const urls = await page.evaluate(() => window.__r55_xhr.concat(window.__r55_fetch || []));
        const provider_urls = urls.filter((url) => /\/v1\/|chat\/completions|mock_ai|18899/.test(url));
        assert.deepEqual(provider_urls, []);
        const text = await page.evaluate(() => NEWSBLUR.app.ai_digest.$el.text());
        assert.ok(!text.includes('foreign-owner-secret'));
    });

    await context.close();
    await check('no page errors', async () => assert.deepEqual(errors, []));
    console.log('r55 digest receipt behavior: ' + checks + ' checks passed');
} finally {
    await browser.close();
}
