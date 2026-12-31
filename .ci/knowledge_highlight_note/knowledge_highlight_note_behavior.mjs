// Hosted-only paired browser regression for the knowledge highlight note fix.
// This file is part of the entry commit, never part of the tested product trees.
import { createRequire } from 'node:module';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.KH_PLAYWRIGHT_CORE || 'playwright-core');

const VARIANT = process.env.KH_VARIANT;
const BASE_URL = (process.env.KH_BASE_URL || '').replace(/\/$/, '');
const EVIDENCE_DIR = process.env.KH_EVIDENCE_DIR || '';
const CHROME_PATH = process.env.CHROME_PATH || process.env.CHROME_BIN || '';
const CONFLICT_MESSAGE = 'Highlight changed elsewhere. Reload and try again.';
const SUCCESS_MESSAGE = 'Highlight note saved.';

if (!['baseline', 'candidate'].includes(VARIANT)) {
    throw new Error('KH_VARIANT must be baseline or candidate');
}
if (!BASE_URL || !EVIDENCE_DIR || !CHROME_PATH) {
    throw new Error('KH_BASE_URL, KH_EVIDENCE_DIR and CHROME_PATH are required');
}

const fixture = {
    username: process.env.KH_USERNAME,
    password: process.env.KH_PASSWORD,
    storyHash: process.env.KH_STORY_HASH,
    highlightId: process.env.KH_HIGHLIGHT_ID,
    initialNote: process.env.KH_INITIAL_NOTE,
    initialUpdatedAt: process.env.KH_INITIAL_UPDATED_AT,
    articleNote: process.env.KH_ARTICLE_NOTE,
    tag: process.env.KH_TAG,
    noteA: process.env.KH_NOTE_A,
    noteB: process.env.KH_NOTE_B,
    noteC: process.env.KH_NOTE_C,
    noteD: process.env.KH_NOTE_D,
};
for (const [key, value] of Object.entries(fixture)) {
    if (!value) throw new Error('Missing fixture environment value: ' + key);
}

const result = {
    schema: 'kh-highlight-note-browser-v1',
    variant: VARIANT,
    expected_second_save_outcome: VARIANT === 'baseline' ? 'baseline_conflict' : 'candidate_success',
    base_url: BASE_URL,
    chrome_path: CHROME_PATH,
    started_at: new Date().toISOString(),
    finished_at: null,
    status: 'running',
    fixture: {
        username: fixture.username,
        story_hash: fixture.storyHash,
        highlight_id: fixture.highlightId,
        initial_note: fixture.initialNote,
        initial_updated_at: fixture.initialUpdatedAt,
        article_note: fixture.articleNote,
        tag: fixture.tag,
        note_a: fixture.noteA,
        note_b: fixture.noteB,
        note_c: fixture.noteC,
        note_d: fixture.noteD,
    },
    checks: [],
    scenario1: {},
    scenario2: {},
    compatibility: null,
    page_errors: [],
    failure: null,
};
let fatal = null;
let browser = null;

function ensure(name, condition, details) {
    const entry = { name, ok: Boolean(condition) };
    if (details !== undefined) entry.details = details;
    result.checks.push(entry);
    if (!condition) {
        throw new Error(name + (details === undefined ? '' : ': ' + JSON.stringify(details)));
    }
}

function equalCheck(name, actual, expected) {
    ensure(name, actual === expected, { actual, expected });
}

function findHighlight(body, id) {
    return (body && Array.isArray(body.highlights))
        ? body.highlights.find((item) => item && item.id === id)
        : null;
}

async function loginAndOpen(page, label) {
    await page.goto(BASE_URL + '/', { waitUntil: 'domcontentloaded', timeout: 60000 });
    const username = page.locator('input[name="login-username"]');
    if (await username.count()) {
        await username.fill(fixture.username);
        await page.locator('input[name="login-password"]').fill(fixture.password);
        await page.getByRole('button', { name: 'Log In' }).click();
        await page.waitForFunction(
            () => window.NEWSBLUR && !document.querySelector('input[name="login-username"]'),
            null,
            { timeout: 30000 }
        );
    }
    await page.goto(BASE_URL + '/saved/knowledge', { waitUntil: 'domcontentloaded', timeout: 60000 });
    await page.waitForSelector('.NB-knowledge-item', { state: 'visible', timeout: 30000 });
    equalCheck(label + ': landed on knowledge page', new URL(page.url()).pathname, '/saved/knowledge');
}

async function openEditor(page) {
    const items = page.locator('.NB-knowledge-item');
    await items.first().waitFor({ state: 'visible', timeout: 30000 });
    const itemCount = await items.count();
    ensure('knowledge fixture has exactly one item', itemCount === 1, { itemCount });
    const item = items.first();
    const toggle = item.locator('.NB-knowledge-edit-toggle');
    if ((await toggle.getAttribute('aria-expanded')) !== 'true') {
        await toggle.click();
    }
    await item.locator('.NB-knowledge-editor').waitFor({ state: 'visible', timeout: 10000 });
    const blocks = item.locator('.NB-knowledge-highlight');
    const blockCount = await blocks.count();
    ensure('knowledge fixture has exactly one highlight block', blockCount === 1, { blockCount });
    const block = blocks.first();
    await block.waitFor({ state: 'visible', timeout: 10000 });
    return { item, block };
}

async function captureSave(page, editor, note) {
    await editor.block.locator('.NB-knowledge-highlight-note').fill(note);
    const isSaveTarget = (request) => {
        try {
            return request.method() === 'POST' && new URL(request.url()).pathname.endsWith('/reader/knowledge/highlights');
        } catch (error) {
            return false;
        }
    };
    const requestPromise = page.waitForRequest(isSaveTarget, { timeout: 15000 });
    const responsePromise = page.waitForResponse(
        (response) => response.request().method() === 'POST'
            && new URL(response.url()).pathname.endsWith('/reader/knowledge/highlights'),
        { timeout: 15000 }
    );
    await editor.block.locator('.NB-knowledge-highlight-note-save').click();
    const [request, response] = await Promise.all([requestPromise, responsePromise]);
    const requestBody = JSON.parse(request.postData() || '{}');
    let responseBody = null;
    try {
        responseBody = await response.json();
    } catch (error) {
        responseBody = { parse_error: String(error) };
    }
    return {
        request: {
            method: request.method(),
            path: new URL(request.url()).pathname,
            body: requestBody,
        },
        response: {
            status: response.status(),
            body: responseBody,
        },
    };
}

async function waitForFeedback(page, text, isError) {
    await page.waitForFunction(
        ({ text, isError }) => {
            const node = document.querySelector('.NB-knowledge-item .NB-knowledge-feedback');
            return Boolean(
                node
                && node.textContent.trim() === text
                && node.classList.contains('NB-error') === isError
            );
        },
        { text, isError },
        { timeout: 10000 }
    );
    const node = page.locator('.NB-knowledge-item .NB-knowledge-feedback').first();
    return {
        text: (await node.textContent()).trim(),
        is_error: await node.evaluate((el) => el.classList.contains('NB-error')),
    };
}

async function waitForFreshFeedback(page, text, isError, marker) {
    // The production notice() removes the old .NB-knowledge-feedback and appends
    // a new node. Require the node observed after the click to be a different,
    // live element and the marked previous node to be disconnected.
    await page.waitForFunction(
        ({ text, isError, marker }) => {
            const previous = window[marker] || null;
            const node = document.querySelector('.NB-knowledge-item .NB-knowledge-feedback');
            return Boolean(
                node
                && node !== previous
                && (!previous || !previous.isConnected)
                && node.textContent.trim() === text
                && node.classList.contains('NB-error') === isError
            );
        },
        { text, isError, marker },
        { timeout: 10000 }
    );
    const state = await page.evaluate((marker) => {
        const previous = window[marker] || null;
        const node = document.querySelector('.NB-knowledge-item .NB-knowledge-feedback');
        return {
            text: node ? node.textContent.trim() : '',
            is_error: Boolean(node && node.classList.contains('NB-error')),
            fresh_node: Boolean(node && node !== previous),
            previous_node_removed: Boolean(!previous || !previous.isConnected),
        };
    }, marker);
    return state;
}

async function readServer(page, storyHash) {
    return await page.evaluate(async (hash) => {
        const highlightResponse = await fetch(
            '/reader/knowledge/highlights?story_hash=' + encodeURIComponent(hash),
            { credentials: 'same-origin', cache: 'no-store' }
        );
        const libraryResponse = await fetch(
            '/reader/knowledge/library?hashes=' + encodeURIComponent(hash),
            { credentials: 'same-origin', cache: 'no-store' }
        );
        let highlightBody = null;
        let libraryBody = null;
        try { highlightBody = await highlightResponse.json(); } catch (error) { highlightBody = { parse_error: String(error) }; }
        try { libraryBody = await libraryResponse.json(); } catch (error) { libraryBody = { parse_error: String(error) }; }
        return {
            highlight: { status: highlightResponse.status, body: highlightBody },
            library: { status: libraryResponse.status, body: libraryBody },
        };
    }, storyHash);
}

function summarizeReadback(raw, label) {
    equalCheck(label + ': highlight readback HTTP', raw.highlight.status, 200);
    equalCheck(label + ': highlight readback code', raw.highlight.body && raw.highlight.body.code, 1);
    equalCheck(label + ': library readback HTTP', raw.library.status, 200);
    equalCheck(label + ': library readback code', raw.library.body && raw.library.body.code, 1);
    const highlight = findHighlight(raw.highlight.body, fixture.highlightId);
    ensure(label + ': highlight present in server readback', Boolean(highlight), raw.highlight.body);
    const items = (raw.library.body && raw.library.body.items) || [];
    const item = items.find((candidate) => candidate.story_hash === fixture.storyHash);
    ensure(label + ': saved story present in library readback', Boolean(item), { count: items.length });
    return {
        highlight: highlight,
        item: {
            story_hash: item.story_hash,
            note: item.note,
            tags: item.tags,
            highlight_count: (item.highlights || []).length,
            anchored: item.anchored,
        },
    };
}

function pickMetadata(highlight) {
    return {
        id: highlight.id,
        quote: highlight.quote,
        prefix: highlight.prefix,
        suffix: highlight.suffix,
        start: highlight.start,
        end: highlight.end,
        content_hash: highlight.content_hash,
        language: highlight.language,
        representation: highlight.representation,
    };
}

function assertMetadata(label, highlight, metadata) {
    equalCheck(label + ': quote unchanged', highlight.quote, metadata.quote);
    equalCheck(label + ': prefix unchanged', highlight.prefix, metadata.prefix);
    equalCheck(label + ': suffix unchanged', highlight.suffix, metadata.suffix);
    equalCheck(label + ': start unchanged', highlight.start, metadata.start);
    equalCheck(label + ': end unchanged', highlight.end, metadata.end);
    equalCheck(label + ': content_hash unchanged', highlight.content_hash, metadata.content_hash);
    equalCheck(label + ': language unchanged', highlight.language, metadata.language);
    equalCheck(label + ': representation unchanged', highlight.representation, metadata.representation);
}

function assertStoryFields(label, snapshot) {
    equalCheck(label + ': article note unchanged', snapshot.item.note, fixture.articleNote);
    equalCheck(label + ': tags unchanged', JSON.stringify(snapshot.item.tags), JSON.stringify([fixture.tag]));
    equalCheck(label + ': highlight count stays one', snapshot.item.highlight_count, 1);
    equalCheck(label + ': anchored flag stays true', snapshot.item.anchored, true);
}

async function exportPrivate(page, storyHash) {
    return await page.evaluate(async (hash) => {
        const response = await fetch(
            '/reader/knowledge/export?story_hash=' + encodeURIComponent(hash) + '&include_private=1',
            { credentials: 'same-origin', cache: 'no-store' }
        );
        return {
            status: response.status,
            content_type: response.headers.get('content-type') || '',
            content_disposition: response.headers.get('content-disposition') || '',
            body: await response.text(),
        };
    }, storyHash);
}

async function setCompatibilityHighlightState(page, desired) {
    return await page.evaluate((state) => {
        const item = window.NEWSBLUR.Knowledge.items[0];
        const highlight = item.highlights[0];
        if (state.delete_id) {
            delete highlight.id;
        } else {
            highlight.id = state.id;
        }
        highlight.note = state.note;
        highlight.updated_at = state.updated_at;
        const jq = window.jQuery || window.$;
        const blockHighlight = jq ? jq('.NB-knowledge-highlight').first().data('highlight') : null;
        return {
            delete_id: Boolean(state.delete_id),
            id_defined: Object.prototype.hasOwnProperty.call(highlight, 'id') && highlight.id !== undefined,
            id: highlight.id === undefined ? null : highlight.id,
            note: highlight.note,
            updated_at: highlight.updated_at,
            updated_at_defined: highlight.updated_at !== undefined,
            same_object_as_block: blockHighlight === highlight,
        };
    }, desired);
}

async function runCandidateCompatibility(expectedCurrent) {
    if (VARIANT !== 'candidate') {
        result.compatibility = {
            status: 'not_applicable_baseline',
            reason: 'baseline has no response-version sync; its only accepted non-success is the real second-save conflict',
        };
        return;
    }
    const receipt = expectedCurrent && expectedCurrent.receipt ? expectedCurrent.receipt : {};
    equalCheck('compat prerequisite: verified C receipt HTTP', receipt.status, 200);
    equalCheck('compat prerequisite: verified C receipt business code', receipt.code, 1);
    equalCheck('compat prerequisite: verified C receipt target id', receipt.target_id, fixture.highlightId);
    equalCheck('compat prerequisite: verified C receipt note', receipt.note, fixture.noteC);
    equalCheck('compat prerequisite: verified C receipt version', receipt.updated_at, expectedCurrent.updated_at);
    ensure('compat prerequisite: C version differs from initial and scenario-1',
        expectedCurrent.updated_at !== fixture.initialUpdatedAt && expectedCurrent.updated_at !== receipt.previous_version,
        { initial: fixture.initialUpdatedAt, scenario1: receipt.previous_version, current: expectedCurrent.updated_at });

    const checks = [];
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();
    page.on('pageerror', (error) => result.page_errors.push({ page: 'compatibility', error: String(error) }));
    await loginAndOpen(page, 'compatibility');
    let editor = await openEditor(page);

    // The compatibility page is opened after real C/D scenarios. Its expected
    // state is the verified C success receipt plus the server's current readback,
    // never the fixture's initial A version and never only the page's own memory.
    const currentReadback = summarizeReadback(await readServer(page, fixture.storyHash), 'compatibility_current');
    equalCheck('compat prerequisite: server current target id', currentReadback.highlight.id, expectedCurrent.highlight_id);
    equalCheck('compat prerequisite: server current note C', currentReadback.highlight.note, expectedCurrent.note);
    equalCheck('compat prerequisite: server current version C', currentReadback.highlight.updated_at, expectedCurrent.updated_at);
    assertStoryFields('compatibility_current', currentReadback);
    const pageLoaded = await page.evaluate(() => {
        const item = window.NEWSBLUR.Knowledge.items[0];
        const highlight = item.highlights[0];
        const block = document.querySelector('.NB-knowledge-highlight');
        const textarea = block ? block.querySelector('.NB-knowledge-highlight-note') : null;
        return {
            path: window.location.pathname,
            item_count: document.querySelectorAll('.NB-knowledge-item').length,
            highlight_block_count: document.querySelectorAll('.NB-knowledge-highlight').length,
            id: highlight.id === undefined ? null : highlight.id,
            note: highlight.note,
            updated_at: highlight.updated_at,
            textarea_note: textarea ? textarea.value : null,
            item_note: item.note,
            tags: item.tags,
            highlight_count: (item.highlights || []).length,
        };
    });
    equalCheck('compat prerequisite: page path', pageLoaded.path, '/saved/knowledge');
    equalCheck('compat prerequisite: page has one item', pageLoaded.item_count, 1);
    equalCheck('compat prerequisite: page has one highlight block', pageLoaded.highlight_block_count, 1);
    equalCheck('compat prerequisite: page memory target id', pageLoaded.id, expectedCurrent.highlight_id);
    equalCheck('compat prerequisite: page memory note C', pageLoaded.note, expectedCurrent.note);
    equalCheck('compat prerequisite: page memory version C', pageLoaded.updated_at, expectedCurrent.updated_at);
    equalCheck('compat prerequisite: editor textarea shows C', pageLoaded.textarea_note, expectedCurrent.note);
    equalCheck('compat prerequisite: page article note', pageLoaded.item_note, fixture.articleNote);
    equalCheck('compat prerequisite: page tags', JSON.stringify(pageLoaded.tags), JSON.stringify([fixture.tag]));
    equalCheck('compat prerequisite: page highlight count', pageLoaded.highlight_count, 1);
    ensure('compat prerequisite: verified C receipt, server readback and loaded page agree',
        receipt.status === 200 && receipt.code === 1 && receipt.target_id === fixture.highlightId
        && receipt.note === fixture.noteC && receipt.updated_at === expectedCurrent.updated_at
        && currentReadback.highlight.id === fixture.highlightId
        && currentReadback.highlight.note === fixture.noteC
        && currentReadback.highlight.updated_at === expectedCurrent.updated_at
        && pageLoaded.id === fixture.highlightId && pageLoaded.note === fixture.noteC
        && pageLoaded.updated_at === expectedCurrent.updated_at && pageLoaded.textarea_note === fixture.noteC,
        { receipt, server_current: currentReadback.highlight, page_loaded: pageLoaded });

    let syntheticResponse = null;
    const postPath = '/reader/knowledge/highlights';
    await page.route('**/reader/knowledge/highlights', async (route) => {
        const request = route.request();
        if (request.method() === 'POST') {
            await route.fulfill({
                status: 200,
                contentType: 'application/json',
                body: JSON.stringify(syntheticResponse),
            });
        } else {
            await route.continue();
        }
    });

    async function syntheticSave(name, payload, note, oldState) {
        syntheticResponse = payload;
        const applied = await setCompatibilityHighlightState(page, oldState);
        ensure('compat ' + name + ': prior memory state applied to the real block object',
            applied.same_object_as_block === true
            && applied.id_defined === !oldState.delete_id
            && applied.note === oldState.note
            && applied.updated_at === oldState.updated_at
            && applied.updated_at_defined === true,
            applied);
        await page.evaluate(() => {
            window.__khCompatPreviousFeedback = document.querySelector('.NB-knowledge-item .NB-knowledge-feedback') || null;
        });
        await editor.block.locator('.NB-knowledge-highlight-note').fill(note);
        const requestPromise = page.waitForRequest(
            (request) => request.method() === 'POST' && new URL(request.url()).pathname.endsWith(postPath),
            { timeout: 10000 }
        );
        const responsePromise = page.waitForResponse(
            (response) => response.request().method() === 'POST' && new URL(response.url()).pathname.endsWith(postPath),
            { timeout: 10000 }
        );
        await editor.block.locator('.NB-knowledge-highlight-note-save').click();
        const [request, response] = await Promise.all([requestPromise, responsePromise]);
        const feedback = await waitForFreshFeedback(page, 'Highlight note saved.', false, '__khCompatPreviousFeedback');
        const requestBody = JSON.parse(request.postData() || '{}');
        const memory = await page.evaluate(() => {
            const item = window.NEWSBLUR.Knowledge.items[0];
            const highlight = item.highlights[0];
            const jq = window.jQuery || window.$;
            const blockHighlight = jq ? jq('.NB-knowledge-highlight').first().data('highlight') : null;
            return {
                id_defined: Object.prototype.hasOwnProperty.call(highlight, 'id') && highlight.id !== undefined,
                id: highlight.id === undefined ? null : highlight.id,
                id_type: typeof highlight.id,
                note: highlight.note,
                updated_at: highlight.updated_at,
                updated_at_defined: highlight.updated_at !== undefined,
                same_object_as_block: blockHighlight === highlight,
                summary: (document.querySelector('.NB-knowledge-item .NB-knowledge-summary') || {}).innerText || '',
            };
        });
        return {
            name,
            old_state: applied,
            request: requestBody,
            fulfilled_response: syntheticResponse,
            response_status: response.status(),
            feedback,
            memory,
        };
    }

    // Each case establishes its own valid prior memory state on the same real
    // highlight block; no case relies on a previous synthetic response's residue.
    const duplicate = await syntheticSave('duplicate_first_valid_second_incomplete', {
        code: 1,
        highlights: [
            { id: fixture.highlightId, quote: 'synthetic', note: 'KH_SYNTHETIC_FIRST', updated_at: '2031-01-01T00:00:00' },
            { id: fixture.highlightId, quote: 'synthetic duplicate' },
        ],
    }, 'KH_SYNTHETIC_LOCAL_1', {
        delete_id: false, id: fixture.highlightId, note: 'KH_SYNTHETIC_OLD_1', updated_at: '2030-01-01T00:00:00',
    });
    equalCheck('compat duplicate: request targeted same highlight id', duplicate.request.id, fixture.highlightId);
    equalCheck('compat duplicate: request carried case prior version', duplicate.request.expected_updated_at, '2030-01-01T00:00:00');
    equalCheck('compat duplicate: synced first valid server version', duplicate.memory.updated_at, '2031-01-01T00:00:00');
    equalCheck('compat duplicate: synced first valid server note', duplicate.memory.note, 'KH_SYNTHETIC_FIRST');
    equalCheck('compat duplicate: memory keeps defined version', duplicate.memory.updated_at_defined, true);
    ensure('compat duplicate: response handler kept the real block object', duplicate.memory.same_object_as_block === true, duplicate.memory);
    checks.push({ name: 'duplicate_id_first_match', ok: true, result: duplicate });

    // Target exists but its updated_at is missing/blank: keep this case's prior valid version.
    const missingVersion = await syntheticSave('target_without_usable_version', {
        code: 1,
        highlights: [{ id: fixture.highlightId, quote: 'synthetic', note: 'KH_SYNTHETIC_NO_VERSION' }],
    }, 'KH_SYNTHETIC_LOCAL_2', {
        delete_id: false, id: fixture.highlightId, note: 'KH_SYNTHETIC_OLD_2', updated_at: '2031-01-01T00:00:00',
    });
    equalCheck('compat missing version: request targeted same highlight id', missingVersion.request.id, fixture.highlightId);
    equalCheck('compat missing version: request carried case prior version', missingVersion.request.expected_updated_at, '2031-01-01T00:00:00');
    equalCheck('compat missing version: prior valid version kept', missingVersion.memory.updated_at, '2031-01-01T00:00:00');
    equalCheck('compat missing version: note still synced from verified target row', missingVersion.memory.note, 'KH_SYNTHETIC_NO_VERSION');
    checks.push({ name: 'target_without_version_preserves_prior', ok: true, result: missingVersion });

    // Target absent from response: keep this case's prior valid version and local note.
    const missingTarget = await syntheticSave('target_absent', {
        code: 1,
        highlights: [{ id: 'other-highlight-id', quote: 'other', note: 'KH_SYNTHETIC_OTHER', updated_at: '2032-01-01T00:00:00' }],
    }, 'KH_SYNTHETIC_LOCAL_3', {
        delete_id: false, id: fixture.highlightId, note: 'KH_SYNTHETIC_OLD_3', updated_at: '2031-01-01T00:00:00',
    });
    equalCheck('compat missing target: request targeted same highlight id', missingTarget.request.id, fixture.highlightId);
    equalCheck('compat missing target: request carried case prior version', missingTarget.request.expected_updated_at, '2031-01-01T00:00:00');
    equalCheck('compat missing target: prior valid version kept', missingTarget.memory.updated_at, '2031-01-01T00:00:00');
    equalCheck('compat missing target: local note kept', missingTarget.memory.note, 'KH_SYNTHETIC_LOCAL_3');
    checks.push({ name: 'target_absent_preserves_prior', ok: true, result: missingTarget });

    // A later normal single-target response still syncs this case's prior valid version.
    const validSingle = await syntheticSave('valid_single_target', {
        code: 1,
        highlights: [{ id: fixture.highlightId, quote: 'synthetic', note: 'KH_SYNTHETIC_GOOD', updated_at: '2034-01-01T00:00:00' }],
    }, 'KH_SYNTHETIC_LOCAL_4', {
        delete_id: false, id: fixture.highlightId, note: 'KH_SYNTHETIC_OLD_4', updated_at: '2031-01-01T00:00:00',
    });
    equalCheck('compat valid single: request targeted same highlight id', validSingle.request.id, fixture.highlightId);
    equalCheck('compat valid single: request carried case prior version', validSingle.request.expected_updated_at, '2031-01-01T00:00:00');
    equalCheck('compat valid single: synced new server version', validSingle.memory.updated_at, '2034-01-01T00:00:00');
    equalCheck('compat valid single: synced server note', validSingle.memory.note, 'KH_SYNTHETIC_GOOD');
    checks.push({ name: 'valid_single_target_syncs', ok: true, result: validSingle });

    // Current old row has no explicit ID: do not guess a target even if a response row lacks id.
    const missingCurrentId = await syntheticSave('current_row_without_id', {
        code: 1,
        highlights: [{ quote: 'synthetic idless', note: 'KH_SYNTHETIC_IDLESS', updated_at: '2033-01-01T00:00:00' }],
    }, 'KH_SYNTHETIC_LOCAL_5', {
        delete_id: true, note: 'KH_SYNTHETIC_OLD_5', updated_at: '2001-01-01T00:00:00',
    });
    ensure('compat missing current ID: request omitted id', !Object.prototype.hasOwnProperty.call(missingCurrentId.request, 'id'), missingCurrentId.request);
    equalCheck('compat missing current ID: request kept case prior version', missingCurrentId.request.expected_updated_at, '2001-01-01T00:00:00');
    equalCheck('compat missing current ID: prior valid version kept', missingCurrentId.memory.updated_at, '2001-01-01T00:00:00');
    equalCheck('compat missing current ID: local note kept', missingCurrentId.memory.note, 'KH_SYNTHETIC_LOCAL_5');
    equalCheck('compat missing current ID: memory still has no id', missingCurrentId.memory.id_defined, false);
    checks.push({ name: 'current_missing_id_preserves_prior', ok: true, result: missingCurrentId });

    const afterSynthetic = summarizeReadback(await readServer(page, fixture.storyHash), 'compatibility_after_synthetic');
    equalCheck('compat synthetic receipts did not change server target id', afterSynthetic.highlight.id, expectedCurrent.highlight_id);
    equalCheck('compat synthetic receipts did not change server note C', afterSynthetic.highlight.note, expectedCurrent.note);
    equalCheck('compat synthetic receipts did not change server version C', afterSynthetic.highlight.updated_at, expectedCurrent.updated_at);
    assertStoryFields('compatibility_after_synthetic', afterSynthetic);
    ensure('compat synthetic receipts did not alter server state',
        afterSynthetic.highlight.id === fixture.highlightId && afterSynthetic.highlight.note === fixture.noteC
        && afterSynthetic.highlight.updated_at === expectedCurrent.updated_at,
        { expected: { id: fixture.highlightId, note: fixture.noteC, updated_at: expectedCurrent.updated_at },
          actual: { id: afterSynthetic.highlight.id, note: afterSynthetic.highlight.note, updated_at: afterSynthetic.highlight.updated_at } });

    await context.close();
    result.compatibility = {
        status: 'passed',
        detail: 'candidate-only synthetic response-handling checks on the real /saved/knowledge page; all POSTs were route-fulfilled and did not alter server state',
        prerequisite: {
            verified_c_receipt: receipt,
            server_current: {
                id: currentReadback.highlight.id,
                note: currentReadback.highlight.note,
                updated_at: currentReadback.highlight.updated_at,
            },
            page_loaded: pageLoaded,
        },
        server_after_synthetic: {
            id: afterSynthetic.highlight.id,
            note: afterSynthetic.highlight.note,
            updated_at: afterSynthetic.highlight.updated_at,
        },
        checks,
    };
}

async function run() {
    browser = await chromium.launch({
        executablePath: CHROME_PATH,
        args: ['--no-sandbox', '--disable-dev-shm-usage'],
    });
    const context1 = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page1 = await context1.newPage();
    page1.on('pageerror', (error) => result.page_errors.push({ page: 'page1', error: String(error) }));

    await loginAndOpen(page1, 'page1');
    let editor1 = await openEditor(page1);
    const initial = summarizeReadback(await readServer(page1, fixture.storyHash), 'initial');
    equalCheck('initial highlight server note', initial.highlight.note, fixture.initialNote);
    equalCheck('initial highlight server version', initial.highlight.updated_at, fixture.initialUpdatedAt);
    assertStoryFields('initial', initial);
    const metadata = pickMetadata(initial.highlight);
    result.scenario1.initial = { highlight: metadata, note: initial.highlight.note, updated_at: initial.highlight.updated_at, item: initial.item };

    // First save A from the same open editor.
    const first = await captureSave(page1, editor1, fixture.noteA);
    equalCheck('first request method', first.request.method, 'POST');
    equalCheck('first request action', first.request.body.action, 'update');
    equalCheck('first request highlight id', first.request.body.id, fixture.highlightId);
    equalCheck('first request story hash', first.request.body.story_hash, fixture.storyHash);
    equalCheck('first request note A', first.request.body.note, fixture.noteA);
    equalCheck('first request expected initial server version', first.request.body.expected_updated_at, fixture.initialUpdatedAt);
    equalCheck('first response HTTP', first.response.status, 200);
    equalCheck('first response code', first.response.body && first.response.body.code, 1);
    const firstHighlight = findHighlight(first.response.body, fixture.highlightId);
    ensure('first response contains updated highlight', Boolean(firstHighlight), first.response.body);
    equalCheck('first response note A', firstHighlight.note, fixture.noteA);
    ensure('first response server version changed', firstHighlight.updated_at !== fixture.initialUpdatedAt,
        { initial: fixture.initialUpdatedAt, first: firstHighlight.updated_at });
    const firstFeedback = await waitForFeedback(page1, SUCCESS_MESSAGE, false);
    const afterFirst = summarizeReadback(await readServer(page1, fixture.storyHash), 'after_first');
    equalCheck('after first server note A', afterFirst.highlight.note, fixture.noteA);
    equalCheck('after first server version matches response', afterFirst.highlight.updated_at, firstHighlight.updated_at);
    assertMetadata('after_first', afterFirst.highlight, metadata);
    assertStoryFields('after_first', afterFirst);
    result.scenario1.first_save = {
        request: first.request,
        response: first.response,
        feedback: firstFeedback,
        readback: { note: afterFirst.highlight.note, updated_at: afterFirst.highlight.updated_at, item: afterFirst.item },
    };
    const versionAfterFirst = afterFirst.highlight.updated_at;

    // Wait enough for the server's second-resolution timestamp to advance, then save B.
    await page1.waitForTimeout(1500);
    editor1 = await openEditor(page1);
    const previousFeedbackMarked = await page1.evaluate(() => {
        window.__khSecondSavePreviousFeedback = document.querySelector('.NB-knowledge-item .NB-knowledge-feedback') || null;
        return Boolean(window.__khSecondSavePreviousFeedback);
    });
    ensure('second save: first feedback node is present before click', previousFeedbackMarked);
    const second = await captureSave(page1, editor1, fixture.noteB);
    equalCheck('second request method', second.request.method, 'POST');
    equalCheck('second request action', second.request.body.action, 'update');
    equalCheck('second request note B', second.request.body.note, fixture.noteB);
    const secondFeedbackExpected = VARIANT === 'candidate' ? SUCCESS_MESSAGE : CONFLICT_MESSAGE;
    const secondFeedback = await waitForFreshFeedback(
        page1, secondFeedbackExpected, VARIANT === 'baseline', '__khSecondSavePreviousFeedback'
    );
    ensure('second save: feedback is a fresh node from the second response',
        secondFeedback.fresh_node && secondFeedback.previous_node_removed, secondFeedback);
    const afterSecond = summarizeReadback(await readServer(page1, fixture.storyHash), 'after_second');
    assertMetadata('after_second', afterSecond.highlight, metadata);
    assertStoryFields('after_second', afterSecond);

    let persistedAfterScenario1;
    if (VARIANT === 'candidate') {
        equalCheck('candidate second request uses first returned version', second.request.body.expected_updated_at, versionAfterFirst);
        equalCheck('candidate second response HTTP', second.response.status, 200);
        equalCheck('candidate second response code', second.response.body && second.response.body.code, 1);
        ensure('candidate second response has no conflict', second.response.body && second.response.body.conflict !== true, second.response.body);
        const secondHighlight = findHighlight(second.response.body, fixture.highlightId);
        ensure('candidate second response contains updated highlight', Boolean(secondHighlight), second.response.body);
        equalCheck('candidate second response note B', secondHighlight.note, fixture.noteB);
        ensure('candidate second response has a new server version', secondHighlight.updated_at !== versionAfterFirst,
            { first: versionAfterFirst, second: secondHighlight.updated_at });
        equalCheck('candidate after second server note B', afterSecond.highlight.note, fixture.noteB);
        equalCheck('candidate after second server version matches response', afterSecond.highlight.updated_at, secondHighlight.updated_at);
        persistedAfterScenario1 = fixture.noteB;
        result.scenario1.second_save = {
            outcome: 'candidate_success',
            request: second.request,
            response: second.response,
            feedback: secondFeedback,
            readback: { note: afterSecond.highlight.note, updated_at: afterSecond.highlight.updated_at },
            version_relations: {
                initial: fixture.initialUpdatedAt,
                first: versionAfterFirst,
                second: afterSecond.highlight.updated_at,
            },
        };
    } else {
        equalCheck('baseline second request still carries stale initial version', second.request.body.expected_updated_at, fixture.initialUpdatedAt);
        ensure('baseline second request does not carry first returned version', second.request.body.expected_updated_at !== versionAfterFirst,
            { sent: second.request.body.expected_updated_at, firstReturned: versionAfterFirst });
        equalCheck('baseline second response HTTP', second.response.status, 200);
        equalCheck('baseline second response code', second.response.body && second.response.body.code, -1);
        equalCheck('baseline second response conflict flag', second.response.body && second.response.body.conflict, true);
        equalCheck('baseline second response exact conflict message', second.response.body && second.response.body.message, CONFLICT_MESSAGE);
        equalCheck('baseline after conflict server note remains first-save A', afterSecond.highlight.note, fixture.noteA);
        equalCheck('baseline after conflict server version remains first-save version', afterSecond.highlight.updated_at, versionAfterFirst);
        persistedAfterScenario1 = fixture.noteA;
        result.scenario1.second_save = {
            outcome: 'baseline_conflict',
            request: second.request,
            response: second.response,
            feedback: secondFeedback,
            readback: { note: afterSecond.highlight.note, updated_at: afterSecond.highlight.updated_at },
            version_relations: {
                initial: fixture.initialUpdatedAt,
                first: versionAfterFirst,
                secondRequestSent: second.request.body.expected_updated_at,
                currentOnServer: afterSecond.highlight.updated_at,
            },
        };
    }

    // Reload the same page and verify the persisted content and fresh version.
    await page1.reload({ waitUntil: 'domcontentloaded', timeout: 60000 });
    await page1.waitForSelector('.NB-knowledge-item', { state: 'visible', timeout: 30000 });
    editor1 = await openEditor(page1);
    const reloadValue = await editor1.block.locator('.NB-knowledge-highlight-note').inputValue();
    equalCheck('reload shows persisted scenario-1 note', reloadValue, persistedAfterScenario1);
    equalCheck('scenario-1 post-reload server note', afterSecond.highlight.note, persistedAfterScenario1);
    const page1Version = await page1.evaluate(() => {
        const items = window.NEWSBLUR && window.NEWSBLUR.Knowledge && window.NEWSBLUR.Knowledge.items;
        return items && items[0] && items[0].highlights && items[0].highlights[0]
            ? items[0].highlights[0].updated_at
            : null;
    });
    equalCheck('reloaded page memory has current server version', page1Version, afterSecond.highlight.updated_at);
    result.scenario1.after_reload = {
        note: reloadValue,
        expected_note: persistedAfterScenario1,
        page_memory_updated_at: page1Version,
        server_updated_at: afterSecond.highlight.updated_at,
    };

    // Independent browser context updates the same highlight normally.
    const context2 = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page2 = await context2.newPage();
    page2.on('pageerror', (error) => result.page_errors.push({ page: 'page2', error: String(error) }));
    await loginAndOpen(page2, 'page2');
    let editor2 = await openEditor(page2);
    const page2Initial = summarizeReadback(await readServer(page2, fixture.storyHash), 'page2_initial');
    equalCheck('page2 sees scenario-1 server note', page2Initial.highlight.note, persistedAfterScenario1);
    equalCheck('page2 sees scenario-1 server version', page2Initial.highlight.updated_at, afterSecond.highlight.updated_at);
    await page2.waitForTimeout(1500);
    const otherSave = await captureSave(page2, editor2, fixture.noteC);
    equalCheck('other page request expected scenario-1 version', otherSave.request.body.expected_updated_at, afterSecond.highlight.updated_at);
    equalCheck('other page response HTTP', otherSave.response.status, 200);
    equalCheck('other page response code', otherSave.response.body && otherSave.response.body.code, 1);
    const otherHighlight = findHighlight(otherSave.response.body, fixture.highlightId);
    ensure('other page response contains highlight', Boolean(otherHighlight), otherSave.response.body);
    equalCheck('other page response note C', otherHighlight.note, fixture.noteC);
    ensure('other page creates a new server version', otherHighlight.updated_at !== afterSecond.highlight.updated_at,
        { before: afterSecond.highlight.updated_at, after: otherHighlight.updated_at });
    const otherFeedback = await waitForFeedback(page2, SUCCESS_MESSAGE, false);
    const afterOther = summarizeReadback(await readServer(page2, fixture.storyHash), 'after_other_page');
    equalCheck('server after other page note C', afterOther.highlight.note, fixture.noteC);
    equalCheck('server after other page version matches response', afterOther.highlight.updated_at, otherHighlight.updated_at);
    assertMetadata('after_other_page', afterOther.highlight, metadata);
    assertStoryFields('after_other_page', afterOther);
    result.scenario2.other_page_save = {
        request: otherSave.request,
        response: otherSave.response,
        feedback: otherFeedback,
        readback: { note: afterOther.highlight.note, updated_at: afterOther.highlight.updated_at },
    };

    // Old page still holds the pre-page2 version; its save must conflict and not overwrite C.
    editor1 = await openEditor(page1);
    const staleSave = await captureSave(page1, editor1, fixture.noteD);
    equalCheck('old page request carries its stale loaded version', staleSave.request.body.expected_updated_at, afterSecond.highlight.updated_at);
    ensure('old page request does not carry the other page version', staleSave.request.body.expected_updated_at !== afterOther.highlight.updated_at,
        { sent: staleSave.request.body.expected_updated_at, current: afterOther.highlight.updated_at });
    equalCheck('old page conflict response HTTP', staleSave.response.status, 200);
    equalCheck('old page conflict response code', staleSave.response.body && staleSave.response.body.code, -1);
    equalCheck('old page conflict flag', staleSave.response.body && staleSave.response.body.conflict, true);
    equalCheck('old page exact conflict message', staleSave.response.body && staleSave.response.body.message, CONFLICT_MESSAGE);
    const staleFeedback = await waitForFeedback(page1, CONFLICT_MESSAGE, true);
    const afterStale = summarizeReadback(await readServer(page1, fixture.storyHash), 'after_old_page_conflict');
    equalCheck('stale old-page save does not overwrite C', afterStale.highlight.note, fixture.noteC);
    equalCheck('stale old-page save does not change server version', afterStale.highlight.updated_at, afterOther.highlight.updated_at);
    assertMetadata('after_old_page_conflict', afterStale.highlight, metadata);
    assertStoryFields('after_old_page_conflict', afterStale);
    result.scenario2.stale_page_save = {
        request: staleSave.request,
        response: staleSave.response,
        feedback: staleFeedback,
        readback: { note: afterStale.highlight.note, updated_at: afterStale.highlight.updated_at },
    };

    // Private export reflects C and article note, not rejected D.
    const exported = await exportPrivate(page1, fixture.storyHash);
    equalCheck('private export HTTP', exported.status, 200);
    ensure('private export is an attachment', /attachment/i.test(exported.content_disposition), { content_disposition: exported.content_disposition });
    ensure('private export contains current highlight note C', exported.body.includes(fixture.noteC), { chars: exported.body.length });
    ensure('private export contains article note', exported.body.includes(fixture.articleNote), { chars: exported.body.length });
    ensure('private export excludes rejected old-page note D', !exported.body.includes(fixture.noteD), { chars: exported.body.length });
    result.scenario2.export = {
        status: exported.status,
        content_type: exported.content_type,
        content_disposition: exported.content_disposition,
        contains_note_c: exported.body.includes(fixture.noteC),
        contains_article_note: exported.body.includes(fixture.articleNote),
        contains_note_d: exported.body.includes(fixture.noteD),
        body_length: exported.body.length,
    };

    // A final reload proves the old page sees C, not D, after the rejected save.
    await page1.reload({ waitUntil: 'domcontentloaded', timeout: 60000 });
    await page1.waitForSelector('.NB-knowledge-item', { state: 'visible', timeout: 30000 });
    editor1 = await openEditor(page1);
    const finalReloadValue = await editor1.block.locator('.NB-knowledge-highlight-note').inputValue();
    equalCheck('reload after rejected save shows C', finalReloadValue, fixture.noteC);
    const finalMemoryNote = await page1.evaluate(() => window.NEWSBLUR.Knowledge.items[0].highlights[0].note);
    equalCheck('reload after rejected save loads C into page memory', finalMemoryNote, fixture.noteC);
    const finalSummary = await editor1.item.locator('.NB-knowledge-summary').first().innerText();
    ensure('summary after rejected save keeps article note and never shows rejected D',
        finalSummary.includes(fixture.articleNote) && !finalSummary.includes(fixture.noteD), { summary: finalSummary });
    result.scenario2.final_reload = { note: finalReloadValue, expected_note: fixture.noteC, page_memory_note: finalMemoryNote, summary: finalSummary };

    await context2.close();
    if (VARIANT === 'candidate') {
        const verifiedCurrentC = {
            highlight_id: otherHighlight.id,
            note: afterStale.highlight.note,
            updated_at: afterStale.highlight.updated_at,
            receipt: {
                status: otherSave.response.status,
                code: otherSave.response.body && otherSave.response.body.code,
                request_expected_updated_at: otherSave.request.body.expected_updated_at,
                target_id: otherHighlight.id,
                note: otherHighlight.note,
                updated_at: otherHighlight.updated_at,
                previous_version: afterSecond.highlight.updated_at,
            },
        };
        ensure('compatibility prerequisite: verified C success receipt and server readback agree',
            verifiedCurrentC.highlight_id === fixture.highlightId
            && verifiedCurrentC.note === fixture.noteC
            && verifiedCurrentC.updated_at === afterOther.highlight.updated_at
            && verifiedCurrentC.receipt.status === 200 && verifiedCurrentC.receipt.code === 1
            && verifiedCurrentC.receipt.target_id === fixture.highlightId
            && verifiedCurrentC.receipt.note === fixture.noteC
            && verifiedCurrentC.receipt.updated_at === verifiedCurrentC.updated_at
            && verifiedCurrentC.receipt.request_expected_updated_at === afterSecond.highlight.updated_at
            && verifiedCurrentC.updated_at !== afterSecond.highlight.updated_at
            && verifiedCurrentC.updated_at !== fixture.initialUpdatedAt,
            verifiedCurrentC);
        await runCandidateCompatibility(verifiedCurrentC);
    } else {
        await runCandidateCompatibility();
    }
    ensure('no uncaught page errors', result.page_errors.length === 0, result.page_errors);
}

try {
    await run();
    result.status = 'passed';
} catch (error) {
    fatal = error;
    result.status = 'failed';
    result.failure = { message: String(error && error.message ? error.message : error), stack: String(error && error.stack ? error.stack : '') };
} finally {
    if (browser) await browser.close().catch(() => {});
    result.finished_at = new Date().toISOString();
    fs.mkdirSync(EVIDENCE_DIR, { recursive: true });
    fs.writeFileSync(path.join(EVIDENCE_DIR, 'result.json'), JSON.stringify(result, null, 2) + '\n');
    const checkFailures = result.checks.filter((check) => !check.ok);
    if (fatal) {
        console.error('KH_BROWSER_FAILED ' + (fatal.message || String(fatal)));
        process.exitCode = 1;
    } else {
        assert.equal(checkFailures.length, 0);
        console.log('KH_BROWSER_PASSED variant=' + VARIANT + ' checks=' + result.checks.length
            + ' second_save_outcome=' + result.scenario1.second_save.outcome);
    }
}
