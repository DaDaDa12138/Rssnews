// Behaviour checks for the digest state machine and export document.
// Runs the real reader_ai_digest.js prototype; only browser I/O is stubbed.
import fs from 'node:fs';
import vm from 'node:vm';
import assert from 'node:assert/strict';

const source = fs.readFileSync(new URL('../../media/js/newsblur/reader/reader_ai_digest.js', import.meta.url), 'utf8');

const _ = {
  extend(target, ...sources) { return Object.assign(target, ...sources); },
  each(list, fn) {
    if (Array.isArray(list)) list.forEach((v, i) => fn(v, i));
    else if (list && typeof list === 'object') Object.keys(list).forEach(k => fn(list[k], k));
  },
  filter(list, fn) { return (list || []).filter(fn); },
  map(list, fn) { return (list || []).map(fn); },
  keys(obj) { return Object.keys(obj || {}); },
  values(obj) { return Object.values(obj || {}); },
  find(list, fn) { return (list || []).find(fn); }
};
const $ = (value) => ({
  html(html) { this._html = String(html == null ? '' : html); return this; },
  text() {
    if (this._html === undefined) return String(value == null ? '' : value);
    return this._html.replace(/<[^>]*>/g, '');
  }
});
$.extend = _.extend;

const NEWSBLUR = {};
const context = {
  NEWSBLUR, $, _, window: {}, document: {},
  gettext: (s) => s,
  interpolate: (text, vars) => String(text).replace(/%\((\w+)\)s/g, (m, k) => vars[k]),
  navigator: {}, URL: {}, Blob: function () {},
  console, setTimeout, clearTimeout
};
vm.runInNewContext(source, context, { filename: 'reader_ai_digest.js' });

const proto = NEWSBLUR.ReaderAIDigest.prototype;
const make = (fields) => Object.assign(Object.create(proto), fields);
let checks = 0;
const check = (name, fn) => { fn(); checks += 1; console.log('ok - ' + name); };

const stories = {
  h1: { hash: 'h1', title: 'Story one', permalink: 'https://example.test/1' },
  h2: { hash: 'h2', title: 'Story two', permalink: 'https://example.test/2' },
  h3: { hash: 'h3', title: 'Story three', permalink: 'https://example.test/3' }
};
const sections = [{ feed_id: 1, title: 'Feed', count: 3, line: '', stories: [stories.h1, stories.h2, stories.h3] }];

check('status labels cover every task state', () => {
  const d = make({});
  const cases = {
    pending: 'Queued', queued: 'Queued', running: 'Running', finalizing: 'Finalizing',
    cancelling: 'Cancelling', done: 'Completed', completed: 'Completed',
    cancelled: 'Cancelled', canceled: 'Cancelled', error: 'Failed', failed: 'Failed'
  };
  for (const [status, label] of Object.entries(cases)) {
    assert.equal(d.status_info({ status }).label, label, status);
  }
  assert.equal(d.status_info({ status: 'done', options: { partial: true } }).label, 'Partial');
  assert.equal(d.status_info({ status: 'running' }).label, 'Running');
  assert.equal(d.status_info({}).label, 'Unknown');
});

check('citations are numbered only for stories actually cited', () => {
  const payload = {
    bullets: [
      { text: 'First claim [[h2]]', sources: ['h1'] },
      { text: 'Second claim', sources: ['h2', 'missing'] }
    ],
    sections
  };
  const d = make({});
  const idx = d.citation_index(payload);
  assert.equal(JSON.stringify(idx.numbers), JSON.stringify({ h2: 1, h1: 2 }));
  assert.equal(idx.ordered.map(s => s.hash).join(','), 'h2,h1');
});

check('history delivery never replaces the viewed history id', () => {
  const d = make({
    mode: 'history', history_detail: true, viewed_digest_id: 42, digest_id: 41,
    active_result: null, active_result_id: null, $result: {},
    render_result() {}
  });
  d.deliver_active_result({ id: 99, bullets: [] });
  assert.equal(d.digest_id, 99);
  assert.equal(d.viewed_digest_id, 42);
  assert.equal(d.active_result_id, 99);
  assert.equal(d.mode, 'history');
});

check('markdown uses the same citations, only cited stories, and no raw markers', () => {
  const payload = {
    id: 7, status: 'cancelled', model: 'mock-model',
    options: { coverage: { sent: 2, picked: 3 } },
    bullets: [
      { label: 'Theme', text: 'First [[h2]] and second [[h1]]', sources: ['h2', 'h1'] },
      { label: 'Second', text: 'Extra', sources: ['h3'] }
    ],
    sections
  };
  const d = make({ mode: 'history', history_detail: true, history_result: payload });
  const md = d.markdown('history');
  assert.match(md, /\*\*Status:\*\* Cancelled/);
  assert.match(md, /\*\*Coverage:\*\* Sent 2 of 3 picked stories · 1 skipped/);
  assert.match(md, /\*\*Model:\*\* mock-model/);
  assert.match(md, /Generation cancelled\./);
  assert.ok(!md.includes('[['), 'raw markers leaked');
  assert.ok(md.includes('[1](https://example.test/2)'));
  assert.ok(md.includes('[2](https://example.test/1)'));
  assert.ok(md.includes('3. [Story three]'));
  assert.ok(!md.includes('4. '));
  const idx = d.citation_index(payload);
  assert.equal(idx.numbers.h2, 1);
  assert.equal(idx.numbers.h1, 2);
  assert.equal(idx.numbers.h3, 3);
});


check('overview-only documents render and export without dropping content', () => {
  const payload = { id: 8, status: 'done', overview: '只有概览 [[h1]]', bullets: [], sections };
  const d = make({ mode: 'new', result: payload, active_result: payload });
  const md = d.markdown('active');
  assert.match(md, /## Overview/);
  assert.match(md, /\[1\]\(https:\/\/example\.test\/1\)/);
  assert.ok(!md.includes('[['));
});

check('UI citation markers use the same numbers and never leak hashes', () => {
  const payload = { bullets: [{ text: 'A [[h2]] B [[missing]]', sources: ['h1'] }], sections };
  const d = make({});
  const idx = d.citation_index(payload);
  const text = d.format_citations(payload.bullets[0].text, idx);
  assert.equal(text, 'A [1] B [?]');
  assert.equal(idx.numbers.h1, 2);
});

check('history identity survives active delivery and render', () => {
  const d = make({
    mode: 'history', history_detail: true, history_digest_id: 42, digest_id: 41,
    active_result: null, active_result_id: null, $result: {},
    render_result() {}
  });
  d.deliver_active_result({ id: 99, bullets: [] });
  assert.equal(d.history_digest_id, 42);
  assert.equal(d.active_result_id, 99);
  assert.equal(d.digest_id, 99);
  assert.equal(d.mode, 'history');
});

check('preview expiry is evaluated from the server UTC timestamp', () => {
  const d = make({ preview_expires_at: '2020-01-01T00:00:00' });
  assert.equal(d.preview_expired(), true);
  d.preview_expires_at = '2999-01-01T00:00:00Z';
  assert.equal(d.preview_expired(), false);
  d.preview_expires_at = null;
  assert.equal(d.preview_expired(), false);
});

check('naive server preview timestamps are read as UTC', () => {
  const d = make({});
  const naive = d.parse_server_time('2026-12-18T03:54:21.366665');
  assert.equal(naive.toISOString(), '2026-12-18T03:54:21.366Z');
  assert.equal(d.parse_server_time('2026-12-18T03:54:21Z').toISOString(), '2026-12-18T03:54:21.000Z');
  assert.equal(d.parse_server_time(''), null);
});

check('running and pending statuses never export as completed', () => {
  const d = make({ mode: 'new' });
  for (const status of ['pending', 'running', 'finalizing']) {
    const payload = { status, bullets: ['x'], sections };
    d.result = payload;
    const md = d.markdown('active');
    assert.match(md, new RegExp('\\*\\*Status:\\*\\* ' + (status === 'pending' ? 'Queued' : status.charAt(0).toUpperCase() + status.slice(1))));
    assert.ok(!/\*\*Status:\*\* Completed/.test(md), status);
  }
});

check('empty documents do not export', () => {
  const d = make({ result: { id: 1, bullets: [], sections: [] }, mode: 'new' });
  assert.equal(d.markdown('active'), '');
  assert.equal(d.markdown('history'), '');
});

console.log(`${checks} digest state checks passed`);
