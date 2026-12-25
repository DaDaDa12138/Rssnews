// R56: zh-Hans digest localization. Drives the real reader digest page with
// synthetic digest endpoints; no provider or production request is made.
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import assert from 'node:assert/strict';

const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');

const BASE_URL = (process.env.R56_BASE_URL || process.env.R55_BASE_URL || process.env.R54_BASE_URL || 'http://127.0.0.1:8091').replace(/\/$/, '');
const USERNAME = process.env.R56_USERNAME || process.env.R55_USERNAME || process.env.R54_USERNAME || process.env.R39_USERNAME || 'r37local';
const PASSWORD = process.env.R56_PASSWORD || process.env.R55_PASSWORD || process.env.R54_PASSWORD || process.env.R39_PASSWORD || 'R37localpass!';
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

async function get_language(page) {
    return await page.evaluate(async () => {
        const res = await fetch('/profile/language', { credentials: 'same-origin' });
        const data = await res.json();
        return data.language || 'auto';
    });
}

async function set_language(page, language) {
    const result = await page.evaluate(async (lang) => {
        const body = new URLSearchParams();
        body.set('language', lang);
        const res = await fetch('/profile/language', {
            method: 'POST',
            credentials: 'same-origin',
            headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
            body: body.toString()
        });
        return await res.json();
    }, language);
    assert.equal(result.code, 1, 'language switch accepted');
    return result;
}

async function clear_digest_storage(page) {
    await page.evaluate(() => {
        Object.keys(localStorage)
            .filter((key) => key.indexOf('nb-digest-') === 0)
            .forEach((key) => localStorage.removeItem(key));
    });
}

async function ensure_digest_js(page) {
    const has_r56 = await page.evaluate(() => {
        const proto = window.NEWSBLUR && NEWSBLUR.ReaderAIDigest && NEWSBLUR.ReaderAIDigest.prototype;
        return !!(proto && typeof proto.stable_action_id === 'function' &&
            typeof proto.receipt_numbers === 'function' && typeof proto.render_plan_strip === 'function' &&
            typeof proto.digest_phase_label === 'function' &&
            typeof proto.digest_attempt_status_label === 'function' &&
            typeof proto.digest_usage_source_label === 'function' &&
            typeof proto.digest_receipt_status_label === 'function');
    });
    if (has_r56) return;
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
        window.__r56_xhr = [];
        window.__r56_fetch = [];
        const original_open = XMLHttpRequest.prototype.open;
        XMLHttpRequest.prototype.open = function (method, url) {
            window.__r56_xhr.push(String(url));
            return original_open.apply(this, arguments);
        };
        const original_fetch = window.fetch;
        if (original_fetch) {
            window.fetch = function (input) {
                window.__r56_fetch.push(String(input && input.url ? input.url : input));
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

function digest_payload(id, ledger, themes_status) {
    const options = {
        citation_audit: { occurrence_count: 4, unique_story_count: 2 },
        output_language: 'en',
        depth: 'standard',
        themes_status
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
        digest_mode: 'full',
        schema_version: 2,
        items: []
    };
}

const DIGESTS = {
    101: digest_payload(101, base_ledger(101), 'stale'),
    102: digest_payload(102, null, 'missing'),
    103: digest_payload(103, legacy_ledger(103), 'failed'),
    104: digest_payload(104, unknown_ledger(104), 'pending')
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
let context = null;
let page;
let original_language = null;
let restored = false;
try {
    context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    page = await context.newPage();
    page.on('pageerror', (error) => errors.push(String(error)));
    await login(page);
    original_language = await get_language(page);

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

    // ---------- zh-Hans ----------
    await set_language(page, 'zh-Hans');
    await clear_digest_storage(page);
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

    await check('zh-Hans catalog is active and the plan strip is localized', async () => {
        const catalog = await page.evaluate(() => gettext('Matched %(count)s'));
        assert.equal(catalog, '已匹配 %(count)s');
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
        assert.equal(plan.text, '已匹配 3已选 2 篇文章/1 个来源未处理 1估算 2 次请求约 1200 tokens');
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
        assert.equal(await page.locator('.NB-digest-generate').innerText(), '生成 2 篇 · 1 个来源');
    });

    await check('an empty selected scope is localized', async () => {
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
        assert.ok(empty_text.includes('选择要包含的文章'));
        assert.ok(empty_text.includes('请为这份摘要至少选择一篇文章，或选择该时间范围内的全部文章。'));
        assert.equal(await page.locator('.NB-digest-preview-status').innerText(), '尚未选择任何文章——未发起 AI 请求。');
        assert.equal(await page.locator('.NB-digest-generate').innerText(), '预览所选内容');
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

    await check('a preview without an estimate is localized', async () => {
        const before = preview_requests.length;
        next_no_estimate = true;
        await page.evaluate(() => NEWSBLUR.app.ai_digest.preview());
        await page.waitForFunction(() => {
            const view = NEWSBLUR.app.ai_digest;
            return !view.previewing && view.preview_ready && view.preview_payload &&
                !view.preview_payload.estimate.calls;
        }, null, { timeout: 30000 });
        assert.equal(preview_requests.length, before + 1);
        assert.equal(await page.locator('.NB-digest-plan-strip').getAttribute('data-plan-state'), 'unestimated');
        assert.equal(await page.locator('.NB-digest-generate').innerText(), '预览所选内容');
        await page.click('.NB-digest-generate');
        await page.waitForFunction(() => {
            const view = NEWSBLUR.app.ai_digest;
            const status = document.querySelector('.NB-digest-preview-status');
            return view.preview_ready === false && status &&
                status.textContent.indexOf('缺少计划估算，请重新预览所选内容。') !== -1;
        }, null, { timeout: 30000 });
        assert.equal(stream_requests.length, 0, 'missing estimate must not start a run');
        await page.click('.NB-digest-generate');
        await page.waitForFunction(() => {
            const view = NEWSBLUR.app.ai_digest;
            return view.preview_ready && view.preview_token && !view.previewing;
        }, null, { timeout: 30000 });
    });

    await check('an exhausted budget is localized', async () => {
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
        assert.ok(plan.text.includes('本次预览的预算不足：已达到任务数量上限。请减少所选内容并重新预览。'));
        assert.equal(await page.locator('.NB-digest-generate').isDisabled(), true);
        assert.equal(await page.locator('.NB-digest-generate').innerText(), '预算不足');
        await page.evaluate(() => NEWSBLUR.app.ai_digest.preview());
        await page.waitForFunction(() => {
            const view = NEWSBLUR.app.ai_digest;
            return view.preview_ready && view.preview_token && !view.previewing &&
                document.querySelector('.NB-digest-plan-strip').getAttribute('data-plan-state') === 'ready';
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

    const active_receipt = await page.evaluate(() => {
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
    const active_topline = await page.locator('.NB-digest-active-view .NB-digest-status').innerText();

    await check('the completed zh-Hans receipt reports localized attempts and tokens', async () => {
        assert.equal(active_receipt.has_ledger, 'true');
        assert.equal(active_receipt.run_id, 'r55-run-101');
        assert.equal(active_receipt.logical_job_id, '101');
        assert.equal(active_receipt.owner_scope, OWNER_SCOPE);
        assert.equal(active_receipt.actual_requests, '2');
        assert.equal(active_receipt.reported_tokens, '300');
        assert.equal(active_receipt.cache_hit, 'false');
        assert.equal(active_receipt.unknown_cost, 'false');
        assert.equal(active_receipt.headline, '已完成 2/3 篇文章 · 实际 2 次请求 · 300 tokens');
        assert.equal(active_receipt.cost, '费用未知——token 数量不是货币价格。');
        const expected = [
            '计划估算：2 次请求 · 1200 tokens',
            '服务商报告 tokens：300（提示 200 · 补全 100 · 推理 0）',
            '缓存命中：否。',
            '按用量来源统计的请求：已报告 2 · 估算 0 · 未报告 0',
            '服务商估算 tokens：0（提示 0 · 补全 0 · 推理 0）',
            '独立服务商请求：2 次（单次 1 · 映射 1 · 合并 0 · 主题 0 · 其他 0；摘要与分块是其中的子集，不额外计为请求）',
            '收据状态：已完成',
            '覆盖情况：共 3 篇，已摘要 2 篇 · 已提交 2 篇 · 2 个主题',
            '引用：4 次 · 2 篇不同文章',
            '预算：2 次预留（1600 tokens） · 2 次已结算（预留 1600 → 实际 300 tokens） · 0 次已释放（0 tokens） · 0 次被拒绝 · 0 次不可用 · 0 次未知（0 tokens）',
            '收据：运行 r55-run-101 · 任务 #101 · 所有者范围 ownerhash-r55',
            '收据模型：test-model（提示 r55-p1）'
        ];
        expected.forEach((line) => assert.ok(active_receipt.text.includes(line), 'missing receipt line: ' + line));
        const english_residue = [
            'Plan estimate:', 'Provider-reported tokens:', 'Cache hit:', 'Attempts by usage source:',
            'Distinct provider attempts:', 'Receipt status:', 'Coverage:', 'Citations:', 'Budget:',
            'Receipt: run', 'Receipt model:', 'Actual 2 requests'
        ];
        english_residue.forEach((line) => assert.ok(!active_receipt.text.includes(line), 'English residue: ' + line));
        const result_text = await page.evaluate(() => NEWSBLUR.app.ai_digest.$result.text());
        assert.ok(result_text.includes('覆盖详情'));
        assert.ok(result_text.includes('引用 4 · 2 篇不同文章'));
        assert.ok(result_text.includes('范围内 3 篇，已生成 2 篇 · 已提交 2 篇 · 2 个主题 · 引用 4 · 2 篇不同文章 · test-model'));
        assert.equal(active_topline, '原匹配 3 · 当前范围 3 · 预计发送 2 · 已生成 2 · 缺口 0 · 输出 英语 · 主题已过期');
        assert.equal(await page.locator('.NB-digest-result .NB-digest-theme-status').innerText(), '主题需要更新');
        assert.equal(await page.locator('.NB-digest-result .NB-digest-state').innerText(), '已完成');
    });

    await check('the zh-Hans receipt details expand and list both provider attempts', async () => {
        const details = page.locator('.NB-digest-result .NB-digest-receipt-details');
        assert.equal(await details.locator('summary').innerText(), '用量详情');
        assert.equal(await details.evaluate((el) => el.open), false);
        await details.locator('summary').click();
        assert.equal(await details.evaluate((el) => el.open), true);
        assert.equal(await details.locator('.NB-digest-receipt-subhead').innerText(), '服务商请求');
        const body = await details.locator('.NB-digest-receipt-body').innerText();
        assert.ok(body.includes('独立服务商请求：2 次（单次 1 · 映射 1 · 合并 0 · 主题 0 · 其他 0；摘要与分块是其中的子集，不额外计为请求）'));
        assert.ok(body.includes('引用：4 次 · 2 篇不同文章'));
        const attempts = await page.locator('.NB-digest-result .NB-digest-receipt-attempts li').allInnerTexts();
        assert.equal(attempts.length, 2);
        assert.equal(attempts[0], '单次 · 成功 · HTTP 200 · 服务商 · 180 tokens');
        assert.equal(attempts[1], '映射 · 成功 · HTTP 200 · 服务商 · 120 tokens');
    });

    await check('zh-Hans history rows show localized badges, meta, and status', async () => {
        const before_preview = preview_requests.length;
        const before_stream = stream_requests.length;
        await page.click('.NB-digest-tab[data-digest-tab="history"]');
        await page.waitForSelector('.NB-digest-history-row[data-id="101"]', { timeout: 20000 });
        const rows = await page.evaluate(() => {
            const out = {};
            document.querySelectorAll('.NB-digest-history-row').forEach((row) => {
                const badge = row.querySelector('.NB-digest-history-receipt');
                const meta = row.querySelector('.NB-digest-history-meta');
                const status = row.querySelector('.NB-digest-history-status');
                out[row.getAttribute('data-id')] = {
                    badge: badge ? badge.textContent : null,
                    badge_ledger: badge ? badge.getAttribute('data-has-ledger') : null,
                    meta: meta ? meta.textContent : null,
                    status: status ? status.textContent : null
                };
            });
            return out;
        });
        assert.equal(rows['101'].badge, '实际 2 次请求 · 300 tokens');
        assert.equal(rows['101'].badge_ledger, 'true');
        assert.equal(rows['101'].meta, '1 个订阅源 · 2 篇文章 · 完整 2/3');
        assert.equal(rows['101'].status, '已完成');
        assert.equal(rows['102'].badge, '未记录用量');
        assert.equal(rows['102'].badge_ledger, 'false');
        assert.equal(rows['103'].badge, '缓存命中 · 0 次请求');
        assert.equal(rows['104'].badge, '实际 1 次请求 · tokens 未知');
        assert.equal(rows['104'].status, '已完成');
        assert.equal(preview_requests.length, before_preview);
        assert.equal(stream_requests.length, before_stream);
        assert.equal(provider_requests.length, 0);
    });

    await check('zh-Hans history detail keeps the same receipt, top line, and theme status', async () => {
        await page.click('.NB-digest-history-row[data-id="101"] .NB-digest-history-open');
        await page.waitForFunction(() => {
            const view = NEWSBLUR.app.ai_digest;
            return view.history_result && view.history_result.id === 101;
        }, null, { timeout: 20000 });
        const detail = await page.evaluate(() => {
            const view = document.querySelector('.NB-digest-history-detail-view');
            const el = view.querySelector('.NB-digest-receipt');
            return {
                text: el.textContent,
                headline: el.querySelector('.NB-digest-receipt-headline').textContent,
                run_id: el.getAttribute('data-run-id'),
                owner_scope: el.getAttribute('data-owner-scope'),
                topline: view.querySelector('.NB-digest-topline') ? view.querySelector('.NB-digest-topline').textContent : null,
                theme_status: view.querySelector('.NB-digest-theme-status') ? view.querySelector('.NB-digest-theme-status').textContent : null
            };
        });
        assert.equal(detail.text, active_receipt.text);
        assert.equal(detail.headline, '已完成 2/3 篇文章 · 实际 2 次请求 · 300 tokens');
        assert.equal(detail.run_id, 'r55-run-101');
        assert.equal(detail.owner_scope, OWNER_SCOPE);
        assert.equal(detail.topline, active_topline);
        assert.equal(detail.theme_status, '主题需要更新');
    });

    await check('zh-Hans copy and download carry the same localized receipt markdown', async () => {
        await page.evaluate(() => {
            window.__r56_copied = null;
            window.__r56_blob = null;
            window.__r56_download = null;
            window.__r56_clipboard_error = null;
            try {
                Object.defineProperty(navigator, 'clipboard', {
                    configurable: true,
                    value: {
                        writeText: async (text) => { window.__r56_copied = text; }
                    }
                });
            } catch (error) {
                window.__r56_clipboard_error = String(error);
            }
            URL.createObjectURL = function (blob) {
                window.__r56_blob = blob;
                return 'blob:r56-test';
            };
            URL.revokeObjectURL = function () {};
            const original_click = HTMLAnchorElement.prototype.click;
            HTMLAnchorElement.prototype.click = function () {
                if (this.download) {
                    window.__r56_download = { download: this.download, href: this.href };
                    return;
                }
                return original_click.call(this);
            };
        });
        await page.locator('.NB-digest-history-detail-view .NB-digest-copy:visible').click();
        await page.waitForFunction(() => typeof window.__r56_copied === 'string', null, { timeout: 10000 });
        assert.equal(await page.evaluate(() => window.__r56_clipboard_error), null);
        const copied = await page.evaluate(() => window.__r56_copied);
        const expected = [
            '**用量:** 已完成 2/3 篇文章 · 实际 2 次请求 · 300 tokens',
            '- 计划估算：2 次请求 · 1200 tokens',
            '- 服务商报告 tokens：300（提示 200 · 补全 100 · 推理 0）',
            '- 引用：4 次 · 2 篇不同文章',
            '- 费用未知——token 数量不是货币价格。',
            '- 收据：运行 r55-run-101 · 任务 #101 · 所有者范围 ownerhash-r55'
        ];
        expected.forEach((line) => assert.ok(copied.includes(line), 'missing markdown line: ' + line));
        assert.ok(!copied.includes('Actual 2 requests'));
        assert.ok(!copied.includes('client_job_id'));
        assert.ok(!copied.includes('[[#'));
        await page.locator('.NB-digest-history-detail-view .NB-digest-download:visible').click();
        await page.waitForFunction(() => window.__r56_download && window.__r56_download.download === 'digest-101.md', null, { timeout: 10000 });
        const downloaded = await page.evaluate(async () => window.__r56_blob ? await window.__r56_blob.text() : null);
        assert.equal(downloaded, copied);
    });

    await page.click('.NB-digest-history-back');
    await page.waitForSelector('.NB-digest-history-row[data-id="102"]', { timeout: 10000 });

    await check('legacy history without a receipt is localized and keeps result and coverage', async () => {
        await page.click('.NB-digest-history-row[data-id="102"] .NB-digest-history-open');
        await page.waitForFunction(() => {
            const view = NEWSBLUR.app.ai_digest;
            return view.history_result && view.history_result.id === 102;
        }, null, { timeout: 20000 });
        const missing = await page.evaluate(() => {
            const detail = document.querySelector('.NB-digest-history-detail-view');
            const el = detail.querySelector('.NB-digest-receipt-missing');
            return {
                exists: !!el,
                text: el ? el.textContent : '',
                coverage: !!detail.querySelector('.NB-digest-coverage-details'),
                detail_text: detail.textContent,
                topline: detail.querySelector('.NB-digest-topline') ? detail.querySelector('.NB-digest-topline').textContent : null,
                theme_status: detail.querySelector('.NB-digest-theme-status') ? detail.querySelector('.NB-digest-theme-status').textContent : null
            };
        });
        assert.equal(missing.exists, true);
        assert.ok(missing.text.includes('本次运行未记录用量。'));
        assert.ok(missing.text.includes('已保存的结果与下方覆盖情况仍然可用。'));
        assert.equal(missing.coverage, true);
        assert.ok(missing.detail_text.includes('利率保持不变'));
        assert.ok(missing.detail_text.includes('范围内 3 篇，已生成 2 篇'));
        assert.ok(missing.topline.endsWith(' · 尚未生成主题'));
        assert.equal(missing.theme_status, '尚未生成主题');
        assert.equal(await page.locator('.NB-digest-history-detail-view .NB-digest-receipt[data-has-ledger="true"]').count(), 0);
    });

    await page.click('.NB-digest-history-back');
    await page.waitForSelector('.NB-digest-history-row[data-id="104"]', { timeout: 10000 });

    await check('missing usage reports are localized and never shown as zero tokens', async () => {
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
        assert.equal(receipt.headline, '已完成 2/3 篇文章 · 实际 1 次请求 · tokens 未知');
        assert.equal(receipt.reported_tokens, '');
        assert.equal(receipt.unknown_cost, 'true');
        assert.ok(receipt.text.includes('服务商报告 tokens：未知——未记录用量报告。'));
        assert.ok(receipt.text.includes('按用量来源统计的请求：已报告 0 · 估算 0 · 未报告 1'));
        assert.ok(receipt.cost.includes('部分用量未上报；服务商账单可能包含此处未显示的收费。'));
        assert.ok(receipt.cost.includes('费用未知——token 数量不是货币价格。'));
        assert.ok(receipt.text.includes('0 次已结算（预留 0 → 实际 0 tokens）'));
        assert.ok(receipt.text.includes('1 次未知（800 tokens）'));
        await page.click('.NB-digest-history-detail-view .NB-digest-receipt-details summary');
        const attempts = await page.locator('.NB-digest-history-detail-view .NB-digest-receipt-attempts li').allInnerTexts();
        assert.equal(attempts.length, 1);
        assert.equal(attempts[0], '单次 · 成功 · HTTP 200 · 未知 · 0 tokens');
    });

    await page.click('.NB-digest-history-back');
    await page.waitForSelector('.NB-digest-history-row[data-id="103"]', { timeout: 10000 });

    await check('a cache hit is localized', async () => {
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
                cache_hit: el.getAttribute('data-cache-hit'),
                topline: document.querySelector('.NB-digest-history-detail-view .NB-digest-topline').textContent,
                theme_status: document.querySelector('.NB-digest-history-detail-view .NB-digest-theme-status').textContent
            };
        });
        assert.equal(receipt.actual_requests, '0');
        assert.equal(receipt.cache_hit, 'true');
        assert.equal(receipt.headline, '已完成 2/3 篇文章 · 实际 0 次请求 · 0 tokens');
        assert.ok(receipt.text.includes('缓存命中：是——未发起服务商请求。'));
        assert.ok(receipt.text.includes('服务商报告 tokens：0（提示 0 · 补全 0 · 推理 0）'));
        assert.ok(receipt.topline.endsWith(' · 主题生成失败'));
        assert.equal(receipt.theme_status, '主题生成失败');
    });

    await check('all theme reference states render in Chinese', async () => {
        const matrix = await page.evaluate(() => {
            const view = NEWSBLUR.app.ai_digest;
            const payload = JSON.parse(JSON.stringify(view.history_result || view.result));
            const expected = {
                ok: { suffix: '', label: '主题已就绪' },
                missing: { suffix: ' · 尚未生成主题', label: '尚未生成主题' },
                stale: { suffix: ' · 主题已过期', label: '主题需要更新' },
                failed: { suffix: ' · 主题生成失败', label: '主题生成失败' },
                pending: { suffix: ' · 主题刷新中', label: '主题刷新进行中' },
                partial: { suffix: ' · 主题部分生成', label: '主题部分生成' },
                unknown: { suffix: ' · 主题覆盖范围未知', label: '主题覆盖范围未知' }
            };
            const out = {};
            Object.keys(expected).forEach((state) => {
                const clone = JSON.parse(JSON.stringify(payload));
                clone.options = clone.options || {};
                clone.options.themes_status = state;
                view.render_result(clone, null, { history: true });
                out[state] = {
                    top: view.$history_detail.find('.NB-digest-topline').text(),
                    label: view.$history_detail.find('.NB-digest-theme-status').text()
                };
            });
            return { out, expected };
        });
        Object.keys(matrix.expected).forEach((state) => {
            const want = matrix.expected[state];
            const got = matrix.out[state];
            assert.ok(got.top.endsWith(want.suffix), state + ' top line: ' + got.top);
            if (state === 'ok') {
                assert.ok(!/主题已过期|尚未生成主题|主题生成失败|主题刷新中|主题部分生成|主题覆盖范围未知/.test(got.top), 'ok top line must not carry a theme warning');
            }
            assert.equal(got.label, want.label, state + ' theme label');
        });
    });

    // ---------- English regression ----------
    await set_language(page, 'en');
    await clear_digest_storage(page);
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

    await check('the English plan strip and primary action are unchanged', async () => {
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
                tokens: el.getAttribute('data-tokens')
            };
        });
        assert.equal(plan.state, 'ready');
        assert.equal(plan.text, 'Matched 3Selected 2 articles/1 sourceNot processed 1Est. 2 requests~1200 tokens');
        assert.equal(plan.matched, '3');
        assert.equal(plan.selected, '2');
        assert.equal(plan.sources, '1');
        assert.equal(plan.not_processed, '1');
        assert.equal(plan.calls, '2');
        assert.equal(plan.tokens, '1200');
        assert.equal(await page.locator('.NB-digest-generate').innerText(), 'Generate 2 articles · 1 sources');
    });

    await page.click('.NB-digest-generate');
    await page.waitForFunction(() => {
        const view = NEWSBLUR.app.ai_digest;
        return !view.loading && view.result && view.result.id === 101;
    }, null, { timeout: 30000 });

    await check('the English receipt, details, and attempts are unchanged', async () => {
        const receipt = await page.evaluate(() => {
            const el = document.querySelector('.NB-digest-result .NB-digest-receipt');
            return {
                headline: el.querySelector('.NB-digest-receipt-headline').textContent,
                cost: el.querySelector('.NB-digest-receipt-cost').textContent,
                text: el.textContent
            };
        });
        assert.equal(receipt.headline, 'Completed 2/3 articles · Actual 2 requests · 300 tokens');
        assert.equal(receipt.cost, 'Cost unknown — token counts are not a currency price.');
        assert.ok(receipt.text.includes('Plan estimate: 2 requests · 1200 tokens'));
        assert.ok(receipt.text.includes('Provider-reported tokens: 300 (prompt 200 · completion 100 · reasoning 0)'));
        assert.ok(receipt.text.includes('Cache hit: no.'));
        assert.ok(receipt.text.includes('Attempts by usage source: reported 2 · estimated 0 · unreported 0'));
        assert.ok(receipt.text.includes('Distinct provider attempts: 2 (single 1 · map 1 · merge 0 · theme 0 · other 0; summary and chunk are subsets, not extra requests)'));
        assert.ok(receipt.text.includes('Receipt status: done'));
        assert.ok(receipt.text.includes('Coverage: 2 of 3 summarized · 2 submitted · 2 themes'));
        assert.ok(receipt.text.includes('Citations: 4 occurrences · 2 unique articles'));
        assert.ok(receipt.text.includes('Budget: 2 reserved (1600 tokens) · 2 settled (reserved 1600 → actual 300 tokens) · 0 released (0 tokens) · 0 denied · 0 unavailable · 0 unknown (0 tokens)'));
        assert.ok(receipt.text.includes('Receipt: run r55-run-101 · job #101 · owner scope ownerhash-r55'));
        assert.ok(receipt.text.includes('Receipt model: test-model (prompt r55-p1)'));
        const details = page.locator('.NB-digest-result .NB-digest-receipt-details');
        assert.equal(await details.locator('summary').innerText(), 'Usage details');
        await details.locator('summary').click();
        assert.equal(await details.locator('.NB-digest-receipt-subhead').innerText(), 'Provider attempts');
        const attempts = await page.locator('.NB-digest-result .NB-digest-receipt-attempts li').allInnerTexts();
        assert.equal(attempts.length, 2);
        assert.equal(attempts[0], 'single · ok · HTTP 200 · provider · 180 tokens');
        assert.equal(attempts[1], 'map · ok · HTTP 200 · provider · 120 tokens');
        const topline = await page.locator('.NB-digest-active-view .NB-digest-status').innerText();
        assert.equal(topline, 'Original matched 3 · Current scope 3 · Planned send 2 · Summarized 2 · Gaps 0 · Output English · themes stale');
        assert.equal(await page.locator('.NB-digest-result .NB-digest-theme-status').innerText(), 'Themes need updating');
        assert.equal(await page.locator('.NB-digest-result .NB-digest-state').innerText(), 'Completed');
    });

    await check('English history rows and legacy no-ledger state are unchanged', async () => {
        await page.click('.NB-digest-tab[data-digest-tab="history"]');
        await page.waitForSelector('.NB-digest-history-row[data-id="101"]', { timeout: 20000 });
        const rows = await page.evaluate(() => {
            const out = {};
            document.querySelectorAll('.NB-digest-history-row').forEach((row) => {
                const badge = row.querySelector('.NB-digest-history-receipt');
                const meta = row.querySelector('.NB-digest-history-meta');
                const status = row.querySelector('.NB-digest-history-status');
                out[row.getAttribute('data-id')] = {
                    badge: badge ? badge.textContent : null,
                    meta: meta ? meta.textContent : null,
                    status: status ? status.textContent : null
                };
            });
            return out;
        });
        assert.equal(rows['101'].badge, 'Actual 2 requests · 300 tokens');
        assert.equal(rows['101'].meta, '1 feed · 2 stories · Full 2/3');
        assert.equal(rows['101'].status, 'Completed');
        assert.equal(rows['102'].badge, 'No usage recorded');
        assert.equal(rows['103'].badge, 'Cache hit · 0 requests');
        assert.equal(rows['104'].badge, 'Actual 1 requests · tokens unknown');
        await page.click('.NB-digest-history-row[data-id="102"] .NB-digest-history-open');
        await page.waitForFunction(() => {
            const view = NEWSBLUR.app.ai_digest;
            return view.history_result && view.history_result.id === 102;
        }, null, { timeout: 20000 });
        const missing = await page.evaluate(() => {
            const detail = document.querySelector('.NB-digest-history-detail-view');
            const el = detail.querySelector('.NB-digest-receipt-missing');
            return {
                text: el ? el.textContent : '',
                topline: detail.querySelector('.NB-digest-topline') ? detail.querySelector('.NB-digest-topline').textContent : null,
                theme_status: detail.querySelector('.NB-digest-theme-status') ? detail.querySelector('.NB-digest-theme-status').textContent : null
            };
        });
        assert.ok(missing.text.includes('No usage was recorded for this run.'));
        assert.ok(missing.text.includes('The saved result and coverage below are still available.'));
        assert.ok(missing.topline.endsWith(' · themes missing'));
        assert.equal(missing.theme_status, 'Themes not generated');
    });

    await set_language(page, original_language);
    restored = true;
    await context.close();
    context = null;
    await check('no page errors', async () => assert.deepEqual(errors, []));
    console.log('r56 digest zh behavior: ' + checks + ' checks passed');
} finally {
    if (!restored && context && original_language) {
        try {
            const restore_page = await context.newPage();
            await restore_page.goto(BASE_URL + '/', { waitUntil: 'domcontentloaded', timeout: 60000 });
            await restore_page.waitForFunction(() => window.NEWSBLUR && NEWSBLUR.reader, null, { timeout: 60000 });
            await set_language(restore_page, original_language);
            await restore_page.close();
        } catch (error) {
            console.error('failed to restore language: ' + error);
        }
    }
    await browser.close();
}
