// R57-C: digest result priority, coverage denominators, progressive usage
// receipts and history consistency. Drives the real reader digest page with
// synthetic digest endpoints; no provider or production request is made.
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import assert from 'node:assert/strict';

const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');

const BASE_URL = (process.env.R57_BASE_URL || process.env.R55_BASE_URL || process.env.R54_BASE_URL || 'http://127.0.0.1:8091').replace(/\/$/, '');
const USERNAME = process.env.R57_USERNAME || process.env.R55_USERNAME || process.env.R54_USERNAME || process.env.R39_USERNAME || 'r37local';
const PASSWORD = process.env.R57_PASSWORD || process.env.R55_PASSWORD || process.env.R54_PASSWORD || process.env.R39_PASSWORD || 'R37localpass!';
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
    const has_r57 = await page.evaluate(() => {
        const proto = window.NEWSBLUR && NEWSBLUR.ReaderAIDigest && NEWSBLUR.ReaderAIDigest.prototype;
        return !!(proto && typeof proto.stable_action_id === 'function' &&
            typeof proto.receipt_numbers === 'function' && typeof proto.render_plan_strip === 'function' &&
            typeof proto.result_coverage_numbers === 'function' &&
            typeof proto.render_result_header === 'function');
    });
    if (has_r57) return;
    await page.evaluate(() => {
        const old = window.NEWSBLUR && NEWSBLUR.app && NEWSBLUR.app.ai_digest;
        if (!old) return;
        if (typeof old.stop_stream === 'function') old.stop_stream();
        if (typeof old.stop_polling === 'function') old.stop_polling();
        if (typeof old.remove === 'function') old.remove();
        else if (old.$el) old.$el.remove();
    });
    const base = path.dirname(fileURLToPath(import.meta.url));
    await page.addScriptTag({ path: path.resolve(base, '../../media/js/newsblur/reader/reader_ai_digest.js') });
    await page.addStyleTag({ path: path.resolve(base, '../../media/css/reader/r55_digest_receipt.css') });
    await page.addStyleTag({ path: path.resolve(base, '../../media/css/reader/r57_digest_priority.css') });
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
        window.__r57_xhr = [];
        window.__r57_fetch = [];
        const original_open = XMLHttpRequest.prototype.open;
        XMLHttpRequest.prototype.open = function (method, url) {
            window.__r57_xhr.push(String(url));
            return original_open.apply(this, arguments);
        };
        const original_fetch = window.fetch;
        if (original_fetch) {
            window.fetch = function (input) {
                window.__r57_fetch.push(String(input && input.url ? input.url : input));
                return original_fetch.apply(this, arguments);
            };
        }
    });
}

function sse(events) {
    return events.map((event) => 'data: ' + JSON.stringify(event) + '\n\n').join('');
}

const FEEDS = [
    { id: 1, title: 'Feed A', count: 3, total: 3 },
    { id: 2, title: 'Feed B', count: 1, total: 1 }
];
const PREVIEW_MANIFEST = 'r57-preview-manifest';
const STABLE_HASH = 'planned-r57';

function preview_payload(preview_seq) {
    return {
        code: 1,
        output_limit: 60,
        budget_hint: '2 calls · about 1,200 tokens',
        campaign: null,
        total: 4,
        feed_count: 2,
        window_hours: 24,
        output_language: 'en',
        source_languages: [],
        source_language: 'en',
        by_language: { en: 4 },
        no_content_count: 1,
        content: {
            picked: 2, readable: 1, sent: 1, matched: 4, window_matched: 4,
            scanned: 4, language_excluded: 0, unread_excluded: 0,
            no_content: 1, insufficient_text: 1, title_only: 0,
            selected_feeds: 2, input_saved_fulltext: 1, input_rss: 0, input_truncated: 0
        },
        state: 'normal_multi',
        state_message: '',
        fast_limit: 60,
        estimated_tokens: 1200,
        estimate: {
            mode: 'full', depth: 'standard', selected_stories: 2,
            readable_stories: 1, item_limit: 60, char_limit: 24000,
            input_budget_chars: 18000, single_call: false, batches: 1,
            map_calls: 1, merge_calls: 1, single_calls: 0, calls: 2,
            input_chars: 3000, input_tokens: 800, max_output_tokens: 400,
            max_output_tokens_per_call: 200, estimated_tokens: 1200,
            planned_count: 1, planned_ids_hash: STABLE_HASH,
            prompt_version: 'r57-p1', note: ''
        },
        sample: [],
        manifest_key: PREVIEW_MANIFEST,
        repair: null, parent_id: null, parent_revision: null,
        preview_token: 'r57-preview-token-' + preview_seq,
        preview_expires_at: new Date(Date.now() + 3600000).toISOString(),
        preview_manifest_key: PREVIEW_MANIFEST,
        options: { scope: 'all', selected_story_hashes: [] }
    };
}

function base_ledger(id) {
    return {
        schema_version: 1,
        run_id: 'r57-run-' + id,
        logical_job_id: id,
        feature: 'ai_digest',
        input_kind: 'unread',
        owner_scope: 'ownerhash-r57',
        input_fingerprint: 'fp-' + id,
        target_language: 'en',
        model: {
            name: 'r57-model', max_tokens: 400, max_input_chars: 18000,
            prompt_version: 'r57-p1'
        },
        plan: {
            calls: 2, map_calls: 1, merge_calls: 1, single_calls: 0, batches: 1,
            planned_count: 1, selected_stories: 2, readable_stories: 1,
            input_chars: 3000, input_tokens: 800, max_output_tokens: 400,
            max_output_tokens_per_call: 200, estimated_tokens: 1200,
            reasoning_reserve_tokens: 0, prompt_version: 'r57-p1',
            planned_ids_hash: STABLE_HASH
        },
        actual: {
            attempts: 2, map: 1, merge: 0, single: 1, theme: 0, other: 0,
            summary: 1, chunk: 1
        },
        attempts: [
            {
                attempt_id: 'abcdef1234567890abcdef1234567890', phase: 'single', status: 'ok', http_status: 200,
                retry_index: 0, started_at: '2026-12-24T12:00:00Z',
                ended_at: '2026-12-24T12:00:01Z', latency_ms: 1000,
                usage_source: 'provider', may_have_billed: true,
                tokens: { prompt: 120, completion: 60, total: 180, reasoning: 0 },
                error_class: ''
            },
            {
                attempt_id: 'f6e5d4c3b2a1f6e5d4c3b2a1f6e5d4c3', phase: 'map', status: 'ok', http_status: 200,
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
}

function cache_hit_ledger(id) {
    return Object.assign(base_ledger(id), {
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

const COVERAGE_201 = {
    raw_window_total: 4, matched: 4, scope_total: 4, listed: 4, eligible: 1,
    selected: 2, submitted: 1, submitted_network: 1, submitted_cached: 0,
    sent: 1, readable: 1, processed: 1, valid: 1,
    themes: 1, theme_cited_unique: 2, themes_unreferenced: 0,
    not_requested: 0, not_selected: 2, skipped: 2, omitted: 1,
    content_missing: 3, missing: 0, failed: 0, cancelled: 0, pending: 0,
    truncated: 0, partial: false, partial_reasons: [], parse_failed: 0,
    historical_input_verified: true,
    by_feed: [
        { feed_id: 1, feed_title: 'Feed A', matched: 3, selected: 2, readable: 1, sent: 1, processed: 1, valid: 1, not_selected: 1, content_missing: 2, missing: 0, failed: 0, not_requested: 0, truncated: 0 },
        { feed_id: 2, feed_title: 'Feed B', matched: 1, selected: 0, readable: 0, sent: 0, processed: 0, valid: 0, not_selected: 1, content_missing: 1, missing: 0, failed: 0, not_requested: 0, truncated: 0 }
    ]
};

const ITEMS_201 = [
    {
        hash: 'h1', story_hash: 'h1', feed_id: 1, feed_title: 'Feed A',
        title: 'Story One', permalink: 'https://example.test/one',
        date: '2026-12-24T10:00:00Z', status: 'summarized',
        ai_summary: 'Summary one [[#h1]]', source_excerpt: 'Excerpt one'
    },
    {
        hash: 'h2', story_hash: 'h2', feed_id: 1, feed_title: 'Feed A',
        title: 'Story Two', permalink: 'https://example.test/two',
        date: '2026-12-24T09:00:00Z', status: 'content_missing',
        ai_summary: '', source_excerpt: ''
    },
    {
        hash: 'h3', story_hash: 'h3', feed_id: 1, feed_title: 'Feed A',
        title: 'Story Three', permalink: 'https://example.test/three',
        date: '2026-12-24T08:00:00Z', status: 'content_missing',
        ai_summary: '', source_excerpt: ''
    },
    {
        hash: 'h4', story_hash: 'h4', feed_id: 2, feed_title: 'Feed B',
        title: 'Story Four', permalink: 'https://example.test/four',
        date: '2026-12-24T07:00:00Z', status: 'content_missing',
        ai_summary: '', source_excerpt: ''
    }
];

function sections_201() {
    return [{
        feed_id: 1, title: 'Feed A', count: 2, line: '',
        stories: [
            { hash: 'h1', title: 'Story One', permalink: 'https://example.test/one', feed_id: 1 },
            { hash: 'h2', title: 'Story Two', permalink: 'https://example.test/two', feed_id: 1 }
        ],
        citations: {
            h1: { hash: 'h1', title: 'Story One', permalink: 'https://example.test/one', feed_id: 1 },
            h2: { hash: 'h2', title: 'Story Two', permalink: 'https://example.test/two', feed_id: 1 }
        }
    }];
}

function digest_payload(id, ledger, coverage) {
    const options = {
        citation_audit: { occurrence_count: 4, unique_story_count: 2 },
        output_language: 'en',
        depth: 'standard'
    };
    if (ledger) options.ledger = ledger;
    return {
        id,
        status: 'done',
        created_at: '2026-12-24T12:00:00Z',
        overview: '',
        bullets: [
            { label: '政策', text: '利率保持不变 [[#h1]]', sources: ['h1'] },
            { label: '市场', text: '投资者保持观望 [[#h2]]', sources: ['h2'] }
        ],
        sections: sections_201(),
        coverage,
        items: ITEMS_201,
        feed_count: 2,
        story_count: 4,
        window_hours: 24,
        model: 'r57-model',
        schema_version: 2,
        digest_mode: 'full',
        options
    };
}

const DIGEST_201 = digest_payload(201, base_ledger(201), COVERAGE_201);
const DIGEST_203 = digest_payload(203, cache_hit_ledger(203), COVERAGE_201);

const DIGEST_202 = {
    id: 202,
    status: 'done',
    created_at: '2026-12-23T12:00:00Z',
    overview: '',
    bullets: [{ label: '政策', text: '旧版摘要仍然可读', sources: ['h1'] }],
    sections: [{
        feed_id: 1, title: 'Feed A', count: 1, line: '',
        stories: [{ hash: 'h1', title: 'Legacy Story', permalink: 'https://example.test/legacy', feed_id: 1 }],
        citations: {
            h1: { hash: 'h1', title: 'Legacy Story', permalink: 'https://example.test/legacy', feed_id: 1 }
        }
    }],
    feed_count: 1,
    story_count: 2,
    window_hours: 24,
    model: 'legacy-model',
    schema_version: 1,
    digest_mode: 'legacy',
    options: { output_language: 'en' }
};

const COVERAGE_204 = {
    matched: 4, scope_total: 4, listed: 4, eligible: 3,
    selected: 2, submitted: 2, sent: 2, readable: 3,
    processed: 1, valid: 1, skipped: 2, omitted: 0, not_selected: 2,
    content_missing: 1, missing: 1, failed: 0, cancelled: 0, pending: 0,
    themes: 1, truncated: 0, partial: true, partial_reasons: ['map_batch_failed'],
    by_feed: [
        { feed_id: 1, feed_title: 'Feed A', matched: 3, selected: 2, readable: 2, sent: 2, processed: 1, valid: 1, not_selected: 1, content_missing: 1, missing: 1, failed: 0, not_requested: 0, truncated: 0 },
        { feed_id: 2, feed_title: 'Feed B', matched: 1, selected: 0, readable: 0, sent: 0, processed: 0, valid: 0, not_selected: 1, content_missing: 0, missing: 0, failed: 0, not_requested: 0, truncated: 0 }
    ]
};

const DIGEST_204 = Object.assign(digest_payload(204, base_ledger(204), COVERAGE_204), {
    partial: true,
    partial_reasons: ['map_batch_failed'],
    items: [
        {
            hash: 'h1', story_hash: 'h1', feed_id: 1, feed_title: 'Feed A',
            title: 'Story One', permalink: 'https://example.test/one',
            date: '2026-12-24T10:00:00Z', status: 'summarized',
            ai_summary: 'Summary one [[#h1]]', source_excerpt: 'Excerpt one'
        },
        {
            hash: 'h2', story_hash: 'h2', feed_id: 1, feed_title: 'Feed A',
            title: 'Story Two', permalink: 'https://example.test/two',
            date: '2026-12-24T09:00:00Z', status: 'missing',
            ai_summary: '', source_excerpt: ''
        },
        {
            hash: 'h3', story_hash: 'h3', feed_id: 1, feed_title: 'Feed A',
            title: 'Story Three', permalink: 'https://example.test/three',
            date: '2026-12-24T08:00:00Z', status: 'content_missing',
            ai_summary: '', source_excerpt: ''
        },
        {
            hash: 'h4', story_hash: 'h4', feed_id: 2, feed_title: 'Feed B',
            title: 'Story Four', permalink: 'https://example.test/four',
            date: '2026-12-24T07:00:00Z', status: 'not_requested',
            ai_summary: '', source_excerpt: ''
        }
    ]
});

const DIGEST_205 = {
    id: 205,
    status: 'error',
    error: 'upstream exploded',
    created_at: '2026-12-24T13:00:00Z',
    overview: '',
    bullets: [],
    sections: [],
    coverage: {
        matched: 4, scope_total: 4, listed: 4, eligible: 3,
        selected: 2, submitted: 2, sent: 2, readable: 3,
        processed: 0, valid: 0, skipped: 2, omitted: 0, not_selected: 2,
        content_missing: 1, missing: 2, failed: 0, cancelled: 0, pending: 0,
        truncated: 0, partial: false, partial_reasons: []
    },
    items: [],
    feed_count: 2,
    story_count: 4,
    window_hours: 24,
    model: 'r57-model',
    schema_version: 2,
    digest_mode: 'full',
    options: {}
};

const HISTORY_ROWS = [
    {
        id: 201, status: 'done', created_at_local: '2026-12-24 12:00',
        name: 'Morning digest', feed_titles: ['Feed A', 'Feed B'],
        feed_count: 2, story_count: 4, partial: false, digest_mode: 'full',
        coverage: COVERAGE_201, has_ledger: true, run_id: 'r57-run-201',
        ledger_summary: {
            run_id: 'r57-run-201', status: 'done', actual_requests: 2,
            cache_hit: false, reported_tokens: 300, reported_known: true, unknown_cost: false
        }
    },
    {
        id: 202, status: 'done', created_at_local: '2026-12-23 12:00',
        name: 'Legacy digest', feed_titles: ['Feed A'],
        feed_count: 1, story_count: 2, partial: false, digest_mode: 'legacy',
        coverage: null, has_ledger: false, ledger_summary: null
    },
    {
        id: 203, status: 'done', created_at_local: '2026-12-22 12:00',
        name: 'Cache hit digest', feed_titles: ['Feed A', 'Feed B'],
        feed_count: 2, story_count: 4, partial: false, digest_mode: 'full',
        coverage: COVERAGE_201, has_ledger: true, run_id: 'r57-run-203',
        ledger_summary: {
            run_id: 'r57-run-203', status: 'done', actual_requests: 0,
            cache_hit: true, reported_tokens: 0, reported_known: true, unknown_cost: false
        }
    }
];

const DIGESTS = { 201: DIGEST_201, 202: DIGEST_202, 203: DIGEST_203, 204: DIGEST_204, 205: DIGEST_205 };

const browser = await chromium.launch({
    executablePath: CHROME,
    headless: true,
    args: ['--no-sandbox', '--disable-dev-shm-usage']
});
let original_language = null;
let changed_language = false;
let context = null;
try {
    context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();
    const errors = [];
    page.on('pageerror', (error) => errors.push(String(error)));

    await login(page);
    original_language = await get_language(page);
    if (original_language !== 'en' && original_language !== 'auto') {
        await set_language(page, 'en');
        changed_language = true;
    }

    let preview_seq = 0;
    let stream_seq = 0;
    let delay_next_201 = false;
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
            return json({ code: 1, folders: [], feeds: FEEDS, loose: [] });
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
            return json({ code: 1, digests: HISTORY_ROWS });
        }
        if (/\/ai\/digest\/\d+\/cancel$/.test(pathname)) {
            return json({ code: 1 });
        }
        if (/\/ai\/digest\/\d+$/.test(pathname)) {
            const id = Number(pathname.match(/(\d+)$/)[1]);
            detail_requests.push(id);
            if (delay_next_201 && id === 201) {
                delay_next_201 = false;
                await sleep(450);
            }
            if (id === 999) {
                return json({ code: -1, message: 'that digest is not available' });
            }
            return json({ code: 1, digest: DIGESTS[id] });
        }
        if (pathname.endsWith('/ai/digest/stream')) {
            stream_seq += 1;
            stream_requests.push(body);
            await sleep(150);
            return route.fulfill({
                status: 200,
                contentType: 'text/event-stream',
                headers: { 'Cache-Control': 'no-cache' },
                body: sse([
                    { type: 'accepted', seq: 1, digest_id: 201, story_count: 4, feed_count: 2 },
                    { type: 'content_delta', seq: 2, text: '• 利率保持不变 [[#h1]]' },
                    { type: 'completed', seq: 3, digest: DIGEST_201 }
                ])
            });
        }
        return json({ code: 1 });
    });

    await page.goto(BASE_URL + '/digest', { waitUntil: 'domcontentloaded', timeout: 60000 });
    await page.waitForFunction(() => window.NEWSBLUR && NEWSBLUR.app && NEWSBLUR.app.ai_digest, null, { timeout: 60000 });
    await ensure_digest_js(page);
    await install_request_probe(page);
    await clear_digest_storage(page);
    await page.waitForSelector('.NB-digest-feed[data-feed="1"]', { timeout: 30000 });
    await page.waitForSelector('.NB-digest-feed[data-feed="2"]', { timeout: 30000 });
    await page.click('.NB-digest-feed[data-feed="1"]');
    await page.click('.NB-digest-feed[data-feed="2"]');
    await page.click('.NB-digest-generate');
    await page.waitForFunction(() => {
        const view = NEWSBLUR.app.ai_digest;
        return view.preview_ready && view.preview_token && !view.previewing;
    }, null, { timeout: 30000 });

    await check('preview stays zero-provider before the user submits', async () => {
        assert.equal(preview_requests.length, 1);
        assert.equal(stream_requests.length, 0);
        assert.equal(provider_requests.length, 0);
        assert.deepEqual(preview_requests[0].feed_ids.slice().sort(), [1, 2]);
    });

    await page.click('.NB-digest-generate');
    await page.waitForFunction(() => {
        const view = NEWSBLUR.app.ai_digest;
        return view.result && view.result.id === 201 && !view.loading;
    }, null, { timeout: 30000 });
    await page.waitForSelector('.NB-digest-active-view .NB-digest-result-header', { timeout: 30000 });

    let active_receipt_text = null;
    let active_receipt_dom_text = null;
    let active_receipt_run = null;

    await check('result header states real matched/selected/readable/sent denominators', async () => {
        const header = await page.evaluate(() => {
            const el = document.querySelector('.NB-digest-active-view .NB-digest-result-header');
            const attrs = {};
            ['data-doc-scope', 'data-digest-id', 'data-run-id', 'data-window-hours', 'data-status',
                'data-coverage', 'data-matched', 'data-selected', 'data-readable', 'data-sent',
                'data-processed', 'data-done', 'data-total', 'data-skipped', 'data-omitted',
                'data-truncated', 'data-gaps'].forEach((name) => { attrs[name] = el.getAttribute(name); });
            return {
                text: el.querySelector('.NB-digest-result-header-line').textContent,
                attrs
            };
        });
        assert.equal(header.text,
            'Last 24 h · Completed · Matched 4 · Selected 2 · Readable 1 · Summarized 1/1 · Not selected 2 · Not sent 1');
        assert.equal(header.attrs['data-doc-scope'], 'active');
        assert.equal(header.attrs['data-digest-id'], '201');
        assert.equal(header.attrs['data-run-id'], 'r57-run-201');
        assert.equal(header.attrs['data-window-hours'], '24');
        assert.equal(header.attrs['data-status'], 'done');
        assert.equal(header.attrs['data-coverage'], 'recorded');
        assert.equal(header.attrs['data-matched'], '4');
        assert.equal(header.attrs['data-selected'], '2');
        assert.equal(header.attrs['data-readable'], '1');
        assert.equal(header.attrs['data-sent'], '1');
        assert.equal(header.attrs['data-processed'], '1');
        assert.equal(header.attrs['data-done'], '1');
        assert.equal(header.attrs['data-total'], '1');
        assert.equal(header.attrs['data-skipped'], '2');
        assert.equal(header.attrs['data-omitted'], '1');
        assert.equal(header.attrs['data-gaps'], '0');
    });

    await check('digest body, themes, article titles and citations come before the receipt', async () => {
        const order = await page.evaluate(() => {
            const doc = document.querySelector('.NB-digest-active-view .NB-digest-doc');
            const receipt = doc.querySelector('.NB-digest-receipt');
            const selectors = ['.NB-digest-result-header', '.NB-digest-summary', '.NB-digest-result-tabs',
                '.NB-digest-items-list', '.NB-digest-source-disclosure'];
            const result = {};
            selectors.forEach((sel) => {
                const el = doc.querySelector(sel);
                result[sel] = {
                    found: !!el,
                    before: !!(el && receipt && (el.compareDocumentPosition(receipt) & Node.DOCUMENT_POSITION_FOLLOWING))
                };
            });
            return {
                result,
                summaryText: doc.querySelector('.NB-digest-summary').textContent,
                itemsText: doc.querySelector('.NB-digest-items-list').textContent,
                citations: Array.from(doc.querySelectorAll('.NB-digest-summary a.NB-digest-citation')).map((link) => ({
                    href: link.getAttribute('href'),
                    before: !!(receipt && (link.compareDocumentPosition(receipt) & Node.DOCUMENT_POSITION_FOLLOWING))
                }))
            };
        });
        Object.keys(order.result).forEach((sel) => {
            assert.ok(order.result[sel].found, sel + ' is rendered');
            assert.ok(order.result[sel].before, sel + ' is before the receipt');
        });
        assert.match(order.summaryText, /利率保持不变/);
        assert.match(order.summaryText, /投资者保持观望/);
        assert.match(order.itemsText, /Story One/);
        assert.match(order.itemsText, /Summary one/);
        assert.ok(order.citations.length >= 1, 'bullets render clickable citations');
        assert.ok(order.citations.every((c) => c.before), 'clickable citations come before the receipt');
        assert.ok(order.citations.some((c) => c.href === 'https://example.test/one'), 'citation points at the real story link');
        await page.click('.NB-digest-result-tab[data-result-tab="themes"]');
        await page.waitForSelector('.NB-digest-active-view [data-result-panel="themes"]:not(.NB-hidden)', { timeout: 10000 });
        await page.click('.NB-digest-active-view .NB-digest-source-disclosure > summary');
        await page.waitForFunction(() => document.querySelector('.NB-digest-active-view .NB-digest-source-disclosure').open, null, { timeout: 10000 });
        await page.click('.NB-digest-active-view .NB-digest-source-head');
        await page.waitForSelector('.NB-digest-active-view .NB-digest-source-detail:not(.NB-hidden)', { timeout: 10000 });
        const sourceText = await page.locator('.NB-digest-active-view .NB-digest-source-detail').innerText();
        assert.match(sourceText, /Story One/);
        assert.match(sourceText, /Story Two/);
        await page.click('.NB-digest-result-tab[data-result-tab="articles"]');
    });

    await check('usage receipt is compact and collapsed by default', async () => {
        const receipt = await page.evaluate(() => {
            const el = document.querySelector('.NB-digest-active-view .NB-digest-receipt');
            const details = el.querySelector('.NB-digest-receipt-details');
            return {
                hasLedger: el.getAttribute('data-has-ledger'),
                runId: el.getAttribute('data-run-id'),
                digestId: el.getAttribute('data-digest-id'),
                actualRequests: el.getAttribute('data-actual-requests'),
                headline: el.querySelector('.NB-digest-receipt-headline').textContent,
                cost: el.querySelector('.NB-digest-receipt-cost').textContent,
                open: details.open,
                bodyDisplay: getComputedStyle(el.querySelector('.NB-digest-receipt-body')).display,
                text: el.innerText,
                domText: el.textContent
            };
        });
        assert.equal(receipt.hasLedger, 'true');
        assert.equal(receipt.runId, 'r57-run-201');
        assert.equal(receipt.digestId, '201');
        assert.equal(receipt.actualRequests, '2');
        assert.equal(receipt.headline, 'Completed 1/4 articles · Actual 2 requests · 300 tokens');
        assert.equal(receipt.cost, 'Cost unknown — token counts are not a currency price.');
        assert.equal(receipt.open, false);
        assert.equal(receipt.bodyDisplay, 'none');
        assert.ok(!receipt.text.includes('Plan estimate:'));
        active_receipt_text = receipt.text;
        active_receipt_dom_text = receipt.domText;
        active_receipt_run = receipt.runId;
    });

    await check('expanded receipt exposes plan, usage source, model, cache, budget and masked traces', async () => {
        await page.click('.NB-digest-active-view .NB-digest-receipt-details > summary');
        await page.waitForFunction(() => document.querySelector('.NB-digest-active-view .NB-digest-receipt-details').open, null, { timeout: 10000 });
        const body = await page.locator('.NB-digest-active-view .NB-digest-receipt-body').innerText();
        assert.match(body, /Plan estimate: 2 requests · 1200 tokens/);
        assert.match(body, /Provider-reported tokens: 300 \(prompt 200 · completion 100 · reasoning 0\)/);
        assert.match(body, /Attempts by usage source: reported 2 · estimated 0 · unreported 0/);
        assert.match(body, /Cache hit: no\./);
        assert.match(body, /Receipt status: done/);
        assert.match(body, /Budget: 2 reserved \(1600 tokens\) · 2 settled \(reserved 1600 → actual 300 tokens\)/);
        assert.match(body, /Receipt: run r57-run-201 · job #201 · owner scope ownerhash-r57/);
        assert.match(body, /Trace IDs: r57-ru…-201 \(run\) · abcdef…7890, f6e5d4…d4c3 \(attempts\)/);
        assert.match(body, /Receipt model: r57-model \(prompt r57-p1\)/);
        assert.ok(!body.includes('abcdef1234567890abcdef1234567890'));
        assert.ok(!body.includes('f6e5d4c3b2a1f6e5d4c3b2a1f6e5d4c3'));
        const text = await page.evaluate(() => document.querySelector('.NB-digest-active-view .NB-digest-receipt').textContent);
        assert.equal(text, active_receipt_dom_text);
    });

    await check('history rows stay compact and show name, sources, coverage and receipt', async () => {
        await page.click('.NB-digest-tab[data-digest-tab="history"]');
        await page.waitForSelector('.NB-digest-history-row[data-id="201"]', { timeout: 30000 });
        await page.waitForSelector('.NB-digest-history-row[data-id="203"]', { timeout: 30000 });
        const rows = await page.evaluate(() => {
            const out = {};
            ['201', '202', '203'].forEach((id) => {
                const row = document.querySelector('.NB-digest-history-row[data-id="' + id + '"]');
                const pick = (sel) => {
                    const el = row.querySelector(sel);
                    return el ? el.textContent : null;
                };
                out[id] = {
                    date: pick('.NB-digest-history-date'),
                    name: pick('.NB-digest-history-name'),
                    meta: pick('.NB-digest-history-meta'),
                    sources: pick('.NB-digest-history-sources'),
                    coverage: pick('.NB-digest-history-coverage'),
                    coverageMode: row.querySelector('.NB-digest-history-coverage').getAttribute('data-coverage'),
                    receipt: pick('.NB-digest-history-receipt'),
                    runId: row.getAttribute('data-run-id'),
                    digestMode: row.getAttribute('data-digest-mode'),
                    hasLedger: row.getAttribute('data-has-ledger')
                };
            });
            return out;
        });
        assert.equal(rows['201'].date, '2026-12-24 12:00');
        assert.equal(rows['201'].name, 'Morning digest');
        assert.equal(rows['201'].meta, '2 feeds · 4 stories · Full 1/4');
        assert.equal(rows['201'].sources, 'Feed A, Feed B');
        assert.equal(rows['201'].coverage, 'Completed 1/4');
        assert.equal(rows['201'].receipt, 'Actual 2 requests · 300 tokens');
        assert.equal(rows['201'].runId, 'r57-run-201');
        assert.equal(rows['201'].hasLedger, 'true');
        assert.equal(rows['202'].name, 'Legacy digest');
        assert.equal(rows['202'].meta, '1 feed · 2 stories · Legacy');
        assert.equal(rows['202'].sources, 'Feed A');
        assert.equal(rows['202'].coverage, 'No coverage recorded');
        assert.equal(rows['202'].coverageMode, 'legacy');
        assert.match(rows['202'].receipt, /^(旧版未记录用量|Legacy — usage not recorded)$/);
        assert.equal(rows['202'].hasLedger, 'false');
        assert.equal(rows['203'].receipt, 'Cache hit · 0 requests');
        assert.equal(rows['203'].runId, 'r57-run-203');
        assert.equal(history_requests.length, 1);
        assert.equal(provider_requests.length, 0);
    });

    await check('opening history shows the same owner-scoped run and receipt without provider calls', async () => {
        await page.click('.NB-digest-history-row[data-id="201"] .NB-digest-history-open');
        await page.waitForFunction(() => {
            const view = NEWSBLUR.app.ai_digest;
            return view.history_result && view.history_result.id === 201;
        }, null, { timeout: 30000 });
        const detail = await page.evaluate(() => {
            const el = document.querySelector('.NB-digest-history-detail-view .NB-digest-receipt');
            const active = document.querySelector('.NB-digest-active-view .NB-digest-receipt');
            return {
                runId: el.getAttribute('data-run-id'),
                digestId: el.getAttribute('data-digest-id'),
                actualRequests: el.getAttribute('data-actual-requests'),
                headline: el.querySelector('.NB-digest-receipt-headline').textContent,
                text: el.textContent,
                activeRunId: active.getAttribute('data-run-id'),
                activeDigestId: active.getAttribute('data-digest-id')
            };
        });
        assert.equal(detail.runId, 'r57-run-201');
        assert.equal(detail.digestId, '201');
        assert.equal(detail.actualRequests, '2');
        assert.equal(detail.headline, 'Completed 1/4 articles · Actual 2 requests · 300 tokens');
        assert.equal(detail.text, active_receipt_dom_text);
        assert.equal(detail.activeRunId, active_receipt_run);
        assert.equal(detail.activeDigestId, '201');
        assert.equal(provider_requests.length, 0);
        assert.equal(stream_requests.length, 1);
    });

    await check('active and history receipts keep separate run ids while switching history', async () => {
        await page.click('.NB-digest-history-detail-view .NB-digest-history-back');
        await page.waitForSelector('.NB-digest-history-row[data-id="203"]', { timeout: 30000 });
        await page.click('.NB-digest-history-row[data-id="203"] .NB-digest-history-open');
        await page.waitForFunction(() => {
            const view = NEWSBLUR.app.ai_digest;
            return view.history_result && view.history_result.id === 203;
        }, null, { timeout: 30000 });
        const runs = await page.evaluate(() => {
            const active = document.querySelector('.NB-digest-active-view .NB-digest-receipt');
            const history = document.querySelector('.NB-digest-history-detail-view .NB-digest-receipt');
            return {
                activeRun: active.getAttribute('data-run-id'),
                activeDigest: active.getAttribute('data-digest-id'),
                activeHeadline: active.querySelector('.NB-digest-receipt-headline').textContent,
                historyRun: history.getAttribute('data-run-id'),
                historyDigest: history.getAttribute('data-digest-id'),
                historyHeadline: history.querySelector('.NB-digest-receipt-headline').textContent,
                historyCache: history.getAttribute('data-cache-hit')
            };
        });
        assert.equal(runs.activeRun, 'r57-run-201');
        assert.equal(runs.activeDigest, '201');
        assert.equal(runs.activeHeadline, 'Completed 1/4 articles · Actual 2 requests · 300 tokens');
        assert.equal(runs.historyRun, 'r57-run-203');
        assert.equal(runs.historyDigest, '203');
        assert.equal(runs.historyHeadline, 'Completed 1/4 articles · Actual 0 requests · 0 tokens');
        assert.equal(runs.historyCache, 'true');
        assert.equal(provider_requests.length, 0);
    });

    await check('a late history response cannot replace a newer selection', async () => {
        await page.click('.NB-digest-history-detail-view .NB-digest-history-back');
        await page.waitForSelector('.NB-digest-history-row[data-id="202"]', { timeout: 30000 });
        const before = detail_requests.length;
        delay_next_201 = true;
        await page.evaluate(() => {
            const view = NEWSBLUR.app.ai_digest;
            view.open_history_item(201);
            view.open_history_item(202);
        });
        await page.waitForFunction(() => {
            const view = NEWSBLUR.app.ai_digest;
            return view.history_result && view.history_result.id === 202;
        }, null, { timeout: 30000 });
        await sleep(800);
        const state = await page.evaluate(() => {
            const view = NEWSBLUR.app.ai_digest;
            const header = document.querySelector('.NB-digest-history-detail-view .NB-digest-result-header');
            return {
                id: view.history_result.id,
                mode: view.mode,
                historyDetail: view.history_detail,
                coverage: header.getAttribute('data-coverage'),
                receiptMissing: !!document.querySelector('.NB-digest-history-detail-view .NB-digest-receipt-missing'),
                historyRun: document.querySelector('.NB-digest-history-detail-view .NB-digest-receipt').getAttribute('data-run-id')
            };
        });
        assert.equal(state.id, 202);
        assert.equal(state.mode, 'history');
        assert.equal(state.historyDetail, true);
        assert.equal(state.coverage, 'legacy');
        assert.equal(state.receiptMissing, true);
        assert.equal(state.historyRun, '');
        const requested = detail_requests.slice(before);
        assert.ok(requested.includes(201), 'the delayed request was issued');
        assert.ok(requested.includes(202), 'the newer request was issued');
        assert.equal(provider_requests.length, 0);
    });

    await check('legacy digest remains readable and says usage was not recorded', async () => {
        const detail = await page.evaluate(() => {
            const root = document.querySelector('.NB-digest-history-detail-view');
            const header = root.querySelector('.NB-digest-result-header');
            const receipt = root.querySelector('.NB-digest-receipt');
            const summary = root.querySelector('.NB-digest-summary');
            const source = root.querySelector('.NB-digest-source-disclosure');
            return {
                headerText: header.querySelector('.NB-digest-result-header-line').textContent,
                coverage: header.getAttribute('data-coverage'),
                matched: header.getAttribute('data-matched'),
                receiptMissing: receipt.classList.contains('NB-digest-receipt-missing'),
                receiptText: receipt.textContent,
                hasLedgerTrue: !!root.querySelector('.NB-digest-receipt[data-has-ledger="true"]'),
                summaryText: summary.textContent,
                legacyBanner: !!root.querySelector('.NB-digest-legacy-banner'),
                sourceFound: !!source,
                summaryBeforeReceipt: !!(summary.compareDocumentPosition(receipt) & Node.DOCUMENT_POSITION_FOLLOWING),
                sourceBeforeReceipt: !!(source && (source.compareDocumentPosition(receipt) & Node.DOCUMENT_POSITION_FOLLOWING))
            };
        });
        assert.equal(detail.headerText, 'Last 24 h · Completed · Coverage not recorded for legacy digests');
        assert.equal(detail.coverage, 'legacy');
        assert.equal(detail.matched, '');
        assert.equal(detail.receiptMissing, true);
        assert.match(detail.receiptText, /Legacy — usage not recorded/);
        assert.match(detail.receiptText, /No usage was recorded for this run\./);
        assert.match(detail.receiptText, /The saved result and coverage below are still available\./);
        assert.equal(detail.hasLedgerTrue, false);
        assert.match(detail.summaryText, /旧版摘要仍然可读/);
        assert.equal(detail.legacyBanner, true);
        assert.equal(detail.sourceFound, true);
        assert.equal(detail.summaryBeforeReceipt, true);
        assert.equal(detail.sourceBeforeReceipt, true);
    });

    await check('reload and reopening history make zero additional preview, stream or provider calls', async () => {
        const previews_before = preview_requests.length;
        const streams_before = stream_requests.length;
        await page.reload({ waitUntil: 'domcontentloaded', timeout: 60000 });
        await page.waitForFunction(() => window.NEWSBLUR && NEWSBLUR.app && NEWSBLUR.app.ai_digest, null, { timeout: 60000 });
        await ensure_digest_js(page);
        await install_request_probe(page);
        await page.waitForSelector('.NB-digest-tab[data-digest-tab="history"]', { timeout: 30000 });
        await page.click('.NB-digest-tab[data-digest-tab="history"]');
        await page.waitForSelector('.NB-digest-history-row[data-id="201"]', { timeout: 30000 });
        await page.click('.NB-digest-history-row[data-id="201"] .NB-digest-history-open');
        await page.waitForFunction(() => {
            const view = NEWSBLUR.app.ai_digest;
            return view.history_result && view.history_result.id === 201;
        }, null, { timeout: 30000 });
        const receipt = await page.evaluate(() => {
            const el = document.querySelector('.NB-digest-history-detail-view .NB-digest-receipt');
            return {
                runId: el.getAttribute('data-run-id'),
                actualRequests: el.getAttribute('data-actual-requests'),
                headline: el.querySelector('.NB-digest-receipt-headline').textContent,
                digestId: el.getAttribute('data-digest-id')
            };
        });
        assert.equal(receipt.runId, 'r57-run-201');
        assert.equal(receipt.digestId, '201');
        assert.equal(receipt.actualRequests, '2');
        assert.equal(receipt.headline, 'Completed 1/4 articles · Actual 2 requests · 300 tokens');
        assert.equal(provider_requests.length, 0);
        assert.equal(preview_requests.length, previews_before);
        assert.equal(stream_requests.length, streams_before);
    });

    await check('partial result keeps the active run and shows body before receipt', async () => {
        await page.click('.NB-digest-tab[data-digest-tab="new"]');
        await page.evaluate((partial) => {
            const view = NEWSBLUR.app.ai_digest;
            view.render_result(partial, view.$result, {});
        }, DIGEST_204);
        await page.waitForSelector('.NB-digest-active-view .NB-digest-partial-warning', { timeout: 10000 });
        const state = await page.evaluate(() => {
            const root = document.querySelector('.NB-digest-active-view');
            const header = root.querySelector('.NB-digest-result-header');
            const receipt = root.querySelector('.NB-digest-receipt');
            const summary = root.querySelector('.NB-digest-summary');
            return {
                headerText: header.querySelector('.NB-digest-result-header-line').textContent,
                digestId: header.getAttribute('data-digest-id'),
                runId: header.getAttribute('data-run-id'),
                status: header.getAttribute('data-status'),
                done: header.getAttribute('data-done'),
                total: header.getAttribute('data-total'),
                gaps: header.getAttribute('data-gaps'),
                receiptRun: receipt.getAttribute('data-run-id'),
                receiptDigest: receipt.getAttribute('data-digest-id'),
                warning: root.querySelector('.NB-digest-partial-warning').textContent,
                summaryBeforeReceipt: !!(summary.compareDocumentPosition(receipt) & Node.DOCUMENT_POSITION_FOLLOWING),
                historyReceiptRun: document.querySelector('.NB-digest-history-detail-view .NB-digest-receipt').getAttribute('data-run-id')
            };
        });
        assert.equal(state.headerText, 'Last 24 h · Partial · Matched 4 · Selected 2 · Summarized 1/2 · Not selected 2 · Gaps 1');
        assert.equal(state.digestId, '204');
        assert.equal(state.runId, 'r57-run-204');
        assert.equal(state.status, 'done');
        assert.equal(state.done, '1');
        assert.equal(state.total, '2');
        assert.equal(state.gaps, '1');
        assert.equal(state.receiptRun, 'r57-run-204');
        assert.equal(state.receiptDigest, '204');
        assert.match(state.warning, /Partial result — a batch failed\. Available summaries are shown; this digest is not complete\./);
        assert.equal(state.summaryBeforeReceipt, true);
        assert.equal(state.historyReceiptRun, 'r57-run-201');
        assert.equal(provider_requests.length, 0);
    });

    await check('failed result uses the active container and never overwrites the history receipt', async () => {
        await page.evaluate((failed) => {
            const view = NEWSBLUR.app.ai_digest;
            view.render_result(failed, view.$result, {});
        }, DIGEST_205);
        await page.waitForSelector('.NB-digest-active-view .NB-digest-cancelled-warning', { timeout: 10000 });
        const state = await page.evaluate(() => {
            const root = document.querySelector('.NB-digest-active-view');
            const header = root.querySelector('.NB-digest-result-header');
            const receipt = root.querySelector('.NB-digest-receipt');
            return {
                headerText: header.querySelector('.NB-digest-result-header-line').textContent,
                digestId: header.getAttribute('data-digest-id'),
                runId: header.getAttribute('data-run-id'),
                receiptDigest: receipt.getAttribute('data-digest-id'),
                receiptMissing: receipt.classList.contains('NB-digest-receipt-missing'),
                warning: root.querySelector('.NB-digest-cancelled-warning').textContent,
                historyRun: document.querySelector('.NB-digest-history-detail-view .NB-digest-receipt').getAttribute('data-run-id'),
                historyDigest: document.querySelector('.NB-digest-history-detail-view .NB-digest-receipt').getAttribute('data-digest-id')
            };
        });
        assert.equal(state.headerText, 'Last 24 h · Failed · Matched 4 · Selected 2 · Summarized 0/2 · Not selected 2 · Gaps 2');
        assert.equal(state.digestId, '205');
        assert.equal(state.runId, '');
        assert.equal(state.receiptDigest, '205');
        assert.equal(state.receiptMissing, true);
        assert.match(state.warning, /Generation failed: upstream exploded/);
        assert.equal(state.historyRun, 'r57-run-201');
        assert.equal(state.historyDigest, '201');
        assert.equal(provider_requests.length, 0);
    });

    await check('no page errors', async () => assert.deepEqual(errors, []));
    console.log('r57 digest priority behavior: ' + checks + ' checks passed');
} finally {
    if (changed_language && original_language && context) {
        // Restore the language the test found so other readers are unaffected.
        try {
            const pages = context.pages();
            if (pages.length) await set_language(pages[0], original_language);
        } catch (error) {
            console.error('language restore failed: ' + error.message);
        }
    }
    if (context) await context.close();
    await browser.close();
}
