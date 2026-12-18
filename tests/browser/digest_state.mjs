// Behaviour checks for the digest state machine, citation tokenizer and export.
// Runs the real reader_ai_digest.js prototype; only browser I/O is stubbed.
import fs from 'node:fs';
import vm from 'node:vm';
import assert from 'node:assert/strict';

const source = fs.readFileSync(new URL('../../media/js/newsblur/reader/reader_ai_digest.js', import.meta.url), 'utf8');
const summary_source = fs.readFileSync(new URL('../../media/js/newsblur/common/ai_summary.js', import.meta.url), 'utf8');

const _ = {
  extend(target, ...sources) { return Object.assign(target, ...sources); },
  each(list, fn, context) {
    if (Array.isArray(list)) list.forEach((v, i) => fn.call(context, v, i));
    else if (list && typeof list === 'object') Object.keys(list).forEach(k => fn.call(context, list[k], k));
  },
  filter(list, fn) { return (list || []).filter(fn); },
  map(list, fn) {
    if (Array.isArray(list)) return list.map(fn);
    if (list && typeof list === 'object') return Object.keys(list).map(k => fn(list[k], k));
    return [];
  },
  keys(obj) { return Object.keys(obj || {}); },
  values(obj) { return Object.values(obj || {}); },
  find(list, fn) { return (list || []).find(fn); }
};

const escapeHtml = (value) => String(value == null ? '' : value)
  .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
  .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
const unescapeHtml = (value) => String(value == null ? '' : value)
  .replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&quot;/g, '"')
  .replace(/&#39;/g, "'").replace(/&amp;/g, '&');

const $ = (value) => ({
  _html: undefined,
  _text: value == null ? '' : String(value),
  html(html) {
    if (arguments.length) { this._html = String(html == null ? '' : html); return this; }
    return this._html !== undefined ? this._html : escapeHtml(this._text);
  },
  text(text) {
    if (arguments.length) { this._text = String(text == null ? '' : text); this._html = undefined; return this; }
    return this._html !== undefined ? unescapeHtml(this._html.replace(/<[^>]*>/g, '')) : this._text;
  }
});
$.extend = _.extend;
$.trim = (value) => String(value == null ? '' : value).trim();

const NEWSBLUR = {};
const context = {
  NEWSBLUR, $, _, window: {}, document: {},
  gettext: (s) => s,
  pgettext: (c, s) => s,
  interpolate: (text, vars) => String(text).replace(/%\((\w+)\)s/g, (m, k) => vars[k]),
  navigator: {}, URL: {}, Blob: function () {},
  console, setTimeout, clearTimeout
};
vm.runInNewContext(summary_source, context, { filename: 'ai_summary.js' });
vm.runInNewContext(source, context, { filename: 'reader_ai_digest.js' });

const proto = NEWSBLUR.ReaderAIDigest.prototype;
const make = (fields) => Object.assign(Object.create(proto), fields);
let checks = 0;
const check = (name, fn) => { fn(); checks += 1; console.log('ok - ' + name); };

const stories = {
  h1: { hash: 'h1', title: 'Story one', permalink: 'https://example.test/1' },
  h2: { hash: 'h2', title: 'Story two', permalink: 'https://example.test/2' },
  h3: { hash: 'h3', title: 'Story three', permalink: 'https://example.test/3' },
  h900: { hash: 'h900', title: 'Beyond the visible 400', permalink: 'https://example.test/900' }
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

check('entities are not citations and only # hashes resolve', () => {
  const payload = {
    bullets: [{
      text: '[[日本央行]] 与 [[503亿美元]] 的决定 [[#h2]]。',
      sources: ['h2']
    }],
    sections
  };
  const d = make({ mode: 'new', result: payload });
  const idx = d.citation_index(payload);
  assert.equal(JSON.stringify(idx.numbers), JSON.stringify({ h2: 1 }));
  assert.equal(idx.ordered.map(s => s.hash).join(','), 'h2');
  const html = d.text_html(payload.bullets[0].text, idx, {});
  assert.ok(html.includes('<mark class="NB-ai-entity'), html);
  assert.ok(html.includes('>日本央行</mark>'), html);
  assert.ok(html.includes('>503亿美元</mark>'), html);
  assert.ok(html.includes('href="https://example.test/2"'), html);
  assert.ok(html.includes('>[1]</a>'), html);
  assert.ok(!html.includes('[[#'), html);
  const md = d.markdown('active');
  assert.ok(md.includes('日本央行') && md.includes('503亿美元'), md);
  assert.ok(md.includes('[1](https://example.test/2)'), md);
  assert.ok(!md.includes('[['), md);
});

check('citations beyond the visible stories limit still resolve and number', () => {
  const payload = {
    bullets: [{ text: 'Deep citation [[#h900]]', sources: ['h900'] }],
    sections: [{
      feed_id: 1, title: 'Feed', count: 1, line: '',
      stories: [stories.h1],
      citations: { h1: stories.h1, h900: stories.h900 }
    }]
  };
  const d = make({});
  const idx = d.citation_index(payload);
  assert.equal(idx.numbers.h900, 1);
  const html = d.text_html(payload.bullets[0].text, idx, {});
  assert.ok(html.includes('href="https://example.test/900"'), html);
  const d2 = make({ mode: 'new', result: payload });
  // Markdown has no DOM target; it reads this.result directly.
  const md = d2.markdown('active');
  assert.ok(md.includes('[1](https://example.test/900)'), md);
  assert.ok(md.includes('1. [Beyond the visible 400]'), md);
});

check('multi-citation tokens normalize every hash in overview and export', () => {
  const payload = {
    overview: '[[日本央行]] 政策 [[#h1, #h2]] 与 [[# h1,#h2 ]] 保持一致。',
    bullets: [], fallback: true,
    sections: [{ feed_id: 1, title: 'Feed', count: 2, line: '', stories: [stories.h1, stories.h2], citations: { h1: stories.h1, h2: stories.h2 } }]
  };
  const d = make({ mode: 'new', result: payload });
  const idx = d.citation_index(payload);
  assert.equal(JSON.stringify(idx.numbers), JSON.stringify({ h1: 1, h2: 2 }));
  const html = d.text_html(payload.overview, idx, {});
  assert.ok(html.includes('href="https://example.test/1"'), html);
  assert.ok(html.includes('href="https://example.test/2"'), html);
  assert.ok(!html.includes('source unavailable'), html);
  const md = d.markdown('active');
  assert.ok(md.includes('[1](https://example.test/1)'), md);
  assert.ok(md.includes('[2](https://example.test/2)'), md);
  assert.ok(!md.includes('[['), md);
});

check('unknown citations stay explicit and never become entity words', () => {
  const payload = {
    bullets: [{ text: 'Claim [[#missing]]', sources: [] }],
    sections,
    overview: 'hidden overview'
  };
  const d = make({});
  const idx = d.citation_index(payload);
  assert.equal(idx.numbers.missing, undefined);
  const html = d.text_html(payload.bullets[0].text, idx, {});
  assert.ok(html.includes('NB-digest-citation-missing'), html);
  assert.ok(html.includes('source unavailable'), html);
  assert.ok(!html.includes('[['), html);
  assert.ok(!html.includes('hidden overview'), 'hidden overview must not be numbered');
});

check('unsafe URLs are rendered as text, not links', () => {
  const unsafe = { h1: { hash: 'h1', title: 'Bad', permalink: 'javascript:alert(1)' } };
  const payload = { bullets: [{ text: 'Bad [[#h1]]', sources: ['h1'] }], sections: [{ feed_id: 1, title: 'Feed', count: 1, line: '', stories: [unsafe.h1] }] };
  const d = make({ mode: 'new', result: payload });
  const idx = d.citation_index(payload);
  const html = d.text_html(payload.bullets[0].text, idx, {});
  assert.ok(html.includes('NB-digest-citation-missing'), html);
  assert.ok(!html.includes('javascript:'), html);
  const md = d.markdown('active');
  assert.ok(md.includes('[1]'), md);
  assert.ok(!md.includes('javascript:'), md);
});

check('markdown uses visible citations, only cited stories and no raw markers', () => {
  const payload = {
    id: 7, status: 'cancelled', partial: true, model: 'mock-model',
    window_hours: 168, feed_count: 2, story_count: 5,
    options: { coverage: { sent: 2, picked: 3 }, depth: 'detailed', length: 'brief' },
    bullets: [
      { label: 'Theme [[日本央行]]', text: 'First [[#h2]] and second [[#h1]]', sources: ['h2', 'h1'] },
      { label: 'Second', text: 'Extra [[#h3]]', sources: ['h3'] }
    ],
    sections
  };
  const d = make({ mode: 'history', history_detail: true, history_result: payload });
  const md = d.markdown('history');
  assert.match(md, /\*\*Status:\*\* Cancelled/);
  assert.match(md, /\*\*Window:\*\* 168 hours/);
  assert.match(md, /\*\*Sources:\*\* 2/);
  assert.match(md, /\*\*Stories:\*\* 5/);
  assert.match(md, /\*\*Depth:\*\* Detailed/);
  assert.match(md, /\*\*Length:\*\* Brief/);
  assert.match(md, /\*\*Coverage:\*\* Sent 2 of 3 picked stories · 1 skipped/);
  assert.match(md, /\*\*Model:\*\* mock-model/);
  assert.ok(!md.includes('[['), 'raw markers leaked');
  assert.ok(md.includes('[1](https://example.test/2)'));
  assert.ok(md.includes('[2](https://example.test/1)'));
  assert.ok(md.includes('3. [Story three]'));
  assert.ok(md.includes('Theme 日本央行'), md);
  assert.ok(!md.includes('4. '));
});

check('overview-only documents render/export and cite visible text only', () => {
  const payload = { id: 8, status: 'done', overview: '只有概览 [[#h1]]，不是实体 [[日本央行]]', bullets: [], sections };
  const d = make({ mode: 'new', result: payload });
  const md = d.markdown('active');
  assert.match(md, /## Overview/);
  assert.ok(md.includes('[1](https://example.test/1)'), md);
  assert.ok(md.includes('日本央行'), md);
  assert.ok(!md.includes('[['), md);
  const idx = d.citation_index(payload);
  assert.equal(idx.numbers.h1, 1);
  assert.equal(idx.numbers['日本央行'], undefined);
});

check('UI text keeps entities while older citation helper stays safe', () => {
  const payload = { bullets: [{ text: 'A [[#h2]] B [[#missing]] C [[日本央行]]', sources: ['h1'] }], sections };
  const d = make({});
  const idx = d.citation_index(payload);
  assert.equal(idx.numbers.h1, 2);
  const html = d.text_html(payload.bullets[0].text, idx, {});
  assert.ok(!html.includes('[['), html);
  assert.ok(html.includes('日本央行'), html);
  assert.ok(!html.includes('h2'), 'hash leaked as text');
});

check('render_bullet places citations at token positions and appends extras', () => {
  const payload = { bullets: [{ text: 'Start [[#h2]] end [[#h1]]', sources: ['h1', 'h3'] }], sections };
  const d = make({});
  const idx = d.citation_index(payload);
  // Minimal DOM tree stub sufficient to inspect rendered HTML.
  const node = (tag) => ({
    tag, html: '', children: [],
    append(...items) { items.forEach(x => this.children.push(x)); return this; },
    html(v) { if (arguments.length) { this._html = String(v); return this; } return this._html || ''; },
    text(v) { if (arguments.length) { this._text = String(v); return this; } return this._text || ''; },
    addClass() { return this; }, attr() { return this; }, data() { return this; },
    find() { return node('x'); }, closest() { return node('x'); }, hasClass() { return false; },
    removeClass() { return this; }, empty() { return this; }
  });
  const old_make = $.make;
  $.make = (tag, attrs, children) => {
    const n = node(tag);
    n._attrs = attrs || {};
    if (children) n.append(...(Array.isArray(children) ? children : [children]));
    return n;
  };
  try {
    const li = d.render_bullet(payload.bullets[0], payload, idx);
    const text_node = li.children.find(c => c._attrs && c._attrs.className === 'NB-digest-bullet-text');
    assert.ok(text_node, 'missing text node');
    assert.ok(text_node._html.indexOf('[1]') < text_node._html.indexOf('[2]'), text_node._html);
    assert.ok(text_node._html.includes('href="https://example.test/2"'), text_node._html);
    assert.ok(li.children.some(c => c._attrs && c._attrs.className === 'NB-digest-citations'), 'extra sources missing');
  } finally { $.make = old_make; }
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

check('R31 partial coverage and item statuses are visible in UI and export', () => {
  const d = make({});
  assert.equal(d.status_info({ status: 'done', coverage: { partial: true } }).label, 'Partial');
  assert.equal(d.item_status_label('content_missing'), 'No article text');
  assert.equal(d.item_status_label('cancelled'), 'Cancelled');
  d.mode = 'active';
  d.result = {
    digest_mode: 'full', status: 'done', overview: '', bullets: [], sections,
    coverage: {
      matched: 4, valid: 2, selected: 3, not_requested: 1, content_missing: 1,
      failed: 0, missing: 0, partial: true, partial_reasons: ['map_batch_failed']
    },
    items: [
      { hash: 'h1', title: 'One', status: 'summarized', ai_summary: 'Summary one' },
      { hash: 'h2', title: 'Two', status: 'content_missing', ai_summary: '' },
      { hash: 'h3', title: 'Three', status: 'failed', ai_summary: '' },
      { hash: 'h900', title: 'Four', status: 'not_requested', ai_summary: '' }
    ]
  };
  const md = d.markdown('active');
  assert.ok(md.includes('Coverage: 2 of 4 articles summarized; 3 selected; 1 not requested; 1 without article text; 0 failed; 0 missing.'), md);
  assert.ok(md.includes('Partial result'), md);
  assert.ok(md.includes('No article text'), md);
});

console.log(`\n${checks} checks passed`);
