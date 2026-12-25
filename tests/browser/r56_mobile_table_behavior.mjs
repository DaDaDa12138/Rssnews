// R56 P0-B: at phone widths the grid reader stacks a table so every value
// keeps its real column label. Production HelloGithub tables put a caption-like
// row ("Star history" + two empty cells) ahead of the real header row and use
// no <thead>. This behavior test loads that exact shape and checks the live DOM,
// the computed ::before labels, the ARIA roles/accessible names and the layout.
//
// Run against the local rssnews_test stack:
//   set -a && . /tmp/r39-seed-local.env && set +a
//   NODE_PATH=/opt/dsh-projects/rssnews/.tools/node_modules \
//     CHROME_PATH=/usr/bin/chromium node tests/browser/r56_mobile_table_behavior.mjs
//
// Screenshots default to a temporary directory so the repo evidence tree is
// never touched; override with R56_SCREENSHOT_DIR.
import { createRequire } from 'node:module';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const BASE_URL = (process.env.R56_BASE_URL || process.env.R54_BASE_URL || 'http://127.0.0.1:8091').replace(/\/$/, '');
const USERNAME = process.env.R56_USERNAME || process.env.R39_USERNAME || 'r37local';
const PASSWORD = process.env.R56_PASSWORD || process.env.R39_PASSWORD || 'R37localpass!';
const FEED_ID = Number(process.env.R56_FEED_ID || process.env.R39_FEED_ID || 1);
const CHROME = process.env.CHROME_PATH || '/usr/bin/chromium';
const SHOT_DIR = process.env.R56_SCREENSHOT_DIR || path.join(os.tmpdir(), 'r56-mobile-table-shots');
fs.mkdirSync(SHOT_DIR, { recursive: true });

let checks = 0;
function ok(name, fn) {
    fn();
    checks += 1;
    console.log('ok - ' + name);
}

const LABELS = ['Date', 'Star', 'Daily change'];
// Production HelloGithub star-history table (story 22:9a279f), 7 data rows.
const HELLO_GITHUB_ROWS = [
    ['周二', '8,598', '—'],
    ['周三', '8,657', '+59'],
    ['周四', '8,705', '+48'],
    ['周五', '8,728', '+23'],
    ['周六', '8,749', '+21'],
    ['周日', '8,769', '+20'],
    ['周一', '8,808', '+39']
];

function helloGithubFixture() {
    return '<table>' +
        '<tr><th>Star history</th><td></td><td></td></tr>' +
        '<tr><th>Date</th><th>Star</th><th>Daily change</th></tr>' +
        HELLO_GITHUB_ROWS.map((row) => '<tr><td>' + row[0] + '</td><td>' + row[1] + '</td><td>' + row[2] + '</td></tr>').join('') +
        '</table>';
}

function theadFixture() {
    const rows = [];
    for (let i = 1; i <= 4; i++) {
        rows.push('<tr><th scope="row">2024-01-0' + i + '</th><td>1,23' + i + '</td><td>+1' + i + '</td></tr>');
    }
    return '<table><caption>Star history</caption>' +
        '<thead><tr><th scope="col">Date</th><th scope="col">Star</th><th scope="col">Daily change</th></tr></thead>' +
        '<tbody>' + rows.join('') + '</tbody></table>';
}

function headerlessFixture() {
    const rows = [];
    for (let r = 1; r <= 3; r++) {
        rows.push('<tr><td>row ' + r + ' col 1</td><td>row ' + r + ' col 2</td><td>row ' + r + ' col 3</td></tr>');
    }
    return '<table><caption>Headerless telemetry</caption><tbody>' + rows.join('') + '</tbody></table>';
}

function wideFixture() {
    const cols = ['Row', 'C1', 'C2', 'C3', 'C4', 'C5', 'C6', 'C7', 'C8'];
    const rows = [];
    for (let r = 1; r <= 20; r++) {
        rows.push('<tr>' + cols.map((c, i) => {
            const tag = i === 0 ? 'th' : 'td';
            const scope = i === 0 ? ' scope="row"' : '';
            return '<' + tag + scope + '>R' + r + ' ' + c + '</' + tag + '>';
        }).join('') + '</tr>');
    }
    return '<table><caption>Wide telemetry</caption><thead><tr>' +
        cols.map((c) => '<th scope="col">' + c + '</th>').join('') +
        '</tr></thead><tbody>' + rows.join('') + '</tbody></table>';
}

async function login(page) {
    await page.goto(BASE_URL + '/', { waitUntil: 'domcontentloaded', timeout: 60000 });
    if (await page.locator('input[name="login-username"]').count()) {
        await page.fill('input[name="login-username"]', USERNAME);
        await page.fill('input[name="login-password"]', PASSWORD);
        await page.locator('input[name="login-password"]').press('Enter');
    }
    await page.waitForFunction(() => window.NEWSBLUR && NEWSBLUR.reader && NEWSBLUR.assets, null, { timeout: 60000 });
}

async function injectReaderSource(page) {
    await page.addStyleTag({ path: path.join(ROOT, 'media/css/reader/grid.css') });
    await page.addScriptTag({ path: path.join(ROOT, 'media/js/newsblur/views/story_detail_view.js') });
    await page.addScriptTag({ path: path.join(ROOT, 'media/js/newsblur/views/grid_reader_view.js') });
    await page.evaluate(() => {
        const old = NEWSBLUR.app.grid_reader;
        if (old) {
            try { old.close(); } catch (e) {}
            try { old.remove(); } catch (e) {}
            if (old.$el) old.$el.remove();
        }
        const view = new NEWSBLUR.Views.GridReaderView();
        NEWSBLUR.app.grid_reader = view;
        document.body.appendChild(view.el);
    });
    await page.waitForFunction(() => NEWSBLUR.app.grid_reader && typeof NEWSBLUR.app.grid_reader.state === 'function', null, { timeout: 10000 });
}

async function openFeed(page) {
    await page.evaluate((id) => {
        NEWSBLUR.reader.open_feed(id, { force: true });
    }, FEED_ID);
    await page.waitForFunction((id) => NEWSBLUR.reader.active_feed === id && NEWSBLUR.assets.stories.length >= 2, FEED_ID, { timeout: 30000 });
    await page.evaluate(() => NEWSBLUR.reader.switch_story_layout('grid', true));
    await page.waitForFunction(() => {
        const cards = Array.from(document.querySelectorAll('.NB-grid-card'));
        return cards.length >= 2 && cards.some((el) => el.getClientRects().length > 0);
    }, null, { timeout: 30000 });
    await page.evaluate(() => NEWSBLUR.reader.set_focus_mode(false, { save: false, restore: false }));
    await page.waitForFunction(() => !document.body.classList.contains('NB-focus-mode'));
}

function readTable(page) {
    return page.evaluate(() => {
        const table = document.querySelector('.NB-grid-reader-story table');
        const content = document.querySelector('.NB-grid-reader-story .NB-feed-story-content');
        if (!table) return null;
        const rect = (el) => el ? el.getBoundingClientRect().toJSON() : null;
        const cellInfo = (cell) => ({
            tag: cell.tagName,
            className: cell.className,
            text: (cell.innerText || '').trim(),
            label: cell.getAttribute('data-label'),
            before: getComputedStyle(cell, '::before').content,
            role: cell.getAttribute('role'),
            scope: cell.getAttribute('scope'),
            id: cell.id || '',
            headers: cell.getAttribute('headers') || '',
            ariaColspan: cell.getAttribute('aria-colspan'),
            display: getComputedStyle(cell).display,
            color: getComputedStyle(cell).color,
            fontWeight: getComputedStyle(cell).fontWeight,
            rect: rect(cell)
        });
        const rowInfo = (tr) => {
            const cs = getComputedStyle(tr);
            return {
                className: tr.className,
                role: tr.getAttribute('role'),
                rect: rect(tr),
                borderTopWidth: cs.borderTopWidth,
                borderTopStyle: cs.borderTopStyle,
                marginBottom: cs.marginBottom,
                paddingTop: cs.paddingTop,
                backgroundColor: cs.backgroundColor,
                cells: Array.from(tr.children).map(cellInfo)
            };
        };
        const wrapper = table.closest('.NB-grid-table-scroll-wrap');
        return {
            viewport: { innerWidth: window.innerWidth, innerHeight: window.innerHeight },
            doc: { scrollWidth: document.documentElement.scrollWidth, clientWidth: document.documentElement.clientWidth },
            dark: document.body.classList.contains('NB-dark'),
            content: content ? {
                rect: rect(content),
                scrollWidth: content.scrollWidth,
                clientWidth: content.clientWidth
            } : null,
            table: {
                className: table.className,
                role: table.getAttribute('role'),
                caption: table.caption ? (table.caption.innerText || '').trim() : '',
                rect: rect(table),
                scrollWidth: table.scrollWidth,
                clientWidth: table.clientWidth,
                rows: Array.from(table.querySelectorAll('tbody > tr')).map(rowInfo),
                thead: Array.from(table.querySelectorAll('thead > tr')).map(rowInfo),
                nbAttrs: table.querySelectorAll('[data-nb-grid-aria], [data-nb-grid-scope], [data-nb-grid-headers], [data-nb-grid-colspan], [data-nb-grid-id]').length,
                selfAria: table.getAttribute('data-nb-grid-aria'),
                wrapper: wrapper ? {
                    className: wrapper.className,
                    role: wrapper.getAttribute('role'),
                    tabindex: wrapper.getAttribute('tabindex'),
                    ariaLabel: wrapper.getAttribute('aria-label'),
                    rect: rect(wrapper),
                    scrollLeft: wrapper.scrollLeft,
                    scrollTop: wrapper.scrollTop,
                    scrollWidth: wrapper.scrollWidth,
                    clientWidth: wrapper.clientWidth
                } : null
            }
        };
    });
}

function assertNoPageOverflow(state, label) {
    assert.ok(state.doc.scrollWidth <= state.viewport.innerWidth + 1,
        label + ': document horizontal overflow ' + state.doc.scrollWidth + ' > ' + state.viewport.innerWidth);
    if (state.content) {
        assert.ok(state.content.scrollWidth <= state.content.clientWidth + 1,
            label + ': content horizontal overflow ' + state.content.scrollWidth + ' > ' + state.content.clientWidth);
    }
}

function assertHelloGithubLayout(state, label) {
    const t = state.table;
    assert.ok(t.className.split(/\s+/).includes('NB-grid-table-stacked'), label + ': table must be stacked: ' + t.className);
    assert.equal(t.role, 'table', label + ': table role=table');
    assert.equal(t.rows.length, 9, label + ': caption row + header row + 7 data rows');
    const captionRow = t.rows[0];
    const headerRow = t.rows[1];
    const dataRows = t.rows.slice(2);
    assert.equal(dataRows.length, 7, label + ': data row count');

    // Caption-like first row: visible caption text, no labels, empty cells gone.
    assert.ok(captionRow.className.split(/\s+/).includes('NB-grid-row-caption'), label + ': caption row class');
    assert.equal(captionRow.cells.length, 3);
    assert.equal(captionRow.cells[0].text, 'Star history');
    assert.equal(captionRow.cells[0].role, 'rowheader');
    assert.equal(captionRow.cells[0].ariaColspan, '3');
    assert.ok(captionRow.cells[0].rect.width > 0 && captionRow.cells[0].rect.height > 0, label + ': caption text must be visible');
    for (const cell of captionRow.cells) {
        assert.equal(cell.label, null, label + ': caption cells must not get data-label');
        assert.equal(cell.before, 'none', label + ': caption cells must not render a label prefix');
        assert.equal(cell.headers, '', label + ': caption cells must not get headers');
    }
    assert.equal(captionRow.cells[1].display, 'none', label + ': empty caption cell hidden');
    assert.equal(captionRow.cells[2].display, 'none', label + ': empty caption cell hidden');
    assert.ok(!/Date:/.test(captionRow.cells[0].text), label + ': caption text must not carry a Date: prefix');

    // Real header row: stable ids, scope=col, columnheader, visually hidden.
    assert.ok(headerRow.className.split(/\s+/).includes('NB-grid-row-header-row'), label + ': header row class');
    assert.deepEqual(headerRow.cells.map((c) => c.text), LABELS, label + ': header labels');
    const headerIds = headerRow.cells.map((c) => c.id);
    for (let i = 0; i < headerIds.length; i++) {
        assert.ok(headerIds[i], label + ': header id missing for ' + LABELS[i]);
        assert.equal(headerRow.cells[i].scope, 'col', label + ': scope=col for ' + LABELS[i]);
        assert.equal(headerRow.cells[i].role, 'columnheader', label + ': columnheader role for ' + LABELS[i]);
        assert.equal(headerRow.cells[i].label, null, label + ': header cells must not get data-label');
        assert.ok(headerRow.cells[i].rect.width <= 2, label + ': header cell visually hidden, width ' + headerRow.cells[i].rect.width);
    }
    assert.equal(new Set(headerIds).size, 3, label + ': header ids must be unique');

    // Data rows: card geometry + full "Column: value" labels.
    dataRows.forEach((row, r) => {
        const expected = HELLO_GITHUB_ROWS[r];
        assert.equal(row.role, 'row', label + ': row role, row ' + r);
        assert.equal(row.cells.length, 3, label + ': 3 cells in data row ' + r);
        assert.ok(parseFloat(row.borderTopWidth) >= 1 && row.borderTopStyle !== 'none',
            label + ': data row ' + r + ' must be its own bordered card');
        assert.ok(parseFloat(row.marginBottom) > 0, label + ': data row ' + r + ' needs card spacing');
        if (r > 0) {
            assert.ok(row.rect.top >= dataRows[r - 1].rect.bottom - 1,
                label + ': data rows overlap at row ' + r + ' (' + row.rect.top + ' < ' + dataRows[r - 1].rect.bottom + ')');
        }
        row.cells.forEach((cell, c) => {
            assert.equal(cell.label, LABELS[c], label + ': row ' + r + ' col ' + c + ' label');
            assert.ok(cell.before.indexOf(LABELS[c] + ': ') !== -1,
                label + ': row ' + r + ' col ' + c + ' ::before content missing label, got ' + cell.before);
            assert.equal(cell.text, expected[c], label + ': row ' + r + ' col ' + c + ' value');
            assert.equal(cell.role, 'cell', label + ': row ' + r + ' col ' + c + ' role=cell');
            assert.equal(cell.headers, headerIds[c], label + ': row ' + r + ' col ' + c + ' headers reference');
            assert.ok(cell.rect.right <= state.content.rect.right + 2,
                label + ': row ' + r + ' col ' + c + ' must stay inside the content column');
        });
        const first = row.cells[0];
        assert.ok(first.className.split(/\s+/).includes('NB-grid-row-first-cell'),
            label + ': row ' + r + ' first cell must carry the row identity class');
        assert.ok(parseFloat(first.fontWeight) >= 600, label + ': row ' + r + ' first value is emphasized');
    });
    assertNoPageOverflow(state, label);
}

async function assertAccessibleNames(page, label) {
    await page.locator('.NB-grid-reader-story').getByRole('rowheader', { name: 'Star history' }).first().waitFor({ timeout: 5000 });
    await page.locator('.NB-grid-reader-story').getByRole('columnheader', { name: 'Star' }).first().waitFor({ timeout: 5000 });
    await page.locator('.NB-grid-reader-story').getByRole('cell', { name: 'Star: 8,598', exact: true }).first().waitFor({ timeout: 5000 });
    const snap = await page.locator('.NB-grid-reader-story table').ariaSnapshot();
    assert.ok(snap.includes('rowheader "Star history"'), label + ': aria rowheader caption missing\n' + snap);
    for (const col of LABELS) {
        assert.ok(snap.includes('columnheader "' + col + '"'), label + ': aria columnheader ' + col + ' missing\n' + snap);
    }
    assert.ok(snap.includes('row "Star history"'), label + ': aria caption row missing\n' + snap);
    for (const row of HELLO_GITHUB_ROWS) {
        assert.ok(snap.includes('cell "Date: ' + row[0] + '"'), label + ': aria Date cell missing: ' + row[0] + '\n' + snap);
        assert.ok(snap.includes('cell "Star: ' + row[1] + '"'), label + ': aria Star cell missing: ' + row[1] + '\n' + snap);
        assert.ok(snap.includes('cell "Daily change: ' + row[2] + '"'), label + ': aria Daily change cell missing: ' + row[2] + '\n' + snap);
    }
    assert.equal(await page.getByRole('cell', { name: 'Star: 8,598', exact: true }).count(), 1,
        label + ': exactly one cell should be named Star: 8,598');
}

async function setFixture(page, html) {
    await page.evaluate((source) => {
        const gr = NEWSBLUR.app.grid_reader;
        gr.story.set('story_content', source);
        gr.apply_content(source);
    }, html);
}

async function waitWidth(page, width) {
    await page.setViewportSize({ width: width, height: 844 });
    await page.waitForFunction((w) => window.innerWidth === w &&
        Math.abs(document.querySelector('.NB-grid-reader-panel').getBoundingClientRect().width - w) <= 1, width, { timeout: 10000 });
}

async function shot(page, name) {
    const file = path.join(SHOT_DIR, name);
    await page.screenshot({ path: file });
    console.log('screenshot - ' + file);
}

const browser = await chromium.launch({
    executablePath: CHROME,
    args: ['--no-sandbox', '--disable-dev-shm-usage', '--disable-gpu']
});
const errors = [];
let context;
let page;
let initialTheme = 'light';
try {
    context = await browser.newContext({ viewport: { width: 1440, height: 900 }, locale: 'zh-CN' });
    page = await context.newPage();
    page.on('pageerror', (e) => errors.push(String(e)));
    await login(page);
    await openFeed(page);
    await page.waitForFunction(() => NEWSBLUR.reader.active_feed && NEWSBLUR.assets.stories.length >= 2, null, { timeout: 30000 });
    initialTheme = await page.evaluate(() => document.body.classList.contains('NB-dark') ? 'dark' : 'light');
    await page.evaluate(() => { NEWSBLUR.Preferences.story_fulltext_preference = 'cached'; });
    await injectReaderSource(page);

    const picked = await page.evaluate(() => {
        const views = NEWSBLUR.app.grid_reader.visible_story_views();
        const models = views.map((v) => v.model);
        const story = models.find((s) => {
            const cached = s.get('cached_fulltext') || {};
            return !cached.available && !s.get('original_text') && s.get('story_content');
        }) || models[0];
        return { hash: story.get('story_hash') };
    });
    assert.ok(picked.hash, 'local fixture must expose a story to open');
    const fixtureSet = await page.evaluate(({ hash, html }) => {
        const gr = NEWSBLUR.app.grid_reader;
        const view = gr.visible_story_views().find((v) => v.model.get('story_hash') === hash);
        if (!view) return false;
        view.model.set('story_content', html);
        return true;
    }, { hash: picked.hash, html: helloGithubFixture() });
    assert.ok(fixtureSet, 'fixture story must still be visible');
    await page.locator('.NB-story-title-container[data-nb-story-hash="' + picked.hash + '"] .story_title:visible').first().click();
    await page.waitForFunction((hash) => {
        const s = NEWSBLUR.app.grid_reader.state();
        return s.is_open && !s.content_loading && s.story_hash === hash;
    }, picked.hash, { timeout: 30000 });
    if (await page.evaluate(() => NEWSBLUR.app.grid_reader.state().content_mode) !== 'rss') {
        await page.locator('.NB-grid-reader-open .NB-grid-reader-content-mode[data-content-mode="rss"]').click();
        await page.waitForFunction((hash) => {
            const s = NEWSBLUR.app.grid_reader.state();
            return s.is_open && !s.content_loading && s.story_hash === hash && s.content_mode === 'rss';
        }, picked.hash, { timeout: 30000 });
    }
    await page.waitForFunction(() => {
        const table = document.querySelector('.NB-grid-reader-story table');
        return !!table && table.querySelectorAll('tbody > tr').length === 9;
    }, null, { timeout: 10000 });
    const storyHash = await page.evaluate(() => NEWSBLUR.app.grid_reader.story.get('story_hash'));

    for (const width of [390, 360, 320]) {
        await waitWidth(page, width);
        await page.waitForFunction((w) => {
            const table = document.querySelector('.NB-grid-reader-story table');
            if (!table || !table.classList.contains('NB-grid-table-stacked')) return false;
            const cells = table.querySelectorAll('tbody > tr > td[data-label]');
            return cells.length === 21 && document.documentElement.scrollWidth <= w + 1;
        }, width, { timeout: 10000 });
        const state = await readTable(page);
        assert.ok(state && state.table, 'table missing at ' + width);
        assertHelloGithubLayout(state, width + 'px');
        await assertAccessibleNames(page, width + 'px');
        ok(width + 'px HelloGithub table stacks: header ids/scope, per-row cards, real labels and accessible names', () => {});
        if (width === 390) {
            await shot(page, 'r56-hello-390.png');
        }
        if (width === 360) await shot(page, 'r56-hello-360.png');
        if (width === 320) await shot(page, 'r56-hello-320.png');
    }

    // Dark theme uses the same tokens; the layout and names must survive.
    const switchTheme = async (theme) => {
        await page.evaluate((t) => NEWSBLUR.reader.switch_theme(t), theme);
        await page.waitForFunction((dark) => document.body.classList.contains('NB-dark') === dark, theme === 'dark', { timeout: 10000 });
        await page.waitForFunction(() => !document.body.classList.contains('NB-theme-transitioning'), null, { timeout: 10000 });
    };
    await waitWidth(page, 390);
    await switchTheme('light');
    const light390 = await readTable(page);
    await switchTheme('dark');
    const dark390 = await readTable(page);
    ok('390px dark theme keeps the stacked table readable and token-coloured', () => {
        assert.equal(dark390.dark, true, 'dark class must be set');
        assertHelloGithubLayout(dark390, 'dark 390px');
        assert.notEqual(dark390.table.rows[0].cells[0].color, light390.table.rows[0].cells[0].color,
            'caption colour must come from a theme token');
        assert.notEqual(dark390.table.rows[2].cells[0].color, light390.table.rows[2].cells[0].color,
            'first value colour must come from a theme token');
    });
    await assertAccessibleNames(page, 'dark 390px');
    await shot(page, 'r56-hello-dark-390.png');
    await switchTheme(initialTheme);

    // Headerless tables never stack and never get invented labels.
    await page.evaluate((html) => {
        const gr = NEWSBLUR.app.grid_reader;
        gr.story.set('story_content', html);
        gr.apply_content(html);
    }, headerlessFixture());
    await page.waitForFunction(() => {
        const table = document.querySelector('.NB-grid-reader-story table');
        return table && table.classList.contains('NB-grid-table-local-scroll');
    }, null, { timeout: 10000 });
    const headerless = await readTable(page);
    ok('390px headerless table stays semantic, local-scroll and unlabelled', () => {
        assert.ok(!headerless.table.className.split(/\s+/).includes('NB-grid-table-stacked'), 'headerless must not stack');
        assert.ok(headerless.table.className.split(/\s+/).includes('NB-grid-table-local-scroll'), 'headerless keeps local scroll');
        assert.equal(headerless.table.rows.length, 3);
        assert.equal(headerless.table.role, null, 'no ARIA role added to a headerless table');
        assert.equal(headerless.table.nbAttrs, 0, 'no generated table semantics left behind');
        for (const row of headerless.table.rows) {
            assert.equal(row.role, null);
            for (const cell of row.cells) {
                assert.equal(cell.label, null, 'headerless cell must not get data-label');
                assert.equal(cell.before, 'none');
                assert.equal(cell.role, null);
            }
        }
        assert.ok(headerless.table.wrapper, 'headerless table needs a local scroll wrapper');
        assert.equal(headerless.table.wrapper.role, 'region');
        assert.equal(headerless.table.wrapper.tabindex, '0');
        assertNoPageOverflow(headerless, 'headerless 390px');
    });
    await page.locator('.NB-grid-table-scroll-wrap').focus();
    await page.keyboard.press('End');
    await page.waitForFunction(() => {
        const wrap = document.querySelector('.NB-grid-table-scroll-wrap');
        return wrap && wrap.scrollLeft > 0;
    }, null, { timeout: 5000 });
    const headerlessEnd = await readTable(page);
    ok('390px keyboard End still scrolls a local table region horizontally', () => {
        assert.equal(headerlessEnd.table.wrapper.scrollLeft > 0, true);
        assert.equal(headerlessEnd.table.rows.length, 3);
    });
    await page.keyboard.press('Home');
    await page.waitForFunction(() => {
        const wrap = document.querySelector('.NB-grid-table-scroll-wrap');
        return wrap && wrap.scrollLeft <= 1;
    }, null, { timeout: 5000 });

    // A <thead> table still stacks at phone widths with real header semantics.
    await page.evaluate((html) => {
        const gr = NEWSBLUR.app.grid_reader;
        gr.story.set('story_content', html);
        gr.apply_content(html);
    }, theadFixture());
    await page.waitForFunction(() => {
        const table = document.querySelector('.NB-grid-reader-story table');
        return table && table.classList.contains('NB-grid-table-stacked') && table.querySelectorAll('thead > tr').length === 1;
    }, null, { timeout: 10000 });
    await page.locator('.NB-grid-reader-story').getByRole('columnheader', { name: 'Date' }).first().waitFor({ timeout: 5000 });
    const theadState = await readTable(page);
    const theadSnap = await page.locator('.NB-grid-reader-story table').ariaSnapshot();
    ok('390px thead table still stacks with its column headers preserved', () => {
        assert.ok(theadState.table.className.split(/\s+/).includes('NB-grid-table-stacked'));
        assert.equal(theadState.table.role, 'table');
        assert.equal(theadState.table.rows.length, 4);
        assert.equal(theadState.table.thead.length, 1);
        assert.deepEqual(theadState.table.thead[0].cells.map((c) => c.text), LABELS);
        const ids = theadState.table.thead[0].cells.map((c) => c.id);
        for (let i = 0; i < 3; i++) {
            assert.ok(ids[i], 'thead header id missing');
            assert.equal(theadState.table.thead[0].cells[i].role, 'columnheader');
        }
        assert.equal(new Set(ids).size, 3);
        for (const row of theadState.table.rows) {
            assert.equal(row.cells.length, 3);
            assert.deepEqual(row.cells.map((c) => c.label), LABELS);
            for (let c = 0; c < 3; c++) {
                assert.ok(row.cells[c].before.indexOf(LABELS[c] + ': ') !== -1);
                assert.equal(row.cells[c].headers, ids[c]);
            }
        }
        assert.ok(theadSnap.includes('columnheader "Date"'), 'thead columnheader missing from aria snapshot');
        assert.ok(theadSnap.includes('columnheader "Daily change"'), 'thead columnheader missing from aria snapshot');
        assert.ok(theadSnap.includes('cell "Star: 1,231"'), 'data cell name missing from aria snapshot: ' + theadSnap);
        assertNoPageOverflow(theadState, 'thead 390px');
    });

    // Desktop keeps the semantic table: no stacked labels or generated ARIA.
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.waitForFunction(() => window.innerWidth === 1440, null, { timeout: 10000 });
    await page.evaluate((html) => {
        const gr = NEWSBLUR.app.grid_reader;
        gr.story.set('story_content', html);
        gr.apply_content(html);
    }, helloGithubFixture());
    await page.waitForFunction(() => {
        const table = document.querySelector('.NB-grid-reader-story table');
        return table && !table.classList.contains('NB-grid-table-stacked') && !table.querySelector('[data-label]');
    }, null, { timeout: 10000 });
    const desktop = await readTable(page);
    ok('1440px HelloGithub table stays a real table without generated labels or roles', () => {
        assert.ok(!desktop.table.className.split(/\s+/).includes('NB-grid-table-stacked'));
        assert.equal(desktop.table.role, null);
        assert.equal(desktop.table.nbAttrs, 0, 'resize must clean generated ARIA attributes');
        assert.equal(desktop.table.rows.length, 9);
        assert.equal(desktop.table.rows[0].cells[0].text, 'Star history');
        assert.deepEqual(desktop.table.rows[1].cells.map((c) => c.text), LABELS);
        assert.equal(desktop.table.rows[1].cells[0].scope, null, 'no generated scope at desktop');
        for (const row of desktop.table.rows) {
            assert.equal(row.role, null);
            for (const cell of row.cells) {
                assert.equal(cell.label, null);
                assert.equal(cell.role, null);
            }
        }
        assertNoPageOverflow(desktop, 'desktop 1440px');
    });

    // Local-scroll keyboard contract on a wide table at desktop width.
    await page.evaluate((html) => {
        const gr = NEWSBLUR.app.grid_reader;
        gr.story.set('story_content', html);
        gr.apply_content(html);
    }, wideFixture());
    await page.waitForFunction(() => {
        const table = document.querySelector('.NB-grid-reader-story table');
        const wrap = table && table.closest('.NB-grid-table-scroll-wrap');
        return table && wrap && wrap.scrollWidth > wrap.clientWidth + 1 && !table.classList.contains('NB-grid-table-stacked');
    }, null, { timeout: 10000 });
    const wide = await readTable(page);
    ok('1440px wide table keeps one labelled keyboard scroll region', () => {
        assert.equal(wide.table.wrapper.role, 'region');
        assert.equal(wide.table.wrapper.tabindex, '0');
        assert.equal(wide.table.wrapper.ariaLabel, 'Scrollable table');
        assert.equal(wide.table.rows[0].cells.length, 9);
        assert.equal(wide.table.rows.length, 20);
        assertNoPageOverflow(wide, 'wide 1440px');
    });
    await page.locator('.NB-grid-table-scroll-wrap').focus();
    await page.keyboard.press('End');
    await page.waitForFunction(() => {
        const wrap = document.querySelector('.NB-grid-table-scroll-wrap');
        return wrap && wrap.scrollLeft > 0;
    }, null, { timeout: 5000 });
    await page.keyboard.press('Home');
    await page.waitForFunction(() => {
        const wrap = document.querySelector('.NB-grid-table-scroll-wrap');
        return wrap && wrap.scrollLeft <= 1;
    }, null, { timeout: 5000 });
    for (let i = 0; i < 4; i++) await page.keyboard.press('ArrowDown');
    await page.waitForFunction(() => {
        const wrap = document.querySelector('.NB-grid-table-scroll-wrap');
        return wrap && wrap.scrollTop > 0;
    }, null, { timeout: 5000 });
    const keyed = await readTable(page);
    const hashAfterKeys = await page.evaluate(() => NEWSBLUR.app.grid_reader.story.get('story_hash'));
    ok('1440px arrow keys scroll the table region without changing the story', () => {
        assert.ok(keyed.table.wrapper.scrollLeft <= 1, 'Home must return to the first column');
        assert.ok(keyed.table.wrapper.scrollTop > 0, 'ArrowDown must scroll a tall table');
        assert.equal(hashAfterKeys, storyHash, 'keyboard scrolling must not navigate away');
    });
    await shot(page, 'r56-wide-1440.png');

    assert.deepEqual(errors, [], 'page errors: ' + errors.join(' | '));
    console.log('R56 mobile table behavior passed: ' + checks + ' checks');
} finally {
    try {
        if (page && !page.isClosed()) {
            await page.evaluate((theme) => {
                if (NEWSBLUR.reader && NEWSBLUR.reader.switch_theme) NEWSBLUR.reader.switch_theme(theme);
            }, initialTheme).catch(() => {});
        }
    } catch (e) {}
    if (context) await context.close().catch(() => {});
    await browser.close().catch(() => {});
}
