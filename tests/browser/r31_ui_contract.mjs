// R31 UI contracts: server-authoritative image routes, no direct fallback,
// internal reader links and the per-feed network-route settings surface.
import fs from 'node:fs';
import vm from 'node:vm';
import assert from 'node:assert/strict';

const read = (p) => fs.readFileSync(new URL('../../' + p, import.meta.url), 'utf8');
const image_source = read('media/js/newsblur/common/image_fallback.js');
const digest_source = read('media/js/newsblur/reader/reader_ai_digest.js');
const route_source = read('media/js/newsblur/reader/reader_network_route.js');
const title_source = read('media/js/newsblur/views/story_title_view.js');
const detail_source = read('media/js/newsblur/views/story_detail_view.js');
const grid_source = read('media/js/newsblur/views/grid_reader_view.js');

const _ = {
  each(list, fn) { (list || []).forEach(fn); },
  some(list, fn) { return (list || []).some(fn); },
};
const document = {
  addEventListener() {},
  documentElement: {},
  getElementById() { return null; },
};
const window = {
  location: { href: 'https://reader.test/reader/', origin: 'https://reader.test', protocol: 'https:', host: 'reader.test' },
};
const $ = () => ({ trigger() {} });
const context = { window, document, $, jQuery: $, _, DOMParser: undefined, URL, encodeURIComponent, console };
vm.runInNewContext(image_source, context, { filename: 'image_fallback.js' });
const NB = window.NEWSBLUR;

let checks = 0;
const check = (name, fn) => { fn(); checks += 1; console.log('ok - ' + name); };

check('external images proxy through same-origin route with story context', () => {
  const url = NB.image_proxy_url('https://cdn.example/a.jpg', '1:abc', 'https://cdn.example/a.jpg');
  assert.match(url, /^\/imageproxy\?url=https%3A%2F%2Fcdn\.example%2Fa\.jpg&story_hash=1%3Aabc&candidate=/);
  assert.equal(NB.image_should_proxy('https://cdn.example/a.jpg'), true);
  assert.equal(NB.image_should_proxy('https://reader.test/static/x.png'), false);
  assert.equal(NB.image_should_proxy('data:image/png;base64,xx'), false);
  assert.equal(NB.image_is_proxy_url(url), true);
});

const make_img = (attrs = {}, parent = null) => {
  const a = Object.assign({ src: 'https://cdn.example/a.jpg' }, attrs);
  return {
    tagName: 'IMG', currentSrc: a.src, parentElement: parent,
    getAttribute(k) { return a[k] === undefined ? null : a[k]; },
    setAttribute(k, v) { a[k] = String(v); },
    removeAttribute(k) { delete a[k]; },
    attrs: a,
  };
};

check('direct-feed image error retries once through proxy, never loops', () => {
  const holder = { tagName: 'DIV', parentElement: null, getAttribute(k) { return k === 'data-nb-story-hash' ? '1:abc' : k === 'data-nb-image-route' ? 'direct' : null; } };
  const img = make_img({}, holder);
  NB.handle_image_error(img);
  assert.equal(img.attrs['data-nb-image-proxy-tried'], '1');
  assert.match(img.attrs.src, /^\/imageproxy\?url=.*story_hash=1%3Aabc/);
  const proxied = img.attrs.src;
  NB.handle_image_error(img);
  assert.equal(img.attrs.src, proxied, 'a failed proxy must not fall back to the publisher');
});

check('unavailable route fails closed without any outbound retry', () => {
  const holder = { tagName: 'DIV', parentElement: null, getAttribute(k) { return k === 'data-nb-story-hash' ? '1:abc' : k === 'data-nb-image-route' ? 'unavailable' : null; } };
  const img = make_img({}, holder);
  NB.handle_image_error(img);
  assert.equal(img.attrs.src, 'https://cdn.example/a.jpg');
  assert.equal(img.attrs['data-nb-image-failed'], '1');
  assert.equal(img.attrs['data-nb-image-proxy-tried'], undefined);
});

check('digest UI exposes scannable source excerpt, internal reader link and partial coverage', () => {
  assert.match(digest_source, /NB-digest-item-source-preview/);
  assert.match(digest_source, /\/site\/' \+/);
  assert.match(digest_source, /partial/);
  assert.match(digest_source, /content_missing/);
  assert.match(digest_source, /not_requested/);
});

check('per-feed route settings expose staff save/test and subscriber read-only state', () => {
  assert.match(route_source, /feed-network-route/);
  assert.match(route_source, /save-feed-network-route/);
  assert.match(route_source, /test-feed-network-route/);
  assert.match(route_source, /data\.is_staff/);
  assert.match(route_source, /profile\.available/);
});

check('story views pass route and story hash to image helpers', () => {
  assert.match(title_source, /data-nb-image-route/);
  assert.match(title_source, /data-nb-story-hash/);
  assert.match(detail_source, /apply_story_image_context/);
  assert.match(detail_source, /data-nb-image-route/);
  assert.match(grid_source, /apply_story_image_context/);
});

console.log(`${checks} checks passed`);
