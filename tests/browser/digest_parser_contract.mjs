// Real Python parser output -> real reader_ai_digest.js renderer/serializer.
import fs from 'node:fs';
import vm from 'node:vm';
import assert from 'node:assert/strict';

const fixture = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const source = fs.readFileSync(new URL('../../media/js/newsblur/reader/reader_ai_digest.js', import.meta.url), 'utf8');
const summary_source = fs.readFileSync(new URL('../../media/js/newsblur/common/ai_summary.js', import.meta.url), 'utf8');
const _ = {
  extend(target, ...sources) { return Object.assign(target, ...sources); },
  each(list, fn, context) {
    if (Array.isArray(list)) list.forEach((v, i) => fn.call(context, v, i));
    else if (list && typeof list === 'object') Object.keys(list).forEach(k => fn.call(context, list[k], k));
  },
  filter(list, fn) { return (list || []).filter(fn); },
  map(list, fn) { return Array.isArray(list) ? list.map(fn) : []; },
  keys(obj) { return Object.keys(obj || {}); },
  values(obj) { return Object.values(obj || {}); },
  find(list, fn) { return (list || []).find(fn); }
};
const escapeHtml = (value) => String(value == null ? '' : value)
  .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#39;');
const unescapeHtml = (value) => String(value == null ? '' : value)
  .replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&quot;/g, '"').replace(/&#39;/g, "'").replace(/&amp;/g, '&');
const $ = (value) => ({
  _html: undefined, _text: value == null ? '' : String(value),
  html(html) { if (arguments.length) { this._html = String(html == null ? '' : html); return this; } return this._html !== undefined ? this._html : escapeHtml(this._text); },
  text(text) { if (arguments.length) { this._text = String(text == null ? '' : text); this._html = undefined; return this; } return this._html !== undefined ? unescapeHtml(this._html.replace(/<[^>]*>/g, '')) : this._text; }
});
$.extend = _.extend;
$.trim = (value) => String(value == null ? '' : value).trim();
const NEWSBLUR = {};
const context = {
  NEWSBLUR, $, _, window: {}, document: {},
  gettext: (s) => s, pgettext: (c, s) => s,
  interpolate: (text, vars) => String(text).replace(/%\((\w+)\)s/g, (m, k) => vars[k]),
  navigator: {}, URL: {}, Blob: function () {}, console, setTimeout, clearTimeout
};
vm.runInNewContext(summary_source, context, { filename: 'ai_summary.js' });
vm.runInNewContext(source, context, { filename: 'reader_ai_digest.js' });
const proto = NEWSBLUR.ReaderAIDigest.prototype;
const d = Object.assign(Object.create(proto), { mode: 'new', result: fixture });
let checks = 0;
const check = (name, fn) => { fn(); checks += 1; console.log('ok - ' + name); };

check('real parser output keeps entity words in the complete sentence', () => {
  const idx = d.citation_index(fixture);
  const html = d.text_html(fixture.bullets[0].text, idx, {});
  assert.ok(html.includes('日本央行') && html.includes('503亿美元'), html);
  assert.ok(html.includes('调整利率，影响'), html);
  assert.ok(!html.includes('[['), html);
  assert.ok(!html.includes('source unavailable'), html);
});

check('real parser structured sources resolve in the rendered bullet', () => {
  const idx = d.citation_index(fixture);
  const node = (tag) => ({ tag, html: '', children: [],
    append(...items) { items.forEach(x => this.children.push(x)); return this; },
    html(v) { if (arguments.length) { this._html = String(v); return this; } return this._html || ''; },
    text(v) { if (arguments.length) { this._text = String(v); return this; } return this._text || ''; },
    addClass() { return this; }, attr() { return this; }, data() { return this; },
    find() { return node('x'); }, closest() { return node('x'); }, hasClass() { return false; },
    removeClass() { return this; }, empty() { return this; } });
  const old_make = $.make;
  $.make = (tag, attrs, children) => { const n = node(tag); n._attrs = attrs || {}; if (children) n.append(...(Array.isArray(children) ? children : [children])); return n; };
  try {
    const li = d.render_bullet(fixture.bullets[0], fixture, idx);
    const text = li.children.find(c => c._attrs && c._attrs.className === 'NB-digest-bullet-text');
    assert.ok(text._html.includes('日本央行') && text._html.includes('503亿美元'), text._html);
    const cites = li.children.find(c => c._attrs && c._attrs.className === 'NB-digest-citations');
    assert.ok(cites, 'structured sources must be rendered');
    const link = cites.children.find(c => c.tag === 'a');
    assert.equal(link._attrs.href, 'https://example.test/1');
    assert.equal(link._attrs.className, 'NB-digest-citation');
    assert.ok(link.children.includes('[1]'), JSON.stringify(link.children));
  } finally { $.make = old_make; }
  assert.equal(idx.numbers.h900, 3);
  assert.ok(fixture.bullets[1].sources.includes('h900'));
});

check('real parser keeps a bare legacy token as visible text, not a citation', () => {
  const idx = d.citation_index(fixture);
  assert.equal(idx.numbers.h1, 1);
  assert.ok(fixture.bullets[2].text.includes('[[h1]]'));
  const html = d.text_html(fixture.bullets[2].text, idx, {});
  assert.ok(html.includes('NB-ai-entity'), html);
  assert.ok(html.includes('>h1</mark>'), html);
});

check('real parser output exports entities, sources and metadata', () => {
  const md = d.markdown('active');
  assert.ok(md.includes('日本央行') && md.includes('503亿美元'), md);
  assert.ok(md.includes('[1](https://example.test/1)'), md);
  assert.ok(md.includes('**Window:** 168 hours'), md);
  assert.ok(md.includes('**Model:** real-parser-fixture'), md);
  assert.ok(!md.includes('[['), md);
  assert.ok(!md.includes('hidden overview'), md);
});


check('real parser overview multi-citation resolves both hashes', () => {
  const idx = d.citation_index(fixture);
  assert.equal(idx.numbers.h1, 1);
  assert.equal(idx.numbers.h2, 2);
  const html = d.text_html(fixture.overview, idx, {});
  assert.ok(html.includes('href="https://example.test/1"'), html);
  assert.ok(html.includes('href="https://example.test/2"'), html);
  assert.ok(html.includes('日本央行'), html);
  assert.ok(!html.includes('source unavailable'), html);
});

console.log(checks + ' checks passed');
