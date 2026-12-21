// R38 UI contracts: grid reader content fits the column, cached fulltext uses
// its own request queue, and stale story responses cannot render into a new view.
import fs from 'node:fs';
import assert from 'node:assert/strict';

const read = (p) => fs.readFileSync(new URL('../../' + p, import.meta.url), 'utf8');
const asset = read('media/js/newsblur/common/assetmodel.js');
const detail = read('media/js/newsblur/views/story_detail_view.js');
const grid = read('media/js/newsblur/views/grid_reader_view.js');
const css = read('media/css/reader/grid.css');
const jobs = read('media/js/newsblur/reader/reader_fulltext_jobs.js');

let checks = 0;
const check = (name, fn) => { fn(); checks += 1; console.log('ok - ' + name); };

check('cached fulltext uses a non-aborting queue', () => {
  assert.match(asset, /this\.ajax\['fulltext'\] = \$\.manageAjax\.create\('fulltext', \{ queue: false \}\);/);
  assert.match(asset, /fetch_original_text:[\s\S]*?ajax_group: 'fulltext'/);
  assert.doesNotMatch(asset, /fetch_original_text:[\s\S]{0,1200}ajax_group: 'statistics'/);
});

check('cached fulltext callbacks ignore a story switch', () => {
  assert.match(detail, /var story_hash = this\.model\.get\('story_hash'\);/);
  assert.match(detail, /self\.model\.get\('story_hash'\) !== story_hash/);
  assert.match(jobs, /var story_hash = story\.get\('story_hash'\);/);
  assert.match(jobs, /detail\.model\.get\('story_hash'\) !== story_hash/);
});

check('grid reader wraps content instead of clipping it', () => {
  assert.match(css, /\.NB-grid-reader-story \.NB-story-content-container \{[\s\S]*?overflow: visible;/);
  assert.match(css, /\.NB-grid-reader-story \.NB-story-content-container \{[\s\S]*?box-sizing: border-box;/);
  assert.match(css, /\.NB-grid-reader-story \.NB-feed-story-content pre,[\s\S]*?white-space: pre-wrap;/);
});

check('wide grid tables become stacked rows with labels', () => {
  assert.match(grid, /sanitize_content_layout: function/);
  assert.match(grid, /normalize_tables: function/);
  assert.doesNotMatch(css, /!important/);
  assert.match(grid, /max_cells < 5/);
  assert.match(grid, /NB-grid-table-stacked/);
  assert.match(grid, /data-label/);
  assert.match(css, /table\.NB-grid-table-stacked/);
  assert.match(css, /\[data-label\]::before/);
});

check('grid reader normalizes initial and replaced content', () => {
  assert.match(grid, /this\.detail_view\.render\(\);\s*this\.detail_view\.\$el\.addClass\('NB-grid-reader-story'\);\s*this\.sanitize_content_layout\(\);\s*this\.normalize_tables\(\);/);
  assert.match(grid, /this\.normalize_tables\(\);\s*this\.detail_view\.attach_handlers\(\);/);
});

console.log(`${checks} checks passed`);
