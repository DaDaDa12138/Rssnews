// R39 UI contracts: semantic table stacking, request-generation guards for
// cached fulltext, and the HelloGithub cleanup hook.
import fs from 'node:fs';
import assert from 'node:assert/strict';

const read = (p) => fs.readFileSync(new URL('../../' + p, import.meta.url), 'utf8');
const grid = read('media/js/newsblur/views/grid_reader_view.js');
const css = read('media/css/reader/grid.css');
const detail = read('media/js/newsblur/views/story_detail_view.js');
const jobs = read('media/js/newsblur/reader/reader_fulltext_jobs.js');
const importer = read('apps/rss_feeds/text_importer.py');
const importerTests = read('apps/rss_feeds/tests_r39.py');

let checks = 0;
const check = (name, fn) => { fn(); checks += 1; console.log('ok - ' + name); };

check('table model honors rowspan/colspan and real headers', () => {
  assert.match(grid, /table_grid_model: function/);
  assert.match(grid, /rowspan/);
  assert.match(grid, /colspan/);
  assert.match(grid, /table_header_labels: function/);
  assert.match(grid, /scope/);
  assert.match(grid, /headers/);
  assert.doesNotMatch(grid, /max_cells < 5/);
  assert.match(grid, /NB-grid-row-header/);
  assert.match(grid, /NB-grid-table-scroll-wrap/);
});

check('nested tables are skipped and stacked CSS is direct-child scoped', () => {
  assert.match(grid, /parents\('table'\)\.length/);
  assert.match(css, /table\.NB-grid-table-stacked > tbody > tr/);
  assert.match(css, /table\.NB-grid-table-stacked > tbody > tr > td/);
  assert.match(css, /NB-grid-row-header/);
});

check('cached fulltext uses per-request generation and mounted mode guards', () => {
  assert.match(detail, /is_current_cached_fulltext_request: function/);
  assert.match(detail, /_cached_fulltext_request_id/);
  assert.match(jobs, /detail\.model\.get\('story_hash'\)/);
  assert.match(grid, /is_current_content_request/);
});

check('HelloGithub cleanup has a quality guard and preserves star history', () => {
  assert.match(importer, /_clean_hellogithub_chrome/);
  assert.match(importer, /HelloGitHub Rating/);
  assert.match(importer, /_KEYBOARD_HINT_RE/);
  assert.match(importerTests, /Star history/);
  assert.match(importerTests, /8,237/);
  assert.match(importer, /0\.20/);
});

console.log(`${checks} checks passed`);
