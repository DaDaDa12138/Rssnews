// RC2 Astra mobile reader real-browser contract for GitHub-hosted CI.
// Runs inside the loopback-only network namespace as the unprivileged rc2net
// uid against synthetic local PG/Redis/Django. No external probes, no real
// profiles/accounts, no bridge. Always writes JSON, even on failure.
import { createRequire } from 'node:module';
import { createHash } from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
const require = createRequire(import.meta.url);
const NODE_MODULES_DIR = (process.env.NODE_PATH || '/tmp/rc2-astra-tools/node_modules').split(path.delimiter)[0];
let chromium = null;
let PNG = null;

const BASE = (process.env.RC2_ASTRA_BASE_URL || 'http://127.0.0.1:18090').replace(/\/$/, '');
const USERNAME = process.env.RC2_ASTRA_USERNAME || '';
const PASSWORD = process.env.RC2_ASTRA_PASSWORD || '';
const FEED_LIST = Number(process.env.RC2_ASTRA_FEED_LIST || 0);
const FEED_MAGAZINE = Number(process.env.RC2_ASTRA_FEED_MAGAZINE || 0);
const FEED_PAG_OK = Number(process.env.RC2_ASTRA_FEED_PAGINATE_OK || 0);
const FEED_PAG_CANCEL = Number(process.env.RC2_ASTRA_FEED_PAGINATE_CANCEL || 0);
const HASHES_LIST = String(process.env.RC2_ASTRA_HASHES_LIST || '').split(',').filter(Boolean);
const HASHES_MAGAZINE = String(process.env.RC2_ASTRA_HASHES_MAGAZINE || '').split(',').filter(Boolean);
const HASHES_PAG_OK = String(process.env.RC2_ASTRA_HASHES_PAGINATE_OK || '').split(',').filter(Boolean);
const HASHES_PAG_CANCEL = String(process.env.RC2_ASTRA_HASHES_PAGINATE_CANCEL || '').split(',').filter(Boolean);
const RTL_USERNAME = process.env.RC2_ASTRA_RTL_USERNAME || '';
const RTL_PASSWORD = process.env.RC2_ASTRA_RTL_PASSWORD || '';
const FEED_RTL = Number(process.env.RC2_ASTRA_FEED_RTL || 0);
const HASHES_RTL = String(process.env.RC2_ASTRA_HASHES_RTL || '').split(',').filter(Boolean);
const CHROME = process.env.CHROME_PATH || '/usr/bin/chromium';
const EVIDENCE_DIR = path.resolve(process.env.RC2_ASTRA_EVIDENCE_DIR || path.join(process.cwd(), 'rc2-astra-evidence'));
fs.mkdirSync(EVIDENCE_DIR, { recursive: true });

let runIdentity = {};
try { runIdentity = JSON.parse(fs.readFileSync(path.join(EVIDENCE_DIR, 'run-identity.json'), 'utf8')); } catch (e) { runIdentity = { ok: false, missing: true, error: String(e).slice(0, 200) }; }

const checks = [];
const failures = [];
const externalRequests = [];
const markReadResponses = [];
const feedResponses = [];
// Same encoding as canonical() in the external evidence pass. No decimal
// formatting, locale dependence or key-order dependence for numeric geometry.
function canonical(x) {
  if(typeof x==='number'){
    if(!Number.isFinite(x)) throw new Error('nonfinite sample');
    const b=Buffer.alloc(8); b.writeDoubleBE(x===0?0:x);
    return ['n',b.toString('hex')];
  }
  if(Array.isArray(x)) return ['a',x.map(canonical)];
  if(x && typeof x==='object') return ['o',Object.keys(x).sort().map(k=>[k,canonical(x[k])])];
  if(x===undefined) throw new Error('missing sample field');
  return x;
}
const frameDigest=x=>createHash('sha256').update(JSON.stringify(canonical(x))).digest('hex');
let currentLabel='global';
function check(name, cond, detail, optional=false, frames=[]) {
  checks.push({ label:currentLabel, name, pass: !!cond, detail, optional: !!optional, frames });
  console.log((cond ? 'PASS ' : (optional ? 'INFO ' : 'FAIL ')) + name + (cond ? '' : ' :: ' + JSON.stringify(detail)));
}
function sleep(ms) { return new Promise((resolve) => setTimeout(resolve, ms)); }
function parseRgb(s) { const m = (s || '').match(/rgba?\((\d+),\s*(\d+),\s*(\d+)/); return m ? [Number(m[1]), Number(m[2]), Number(m[3])] : null; }
function pixelAt(png, x, y) { const xi = Math.round(x), yi = Math.round(y); if (xi < 0 || yi < 0 || xi >= png.width || yi >= png.height) return null; const i = (png.width * yi + xi) * 4; return [png.data[i], png.data[i + 1], png.data[i + 2], png.data[i + 3]]; }
function colorDist(a, b) { if (!a || !b) return null; return Math.round(Math.sqrt((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2)); }
function inViewport(r, w, h) {
  if (!r) return false;
  const rw = r.w ?? r.width;
  const rh = r.h ?? r.height;
  return rw > 1 && rh > 1 && r.x >= -0.5 && r.y >= -0.5 && r.x + rw <= w + 1 && r.y + rh <= h + 1;
}
function isPageTwo(url, feedId) {
  const u = new URL(url);
  return u.origin === BASE && u.pathname.replace(/\/$/, '') === `/reader/feed/${feedId}` &&
    u.searchParams.getAll('page').length === 1 && u.searchParams.get('page') === '2';
}
function requireGate(condition, message) {
  if (!condition) throw new Error(`page 2: ${message}`);
}
function armPage2Gate(ctx, spec) {
  const proof = { label: spec.label, feed_id: spec.feedId, page: 2, source_hash: spec.hashes[5],
    target_hash: spec.hashes[6], page_hashes: spec.hashes.slice(6, 12), hits: 0, released: false };
  let resolve;
  const hold = new Promise(done => { resolve = done; });
  ctx.__page2Gate = { proof, hold, resolve, requests: new Set() };
  result.page2_gates.push(proof);
  ctx.on('requestfailed', request => ctx.__page2Gate.requests.delete(request));
}
async function blockExternal(ctx) {
  await ctx.route('**/*', async (route) => {
    const url = route.request().url();
    if (/\/favicon\.ico(\?|$)/.test(url)) return route.fulfill({ status: 204, body: '' });
    if (url.startsWith(BASE + '/') || url === BASE) {
      const gate = ctx.__page2Gate;
      if (gate && !gate.proof.released && isPageTwo(url, gate.proof.feed_id)) {
        const request = route.request();
        if (request.method() !== 'GET') return route.abort();
        gate.proof.url = url.slice(BASE.length);
        gate.proof.hits++;
        gate.requests.add(request);
        // All matching retries wait as well. A failed scenario aborts, never auto-releases.
        if (!await gate.hold || !gate.requests.has(request)) return route.abort().catch(() => {});
      }
      return route.continue();
    }
    externalRequests.push(url);
    return route.abort();
  });
}
async function initialSecondPage(page) {
  const gate = page.context().__page2Gate;
  if (!gate) return;
  const p = gate.proof;
  // Separate authenticated API read, never passed to reader JS or its collection.
  const response = await page.request.get(`${BASE}/reader/feed/${p.feed_id}?page=2&order=newest&read_filter=all`,
    { timeout: 5000, maxRedirects: 0 });
  requireGate(response.status() === 200 && isPageTwo(response.url(), p.feed_id), 'initial GET failed');
  const data = await response.json();
  p.initial = data.stories.map(({ story_hash, read_status }) => ({ story_hash, read_status }));
  requireGate(p.initial.length === 6 && p.page_hashes.every((h,i) => p.initial[i].story_hash === h && p.initial[i].read_status === 0), 'wrong initial page');
  // The List scenario exercises other controls for longer than the default
  // 15s AJAX timeout. Extend only the synthetic held GET, never the 10s focus timer.
  await page.evaluate(id => {
    $.ajaxPrefilter(options => {
      const u = new URL(options.url, location.href);
      const pageNumber = u.searchParams.get('page') || new URLSearchParams(options.data).get('page');
      if (u.origin === location.origin && u.pathname.replace(/\/$/, '') === `/reader/feed/${id}` &&
          pageNumber === '2' && options.type.toUpperCase() === 'GET') options.timeout = 120000;
    });
  }, p.feed_id);
}
async function paginate(page, hashes, cancel = false) {
  const gate = page.context().__page2Gate;
  const p = gate.proof;
  const target = p.target_hash;
  const held = () => gate.requests.size > 0 && !p.released && !feedResponses.some(r =>
    r.label === p.label && r.feed_id === p.feed_id && r.page === 2);
  const button = page.locator('#story_titles .NB-story-title.NB-selected + .NB-story-detail .NB-story-mobile-next:visible');
  await button.evaluate(el => el.focus({preventScroll:true}));
  p.source_frame=(await capture(page,p.label==='list'?'list-text-open.png':null,5,'article','source')).id;
  const before = await rowState(page);
  p.before = { hash: before.selected_hash, loaded: await storyLoaded(page, target),
    count: await page.evaluate(() => NEWSBLUR.assets.stories.length), pending: before.focus_handoff_pending };
  requireGate(!p.before.loaded && p.before.count === 6 && !p.before.pending && p.before.hash === p.source_hash &&
    before.active_element?.story_hash === p.source_hash && before.active_element.in_mobile_bar, 'incorrect state before Enter');
  await page.keyboard.press('Enter');
  const deadline = Date.now() + 5000;
  while (!held() && Date.now() < deadline) await sleep(40);
  await page.waitForTimeout(100);
  const waiting = await rowState(page);
  p.waiting = { loaded: await storyLoaded(page,target), hash: waiting.selected_hash, pending: waiting.focus_handoff_pending,
    from: waiting.focus_from, focus: waiting.active_element?.story_hash, held: held() };
  requireGate(p.waiting.held && !p.waiting.loaded && p.waiting.pending && p.waiting.hash === p.source_hash &&
    p.waiting.from === p.source_hash && p.waiting.focus === p.source_hash && waiting.active_element.in_mobile_bar, 'no live pending request');
  let chosen;
  if (cancel) {
    chosen = await page.locator(`#story_titles .NB-story-title-container[data-nb-story-hash="${hashes[1]}"] a.story_title`).elementHandle();
    await chosen.focus();
    const state = await rowState(page);
    p.cancelled = { hash: state.selected_hash, pending: state.focus_handoff_pending, reason: state.focus_cancel_reason,
      focus: state.active_element?.story_hash, loaded: await storyLoaded(page,target), held: held() };
    requireGate(p.cancelled.held && !p.cancelled.loaded && !p.cancelled.pending && state.selected_hash === p.source_hash &&
      ['user_input','focus_moved'].includes(p.cancelled.reason) && p.cancelled.focus === hashes[1] &&
      await chosen.evaluate(el => el === document.activeElement), 'focus did not cancel while held');
  }
  requireGate(held(), 'lost held request');
  const inflight = new Set(gate.requests);
  const arrived = page.waitForResponse(r => inflight.has(r.request()) && isPageTwo(r.url(),p.feed_id), { timeout: 8000 });
  p.released = true;
  gate.resolve(true);
  const response = await arrived;
  const body = await response.json();
  p.response = { status: response.status(), url: response.url().slice(BASE.length),
    hashes: body.stories.map(s => s.story_hash), read_status: body.stories.map(s => s.read_status) };
  requireGate(p.response.status === 200 && p.response.hashes.length === 6 && p.page_hashes.every((h,i) =>
    p.response.hashes[i] === h && p.response.read_status[i] === 0), 'wrong real second page');
  await waitForDetail(page,target);
  const mark = await waitForMarkRead(target);
  await page.waitForTimeout(400);
  const after = await rowState(page);
  const active = after.active_element;
  // The reader reveals the replacement bar before handing over focus. Measure
  // without scrolling or a trial click, either of which could hide a regression.
  const bar = after.bar_rect, sr = after.scroller_rect;
  const contained = r => !!r && !!sr && inViewport(r, after.viewport.w, after.viewport.h) &&
    r.x >= sr.x - 1 && r.right <= sr.right + 1 && r.y >= sr.y - 1 && r.bottom <= sr.bottom + 1;
  const controlVisible = after.bar_visible && contained(bar) && contained(after.back_rect) && contained(after.next_rect);
  p.after = { hash: after.selected_hash, focus: active?.story_hash, tag: active?.tag, bar: active?.in_mobile_bar,
    controls: after.controls,
    visible: controlVisible, actionable: after.next_actionable, pending: after.focus_handoff_pending,
    geometry: { bar, back: after.back_rect, next: after.next_rect, scroller: sr, viewport: after.viewport },
    reason: after.focus_cancel_reason, same_element: cancel ? await chosen.evaluate(el => el === document.activeElement) :
      await button.evaluate(el => el === document.activeElement), mark_code: mark?.response_code };
  const focusOk = cancel ? active?.tag === 'A' && active.story_hash === hashes[1] && !active.in_mobile_bar && p.after.reason === p.cancelled.reason :
    active?.tag === 'BUTTON' && active.story_hash === target && active.in_mobile_bar && p.after.visible &&
    p.after.actionable && after.controls.next.usable && after.controls.back.usable && p.after.reason === 'completed';
  const passed = after.selected_hash === target && after.active_story === target && after.detail_text?.includes('RC2_ASTRA_FULLTEXT_' + target) &&
    !p.after.pending && p.after.same_element && focusOk && !!mark && after.story_view === 'text' && after.layout.includes('NB-layout-list');
  // Preserve the actual failing frame and the remaining scenario evidence. A
  // failed check is mandatory and also independently rejected by gate_ok.
  check(`${p.label}: exact held request, response and focus`, passed, p, false, [p.source_frame]);
  if (!passed) await page.screenshot({ path: path.join(EVIDENCE_DIR, `gate-failure-${p.label}.png`) });
  return after;
}
function track(page, label) {
  page.bundleResponses = new Map();
  page.imageResponses = new Map();
  page.on('response', r => {
    if (r.url().startsWith(BASE + '/media/')) {
      const url = new URL(r.url()).pathname;
      if (/^\/media\/(embed|img|\/img)\//.test(url)) page.imageResponses.set(url,r);
    }
    if (['script', 'stylesheet'].includes(r.request().resourceType()) && r.url().startsWith(BASE + '/')) {
      page.bundleResponses.set(new URL(r.url()).pathname, r);
    }
  });
  page.on('pageerror', (e) => failures.push({ label, kind: 'pageerror', text: String(e).slice(0, 500) }));
  page.on('console', (m) => {
    if (m.type() !== 'error') return;
    const text = m.text();
    if (/Failed to load resource|net::ERR|ERR_/.test(text)) return;
    failures.push({ label, kind: 'console', text: text.slice(0, 300) });
  });
  page.on('requestfailed', (r) => { const u = r.url(); if (u.startsWith(BASE) && /\.(js|css)(\?|$)/.test(u)) failures.push({ label, kind: 'requestfailed', url: u, error: r.failure()?.errorText }); });
  page.on('response', async (r) => {
    if (!r.url().includes('/reader/feed/') || r.request().method() !== 'GET') return;
    let parsed = null;
    try { parsed = new URL(r.url()); } catch (e) { return; }
    const match = parsed.origin === BASE && parsed.pathname.match(/^\/reader\/feed\/(\d+)\/?$/);
    if (!match) return;
    let body = null;
    try { body = await r.json(); } catch (e) {}
    const stories = Array.isArray(body && body.stories)
      ? body.stories.map((story) => ({ story_hash: story.story_hash, read_status: story.read_status, timestamp:Number(story.story_timestamp) }))
      : [];
    feedResponses.push({
      label,
      feed_id: Number(match[1]),
      page: Number(parsed.searchParams.get('page') || 1),
      status: r.status(),
      url: r.url().replace(BASE, ''),
      stories
    });
  });
  page.on('response', async (r) => {
    if (!r.url().includes('mark_story_hashes_as_read')) return;
    let requestHashes = [];
    try {
      const params = new URLSearchParams(r.request().postData() || '');
      requestHashes = [...params.getAll('story_hash'), ...params.getAll('story_hash[]')];
    } catch (e) {}
    let body = null;
    try { body = await r.json(); } catch (e) {}
    markReadResponses.push({
      label, status: r.status(), url: r.url().replace(BASE, ''),
      request_hashes: requestHashes,
      response_code: body && body.code,
      response_hashes: (body && body.story_hashes) || []
    });
  });
  page.on('response', (r) => { if (r.url().startsWith(BASE) && r.status() >= 400) failures.push({ label, kind: 'http', status: r.status(), url: new URL(r.url()).pathname }); });
}
async function login(page, username, password) {
  await page.goto(BASE + '/', { waitUntil: 'domcontentloaded', timeout: 60000 });
  if (await page.locator('input[name="login-username"]').count()) {
    await page.fill('input[name="login-username"]', username);
    await page.fill('input[name="login-password"]', password);
    await page.locator('input[name="login-password"]').press('Enter');
  }
  await page.waitForFunction(() => window.NEWSBLUR && NEWSBLUR.reader && NEWSBLUR.assets && NEWSBLUR.assets.feeds && NEWSBLUR.assets.feeds.length > 0 && NEWSBLUR.Globals && NEWSBLUR.Globals.user_id, null, { timeout: 60000 });
  await page.waitForTimeout(700);
}
async function openFeed(page, feedId) {
  await page.evaluate((id) => NEWSBLUR.reader.open_feed(id, { force: true }), feedId);
  await page.waitForFunction((id) => NEWSBLUR.reader.active_feed === id && NEWSBLUR.assets.stories.length >= 5, feedId, { timeout: 30000 });
  await page.waitForSelector('#story_titles .NB-story-title', { timeout: 30000 });
  await page.waitForTimeout(800);
}
async function openMore(page) {
  await page.locator('.NB-toolbar-more:visible').first().tap();
  const panel = page.locator('#NB-mobile-sheet.NB-sheet-visible .NB-sheet-panel');
  await panel.waitFor({ state: 'visible', timeout: 5000 });
  // The visible class starts the transition. Observe its end without waiting
  // for a fitting box: a stable panel outside the viewport must still fail.
  return panel.evaluate(async el => {
    const start = performance.now();
    let previous = null;
    while (performance.now() - start < 3000) {
      await new Promise(resolve => requestAnimationFrame(resolve));
      const { x, y, width, height } = el.getBoundingClientRect();
      const transform = getComputedStyle(el).transform;
      if (!el.closest('#NB-mobile-sheet.NB-sheet-visible') || !el.checkVisibility({checkOpacity:true, checkVisibilityCSS:true}) ||
          el.getAnimations().some(a => a.pending || a.playState !== 'finished') ||
          (transform !== 'none' && !new DOMMatrixReadOnly(transform).isIdentity)) {
        previous = null;
        continue;
      }
      const box = { x, y, width, height };
      if (previous && Object.keys(box).every(k => previous[k] === box[k])) {
        return { previous, box, transform, elapsedMs:performance.now()-start };
      }
      previous = box;
    }
    throw new Error('More panel did not settle');
  });
}
async function tapMore(page, attr, value) {
  await openMore(page);
  await page.locator(`#NB-mobile-sheet [${attr}="${value}"]`).tap();
  await page.waitForTimeout(850);
}
async function forceNonTargetViaMore(page) {
  const before = await page.evaluate(() => ({ layout: document.querySelector('#story_titles')?.className || '', view: NEWSBLUR.reader.story_view }));
  await tapMore(page, 'data-sheet-layout', 'grid');
  await page.waitForFunction(() => (document.querySelector('#story_titles')?.className || '').includes('NB-layout-grid'), null, { timeout: 8000 });
  await page.waitForTimeout(450);
  await tapMore(page, 'data-sheet-view', 'feed');
  await page.waitForFunction(() => NEWSBLUR.reader.story_view === 'feed', null, { timeout: 8000 });
  await page.waitForTimeout(350);
  const after = await page.evaluate(() => ({ layout: document.querySelector('#story_titles')?.className || '', view: NEWSBLUR.reader.story_view }));
  return { before, after };
}
async function switchViaMoreToTarget(page, layout) {
  await tapMore(page, 'data-sheet-layout', layout);
  await page.waitForFunction((l) => (document.querySelector('#story_titles')?.className || '').includes('NB-layout-' + l), layout, { timeout: 8000 });
  await page.waitForTimeout(450);
  await tapMore(page, 'data-sheet-view', 'text');
  await page.waitForFunction(() => NEWSBLUR.reader.story_view === 'text', null, { timeout: 8000 });
  await page.waitForTimeout(450);
  return page.evaluate(() => ({ layout: document.querySelector('#story_titles')?.className || '', view: NEWSBLUR.reader.story_view }));
}
async function setTheme(page, dark) {
  await page.evaluate((d) => NEWSBLUR.reader.switch_theme(d ? 'dark' : 'light'), dark);
  await page.waitForFunction((d) => document.body.classList.contains('NB-dark') === d, dark, { timeout: 8000 }).catch(() => {});
  await page.waitForTimeout(400);
}
async function rowState(page) {
  return page.evaluate(() => {
    const scroller = document.querySelector('#story_titles');
    const sr = scroller.getBoundingClientRect();
    const sel = document.querySelector('#story_titles .NB-story-title.NB-selected');
    const detail = document.querySelector('#story_titles .NB-story-title.NB-selected + .NB-story-detail .NB-feed-story');
    const bar = document.querySelector('#story_titles .NB-story-title.NB-selected + .NB-story-detail .NB-story-mobile-bar');
    const back = bar ? bar.querySelector('.NB-story-mobile-back') : null;
    const next = bar ? bar.querySelector('.NB-story-mobile-next') : null;
    const feedbar = document.querySelector('.NB-feedbar');
    const rect = (el) => { if (!el) return null; const r = el.getBoundingClientRect(); return { x: +r.x.toFixed(1), y: +r.y.toFixed(1), w: +r.width.toFixed(1), h: +r.height.toFixed(1), right: +(r.x + r.width).toFixed(1), bottom: +(r.y + r.height).toFixed(1) }; };
    const visible = (el) => !!el && el.getClientRects().length > 0 && el.getBoundingClientRect().width > 1 && el.getBoundingClientRect().height > 1;
    const selRect = sel ? sel.getBoundingClientRect() : null;
    const ae = document.activeElement;
    const identify = el => el && `${el.tagName}#${el.id}.${Array.from(el.classList).join('.')}`.slice(0,140);
    const control = el => {
      if (!el) return { usable:false };
      const r = el.getBoundingClientRect();
      const enabled = !el.matches(':disabled,[aria-disabled="true"]') && !el.closest('[inert]');
      const displayed = el.checkVisibility({ checkOpacity:true, checkVisibilityCSS:true });
      const points = [[.5,.5],[.25,.25],[.75,.25],[.25,.75],[.75,.75]].map(([u,v]) => {
        const x = r.left + r.width*u, y = r.top + r.height*v;
        const hit = document.elementFromPoint(x,y);
        return { x, y, owned: el.contains(hit), hit: identify(hit), stack: document.elementsFromPoint(x,y).slice(0,4).map(identify) };
      });
      return { enabled, displayed, focused: ae === el, points, owner:identify(el), left:r.left, top:r.top, width:r.width, height:r.height,
        usable: enabled && displayed && r.width >= 44 && r.height >= 44 && points.every(p => p.owned) };
    };
    const ask = document.querySelector('#NB-rail .NB-reader-ask');
    const controls = { next:control(next), back:control(back), ask:control(ask), ask_rect:rect(ask),
      rail:rect(document.querySelector('#NB-rail')), scrollHeight:scroller.scrollHeight, clientHeight:scroller.clientHeight };
    return {
      controls, next_actionable: controls.next.focused && controls.next.usable,
      layout: document.querySelector('#story_titles')?.className || '',
      story_view: NEWSBLUR.reader.story_view,
      active_story: NEWSBLUR.reader.active_story ? NEWSBLUR.reader.active_story.get('story_hash') : null,
      selected_hash: sel ? sel.closest('.NB-story-title-container')?.getAttribute('data-nb-story-hash') : null,
      selected_count: document.querySelectorAll('#story_titles .NB-story-title.NB-selected').length,
      selected_visible: !!selRect && selRect.height > 1 && getComputedStyle(sel).display !== 'none',
      detail_present: !!detail,
      detail_text: detail ? (detail.querySelector('.NB-feed-story-content')?.innerText || '').slice(0, 220) : null,
      bar_present: !!bar, bar_visible: visible(bar), bar_display: bar ? getComputedStyle(bar).display : null,
      bar_rect: rect(bar), back_visible: visible(back), back_rect: rect(back), next_visible: visible(next), next_rect: rect(next),
      scroller_rect: rect(scroller),
      feedbar_visible: visible(feedbar), feedbar_rect: rect(feedbar),
      north_hidden: !!(NEWSBLUR.reader?.layout?.rightLayout?.state?.north?.isHidden),
      body_chrome: document.body.classList.contains('NB-mobile-story-chrome'),
      focus_handoff_pending: !!(NEWSBLUR.reader?.flags?.mobile_story_focus_handoff),
      focus_from: NEWSBLUR.reader?.flags?.mobile_story_focus_handoff?.from_hash,
      focus_cancel_reason: NEWSBLUR.reader?.flags?.mobile_story_focus_cancel_reason || '',
      scroll_top: scroller.scrollTop,
      active_element: ae ? { tag: ae.tagName, cls: ae.className, text: (ae.innerText || '').trim().slice(0, 40), story_hash: ae.closest?.('.NB-story-title-container')?.getAttribute('data-nb-story-hash') || null, in_mobile_bar: !!ae.closest?.('.NB-story-mobile-bar') } : null,
      reading_lines: detail ? (() => {
        const lines = [];
        for (const selector of ['.NB-feed-story-title','.NB-feed-story-content p','.NB-feed-story-date-line','.NB-feed-story-date']) {
          for (const el of detail.querySelectorAll(selector)) {
            const walker=document.createTreeWalker(el,NodeFilter.SHOW_TEXT);
            for(let node; (node=walker.nextNode());) {
              if(!node.textContent.trim()) continue;
              const range=document.createRange(); range.selectNodeContents(node);
              for(const r of range.getClientRects()) if(r.width&&r.height) lines.push({kind:selector,text:node.textContent.trim().slice(0,120),
                x:r.left,y:r.top,right:r.right,bottom:r.bottom,height:r.height,clip_top:Math.max(0,sr.top-r.top),clip_bottom:Math.max(0,r.bottom-sr.bottom)});
            }
          }
        }
        return lines;
      })() : [],
      overflow: document.documentElement.scrollWidth - innerWidth,
      viewport: { w: innerWidth, h: innerHeight }
    };
  });
}
// One immutable observation per frame. All rects are physical CSS pixels
// [left,top,right,bottom]. Keep raw range and ancestor clips: subtracting the
// rail before testing collisions would make every intersection zero by design.
function observeFrame({hash, mode, negative=false}) {
  const sc=document.querySelector('#story_titles'), reader=NEWSBLUR.reader;
  const rect=r=>[r.left,r.top,r.right,r.bottom];
  const visible=el=>el?.checkVisibility({checkOpacity:true,checkVisibilityCSS:true}) && el.getClientRects().length;
  const box=el=>visible(el) ? rect(el.getBoundingClientRect()) : null;
  const rowHash=el=>el?.closest('.NB-story-title-container')?.dataset.nbStoryHash || null;
  const target=sc.querySelector(`[data-nb-story-hash="${hash}"]`);
  const selected=[...sc.querySelectorAll('.NB-story-title.NB-selected')].map(rowHash);
  const detail=sc.querySelector('.NB-story-title.NB-selected + .NB-story-detail .NB-feed-story');
  const barEl=detail?.querySelector('.NB-story-mobile-bar'),bar=box(barEl);
  const viewport=[0,0,innerWidth,innerHeight];
  const rail=box(document.querySelector('#NB-rail'));
  const focus=document.activeElement;
  const sr=sc.getBoundingClientRect(),l=sr.left+sc.clientLeft,t=sr.top+sc.clientTop;
  const frame={viewport,client:[l,t,l+sc.clientWidth,t+sc.clientHeight],feed:Number(reader.active_feed),layout:[...sc.classList].find(x=>/^NB-layout-(grid|magazine|list|split)$/.test(x)),
    direction:getComputedStyle(document.documentElement).direction,view:reader.story_view,selected,
    active:reader.active_story?.get('story_hash')||null,detail:rowHash(detail),row:rowHash(target),
    target:box(target),scroller:box(sc),scrollTop:sc.scrollTop,scrollHeight:sc.scrollHeight,clientHeight:sc.clientHeight,
    rail,bar,feedbar:box(document.querySelector('.NB-feedbar')),sheet:box(document.querySelector('#NB-mobile-sheet.NB-sheet-visible .NB-sheet-panel')),
    more:box([...document.querySelectorAll('.NB-toolbar-more')].find(visible)),
    toggle:box([...document.querySelectorAll('.NB-toolbar-layout-toggle')].find(visible)),
    actions:['back','next'].map(name=>box(barEl?.querySelector(`.NB-story-mobile-${name}`))),
    dark:document.body.classList.contains('NB-dark'),focus:[focus.tagName,rowHash(focus),focus.matches('.NB-story-mobile-next')],
    pending:!!reader.flags.mobile_story_focus_handoff};
  if (!mode) return frame;
  frame.domRows=[...sc.querySelectorAll('.NB-story-title-container[data-nb-story-hash]')].map(rowHash);
  const root=document.documentElement, rootStyle=getComputedStyle(root), body=document.body;
  // The viewport already represents root overflow and propagated body overflow.
  const viewportBody=rootStyle.overflowX==='visible'&&rootStyle.overflowY==='visible'&&
    rootStyle.contain==='none'&&getComputedStyle(body).contain==='none';
  const clips=(el,owners)=>{
    const list=[];
    for(let e=el;e&&e!==root;e=e.parentElement){
      if(e===body&&viewportBody) continue;
      const s=getComputedStyle(e), r=e.getBoundingClientRect();
      if(s.display==='inline'||s.display==='contents') continue;
      const x=s.overflowX!=='visible', y=s.overflowY!=='visible';
      if (!x&&!y&&e!==sc) continue;
      const l=r.left+e.clientLeft,t=r.top+e.clientTop;
      list.push([e===sc?'scroller':'ancestor',x||e===sc,y||e===sc,[l,t,l+e.clientWidth,t+e.clientHeight]]);
      if(owners) owners.push({tag:e.tagName,id:e.id,classes:[...e.classList],overflow:[s.overflowX,s.overflowY]});
    }
    return list;
  };
  const clip=(r,chain)=>chain.reduce(([l,t,u,b],[,x,y,q])=>[x?Math.max(l,q[0]):l,y?Math.max(t,q[1]):t,
    x?Math.min(u,q[2]):u,y?Math.min(b,q[3]):b],r);
  const crop=(r,chain)=>clip(r,[['viewport',true,true,viewport],...chain]);
  const positive=r=>r[2]>r[0] && r[3]>r[1];
  const overlap=(r,q)=>q && positive(clip(r,[['',true,true,q]]));
  const path=el=>{
    const ids=[];
    for(let e=el;e?.parentElement;e=e.parentElement) ids.unshift([...e.parentElement.children].indexOf(e));
    return ids.join('/');
  };
  const hits=(r,points)=>points.map(([u,v])=>{
    const x=r[0]+(r[2]-r[0])*u,y=r[1]+(r[3]-r[1])*v;
    return [x,y,path(document.elementFromPoint(x,y))];
  });
  const own=(id,points)=>points.every(([, ,p])=>p===id||p.startsWith(id+'/'));
  const five=[[.5,.5],[.25,.25],[.75,.25],[.25,.75],[.75,.75]];
  frame.paging=bar ? ['back','next'].map(name=>{
    const el=barEl.querySelector(`button.NB-story-mobile-${name}`),r=box(el);
    if(!r) throw new Error('invisible paging button');
    return {name,rect:r,owner:path(el),points:hits(r,five),enabled:el.matches(':enabled')&&!el.closest('[inert]'),focused:el===focus};
  }) : [];
  const asks=[...document.querySelectorAll('#NB-rail .NB-reader-ask')];
  const clipOwners=[];
  const ask=asks[0], ar=box(ask), chain=clips(ask,clipOwners), owner=ask ? path(ask) : null;
  const raw=ask ? rect(ask.getBoundingClientRect()) : null, visibleRect=ar ? crop(ar,chain) : null;
  const tab=ask?.tabIndex ?? null, enabled=!!ask?.matches('button.NB-ai-ask:enabled')&&
    !ask.closest('[inert],[aria-disabled="true"]');
  const points=ar ? hits(ar,five) : [];
  const failed=[];
  if(asks.length!==1) failed.push('count');
  if(!ar || !positive(ar)) failed.push('visible');
  if(!rail || !positive(rail)) failed.push('rail-visible');
  if(ask && !enabled) failed.push('enabled');
  if(ask && tab<0) failed.push('tab-index');
  if(ar && Math.min(ar[2]-ar[0],ar[3]-ar[1])<44) failed.push('minimum-size');
  if(ar && String(visibleRect)!==String(ar)) failed.push('viewport-or-ancestor-clip');
  if(ar && rail && String(clip(ar,[['rail',true,true,rail]]))!==String(ar)) failed.push('rail-containment');
  if(ar && !own(owner,points)) failed.push('five-point-ownership');
  if((!negative && failed.length) || asks.length!==1 || !ar || !rail) {
    return {askFailure:{failed,count:asks.length,viewport,rail,raw,visible:visibleRect,clips:chain,clipOwners,enabled,tab,owner,points}};
  }
  frame.ask={rect:ar,clips:chain,owner,tab,enabled,points};
  frame.scrollClips=clips(sc);
  const bounds=crop(viewport,frame.scrollClips);
  if(overlap(bounds,rail)){
    if(rail[2]-rail[0]>rail[3]-rail[1] && rail[3]>=innerHeight-1) bounds[3]=Math.min(bounds[3],rail[1]);
    else if(rail[3]-rail[1]>rail[2]-rail[0]&&rail[0]<=bounds[0]) bounds[0]=Math.max(bounds[0],rail[2]);
    else if(rail[3]-rail[1]>rail[2]-rail[0]&&rail[2]>=bounds[2]) bounds[2]=Math.min(bounds[2],rail[0]);
  }
  if(overlap(bounds,bar)&&bar[1]<=bounds[1]+1) bounds[1]=Math.max(bounds[1],bar[3]);
  frame.safe=bounds;
  frame.blocks=[]; frame.inventory=[];
  const anchor=['resize','title'].includes(mode) ? reader.inline_reading_anchor : null;
  if(anchor) frame.cycle={generation:reader.inline_generation,phase:reader.inline_locked?reader.inline_cycle:null};
  const articleBlocks=[...(detail?.querySelectorAll('.NB-feed-story-title,.NB-feed-story-content p')||[])];
  const kinds={title:'.NB-story-title .NB-storytitles-title',preview:'.NB-story-title .NB-storytitles-content-preview',
    date:'.NB-story-title .story_date',headline:'.NB-story-detail .NB-feed-story-title',
    published:'.NB-story-detail .NB-feed-story-date',body:'.NB-story-detail .NB-feed-story-content p'};
  // Independent census: walk all elements in document order, including hidden
  // or wholly clipped ones. Measure individual characters, not the line pass's
  // range unions. A missing visible element or run leaves unmatched glyphs.
  const elements=document.createTreeWalker(sc,NodeFilter.SHOW_ELEMENT);
  const tags=[['NB-storytitles-title','title'],['NB-storytitles-content-preview','preview'],['story_date','date'],
    ['NB-feed-story-title','headline'],['NB-feed-story-date','published']];
  for(let el;(el=elements.nextNode());){
    const kind=tags.find(([cls])=>el.classList.contains(cls))?.[1] ||
      (el.tagName==='P'&&el.closest('.NB-feed-story-content')?'body':null);
    if(!kind || !rowHash(el)) continue;
    const item={owner:path(el),hash:rowHash(el),kind,text:el.textContent,index:articleBlocks.indexOf(el),box:box(el),glyphs:[]};
    frame.inventory.push(item);
    if(!visible(el)) continue;
    const nodes=document.createNodeIterator(el,NodeFilter.SHOW_TEXT),g=document.createRange();
    let base=0;
    for(let n;(n=nodes.nextNode());base+=n.length){
      if(!visible(n.parentElement)||!n.data.trim()) continue;
      const chain=clips(n.parentElement);
      g.selectNodeContents(n);
      if(!positive(crop(rect(g.getBoundingClientRect()),chain))) continue;
      for(let i=0;i<n.length;i++){
        if(!n.data[i].trim()) continue;
        g.setStart(n,i);g.setEnd(n,i+1);
        const raw=rect(g.getBoundingClientRect()),q=crop(raw,chain);
        if(!positive(q)) continue;
        item.glyphs.push([base+i,raw,q,hits(q,[[.5,.5]])[0]]);
      }
    }
  }
  const seen=new Set();
  for(const [kind,selector] of Object.entries(kinds)) for(const el of sc.querySelectorAll(selector)){
    if(!visible(el)) continue;
    const block={kind,hash:rowHash(el),index:articleBlocks.indexOf(el),owner:path(el),text:el.textContent,lines:[]};
    const walker=document.createTreeWalker(el,NodeFilter.SHOW_TEXT),range=document.createRange();
    let start=0;
    for(let node;(node=walker.nextNode());start+=node.length){
      if(!node.data.trim()||!visible(node.parentElement)) continue;
      const chain=clips(node.parentElement);
      range.selectNodeContents(node);
      const char=document.createRange();
      const glyphAt=i=>{char.setStart(node,i);char.setEnd(node,i+1);return rect(char.getBoundingClientRect());};
      const physical=[];
      for(const r of range.getClientRects()){
        if(!r.width||!r.height) continue;
        const last=physical.at(-1);
        if(last&&last[1]<r.bottom&&last[3]>r.top){
          last[0]=Math.min(last[0],r.left); last[1]=Math.min(last[1],r.top);
          last[2]=Math.max(last[2],r.right); last[3]=Math.max(last[3],r.bottom);
        }else physical.push(rect(r));
      }
      for(const raw of physical){
        const painted=crop(raw,chain);
        if(!positive(painted)) continue;
        let lo=0,hi=node.length;
        while(lo<hi){const mid=(lo+hi)>>1;if(glyphAt(mid)[3]<=raw[1]) lo=mid+1;else hi=mid;}
        while(lo<node.length && (glyphAt(lo)[1]<raw[3]) &&
              (!node.data[lo].trim()||!positive(glyphAt(lo))||!overlap(raw,glyphAt(lo)))) lo++;
        if(lo===node.length || !overlap(raw,glyphAt(lo))) continue;
        if(!negative&&(overlap(painted,ar)||overlap(painted,rail))) throw new Error(`text underneath Ask/rail: ${kind}`);
        let end=lo+1;
        while(end<node.length && glyphAt(end)[1]<raw[3]) end++;
        const run=[];
        for(let i=lo;i<end;i++){
          if(!node.data[i].trim()) continue;
          const g=glyphAt(i),q=crop(g,chain);
          if(positive(q)) run.push([start+i,g,q,hits(q,[[.5,.5]])[0]]);
        }
        if(!run.length) continue;
        const points=hits(painted,[[.125,.5],[.5,.5],[.875,.5]]);
        const full=String(raw)===String(painted)&&String(clip(raw,[['',true,true,bounds]]))===String(raw)&&!overlap(raw,bar)&&!overlap(raw,rail)&&
          own(block.owner,points)&&run.every(([,g,q,p])=>String(g)===String(q)&&own(block.owner,[p]));
        const line={raw,clips:chain,painted,points,full,start:start+lo,end:start+end,character:start+lo,glyph:glyphAt(lo),
          interval:node.data.slice(lo,end),visible:run.map(([i])=>i),run};
        block.lines.push(line);
        if(full&&block.hash===hash&&(kind!=='body'||mode==='resize'||block.index===1)) seen.add(kind);
        if(anchor && anchor.block===block.index && anchor.offset>=start && anchor.offset<start+node.length){
          const glyph=glyphAt(anchor.offset-start);
          if(positive(glyph)&&overlap(glyph,raw)) frame.anchor={...anchor,glyph,rect:raw,relative:raw[1]-bounds[1],
            full,status:reader.inline_restore_status||'initial',busy:!!reader.inline_pending};
        }
      }
    }
    if(block.lines.length) frame.blocks.push(block);
  }
  const required=mode==='row'?['title','preview','date']:mode==='resize'?['body']:mode==='title'?['headline']:['headline','published','body'];
  const missing=required.filter(k=>!seen.has(k));
  if(!negative && missing.length){
    const ranges=missing.flatMap(kind=>[...sc.querySelectorAll(kinds[kind])]
      .filter(el=>rowHash(el)===hash && (kind!=='body'||mode==='resize'||articleBlocks.indexOf(el)===1))
      .slice(0,2).map(el=>{
        const range=document.createRange(),clipOwners=[];
        range.selectNodeContents(el);
        const chain=clips(el,clipOwners);
        return {kind,index:articleBlocks.indexOf(el),owner:path(el),box:box(el),clipOwners,clips:chain,
          lines:[...range.getClientRects()].filter(r=>r.width&&r.height).slice(0,8).map(r=>{
            const raw=rect(r),painted=crop(raw,chain);
            return {raw,painted:positive(painted)?painted:null,rail:!!overlap(raw,rail),bar:!!overlap(raw,bar),
              hits:positive(painted)?hits(painted,[[.125,.5],[.5,.5],[.875,.5]]):[]};
          })};
      }));
    return {textFailure:{missing,seen:[...seen],viewport,client:frame.client,safe:bounds,rail,bar,
      scrollTop:frame.scrollTop,openingStory:!!reader.flags.opening_story,animating:$(sc).is(':animated'),
      selected,active:frame.active,pending:frame.pending,focus:frame.focus,domRows:frame.domRows,ranges}};
  }
  if(['resize','title'].includes(mode) && (!frame.anchor?.full||frame.anchor.busy||frame.anchor.hash!==hash||
      Math.abs(frame.anchor.relative-frame.anchor.y)>2)) throw new Error('lost reading position');
  return frame;
}

// Start at the actual adjacent rail link. With the drawer closed its legacy
// Ask must reject focus, even if the CSS transform leaves a nonzero box.
async function probeAsk(page,negative=false) {
  const prior=await page.evaluateHandle(()=>document.activeElement);
  const adjacent=await page.evaluate(()=>{
    const old=document.querySelector('.left-pane #NB-saved-searches button.NB-ai-ask');
    if(!old || !old.closest('[inert]') || document.body.classList.contains('NB-sidebar-open')) throw new Error('drawer focus leak');
    old.focus({preventScroll:true});
    if(old===document.activeElement) throw new Error('hidden Ask can take focus');
    const el=[...document.querySelectorAll('#NB-rail .NB-rail-items a[data-rail-action]')].find(e=>
      e.tabIndex>=0 && e.checkVisibility({checkOpacity:true,checkVisibilityCSS:true}) && e.getClientRects().length);
    el.focus({preventScroll:true});
    if(document.activeElement!==el) throw new Error('no real adjacent link');
    return el.dataset.railAction;
  });
  await page.keyboard.press('Shift+Tab');
  const reverse=await page.evaluate(()=>{
    const ids=[];
    for(let e=document.activeElement;e?.parentElement;e=e.parentElement) ids.unshift([...e.parentElement.children].indexOf(e));
    return document.activeElement.matches('#NB-rail .NB-reader-ask:focus-visible') ? ids.join('/') : null;
  });
  let fromCollapse=null;
  if(page.viewportSize().width===800){
    await page.keyboard.press('Shift+Tab');
    const previous=await page.evaluate(()=>document.activeElement.matches('#NB-rail button.NB-rail-collapse'));
    await page.keyboard.press('Tab');
    fromCollapse=previous && await page.evaluate(()=>document.activeElement.matches('#NB-rail .NB-reader-ask:focus-visible'));
    if(!fromCollapse) throw new Error('800px collapse → Ask Tab route failed');
  }
  await page.keyboard.press('Tab');
  const forward=await page.evaluate(()=>document.activeElement.dataset.railAction||null);
  const probe=await page.evaluate(previous=>{
    const ask=document.querySelector('#NB-rail .NB-reader-ask');
    const tab=ask.tabIndex;
    const ids=[];
    for(let e=ask;e?.parentElement;e=e.parentElement) ids.unshift([...e.parentElement.children].indexOf(e));
    if(previous===document.body) document.activeElement.blur(); else previous.focus({preventScroll:true});
    return {key:innerWidth===800?'Shift+Tab,Shift+Tab,Tab,Tab':'Shift+Tab,Tab',owner:ids.join('/'),tab,drawerInert:true,oldFocused:false,restored:document.activeElement===previous};
  },prior);
  await prior.dispose();
  if(!negative&&(reverse!==probe.owner||forward!==adjacent||probe.tab<0||!probe.restored)) throw new Error('Ask Tab or restoration failed');
  return {...probe,reverse,adjacent,forward,fromCollapse};
}

async function capture(page,file,index,mode='',stage=file?.replace('.png',''),bind=0) {
  const {label,feed_id,hashes}=page.scenario,hash=hashes[index];
  const spec={hash,mode};
  const observe=async (phase,negative=false)=>{
    const sample=await page.evaluate(observeFrame,{...spec,negative});
    if(sample.askFailure){
      page.scenario.ask_failure={stage,phase,mode,hash,...sample.askFailure};
      throw new Error(`unreachable Ask (${sample.askFailure.failed.join(', ')})`);
    }
    if(sample.textFailure){
      page.scenario.text_failure={stage,phase,mode,hash,...sample.textFailure};
      throw new Error(`missing visible target text ${hash}: ${sample.textFailure.missing.join(', ')}`);
    }
    return sample;
  };
  await page.evaluate(async()=>{await document.fonts.ready;});
  let before, stable=0, key='', since=0;
  const start=Date.now(), min=mode==='resize'?1300:300;
  while(Date.now()-start<9000){
    await page.waitForTimeout(85);
    if(Date.now()-start<min-200) continue;
    const sample=await observe('settle'), next=JSON.stringify(sample);
    if(next!==key){since=Date.now();stable=0;key=next;}
    if(++stable>=3 && Date.now()-since>=160 && Date.now()-start>=min){before=sample;break;}
  }
  if(!before || before.feed!==feed_id || before.row!==hash || before.pending) throw new Error(`unstable/wrong ${label}/${stage}`);
  const settled=Date.now();
  const bytes=file ? await page.screenshot({path:path.join(EVIDENCE_DIR,file)}) : null;
  const after=await observe('after-screenshot');
  if(JSON.stringify(after)!==key) throw new Error(`geometry changed during ${stage}`);
  let probe=null;
  if(mode){
    try { probe=await probeAsk(page); }
    catch(e){
      page.scenario.ask_failure={stage,phase:'keyboard',mode,hash,failed:[String(e.message || e).slice(0,200)],
        viewport:before.viewport,rail:before.rail,raw:before.ask.rect,visible:before.ask.rect,...before.ask};
      throw e;
    }
    if(JSON.stringify(await observe('after-keyboard'))!==key) throw new Error('probe changed frame');
  }
  const sha256=bytes ? createHash('sha256').update(bytes).digest('hex') : null;
  const meta={label,feed_id,hash,stage,mode,file,sha256,stable,quietMs:settled-since,elapsedMs:settled-start};
  const id=frameDigest([meta,before,probe]);
  result.frames.push({id,meta,before,after,probe});
  if(bind) for(const c of checks.slice(-bind)) c.frames.push(id);
  if(['list-paginate-success.png','paginate-ok.png','paginate-cancel.png'].includes(file)) {
    const gate=page.context().__page2Gate.proof;
    gate.after_frame=id;
    checks.find(c=>c.detail===gate).frames.push(id);
  }
  if(file==='list-more-800.png') result.sheet800.frame=id;
  if(file==='list-text-back.png' || file==='paginate-ok.png'){
    const cases=mode==='row'?['offscreen','stripe','tabindex']:['other-story','marker','second','no-title','no-body'];
    for(const variant of cases){
      // Measure a real changed DOM, including the new ranges, hits and census.
      // The undo closure keeps original child nodes and event handlers intact.
      const undo=await page.evaluateHandle(({variant,hash,donor,centres})=>{
        const row=document.querySelector(`#story_titles .NB-story-title-container[data-nb-story-hash="${hash}"]`);
        const saved=[];
        const replace=(el,text)=>{
          const old=[...el.childNodes]; saved.push(()=>el.replaceChildren(...old)); el.textContent=text;
        };
        const style=(el,prop,value)=>{
          const old=el.getAttribute('style'); saved.push(()=>old===null?el.removeAttribute('style'):el.setAttribute('style',old));
          el.style.setProperty(prop,value,'important');
        };
        const title=row.querySelector('.NB-feed-story-title'), body=row.querySelectorAll('.NB-feed-story-content p');
        if(variant==='other-story'){
          const other=document.querySelector(`#story_titles [data-nb-story-hash="${donor}"] .NB-storytitles-title`);
          replace(title,other.textContent); replace(body[0],body[0].textContent.replace(hash,donor));
        }else if(variant==='marker') replace(body[0],'RC2_ASTRA_FULLTEXT_'+hash);
        else if(variant==='second') replace(body[1],'第二段：错误正文。');
        else if(variant==='no-title') style(title,'display','none');
        else if(variant==='no-body') style(body[0].parentElement,'display','none');
        else if(variant==='offscreen') style(row.querySelector('.NB-storytitles-content-preview'),'transform','translateY(-2000px)');
        else if(variant==='stripe'){
          for(const [x,y] of centres){
            const stripe=document.createElement('div');
            stripe.style.cssText=`position:fixed;left:${x-1}px;top:${y-3}px;width:2px;height:6px;background:black;z-index:2147483647;pointer-events:auto`;
            document.body.append(stripe); saved.push(()=>stripe.remove());
          }
        }else if(variant==='tabindex'){
          const el=document.querySelector('#NB-rail .NB-reader-ask');
          const old=el.getAttribute('tabindex'); saved.push(()=>old===null?el.removeAttribute('tabindex'):el.setAttribute('tabindex',old));
          el.tabIndex=-1;
        }
        return ()=>saved.reverse().forEach(fn=>fn());
      },{variant,hash,donor:hashes[0],centres:before.blocks.filter(b=>b.hash===hash&&b.kind==='preview').flatMap(b=>
        b.lines.filter(l=>l.full).map(l=>before.inventory.find(i=>i.owner===b.owner).glyphs.find(g=>g[0]===l.visible[0])[3].slice(0,2)))});
      try {
        const sample=await observe(variant,true);
        const keyboard=variant==='tabindex'?await probeAsk(page,true):probe;
        result.negatives.push({id,variant,sample,keyboard});
      } finally { await undo.evaluate(fn=>fn()); await undo.dispose(); }
    }
    if(JSON.stringify(await observe('after-counterexamples'))!==key) throw new Error('counterexample altered reference');
  }
  return {bytes,before,id};
}
async function anchorOf(page, hash) {
  return page.evaluate((h) => {
    const scroller = document.querySelector('#story_titles');
    const sr = scroller.getBoundingClientRect();
    const row = document.querySelector(`#story_titles .NB-story-title-container[data-nb-story-hash="${h}"]`);
    if (!row) return { hash: h, found: false, scrollTop: scroller.scrollTop };
    const rr = row.getBoundingClientRect();
    const nav=document.querySelector('#NB-rail');
    const rail = nav?.checkVisibility({checkOpacity:true,checkVisibilityCSS:true}) ? nav.getBoundingClientRect() : null;
    let top=Math.max(0,sr.top+scroller.clientTop),bottom=Math.min(innerHeight,sr.top+scroller.clientTop+scroller.clientHeight);
    let left=Math.max(0,sr.left+scroller.clientLeft),right=Math.min(innerWidth,sr.left+scroller.clientLeft+scroller.clientWidth);
    const root=document.documentElement, rootStyle=getComputedStyle(root), body=document.body;
    const viewportBody=rootStyle.overflowX==='visible'&&rootStyle.overflowY==='visible'&&
      rootStyle.contain==='none'&&getComputedStyle(body).contain==='none';
    for(let el=scroller.parentElement;el&&el!==root;el=el.parentElement){
      if(el===body&&viewportBody) continue;
      const s=getComputedStyle(el),b=el.getBoundingClientRect();
      if(s.display==='inline'||s.display==='contents') continue;
      if(s.overflowY!=='visible'){top=Math.max(top,b.top+el.clientTop);bottom=Math.min(bottom,b.top+el.clientTop+el.clientHeight);}
      if(s.overflowX!=='visible'){left=Math.max(left,b.left+el.clientLeft);right=Math.min(right,b.left+el.clientLeft+el.clientWidth);}
    }
    const bottomRail=rail && rail.width>rail.height && rail.bottom>=innerHeight-1 && rail.right>rr.left && rail.left<rr.right;
    const safeBottom = Math.min(bottom,bottomRail ? rail.top : Infinity);
    const blocked=rail && rail.width && rail.height>rail.width && rail.right>rr.left && rail.left<rr.right && rail.bottom>rr.top && rail.top<rr.bottom;
    const link = row.querySelector('a.story_title');
    const title = link?.querySelector('.NB-storytitles-title')?.getBoundingClientRect();
    const hit = title && document.elementFromPoint(title.left+title.width/2,title.top+title.height/2);
    return { hash: h, found: true, scrollTop: scroller.scrollTop, rowTopInView: +(rr.top - sr.top).toFixed(1), rowBottomInView: +(rr.bottom - sr.top).toFixed(1), rowVisible: rr.top >= sr.top - 1 && rr.bottom <= sr.bottom + 1,
      rowTop:rr.top, rowBottom:rr.bottom, scrollerTop:sr.top, safeBottom, titleHit:!!hit && link.contains(hit),
      safe:safeBottom>top && right>left && !blocked && rr.left>=left-1 && rr.right<=right+1 && rr.top >= top-1 && rr.bottom <= safeBottom+1 };
  }, hash);
}
async function tapRow(page, hash) {
  const row = page.locator(`#story_titles .NB-story-title-container[data-nb-story-hash="${hash}"]`);
  await row.scrollIntoViewIfNeeded();
  await page.waitForTimeout(160);
  await row.locator('.NB-story-title').tap();
}
async function waitForDetail(page, hash, timeout = 8000) {
  await page.waitForFunction((h) => {
    const sel = document.querySelector('#story_titles .NB-story-title.NB-selected');
    const detail = document.querySelector('#story_titles .NB-story-title.NB-selected + .NB-story-detail .NB-feed-story');
    const text = detail?.querySelector('.NB-feed-story-content')?.innerText || '';
    return sel && sel.closest('.NB-story-title-container')?.getAttribute('data-nb-story-hash') === h && detail && text.includes('RC2_ASTRA_FULLTEXT_' + h);
  }, hash, { timeout });
  await page.waitForTimeout(100);
}
async function waitForNoDetail(page, timeout = 6000) {
  await page.waitForFunction(() => !document.querySelector('#story_titles .NB-story-detail .NB-feed-story'), null, { timeout });
  await page.waitForTimeout(220);
}
async function openWithAnchor(page, hash) {
  const row = page.locator(`#story_titles .NB-story-title-container[data-nb-story-hash="${hash}"]`);
  await row.scrollIntoViewIfNeeded();
  // Establish the reading anchor in the usable list before selecting it.
  // Never scroll on behalf of the reader after opening, paging or returning.
  if (!(await anchorOf(page,hash)).safe) await row.evaluate(el => el.scrollIntoView({block:'nearest',behavior:'instant'}));
  await page.waitForTimeout(160);
  const anchor = await anchorOf(page, hash);
  await row.locator('.NB-story-title').tap();
  await waitForDetail(page, hash);
  return anchor;
}
async function waitForAnyDetail(page, hash, timeout = 8000) {
  await page.waitForFunction((h) => {
    const sel = document.querySelector('#story_titles .NB-story-title.NB-selected');
    const detail = document.querySelector('#story_titles .NB-story-title.NB-selected + .NB-story-detail .NB-feed-story');
    return sel && sel.closest('.NB-story-title-container')?.getAttribute('data-nb-story-hash') === h && detail;
  }, hash, { timeout });
  await page.waitForTimeout(100);
}
async function chooseLayoutViaPopover(page, layout) {
  const toggle = page.locator('.NB-toolbar-layout-toggle:visible').first();
  const toggleBox = await toggle.boundingBox();
  await toggle.click();
  const selector = `.NB-popover.NB-layout-popover-container .NB-layout-option[data-layout="${layout}"]`;
  await page.waitForSelector(selector + ':visible', { timeout: 5000 });
  const option = page.locator(selector).first();
  const optionBox = await option.boundingBox();
  await option.click();
  await page.waitForFunction((l) => (document.querySelector('#story_titles')?.className || '').includes('NB-layout-' + l), layout, { timeout: 8000 });
  await page.waitForTimeout(600);
  return { toggleBox, optionBox };
}
async function installShortcutSpies(page) {
  await page.evaluate(() => {
    if (!window.__rc2DocKeySpy) {
      window.__rc2DocKeys = [];
      document.addEventListener('keydown', function (e) { window.__rc2DocKeys.push(e.key); });
      window.__rc2DocKeySpy = true;
    }
  });
}
async function tapBack(page) {
  await page.locator('#story_titles .NB-story-detail .NB-story-mobile-back:visible').tap();
  await waitForNoDetail(page);
}

async function tapAtControl(page, state, name) {
  const hit = state.controls[name];
  check(`${name} has unobstructed touch area before tap`, hit.usable && controlsInViewport(state), state.controls);
  if (!hit.usable) throw new Error(`occluded ${name} control`);
  const {label,hashes}=page.scenario;
  if(label==='rtl'||(label==='paginate_ok'&&name==='next')) checks.at(-1).frames.push(result.frames.at(-1).id);
  else await capture(page,null,hashes.indexOf(state.selected_hash),'',`tap-${name}`,1);
  const {x,y} = hit.points[0];
  const button=result.frames.at(-1).before.actions[name==='back'?0:1];
  if(!button || x!==(button[0]+button[2])/2 || y!==(button[1]+button[3])/2) throw new Error('stale touch coordinates');
  await page.touchscreen.tap(x,y);
}

// Compare the final scroller with the minimum correction required by the
// actual target, not the old article height. The initial offset is independent
// of the final measurement, so an arbitrary re-centering fails this check.
function nearestOffset(start, end, top, bottom, safeTop, safeBottom) {
  const projectedTop = top + end - start, projectedBottom = bottom + end - start;
  const correction = projectedTop < safeTop ? projectedTop - safeTop : Math.max(0,projectedBottom-safeBottom);
  return { start, end, projectedTop, projectedBottom, safeTop, safeBottom, correction,
    error:Math.abs(end-start-correction) };
}
async function waitForMarkRead(hash, timeout = 5000) {
  const start = Date.now();
  while (Date.now() - start < timeout) {
    const hit = markReadResponses.find((r) => r.status === 200 && r.response_code === 1 && (r.request_hashes.includes(hash) || r.response_hashes.includes(hash)));
    if (hit) return hit;
    await sleep(100);
  }
  return null;
}

async function storyLoaded(page, hash) {
  return page.evaluate((h) => {
    const inDom = !!document.querySelector(`#story_titles .NB-story-title-container[data-nb-story-hash="${h}"]`);
    const inCollection = !!NEWSBLUR.assets.stories.get_by_story_hash(h);
    return inDom || inCollection;
  }, hash);
}
function feedStateFromResponses(label, feedId, hashes, sinceIndex = 0) {
  const wanted = new Set(hashes);
  const state = {};
  for (const r of feedResponses.slice(sinceIndex)) {
    if (r.label !== label || r.feed_id !== feedId || r.status !== 200) continue;
    for (const story of r.stories || []) {
      if (wanted.has(story.story_hash)) state[story.story_hash] = story.read_status;
    }
  }
  return state;
}
async function waitForFeedHashes(label, feedId, hashes, sinceIndex = 0, timeout = 10000) {
  const start = Date.now();
  while (Date.now() - start < timeout) {
    const state = feedStateFromResponses(label, feedId, hashes, sinceIndex);
    if (hashes.every((h) => Object.prototype.hasOwnProperty.call(state, h))) return state;
    await sleep(100);
  }
  return feedStateFromResponses(label, feedId, hashes, sinceIndex);
}
async function checkServerFeedState(label, feedId, expectedRead, expectedUnread, sinceIndex, phase) {
  const all = [...expectedRead, ...expectedUnread];
  const state = await waitForFeedHashes(label, feedId, all, sinceIndex);
  const clickedWrong = expectedRead.filter((h) => state[h] !== 1);
  const unclickedWrong = expectedUnread.filter((h) => state[h] !== 0);
  const missing = all.filter((h) => !Object.prototype.hasOwnProperty.call(state, h));
  check(`${label}: real server feed response ${phase} matches story_hash/read_status`, all.length > 0 && clickedWrong.length === 0 && unclickedWrong.length === 0 && missing.length === 0, { phase, expectedRead: [...expectedRead].sort(), expectedUnread: [...expectedUnread].sort(), state, clickedWrong, unclickedWrong, missing, responses: feedResponses.slice(sinceIndex).filter((r) => r.label === label && r.feed_id === feedId).map((r) => ({ page: r.page, status: r.status, stories: r.stories })) });
  return { state, clickedWrong, unclickedWrong, missing };
}
async function checkTypography(page, label) {
  const info = await page.evaluate(async () => {
    await document.fonts.ready;
    const html = document.documentElement;
    return { lang:html.lang, dir:html.dir, direction:getComputedStyle(html).direction,
      registered:NEWSBLUR.languages.map(([code])=>code),
      preference:NEWSBLUR.language_preference, detected:NEWSBLUR.detected_language,
      locale:navigator.language, catalog:[...document.scripts].map(s => s.src && new URL(s.src).pathname).find(u=>u.startsWith('/jsi18n/')) };
  });
  const api = await page.request.get(BASE + '/profile/language/', {maxRedirects:0,timeout:5000});
  info.status = api.status();
  if (api.status() === 200) {
    const body = await api.json();
    info.language = body.language;
    info.resolved = body.resolved_language;
    info.code = body.code;
  }
  // Ask Chromium which fonts actually drew the synthetic Chinese headline.
  // A CSS family name or document.fonts.check alone cannot detect tofu.
  const cdp = await page.context().newCDPSession(page);
  try {
    await cdp.send('DOM.enable');
    await cdp.send('CSS.enable');
    const {root} = await cdp.send('DOM.getDocument');
    const {nodeId} = await cdp.send('DOM.querySelector',{nodeId:root.nodeId,selector:'#story_titles .NB-storytitles-title'});
    info.fonts = (await cdp.send('CSS.getPlatformFontsForNode',{nodeId})).fonts;
  } finally { await cdp.detach(); }
  const language = label === 'rtl' ? 'ar' : 'zh-Hans';
  const direction = label === 'rtl' ? 'rtl' : 'ltr';
  const catalog = page.bundleResponses.get(info.catalog);
  info.catalog_status = catalog?.status();
  info.catalog_language = catalog?.headers()['content-language'];
  info.ok = info.lang === language && info.dir === direction && info.direction === direction &&
    info.registered.includes(language) && info.detected === language &&
    info.preference === language && info.language === language && info.resolved === language && info.code === 1 &&
    info.catalog?.startsWith(`/jsi18n/${language}/`) && info.catalog_status === 200 && info.catalog_language === language &&
    info.fonts.some(f => /Noto.*CJK/i.test(f.familyName) && f.glyphCount > 1);
  check(`${label}: server preference, document direction and rendered CJK glyphs`, info.ok, info);
  return info;
}

async function checkRuntimeAssets(page, label) {
  const info = await page.evaluate(async () => {
    const staticJs = Array.from(document.scripts, s => s.src).filter(Boolean).map(u => new URL(u).pathname);
    const staticCss = Array.from(document.styleSheets, s => s.href).filter(Boolean).map(u => new URL(u).pathname);
    const modules = !!(window.NEWSBLUR_MODULES && window.NEWSBLUR_MODULES.theme);
    const search = document.querySelector('.NB-toolbar-search-icon');
    const toggle = document.querySelector('.NB-toolbar-layout-toggle-icon');
    const searchBg = search ? (getComputedStyle(search).backgroundImage || '') : '';
    const toggleMask = toggle ? (getComputedStyle(toggle).maskImage || getComputedStyle(toggle).webkitMaskImage || '') : '';
    const urls = [];
    for (const value of [searchBg, toggleMask]) {
      const match = (value || '').match(/url\(["']?([^"')]+)/);
      if (match) urls.push(new URL(match[1], location.href).href);
    }
    const iconFetches = [];
    for (const url of [...new Set(urls)]) {
      try {
        const response = await fetch(url, { credentials: 'same-origin', mode: 'same-origin', redirect: 'error' });
        const data = await response.arrayBuffer();
        const svg = new DOMParser().parseFromString(new TextDecoder().decode(data), 'image/svg+xml');
        const sha256 = Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', data)), b => b.toString(16).padStart(2,'0')).join('');
        iconFetches.push({ url, status: response.status, sha256, ok: response.ok && svg.documentElement.localName === 'svg' });
      } catch (e) {
        iconFetches.push({ url, status: 0, ok: false, error: String(e).slice(0, 80) });
      }
    }
    return {
      modules,
      static_js: staticJs,
      static_css: staticCss,
      search_icon_visible: !!(search && search.getClientRects().length > 0),
      search_bg: searchBg,
      toggle_mask: toggleMask,
      icon_fetches: iconFetches
    };
  });
  info.label = label;
  try { info.typography = await checkTypography(page,label); }
  catch (e) {
    info.typography = {ok:false,error:String(e).slice(0,160)};
    check(`${label}: typography measurement`,false,info.typography);
  }
  const digest = bytes => createHash('sha256').update(bytes).digest('hex');
  const root = process.env.RC2_ASTRA_STATIC_ROOT;
  const manifest = JSON.parse(fs.readFileSync(path.join(root, 'staticfiles.json'), 'utf8')).paths;
  info.bundles = [];
  const required = [['js/common.js',info.static_js], ['css/common.css',info.static_css]];
  if (label === 'rtl') required.push(['css/rtl.css',info.static_css]);
  for (const [name, urls] of required) {
    const file = manifest[name];
    const mirrored = label === 'rtl' && name === 'css/common.css';
    const url = mirrored ? urls.find(u => /^\/rtl\/common\/[a-f0-9]{16}\.css$/.test(u)) : '/static/' + file;
    const r = page.bundleResponses.get(url);
    const body = r && await r.body();
    const matches = !!body && body.length > 0 && (mirrored ? url === `/rtl/common/${digest(body).slice(0,16)}.css` :
      body.equals(fs.readFileSync(path.join(root, file))));
    info.bundles.push({ name, url, status: r?.status(), sha256: body && digest(body), matches,
      ok: matches && r.status() === 200 && urls.includes(url) && /\.[a-f0-9]{12}\.(js|css)$/.test(file) &&
        (name === 'css/rtl.css' || body.includes(name.endsWith('.js') ? 'NEWSBLUR_MODULES' : 'NB-story-mobile-bar')) });
  }
  const icons = info.icon_fetches;
  for (const icon of icons) {
    const u = new URL(icon.url);
    icon.matches = u.origin === BASE && /^\/media\/img\/icons\/nouns\/(search|layout-[a-z]+)\.svg$/.test(u.pathname) &&
      icon.sha256 === digest(fs.readFileSync(path.join(process.cwd(),u.pathname)));
  }
  info.ok = info.modules && info.typography.ok && info.bundles.every(b => b.ok) && icons.length === 2 && icons.some(i => i.url.includes('/search.svg')) &&
    icons.some(i => i.url.includes('/layout-')) && icons.every(i => i.matches && i.ok && i.status === 200);
  check(`${label}: actual built module bundle, static bundles and icons load`, info.ok, info);
  return info;
}
function controlsInViewport(state) {
  const w = state.viewport?.w || 0;
  const h = state.viewport?.h || 0;
  const sr = state.scroller_rect;
  const within = (r) => inViewport(r, w, h) && (!sr || (r.y >= sr.y - 1 && r.bottom <= sr.bottom + 1));
  return within(state.back_rect) && within(state.next_rect);
}
async function readDotState(page) {
  return page.evaluate(() => {
    const scroller = document.querySelector('#story_titles');
    const sr = scroller.getBoundingClientRect();
    const rows = [...document.querySelectorAll('#story_titles .NB-story-title')].filter((r) => {
      const b = r.getBoundingClientRect();
      return b.height > 1 && getComputedStyle(r).display !== 'none' && b.top >= sr.top - 1 && b.bottom <= sr.bottom + 1;
    });
    const unread = rows.find((r) => !r.classList.contains('read'));
    const read = rows.find((r) => r.classList.contains('read'));
    const pseudo = (el, which) => { if (!el) return null; const cs = getComputedStyle(el, which); return { content: cs.content, display: cs.display, position: cs.position, width: cs.width, height: cs.height, top: cs.top, left: cs.left, right: cs.right, backgroundColor: cs.backgroundColor, borderRadius: cs.borderRadius, overflow: cs.overflow }; };
    const info = (row) => {
      if (!row) return null;
      const t = row.querySelector('.NB-storytitles-title');
      const r = row.getBoundingClientRect();
      const tr = t ? t.getBoundingClientRect() : null;
      const ts = t ? getComputedStyle(t) : null;
      return {
        row: { hash: row.closest('.NB-story-title-container')?.getAttribute('data-nb-story-hash'), cls: row.className, rect: { left: +r.left.toFixed(1), top: +r.top.toFixed(1), right: +r.right.toFixed(1), bottom: +r.bottom.toFixed(1), h: +r.height.toFixed(1) }, bg: getComputedStyle(row).backgroundColor },
        title: t ? { rect: { left: +tr.left.toFixed(1), top: +tr.top.toFixed(1), right: +tr.right.toFixed(1), bottom: +tr.bottom.toFixed(1), h: +tr.height.toFixed(1) }, fontSize: ts.fontSize, lineHeight: ts.lineHeight, display: ts.display, overflow: ts.overflow, webkitLineClamp: ts.webkitLineClamp, scrollHeight: t.scrollHeight, clientHeight: t.clientHeight } : null,
        rowBefore: pseudo(row, '::before'), titleBefore: pseudo(t, '::before')
      };
    };
    return { dir: document.documentElement.dir, bodyDark: document.body.classList.contains('NB-dark'), unread: info(unread), read: info(read), overflow: document.documentElement.scrollWidth - innerWidth };
  });
}
function dotCenter(info, dir) {
  const p = info.rowBefore;
  if (!p || p.content === 'none' || p.display === 'none') return null;
  const w = parseFloat(p.width) || 6, h = parseFloat(p.height) || 6;
  const row = info.row.rect;
  let x;
  if (p.left !== 'auto' && p.left !== '') x = row.left + parseFloat(p.left) + w / 2;
  else if (p.right !== 'auto' && p.right !== '') x = row.right - parseFloat(p.right) - w / 2;
  else x = dir === 'rtl' ? row.right - 13 : row.left + 13;
  return { x, y: row.top + (parseFloat(p.top) || 34) + h / 2 };
}
async function checkDots(page, label, theme, shotPrefix) {
  await setTheme(page, theme === 'dark');
  await page.evaluate(() => { document.querySelector('#story_titles').scrollTop = 0; });
  await page.waitForTimeout(300);
  const dotState = await readDotState(page);
  const shot = path.join(EVIDENCE_DIR, `${shotPrefix}-${theme}.png`);
  const {bytes:buf,id} = await capture(page,path.basename(shot),1);
  if(JSON.stringify(dotState)!==JSON.stringify(await readDotState(page))) throw new Error('dot geometry changed');
  const png = PNG.sync.read(buf);
  const rowBg = parseRgb(dotState.unread?.row?.bg);
  const readBg = parseRgb(dotState.read?.row?.bg);
  const center = dotState.unread ? dotCenter(dotState.unread, dotState.dir) : null;
  const readCenter = dotState.unread && dotState.read && center ? { x: dotState.read.row.rect.left + (center.x - dotState.unread.row.rect.left), y: dotState.read.row.rect.top + (center.y - dotState.unread.row.rect.top) } : null;
  const dotPx = center ? pixelAt(png, center.x, center.y) : null;
  const readPx = readCenter ? pixelAt(png, readCenter.x, readCenter.y) : null;
  const titleOk = dotState.unread?.title && dotState.unread.title.webkitLineClamp === '2' && dotState.unread.title.overflow === 'hidden' && (dotState.unread.title.display.includes('box') || dotState.unread.title.display === 'flow-root') && Math.abs(dotState.unread.title.rect.h - 2 * parseFloat(dotState.unread.title.lineHeight)) <= 2.5 && dotState.unread.title.scrollHeight > dotState.unread.title.clientHeight;
  const dotOk = dotState.unread?.rowBefore && dotState.unread.rowBefore.content !== 'none' && dotState.unread.rowBefore.display !== 'none' && dotState.unread.rowBefore.width === '6px' && dotState.unread.rowBefore.height === '6px' && dotState.unread.rowBefore.position === 'absolute' && dotState.unread.rowBefore.borderRadius === '50%' && center && dotPx && rowBg && colorDist(dotPx, rowBg) >= 35;
  const readOk = (!dotState.read?.rowBefore || dotState.read.rowBefore.content === 'none' || dotState.read.rowBefore.display === 'none') && readCenter && readPx && readBg && colorDist(readPx, readBg) <= 12;
  const outsideTitle = center && dotState.unread?.title && (dotState.dir === 'rtl' ? center.x >= dotState.unread.title.rect.right : center.x <= dotState.unread.title.rect.left);
  check(`${label}: ${theme} same-screen read/unread dot visible, read hidden, 2-line clamp`, dotState.bodyDark === (theme === 'dark') && !!dotState.read && !!dotState.unread && dotOk && readOk && outsideTitle && titleOk && dotState.overflow <= 1, { dotState, center, readCenter, dotPx, readPx, rowBg, readBg, dotDist: colorDist(dotPx, rowBg), readDist: colorDist(readPx, readBg), titleOk, outsideTitle, shot },false,[id]);
  return { id,label, theme, shot, dotState, dotPx, readPx, dotDist: colorDist(dotPx, rowBg), readDist: colorDist(readPx, readBg) };
}
async function gridMarkerState(page) {
  return page.evaluate(() => {
    const cards = [...document.querySelectorAll('#story_titles .NB-story-title.NB-grid-card')];
    const info = cards.map((card) => {
      const marker = card.querySelector('.NB-grid-card-unread');
      const cs = getComputedStyle(card, '::before');
      const title = card.querySelector('.NB-storytitles-title');
      const tcs = title ? getComputedStyle(title, '::before') : null;
      return {
        hash: card.closest('.NB-story-title-container')?.getAttribute('data-nb-story-hash'),
        read: card.classList.contains('read'),
        markerDisplay: marker ? getComputedStyle(marker).display : null,
        cardBeforeContent: cs.content,
        cardBeforeDisplay: cs.display,
        cardBeforeWidth: cs.width,
        titleBeforeContent: tcs ? tcs.content : null,
        titleBeforeDisplay: tcs ? tcs.display : null,
        titleBeforeWidth: tcs ? tcs.width : null,
        titleBeforeHeight: tcs ? tcs.height : null
      };
    });
    return { count: cards.length, cards: info, layout: document.querySelector('#story_titles')?.className || '', body_chrome: document.body.classList.contains('NB-mobile-story-chrome'), viewport: innerWidth };
  });
}
function gridBaselineOk(grid) {
  const unread = grid.cards.find((c) => !c.read);
  const read = grid.cards.find((c) => c.read);
  return {
    unread,
    read,
    ok: !!unread && !!read &&
      unread.markerDisplay === 'block' && read.markerDisplay === 'none' &&
      unread.cardBeforeContent === 'none' && read.cardBeforeContent === 'none' &&
      unread.titleBeforeContent !== 'none' && unread.titleBeforeDisplay === 'inline-block' &&
      unread.titleBeforeWidth === '6px' && unread.titleBeforeHeight === '6px' &&
      read.titleBeforeDisplay === 'none'
  };
}
async function reloadServerState(page, feedId, expectedRead, expectedUnread, label, loadPage2) {
  const feedStart = feedResponses.length;
  await page.reload({ waitUntil: 'domcontentloaded' });
  await page.waitForFunction(() => window.NEWSBLUR && NEWSBLUR.reader && NEWSBLUR.assets && NEWSBLUR.assets.feeds && NEWSBLUR.assets.feeds.length > 0 && NEWSBLUR.Globals && NEWSBLUR.Globals.user_id, null, { timeout: 60000 });
  await page.waitForTimeout(600);
  await openFeed(page, feedId);
  if (loadPage2) {
    await page.evaluate(() => NEWSBLUR.reader.load_page_of_feed_stories());
    await page.waitForFunction(() => NEWSBLUR.assets.stories.length > 6, null, { timeout: 10000 }).catch(() => {});
    await page.waitForTimeout(700);
  }
  const state = await page.evaluate((hashes) => {
    const out = {};
    for (const hash of hashes) {
      const row = document.querySelector(`#story_titles .NB-story-title-container[data-nb-story-hash="${hash}"] .NB-story-title`);
      out[hash] = row ? row.classList.contains('read') : null;
    }
    return out;
  }, [...expectedRead, ...expectedUnread]);
  const clickedWrong = expectedRead.filter((h) => state[h] !== true);
  const unclickedWrong = expectedUnread.filter((h) => state[h] !== false);
  const missingResponses = expectedRead.filter((h) => !markReadResponses.some((r) => r.label === label && r.status === 200 && r.response_code === 1 && (r.request_hashes.includes(h) || r.response_hashes.includes(h))));
  const serverFeed = await checkServerFeedState(label, feedId, expectedRead, expectedUnread, feedStart, 'after reload');
  check(`${label}: server read state confirms clicked and unclicked records`, expectedRead.length > 0 && expectedUnread.length > 0 && clickedWrong.length === 0 && unclickedWrong.length === 0 && missingResponses.length === 0 && serverFeed.clickedWrong.length === 0 && serverFeed.unclickedWrong.length === 0 && serverFeed.missing.length === 0, { expectedRead: [...expectedRead].sort(), expectedUnread: [...expectedUnread].sort(), state, clickedWrong, unclickedWrong, missingResponses, serverFeed, responses: markReadResponses.filter((r) => r.label === label) });
  return { state, clickedWrong, unclickedWrong, missingResponses, serverFeed };
}
async function resizeShot(page, label, stage, width, hash) {
  if(stage==='before') {
    await page.waitForFunction(h=>{
      const a=NEWSBLUR.reader.inline_reading_anchor;
      return a?.hash===h && a.block===0 && !NEWSBLUR.reader.inline_pending;
    },hash,{timeout:8000});
    await capture(page,null,page.scenario.hashes.indexOf(hash),'title','headline');
    // Deliberate reader scroll once, before taking the reference sample. No
    // correction by the harness between widths. Start midway through a body.
    await page.evaluate(()=>{
      const sc=document.querySelector('#story_titles');
      const paragraph=sc.querySelectorAll('.NB-story-detail .NB-feed-story-content p')[6];
      sc.scrollTop+=paragraph.getBoundingClientRect().top-sc.getBoundingClientRect().top+38;
    });
  }
  const previous=result.frames.filter(f=>f.meta.label===label && f.meta.mode==='resize').at(-1)?.before.cycle.generation??-1;
  await page.waitForFunction(({hash,width,stage,previous})=>{
    const r=NEWSBLUR.reader,a=r.inline_reading_anchor;
    return innerWidth===width && !r.inline_pending && a?.hash===hash && a.text.includes(`RC2_BODY_${hash}_`) &&
      a.offset>0 && (stage==='before'||(r.inline_locked&&r.inline_generation>previous&&r.inline_cycle.width===width&&
        r.inline_cycle.restored===r.inline_generation&&r.inline_cycle.layout===r.inline_generation));
  },{hash,width,stage,previous},{timeout:9000});
  const file = ['rapid','late'].includes(stage)?null:`${label}-resize-${stage}-${width}.png`;
  const {before,id}=await capture(page,file,page.scenario.hashes.indexOf(hash),'resize',stage);
  const state = await rowState(page);
  const first=result.frames.find(f=>f.meta.label===label&&f.meta.stage==='before').before;
  const same=['hash','block','text','offset','y'].every(k=>first.anchor[k]===before.anchor[k]);
  const scrollDelta=Math.abs(first.scrollTop-before.scrollTop);
  // The vertical rail changes the line wrapping and the height above the anchor.
  const reflow=stage==='wide' && first.viewport[2]!==width &&
    first.client[2]-first.client[0]!==before.client[2]-before.client[0];
  const scrollOk=stage==='return' ? scrollDelta<=2 : reflow || scrollDelta<844;
  check(`${label}: ${stage} same character and safe offset`,same && before.selected[0]===hash && before.active===hash &&
    before.layout===`NB-layout-${label}` && before.viewport[2]===width && before.viewport[3]===844 &&
    Math.abs(first.anchor.relative-before.anchor.relative)<=2 && scrollOk,
    {id,anchor:before.anchor},false,[id]);
  state.frame=id;
  return state;
}
async function rapidResize(page,label,hash){
  const prior=await page.evaluate(()=>NEWSBLUR.reader.inline_generation);
  await page.setViewportSize({width:800,height:844});
  await page.waitForFunction(g=>NEWSBLUR.reader.inline_pending && NEWSBLUR.reader.inline_generation>g && NEWSBLUR.reader.inline_cycle.width===800,prior,{timeout:900});
  const wide=await page.evaluate(()=>NEWSBLUR.reader.inline_generation);
  await page.setViewportSize({width:750,height:844});
  await page.waitForFunction(g=>NEWSBLUR.reader.inline_pending && NEWSBLUR.reader.inline_generation>g && NEWSBLUR.reader.inline_cycle.width===750,wide,{timeout:900});
  for(const stage of ['rapid','late']){
    const injection=await page.evaluate(async stage=>{
    const r=NEWSBLUR.reader,sc=document.querySelector('#story_titles');
    const p=sc.querySelector('.NB-story-detail .NB-feed-story-content p');
    const start=performance.now();
    sc.style.overflowAnchor='none';
    await new Promise(resolve=>setTimeout(resolve,stage==='rapid'?1040:180));
    const frozen=r.inline_pending||r.inline_reading_anchor;
    const measure=()=>{
      const block=sc.querySelectorAll('.NB-story-detail .NB-feed-story-title,.NB-story-detail .NB-feed-story-content p')[frozen.block];
      const w=document.createTreeWalker(block,NodeFilter.SHOW_TEXT),range=document.createRange();
      let offset=frozen.offset;
      for(let n;(n=w.nextNode());){
        if(offset>=n.length){offset-=n.length;continue;}
        range.setStart(n,offset);range.setEnd(n,offset+1);
        const g=range.getBoundingClientRect();
        range.selectNodeContents(n);
        const line=[...range.getClientRects()].filter(x=>x.top<g.bottom&&x.bottom>g.top);
        return {glyph:[g.left,g.top,g.right,g.bottom],line:[Math.min(...line.map(x=>x.left)),Math.min(...line.map(x=>x.top)),
          Math.max(...line.map(x=>x.right)),Math.max(...line.map(x=>x.bottom))],scroll:sc.scrollTop};
      }
      throw new Error('missing test character');
    };
    const generation=r.inline_generation, pending=!!r.inline_pending, locked=!!r.inline_locked;
    const elapsed=performance.now()-start, before=measure();
    p.style.paddingBlockStart=(parseFloat(getComputedStyle(p).paddingBlockStart)+96)+'px';
    const displaced=measure();
    return {elapsed,before,displaced,frozen,generation,pending,locked};
    },stage);
    if(injection.pending!==(stage==='rapid') || injection.locked!==(stage==='late')) throw new Error('wrong reflow phase');
    await resizeShot(page,label,stage,750,hash);
    const last=result.frames.at(-1);
    result.late.push({label,stage,wide,...injection,frame:last.id,compensation:last.before.scrollTop-injection.displaced.scroll});
  }
  await page.evaluate(()=>document.querySelector('#story_titles').style.removeProperty('overflow-anchor'));
}
async function runListFeed(page, feedId, hashes, result) {
  const label = 'list';
  await openFeed(page, feedId);
  result.assets.push(await checkRuntimeAssets(page, label));
  const nonTarget = await forceNonTargetViaMore(page);
  const switched = await switchViaMoreToTarget(page, 'list');
  check('list: forced non-target -> real More sheet -> list+Text', nonTarget.after.layout.includes('NB-layout-grid') && nonTarget.after.view === 'feed' && switched.layout.includes('NB-layout-list') && switched.view === 'text', { nonTarget, switched });
  await capture(page,null,1,'','layout',1);
  const initialFeed = await checkServerFeedState('list', feedId, [], hashes.slice(0, 6), 0, 'before open');
  const expectedRead = new Set();
  const expectedUnread = new Set(hashes.slice(7, 12));
  await installShortcutSpies(page);

  // global other shortcut: f toggles focus mode and restores
  await page.evaluate(() => document.activeElement && document.activeElement.blur && document.activeElement.blur());
  await page.keyboard.press('f');
  await page.waitForTimeout(350);
  const focusOn = await page.evaluate(() => !!(NEWSBLUR.reader?.flags?.focus_mode || document.body.classList.contains('NB-focus-mode')));
  await page.keyboard.press('f');
  await page.waitForTimeout(350);
  const focusOff = await page.evaluate(() => !!(NEWSBLUR.reader?.flags?.focus_mode || document.body.classList.contains('NB-focus-mode')));
  check('list: global shortcut f still toggles focus mode outside mobile buttons', focusOn && !focusOff, { focusOn, focusOff });
  await capture(page,null,1,'','focus-mode',1);

  // 1) touch back with real anchor before open
  const h1 = hashes[1];
  const a1 = await openWithAnchor(page, h1);
  const open1 = await rowState(page);
  const mark1 = await waitForMarkRead(h1);
  check('list: touch text-mode open shows visible back/next inside viewport and single top bar', a1.safe && a1.rowVisible && a1.titleHit && open1.bar_visible && controlsInViewport(open1) && open1.feedbar_visible === false && open1.north_hidden === true && open1.body_chrome === true && open1.selected_visible === false && Math.abs(open1.scroll_top - a1.scrollTop) <= 2 && mark1, { a1, open1, mark1 });
  await capture(page,null,1,'article','touch-open',1);
  await tapBack(page);
  expectedRead.add(h1);
  const back1 = await rowState(page);
  const a1back = await anchorOf(page, h1);
  check('list: touch back restores top bar/selected row and real same-row anchor', back1.feedbar_visible === true && back1.north_hidden === false && back1.body_chrome === false && back1.selected_count === 0 && a1back.rowVisible === true && Math.abs(a1back.scrollTop - a1.scrollTop) <= 2, { a1, back1, a1back });
  await capture(page,'list-text-back.png',1,'row','list-text-back',1);

  // 2) light/dark read/unread dots
  result.dot.push(await checkDots(page, 'list-dot', 'light', 'list-dot'));
  result.dot.push(await checkDots(page, 'list-dot', 'dark', 'list-dot'));
  await setTheme(page, false);

  // 3) Grid marker at <=768 (390) via real More sheet
  await tapMore(page, 'data-sheet-layout', 'grid');
  await page.waitForFunction(() => (document.querySelector('#story_titles')?.className || '').includes('NB-layout-grid'), null, { timeout: 8000 });
  await page.waitForTimeout(500);
  const grid = await gridMarkerState(page);
  const gridBaseline = gridBaselineOk(grid);
  check('list: Grid at <=768px (390) keeps baseline marker and adds no row-level dot', grid.viewport <= 768 && grid.layout.includes('NB-layout-grid') && gridBaseline.ok, { grid, gridBaseline });
  await capture(page,'list-grid-390.png',1,'','list-grid-390',1);
  await tapMore(page, 'data-sheet-layout', 'list');
  await page.waitForFunction(() => (document.querySelector('#story_titles')?.className || '').includes('NB-layout-list'), null, { timeout: 8000 });
  await tapMore(page, 'data-sheet-view', 'text');
  await page.waitForFunction(() => NEWSBLUR.reader.story_view === 'text', null, { timeout: 8000 });
  await page.waitForTimeout(400);

  // 4) keyboard back Enter and Space return focus to original row link
  const h2 = hashes[2];
  for (const key of ['Enter', 'Space']) {
    const a2 = await openWithAnchor(page, h2);
    if (key === 'Enter') await waitForMarkRead(h2);
    await page.evaluate(() => { window.__rc2DocKeys = []; });
    await page.locator('#story_titles .NB-story-detail .NB-story-mobile-back').focus();
    await page.keyboard.press(key);
    await waitForNoDetail(page);
    await page.waitForTimeout(250);
    expectedRead.add(h2);
    const st = await rowState(page);
    const a2back = await anchorOf(page, h2);
    const docKeys = await page.evaluate(() => window.__rc2DocKeys.slice());
    check(`list: keyboard back ${key} returns focus to original row link and keeps the key off global hotkeys`, st.active_element?.tag === 'A' && st.active_element?.story_hash === h2 && st.layout.includes('NB-layout-list') && st.story_view === 'text' && st.detail_present === false && st.feedbar_visible === true && st.body_chrome === false && a2back.rowVisible === true && Math.abs(a2back.scrollTop - a2.scrollTop) <= 2 && !docKeys.includes(key === 'Space' ? ' ' : 'Enter'), { a2, st, a2back, docKeys });
    await capture(page,null,2,'',`back-${key}`,1);
  }

  // 5) touch next unread: exact expected hash/fulltext and touch back anchor
  const h3 = hashes[3], h4 = hashes[4];
  const a3 = await openWithAnchor(page, h3);
  await waitForMarkRead(h3);
  const beforeNext = await rowState(page);
  await tapAtControl(page,beforeNext,'next');
  await waitForDetail(page, h4);
  const mark4 = await waitForMarkRead(h4);
  const afterNext = await rowState(page);
  expectedRead.add(h3); expectedRead.add(h4);
  check('list: touch next selects exact expected unread hash/fulltext, visible controls and no scroll jump', afterNext.selected_hash === h4 && afterNext.detail_text.includes('RC2_ASTRA_FULLTEXT_' + h4) && afterNext.bar_visible && controlsInViewport(afterNext) && afterNext.feedbar_visible === false && afterNext.body_chrome === true && Math.abs(afterNext.scroll_top - beforeNext.scroll_top) <= 2 && mark4, { a3, h4, beforeNext, afterNext, mark4 });
  await capture(page,null,4,'','next',1);
  await tapAtControl(page,afterNext,'back');
  await waitForNoDetail(page);
  const nextBack = await rowState(page);
  const a4back = await anchorOf(page, h4);
  check('list: touch back after next restores next-row visible anchor', nextBack.feedbar_visible === true && nextBack.body_chrome === false && a4back.rowVisible === true && Math.abs(a4back.scrollTop - afterNext.scroll_top) <= 80, { afterNext, nextBack, a4back, scrollDelta: a4back.scrollTop - afterNext.scroll_top });

  await capture(page,null,4,'','next-back',1);
  // 6) keyboard next Space (non-pagination) exact hash/fulltext + focus + no scroll jump
  const h0 = hashes[0], h5 = hashes[5];
  const a0 = await openWithAnchor(page, h0);
  await waitForMarkRead(h0);
  const beforeNextSpace = await rowState(page);
  await page.evaluate(() => { window.__rc2DocKeys = []; });
  await page.locator('#story_titles .NB-story-detail .NB-story-mobile-next').focus();
  await page.keyboard.press('Space');
  await waitForDetail(page, h5);
  const mark5 = await waitForMarkRead(h5);
  await page.waitForTimeout(200);
  const afterNextSpace = await rowState(page);
  const nextSpaceDocKeys = await page.evaluate(() => window.__rc2DocKeys.slice());
  expectedRead.add(h0); expectedRead.add(h5);
  check('list: keyboard next Space selects exact next hash, keeps focus in bar, no scroll jump or global Space', afterNextSpace.selected_hash === h5 && afterNextSpace.detail_text.includes('RC2_ASTRA_FULLTEXT_' + h5) && afterNextSpace.active_element?.in_mobile_bar === true && controlsInViewport(afterNextSpace) && afterNextSpace.layout.includes('NB-layout-list') && afterNextSpace.story_view === 'text' && Math.abs(afterNextSpace.scroll_top - beforeNextSpace.scroll_top) <= 2 && mark5 && !nextSpaceDocKeys.includes(' '), { a0, h5, beforeNextSpace, afterNextSpace, mark5, nextSpaceDocKeys });
  await capture(page,null,5,'','space-next',1);
  await tapBack(page);
  await page.waitForTimeout(200);

  // 7) pagination success: hold page 2 before response; pending handoff; release; focus visible
  const h6 = hashes[6];
  await openWithAnchor(page, h5);
  await page.evaluate(() => { window.__rc2DocKeys = []; });
  await paginate(page, hashes);
  const pagDocKeys = await page.evaluate(() => window.__rc2DocKeys.slice());
  expectedRead.add(h6);
  check('list: pagination Enter stays off global shortcuts', !pagDocKeys.includes('Enter'), { pagDocKeys });
  await capture(page,'list-paginate-success.png',6,'article','list-paginate-success',1);

  // other global shortcuts still work while the mobile next button has focus
  await page.keyboard.press('k');
  await page.waitForFunction((h) => document.querySelector('#story_titles .NB-story-title.NB-selected')?.closest('.NB-story-title-container')?.getAttribute('data-nb-story-hash') !== h, hashes[6], { timeout: 5000 }).catch(() => {});
  await page.waitForTimeout(450);
  const afterK = await rowState(page);
  await page.keyboard.press('j');
  await page.waitForFunction((h) => document.querySelector('#story_titles .NB-story-title.NB-selected')?.closest('.NB-story-title-container')?.getAttribute('data-nb-story-hash') === h, hashes[6], { timeout: 5000 }).catch(() => {});
  await page.waitForTimeout(450);
  const afterJ = await rowState(page);
  check('list: global j/k shortcuts still work while mobile button focus is active', afterK.selected_hash && afterK.selected_hash !== hashes[6] && afterJ.selected_hash === hashes[6], { afterK, afterJ });
  await capture(page,null,6,'','jk',1);
  await tapBack(page);
  await page.waitForTimeout(200);

  // 8) resize round-trip 750 -> 800 -> 750 with article kept open
  await page.setViewportSize({ width: 750, height: 844 });
  await page.waitForTimeout(350);
  const aResize = await openWithAnchor(page, hashes[2]);
  const r750a = await resizeShot(page, label, 'before', 750, hashes[2]);
  await page.setViewportSize({ width: 800, height: 844 });
  const r800 = await resizeShot(page, label, 'wide', 800, hashes[2]);
  await page.setViewportSize({ width: 750, height: 844 });
  const r750b = await resizeShot(page, label, 'return', 750, hashes[2]);
  await rapidResize(page,label,hashes[2]);
  check('list: resize 750->800->750 keeps article open and syncs top bar/selected row/bar', r750a.bar_visible && r750a.feedbar_visible === false && r750a.selected_visible === false && r750a.body_chrome === true && r750a.detail_present === true && r800.feedbar_visible === true && r800.bar_display === 'none' && r800.selected_visible === true && r800.body_chrome === false && r800.detail_present === true && r750b.bar_visible && r750b.feedbar_visible === false && r750b.selected_visible === false && r750b.body_chrome === true && r750b.detail_present === true, { aResize, r750a, r800, r750b });
  checks.at(-1).frames=[r750a.frame,r800.frame,r750b.frame];
  await tapBack(page);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.waitForTimeout(350);

  // 9) 800px: visible More sheet, visible layout popover, and global h/l
  await page.setViewportSize({ width: 800, height: 844 });
  await page.waitForTimeout(350);
  await openWithAnchor(page, hashes[6]);
  const visibleControls = [];
  const modeOpen = await rowState(page);
  const moreBox800 = await page.locator('.NB-toolbar-more:visible').first().boundingBox();
  const layoutToggleBox800 = await page.locator('.NB-toolbar-layout-toggle:visible').first().boundingBox();
  visibleControls.push({ name: 'more_800', box: moreBox800 }, { name: 'layout_toggle_800', box: layoutToggleBox800 });
  check('list: 800px text article keeps top bar and visible More + layout toggle', modeOpen.feedbar_visible === true && modeOpen.body_chrome === false && modeOpen.selected_visible === true && modeOpen.bar_display === 'none' && modeOpen.detail_present === true && !!moreBox800 && !!layoutToggleBox800 && inViewport(moreBox800, 800, 844) && inViewport(layoutToggleBox800, 800, 844), { modeOpen, moreBox800, layoutToggleBox800 });
  await capture(page,null,6,'','more-trigger',1);
  const sheet = await openMore(page);
  const sheetPanelBox800 = sheet.box;
  const sheetFeedVisible800 = await page.locator('#NB-mobile-sheet [data-sheet-view="feed"]:visible').count();
  result.sheet800 = { ...sheet, sheetFeedVisible800 };
  check('list: 800px visible More sheet exposes Story layout/view segments', !!sheetPanelBox800 && inViewport(sheetPanelBox800, 800, 844) && sheetFeedVisible800 > 0, result.sheet800);
  await capture(page,'list-more-800.png',6,'','list-more-800',1);
  await page.locator('#NB-mobile-sheet [data-sheet-view="feed"]').tap();
  await page.waitForTimeout(850);
  await page.waitForFunction(() => NEWSBLUR.reader.story_view === 'feed', null, { timeout: 8000 });
  await waitForAnyDetail(page, hashes[6]);
  const modeFeed800 = await rowState(page);
  check('list: 800px visible More sheet Text->Feed keeps article/top bar/selected row', modeFeed800.story_view === 'feed' && modeFeed800.selected_hash === hashes[6] && modeFeed800.detail_present === true && modeFeed800.feedbar_visible === true && modeFeed800.body_chrome === false && modeFeed800.selected_visible === true && modeFeed800.bar_display === 'none', modeFeed800);
  await capture(page,'list-feed-800.png',6,'','list-feed-800',1);
  await page.evaluate(() => document.activeElement && document.activeElement.blur && document.activeElement.blur());
  await page.keyboard.press('l');
  await page.waitForFunction(() => NEWSBLUR.reader.story_view === 'text', null, { timeout: 8000 });
  await waitForDetail(page, hashes[6]);
  const modeText800a = await rowState(page);
  check('list: 800px in-reading Feed->Text via global l keeps article/top bar/selected row', modeText800a.story_view === 'text' && modeText800a.selected_hash === hashes[6] && modeText800a.detail_present === true && modeText800a.feedbar_visible === true && modeText800a.body_chrome === false && modeText800a.selected_visible === true && modeText800a.bar_display === 'none', modeText800a);
  await capture(page,null,6,'','shortcut-l',1);
  await page.keyboard.press('h');
  await page.waitForFunction(() => NEWSBLUR.reader.story_view === 'feed', null, { timeout: 8000 });
  await waitForAnyDetail(page, hashes[6]);
  const modeFeed800b = await rowState(page);
  check('list: 800px in-reading Text->Feed via global h keeps article/top bar/selected row', modeFeed800b.story_view === 'feed' && modeFeed800b.selected_hash === hashes[6] && modeFeed800b.detail_present === true && modeFeed800b.feedbar_visible === true && modeFeed800b.body_chrome === false && modeFeed800b.selected_visible === true && modeFeed800b.bar_display === 'none', modeFeed800b);
  await capture(page,null,6,'','shortcut-h',1);
  await page.keyboard.press('l');
  await page.waitForFunction(() => NEWSBLUR.reader.story_view === 'text', null, { timeout: 8000 });
  await waitForDetail(page, hashes[6]);
  const modeText800 = await rowState(page);
  check('list: 800px global h/l returns to Text with article/top bar/selected row', modeText800.story_view === 'text' && modeText800.selected_hash === hashes[6] && modeText800.detail_present === true && modeText800.feedbar_visible === true && modeText800.body_chrome === false && modeText800.selected_visible === true && modeText800.bar_display === 'none', modeText800);
  await capture(page,'list-text-800.png',6,'','list-text-800',1);
  const popoverGrid = await chooseLayoutViaPopover(page, 'grid');
  const popoverGridVisible = inViewport(popoverGrid.optionBox, 800, 844);
  const modeGrid = await rowState(page);
  const grid800 = await gridMarkerState(page);
  const grid800Baseline = gridBaselineOk(grid800);
  check('list: 800px visible layout popover Grid clears inline selection, keeps top bar and baseline Grid marker/no row dot', popoverGridVisible && modeGrid.layout.includes('NB-layout-grid') && modeGrid.selected_count === 0 && modeGrid.detail_present === false && modeGrid.feedbar_visible === true && modeGrid.body_chrome === false && grid800Baseline.ok, { popoverGrid, popoverGridVisible, modeGrid, grid800, grid800Baseline });
  await capture(page,'list-grid-800.png',1,'','list-grid-800',1);
  const popoverList = await chooseLayoutViaPopover(page, 'list');
  const popoverListVisible = inViewport(popoverList.optionBox, 800, 844);
  const modeList800 = await rowState(page);
  check('list: 800px visible layout popover List restores list/top bar', popoverListVisible && modeList800.layout.includes('NB-layout-list') && modeList800.feedbar_visible === true && modeList800.body_chrome === false, { popoverList, popoverListVisible, modeList800 });

  // 10) 1200px: visible More sheet enters Split + Text; standalone Text tab unaffected
  await capture(page,null,1,'','popover-list',1);
  await page.setViewportSize({ width: 1200, height: 844 });
  await page.waitForTimeout(400);
  const moreBox1200 = await page.locator('.NB-toolbar-more:visible').first().boundingBox();
  visibleControls.push({ name: 'more_1200', box: moreBox1200 });
  check('list: 1200px visible More button', !!moreBox1200 && inViewport(moreBox1200, 1200, 844), { moreBox1200 });
  await capture(page,null,1,'','split-trigger',1);
  await tapMore(page, 'data-sheet-layout', 'split');
  await page.waitForFunction(() => (document.querySelector('#story_titles')?.className || '').includes('NB-layout-split'), null, { timeout: 8000 });
  await page.waitForTimeout(650);
  await tapMore(page, 'data-sheet-view', 'text');
  await page.waitForFunction(() => NEWSBLUR.reader.story_view === 'text', null, { timeout: 8000 });
  await page.waitForTimeout(450);
  await tapRow(page, hashes[2]);
  await page.waitForFunction(() => !!document.querySelector('.NB-text-view .NB-feed-story'), null, { timeout: 8000 });
  await page.waitForTimeout(450);
  const standalone = await page.evaluate(() => ({
    body_chrome: document.body.classList.contains('NB-mobile-story-chrome'),
    feedbar_visible: (() => { const el = document.querySelector('.NB-feedbar'); return !!el && el.getClientRects().length > 0 && el.getBoundingClientRect().height > 1; })(),
    mobile_bars_in_text: document.querySelectorAll('.NB-text-view .NB-story-mobile-bar').length,
    text_story_present: !!document.querySelector('.NB-text-view .NB-feed-story'),
    story_view: NEWSBLUR.reader.story_view,
    layout: document.querySelector('#story_titles')?.className || ''
  }));
  check('list: 1200px visible More sheet enters Split/Text; standalone Text tab unaffected', standalone.story_view === 'text' && standalone.layout.includes('NB-layout-split') && standalone.mobile_bars_in_text === 0 && standalone.body_chrome === false && standalone.feedbar_visible === true && standalone.text_story_present === true, standalone);
  await capture(page,'list-split-text-1200.png',2,'','list-split-text-1200',1);

  // 11) reload server state: page 1 all clicked/read; load page 2 for unclicked records
  await page.setViewportSize({ width: 390, height: 844 });
  await page.waitForTimeout(350);
  const serverList = await reloadServerState(page, feedId, [...expectedRead], [...expectedUnread], 'list', true);
  result.feeds.push({ label, feedId, nonTarget, switched, expectedRead: [...expectedRead].sort(), expectedUnread: [...expectedUnread].sort(), serverList, visibleControls });
}
async function runMagazineFeed(page, feedId, hashes, result) {
  const label = 'magazine';
  await openFeed(page, feedId);
  result.assets.push(await checkRuntimeAssets(page, label));
  const nonTarget = await forceNonTargetViaMore(page);
  const switched = await switchViaMoreToTarget(page, 'magazine');
  check('magazine: forced non-target -> real More sheet -> magazine+Text', nonTarget.after.layout.includes('NB-layout-grid') && nonTarget.after.view === 'feed' && switched.layout.includes('NB-layout-magazine') && switched.view === 'text', { nonTarget, switched });
  await capture(page,null,1,'','layout',1);
  const initialFeed = await checkServerFeedState('magazine', feedId, [], hashes.slice(0, 6), 0, 'before open');
  const expectedRead = new Set();
  const expectedUnread = new Set([hashes[0], hashes[5]]);

  const h1 = hashes[1];
  const a1 = await openWithAnchor(page, h1);
  await waitForMarkRead(h1);
  const open1 = await rowState(page);
  check('magazine: touch text-mode open shows visible back/next inside viewport and single top bar', a1.safe && a1.rowVisible && a1.titleHit && open1.bar_visible && controlsInViewport(open1) && open1.feedbar_visible === false && open1.body_chrome === true && open1.selected_visible === false && Math.abs(open1.scroll_top - a1.scrollTop) <= 2, { a1, open1 });
  await capture(page,'magazine-text-open.png',1,'article','magazine-text-open',1);
  await tapBack(page);
  expectedRead.add(h1);
  const a1back = await anchorOf(page, h1);
  check('magazine: touch back restores top bar and same-row anchor', a1back.rowVisible === true && Math.abs(a1back.scrollTop - a1.scrollTop) <= 2, { a1, a1back });
  await capture(page,'magazine-text-back.png',1,'row','magazine-text-back',1);
  result.dot.push(await checkDots(page, 'magazine-dot', 'light', 'magazine-dot'));
  result.dot.push(await checkDots(page, 'magazine-dot', 'dark', 'magazine-dot'));
  await setTheme(page, false);

  const h2 = hashes[2];
  for (const key of ['Enter', 'Space']) {
    const a2 = await openWithAnchor(page, h2);
    if (key === 'Enter') await waitForMarkRead(h2);
    await page.locator('#story_titles .NB-story-detail .NB-story-mobile-back').focus();
    await page.keyboard.press(key);
    await waitForNoDetail(page);
    await page.waitForTimeout(250);
    expectedRead.add(h2);
    const st = await rowState(page);
    const a2back = await anchorOf(page, h2);
    check(`magazine: keyboard back ${key} returns focus to original row link`, st.active_element?.tag === 'A' && st.active_element?.story_hash === h2 && st.layout.includes('NB-layout-magazine') && st.story_view === 'text' && st.detail_present === false && st.feedbar_visible === true && st.body_chrome === false && a2back.rowVisible === true && Math.abs(a2back.scrollTop - a2.scrollTop) <= 2, { a2, st, a2back });
    await capture(page,null,2,'',`back-${key}`,1);
  }

  const h3 = hashes[3], h4 = hashes[4];
  const a3 = await openWithAnchor(page, h3);
  await waitForMarkRead(h3);
  const beforeNext = await rowState(page);
  const trace = { a3, beforeNext, nextCard: await anchorOf(page,h4) };
  result.magazine_return = trace;
  await tapAtControl(page,beforeNext,'next');
  await waitForDetail(page, h4);
  await waitForMarkRead(h4);
  const afterNext = await rowState(page);
  expectedRead.add(h3); expectedRead.add(h4);
  trace.afterNext = afterNext;
  const { rail } = afterNext.controls;
  const safeStart = Math.max(0,afterNext.scroller_rect.y);
  const safeEnd = Math.min(afterNext.viewport.h, afterNext.scroller_rect.bottom,
    rail?.w>rail?.h && rail.bottom>=afterNext.viewport.h-1 ? rail.y : Infinity);
  // Measure the next card before it is replaced by the article. Reserve its
  // height for Back, bounded by the usable viewport on very small phones.
  const cardHeight = trace.nextCard.rowBottom - trace.nextCard.rowTop;
  const end = Math.max(afterNext.bar_rect.bottom,afterNext.bar_rect.y + Math.min(cardHeight,safeEnd-safeStart));
  trace.nextOffset = nearestOffset(beforeNext.scroll_top,afterNext.scroll_top,afterNext.bar_rect.y,end,safeStart,safeEnd);
  check('magazine: exact next article, only necessary reveal, both controls touchable', afterNext.selected_hash === h4 &&
    afterNext.detail_text.includes('RC2_ASTRA_FULLTEXT_' + h4) && controlsInViewport(afterNext) && afterNext.controls.next.usable &&
    afterNext.controls.back.usable && trace.nextOffset.error <= 2, trace);
  await capture(page,null,4,'','next',1);
  await tapAtControl(page, afterNext,'back');
  await page.waitForFunction(() => !document.querySelector('#story_titles .NB-story-detail .NB-feed-story'), null, {timeout:6000});
  trace.immediate = await anchorOf(page,h4);
  await page.waitForTimeout(520);
  const a4back = await anchorOf(page, h4);
  trace.restored = a4back;
  trace.afterBack = await rowState(page);
  trace.backOffset = nearestOffset(afterNext.scroll_top,a4back.scrollTop,a4back.rowTop,a4back.rowBottom,a4back.scrollerTop,a4back.safeBottom);
  trace.ok = a4back.hash === h4 && a4back.rowVisible && a4back.safe && a4back.titleHit && trace.afterBack.selected_count === 0 &&
    trace.afterBack.feedbar_visible && !trace.afterBack.body_chrome && trace.nextOffset.error <= 2 && trace.backOffset.error <= 2 &&
    trace.immediate.rowVisible && trace.immediate.safe && trace.immediate.titleHit &&
    ['rowTop','rowBottom','scrollerTop'].every(k => Math.abs(trace.immediate[k]-a4back[k]) <= 2) &&
    Math.abs(a4back.scrollTop-afterNext.scroll_top) <= 80 && Math.abs(trace.immediate.scrollTop-a4back.scrollTop) <= 2;
  check('magazine: nearest unobstructed collapsed target and stable scroll after touch back',trace.ok,trace);
  await capture(page,null,4,'','next-back',1);

  // resize round-trip for magazine
  await page.setViewportSize({ width: 750, height: 844 });
  await page.waitForTimeout(350);
  await openWithAnchor(page, h4);
  const r750a = await resizeShot(page, label, 'before', 750, h4);
  await page.setViewportSize({ width: 800, height: 844 });
  const r800 = await resizeShot(page, label, 'wide', 800, h4);
  await page.setViewportSize({ width: 750, height: 844 });
  const r750b = await resizeShot(page, label, 'return', 750, h4);
  await rapidResize(page,label,h4);
  check('magazine: resize 750->800->750 keeps article open and syncs chrome', r750a.bar_visible && r750a.feedbar_visible === false && r750a.selected_visible === false && r750a.body_chrome === true && r800.feedbar_visible === true && r800.bar_display === 'none' && r800.selected_visible === true && r800.body_chrome === false && r750b.bar_visible && r750b.feedbar_visible === false && r750b.selected_visible === false && r750b.body_chrome === true, { r750a, r800, r750b });
  checks.at(-1).frames=[r750a.frame,r800.frame,r750b.frame];
  await tapBack(page);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.waitForTimeout(350);
  const serverMag = await reloadServerState(page, feedId, [...expectedRead], [...expectedUnread], 'magazine', false);
  result.feeds.push({ label, feedId, nonTarget, switched, expectedRead: [...expectedRead].sort(), expectedUnread: [...expectedUnread].sort(), serverMag });
  await checkRevealReadState(page,feedId,hashes);
  // Reset only the collapsed list, before arming the second preference probe.
  await tapBack(page);
  await page.evaluate(()=>{document.querySelector('#story_titles').scrollTop=0;});
  await checkRevealReadState(page,feedId,hashes,'coalesce');
  await tapBack(page);
  await page.evaluate(()=>{document.querySelector('#story_titles').scrollTop=0;});
  await checkRevealReadState(page,feedId,hashes,'highlight');
  await checkSelectedScroll(page,feedId,hashes,false);
}

// Use an unheld feed: opening_feed would bypass the scroll-to-read handler.
// Reopen the already read fifth story in List, with #1 still eligible and unread.
async function checkRevealReadState(page,feedId,hashes,variant='fill') {
  const first=hashes[0],target=hashes[4];
  const coalesce=variant==='coalesce', lateHighlight=variant==='highlight';
  if(variant==='fill'){
    await switchViaMoreToTarget(page,'list');
    await page.setViewportSize({width:390,height:726});
  }
  await page.waitForTimeout(1200);
  await page.waitForFunction(()=>!NEWSBLUR.reader.flags.opening_feed && !NEWSBLUR.reader.flags.opening_story &&
    NEWSBLUR.assets.stories.length>=12 && !document.querySelector('#story_titles .NB-story-title.NB-selected'),null,{timeout:8000});
  const before=await anchorOf(page,target);
  const probe=await page.evaluateHandle(({first,target,coalesce,lateHighlight})=>{
    const sc=document.querySelector('#story_titles'), reader=NEWSBLUR.reader, assets=NEWSBLUR.assets;
    const titles=NEWSBLUR.app.story_titles;
    const pref='mark_read_on_scroll_titles',prior=NEWSBLUR.Preferences[pref];
    const model=assets.stories.get_by_story_hash(first), row=model.story_title_view.el;
    const status=()=>({read:model.get('read_status'),dom:row.querySelector('.NB-story-title').classList.contains('read')});
    const view=assets.stories.get_by_story_hash(target).story_title_view;
    const title=view.el.querySelector('.NB-storytitles-title');
    const box=title.getBoundingClientRect(), events=[], initial=status();
    const reveal=view.reveal_mobile_target, inputs=[], writes=[];
    const inputTypes=['wheel','touchmove','keydown','pointerdown'];
    const input=e=>inputs.push({type:e.type,at:performance.now()});
    const highlightId='rc2-astra-after-reveal';
    let revealIndex, onHighlightScroll;
    if(coalesce){
      view.reveal_mobile_target=function(reading,body){
        const start=sc.scrollTop;
        if(reading && body) for(const type of inputTypes) document.addEventListener(type,input,true);
        const result=reveal.apply(this,arguments);
        if(reading && body){
          // A second programmatic write in the same JS turn, after the real
          // reveal has read back its offset and before native scroll dispatch.
          const guard=titles.release_body_reveal;
          const write={start,revealed:sc.scrollTop,baseline:titles.last_scroll_top,at:performance.now(),
            priorEvents:events.length,guarded:!!guard && !!reader.flags.opening_story};
          sc.scrollTop+=16;
          writes.push({...write,final:sc.scrollTop,after:performance.now(),count:events.length,
            sameGuard:!!guard && titles.release_body_reveal===guard && !!reader.flags.opening_story});
        }
        return result;
      };
    }
    // Scope the real preference lookup to this disposable page, without saving it.
    NEWSBLUR.Preferences[pref]=true;
    function sample(){
      const p=$(sc).offset(),hit=document.elementFromPoint(p.left+30,p.top+30)?.closest('.NB-story-title-container');
      return {at:performance.now(),top:sc.scrollTop,enabled:assets.preference(pref),loading:!!reader.flags.opening_feed,
        guarded:!!reader.flags.opening_story,active:reader.active_story?.get('story_hash'),hit:hit?.dataset.nbStoryHash,
        eligible:model.score()>=reader.get_unread_view_score() && assets.preference('read_story_delay')===0,
        unread:model.get('read_status')===0};
    }
    function observe(e){
      if(e.target!==sc) return;
      const event={...sample(),trusted:e.isTrusted,writes:writes.length,baseline:titles.last_scroll_top,
        pending:!!titles.release_body_reveal,scrollInput:!!titles.release_body_reveal?.scroll_input,inputs:inputs.length};
      if(lateHighlight){
        event.highlight=!!view.el.querySelector(`.NB-highlight-focus[data-highlight-id="${highlightId}"]`);
        event.status=status();
      }
      events.push(event);
      requestAnimationFrame(()=>{event.released=!reader.flags.opening_story;});
    }
    function afterScroll(e){
      if(e.target!==sc || reader.flags.opening_story || titles.release_body_reveal) return;
      const event=events.at(-1);
      event.releasedAt=performance.now();
      if(lateHighlight && revealIndex===undefined && event.trusted && event.pending && event.guarded){
        revealIndex=events.length-1;
        for(const type of inputTypes) document.addEventListener(type,input,true);
      }
      if(event.highlight && onHighlightScroll) onHighlightScroll(events.length-1);
    }
    // Request a real fill after release, observing its delayed zero-argument
    // call without replacing the registered scroll listener or the read logic.
    async function fill(){
      const original=titles.scroll, issued=performance.now(), count=titles.collection.page_fill_outs;
      let timer,queued=false;
      try {
        return await new Promise((resolve,reject)=>{
          timer=setTimeout(()=>reject(new Error('no delayed fill callback')),2000);
          titles.scroll=function(...args){
            if(args.length) return original(...args);
            const before=sample();
            try {
              original();
              resolve({issued,count,scheduled:titles.collection.page_fill_outs,queued,before,after:sample()});
            } catch(error){reject(error);}
          };
          titles.fill_out();
          queued=true;
        });
      } finally {clearTimeout(timer); titles.scroll=original;}
    }
    async function followHighlight(){
      const story=view.model, detail=view.text_view?.story_detail;
      const quote='RC2_ASTRA_FULLTEXT_'+target;
      const oldUrl=location.href, oldHistory=history.state, oldHighlights=story.get('highlights');
      const url=new URL(oldUrl);
      if(revealIndex===undefined || !detail || detail.model!==story || !sc.contains(detail.el) ||
          !detail.$('.NB-feed-story-content').text().includes(quote) || url.searchParams.has('highlight')) {
        throw new Error('late highlight fixture missing released reveal or full text');
      }
      url.searchParams.set('highlight',highlightId);
      const oldScrolledFor=detail._highlight_scrolled_for;
      const before={...sample(),pending:!!titles.release_body_reveal,status:status(),inputs:inputs.length,eventCount:events.length};
      let timer;
      try {
        history.replaceState(oldHistory,'',url);
        story.set('highlights',[{id:highlightId,quote}],{silent:true});
        const secondIndex=await new Promise((resolve,reject)=>{
          timer=setTimeout(()=>reject(new Error('no native scroll from the real highlight locator')),2000);
          onHighlightScroll=resolve;
          // The production matcher schedules scrollIntoView on the marked quote.
          detail.apply_starred_story_selections();
        });
        return {id:highlightId,quote,revealIndex,secondIndex,before,after:{...sample(),
          pending:!!titles.release_body_reveal,status:status(),inputs:inputs.length}};
      } finally {
        clearTimeout(timer);
        onHighlightScroll=null;
        history.replaceState(oldHistory,'',oldUrl);
        if(oldHighlights===undefined) story.unset('highlights',{silent:true});
        else story.set('highlights',oldHighlights,{silent:true});
        detail._highlight_scrolled_for=oldScrolledFor;
        detail.apply_starred_story_selections(true);
      }
    }
    sc.addEventListener('scroll',observe,true);
    sc.addEventListener('scroll',afterScroll);
    return {x:box.left+box.width/2,y:box.top+box.height/2,fill,followHighlight,finish:()=>{
      sc.removeEventListener('scroll',observe,true);
      sc.removeEventListener('scroll',afterScroll);
      if(coalesce) delete view.reveal_mobile_target;
      if(coalesce || lateHighlight){
        for(const type of inputTypes) document.removeEventListener(type,input,true);
      }
      NEWSBLUR.Preferences[pref]=prior;
      return {events,inputs,writes,initial,final:status(),current:model===assets.stories.get_by_story_hash(first)&&sc.contains(row),
        released:!reader.flags.opening_story};
    }};
  },{first,target,coalesce,lateHighlight});
  let trace,opened,fill,highlight;
  try {
    const {x,y}=await probe.evaluate(p=>({x:p.x,y:p.y}));
    await page.touchscreen.tap(x,y);
    await waitForDetail(page,target);
    await page.waitForTimeout(500);
    fill=await probe.evaluate(p=>p.fill());
    opened=await rowState(page);
    if(lateHighlight) highlight=await probe.evaluate(p=>p.followHighlight());
  } finally {
    trace=await probe.evaluate(p=>p.finish());
    await probe.dispose();
  }
  const response=await page.request.get(`${BASE}/reader/feed/${feedId}?page=1&order=newest&read_filter=all`,
    {timeout:5000,maxRedirects:0});
  const server={url:response.url().slice(BASE.length),status:response.status(),
    rows:(await response.json()).stories.map(s=>[s.story_hash,s.read_status])};
  const receipts=markReadResponses.filter(r=>r.label==='magazine' &&
    (r.request_hashes.includes(first)||r.response_hashes.includes(first)));
  const line=opened.reading_lines.find(l=>l.kind==='.NB-feed-story-content p');
  const safeBottom=Math.min(opened.scroller_rect.bottom,opened.controls.rail.y,opened.viewport.h);
  const detail={first,target,before,trace,fill,server,receipts,top:opened.scroll_top,layout:opened.layout,view:opened.story_view,
    selected:opened.selected_hash,viewport:opened.viewport,line,safeBottom};
  if(lateHighlight) detail.highlight=highlight;
  const [write]=trace.writes, event=trace.events[write?.count];
  const combined=trace.writes.length===1 && trace.inputs.length===0 && write.start===before.scrollTop &&
    write.revealed>write.start && write.revealed===write.baseline && write.final===write.revealed+16 &&
    write.final===opened.scroll_top && write.guarded && write.sameGuard && write.count===write.priorEvents &&
    event?.writes===1 && event.inputs===0 && event.scrollInput===false && event.pending && event.baseline===write.revealed &&
    write.at<=write.after && write.after<=event.at;
  const reveal=trace.events[highlight?.revealIndex], second=trace.events[highlight?.secondIndex];
  const later=lateHighlight && reveal && second && trace.inputs.length===0 &&
    highlight.revealIndex===trace.events.findIndex(e=>e.trusted && e.pending && e.guarded) &&
    highlight.revealIndex<highlight.before.eventCount && highlight.before.eventCount===highlight.secondIndex &&
    !reveal.scrollInput && highlight.before.top===reveal.top && reveal.releasedAt<fill.issued &&
    fill.after.at<=highlight.before.at && highlight.before.at<second.at &&
    second.baseline===highlight.before.top && second.top>reveal.top && second.highlight && second.trusted &&
    hashes.indexOf(second.hit)>0 && second.releasedAt<=highlight.after.at && highlight.after.top===second.top &&
    [highlight.before,second,highlight.after].every(s=>s.active===target && s.enabled===true && !s.loading &&
      !s.pending && !s.guarded && s.eligible && s.unread && s.inputs===0 && s.status.read===0 && !s.status.dom);
  const name=coalesce?'magazine: coalesced programmatic scroll without input preserves unread state':lateHighlight?
    'magazine: highlight scroll after body reveal without input preserves unread state':
    'magazine: List body reveal keeps the earlier unclicked story unread with scroll marking enabled';
  check(name, (coalesce?combined:trace.writes.length===0) && (!lateHighlight || later) &&
    before.safe && before.titleHit && before.scrollTop===0 && opened.scroll_top>0 && opened.selected_hash===target &&
    opened.layout.includes('NB-layout-list') && opened.story_view==='text' && line?.text.includes('RC2_ASTRA_FULLTEXT_'+target) &&
    line.y>=0 && line.bottom<=safeBottom && line.bottom+opened.scroll_top>safeBottom && trace.current && trace.released &&
    [trace.initial,trace.final].every(s=>s.read===0 && !s.dom) && !receipts.length &&
    trace.events.some(e=>(!coalesce || e===event) && (!lateHighlight || e===reveal) &&
      e.top===opened.scroll_top && e.active===target && e.hit===hashes[1] && e.trusted &&
      e.enabled===true && !e.loading && e.eligible && e.unread && e.guarded && e.released && e.at<=e.releasedAt && e.releasedAt<fill.issued) &&
    fill.queued && fill.scheduled===fill.count+1 && fill.issued<fill.before.at && fill.before.at<=fill.after.at &&
    [fill.before,fill.after].every(s=>s.top===opened.scroll_top && s.active===target && s.hit===hashes[1] &&
      s.enabled===true && !s.loading && s.eligible && s.unread && !s.guarded) &&
    server.status===200 && server.rows.length===6 && server.rows.every(([h,v],i)=>h===hashes[i] && v===(i>0&&i<5?1:0)),detail);
}
async function markPage1ReadViaUi(page, hashes) {
  for (const hash of hashes.slice(0, 6)) {
    await openWithAnchor(page, hash);
    await waitForMarkRead(hash);
    await tapBack(page);
  }
}
async function runPaginateSuccess(page, feedId, hashes, result) {
  const label = 'paginate_ok';
  await openFeed(page, feedId);
  result.assets.push(await checkRuntimeAssets(page, label));
  const nonTarget = await forceNonTargetViaMore(page);
  const switched = await switchViaMoreToTarget(page, 'list');
  const initialFeed = await checkServerFeedState(label, feedId, [], hashes.slice(0, 6), 0, 'before open');
  await markPage1ReadViaUi(page, hashes);
  const expectedRead = new Set(hashes.slice(0, 7));
  const expectedUnread = new Set(hashes.slice(7, 12));
  await openWithAnchor(page, hashes[5]);
  const paged = await paginate(page, hashes, false);
  await capture(page,'paginate-ok.png',6,'article');
  // Touch the very button that received keyboard focus, without locator scrolling.
  await tapAtControl(page,paged,'next');
  await waitForDetail(page,hashes[7]);
  const receipt = await waitForMarkRead(hashes[7]);
  const touched = await rowState(page);
  result.pagination_touch = { from:paged.selected_hash, target:touched.selected_hash, mark_code:receipt?.response_code,
    controls:touched.controls, ok:touched.selected_hash === hashes[7] && touched.active_story === hashes[7] &&
      touched.controls.back.usable && touched.controls.next.usable && receipt?.response_code === 1 };
  check('paginate_ok: physical center tap advances to exact eighth article',result.pagination_touch.ok,result.pagination_touch);
  await capture(page,null,7,'','eighth',1);
  expectedRead.add(hashes[7]); expectedUnread.delete(hashes[7]);
  await tapAtControl(page,touched,'back');
  await waitForNoDetail(page);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.waitForTimeout(300);
  const server = await reloadServerState(page, feedId, [...expectedRead], [...expectedUnread], label, true);
  result.feeds.push({ label, feedId, nonTarget, switched, expectedRead: [...expectedRead].sort(), expectedUnread: [...expectedUnread].sort(), server, initialFeed });
}
async function runPaginateCancel(page, feedId, hashes, result) {
  const label = 'paginate_cancel';
  await openFeed(page, feedId);
  result.assets.push(await checkRuntimeAssets(page, label));
  await forceNonTargetViaMore(page);
  await switchViaMoreToTarget(page, 'list');
  const initialFeed = await checkServerFeedState(label, feedId, [], hashes.slice(0, 6), 0, 'before open');
  await markPage1ReadViaUi(page, hashes);
  await openWithAnchor(page, hashes[5]);
  await paginate(page, hashes, true);
  await capture(page,'paginate-cancel.png',6,'article');
  const expectedRead = new Set(hashes.slice(0, 7));
  const expectedUnread = new Set(hashes.slice(7, 12));
  const server = await reloadServerState(page, feedId, [...expectedRead], [...expectedUnread], label, true);
  result.feeds.push({ label, feedId, expectedRead: [...expectedRead].sort(), expectedUnread: [...expectedUnread].sort(), server, initialFeed });
}
async function runRtl(page, feedId, hashes, result) {
  const label = 'rtl';
  await openFeed(page, feedId);
  result.assets.push(await checkRuntimeAssets(page, label));
  const nonTarget = await forceNonTargetViaMore(page);
  const switched = await switchViaMoreToTarget(page, 'list');
  const dir = await page.evaluate(() => document.documentElement.dir);
  check('rtl: real More sheet reaches list+Text with html dir=rtl', dir === 'rtl' && nonTarget.after.layout.includes('NB-layout-grid') && switched.layout.includes('NB-layout-list') && switched.view === 'text', { dir, nonTarget, switched });
  await capture(page,null,1,'','layout',1);
  const initialFeed = await checkServerFeedState('rtl', feedId, [], hashes.slice(0, 6), 0, 'before open');
  const h1 = hashes[1];
  const a1 = await openWithAnchor(page, h1);
  await waitForMarkRead(h1);
  const open = await rowState(page);
  const drawer = await page.locator('.left-pane').boundingBox();
  check('rtl: closed drawer clears the entire viewport and both controls are touchable',
    drawer && drawer.x >= open.viewport.w && open.controls.back.usable && open.controls.next.usable, { drawer, open });
  check('rtl: text-mode back bar is visible inside viewport and single top bar', open.bar_visible && controlsInViewport(open) && open.feedbar_visible === false && open.body_chrome === true && open.selected_visible === false, { a1, open });
  await capture(page,'rtl-text-open.png',1,'article','rtl-text-open',2);
  await tapAtControl(page,open,'back');
  await waitForNoDetail(page);
  const back = await rowState(page);
  const a1back = await anchorOf(page, h1);
  check('rtl: touch back restores top bar and same-row anchor', back.feedbar_visible === true && back.body_chrome === false && a1back.rowVisible === true && Math.abs(a1back.scrollTop - a1.scrollTop) <= 2, { a1, back, a1back });
  await capture(page,'rtl-text-back.png',1,'row','rtl-text-back',1);
  result.dot.push(await checkDots(page, 'rtl-dot', 'light', 'rtl-dot'));
  result.dot.push(await checkDots(page, 'rtl-dot', 'dark', 'rtl-dot'));
  await setTheme(page, false);
  const expectedRead = new Set([h1]);
  const expectedUnread = new Set(hashes.slice(0, 6).filter((h) => h !== h1));
  const server = await reloadServerState(page, feedId, [...expectedRead], [...expectedUnread], 'rtl', false);
  result.rtl = { dir, nonTarget, switched, drawer, open, back, a1back, server };
  await checkUserScrollRead(page,feedId,hashes);
  await checkSelectedScroll(page,feedId,hashes,true);
}

// A different feed, after its original reload proof: the first row is still
// unread and the second was explicitly opened. Do not write scrollTop here.
async function checkUserScrollRead(page,feedId,hashes) {
  const first=hashes[0], start=markReadResponses.length;
  await page.waitForFunction(()=>NEWSBLUR.assets.stories.length>=12 && !NEWSBLUR.reader.flags.opening_feed &&
    !NEWSBLUR.reader.flags.opening_story && !document.querySelector('#story_titles .NB-story-title.NB-selected'),null,{timeout:8000});
  const probe=await page.evaluateHandle(first=>{
    const sc=document.querySelector('#story_titles'),reader=NEWSBLUR.reader,assets=NEWSBLUR.assets;
    const pref='mark_read_on_scroll_titles',prior=NEWSBLUR.Preferences[pref],events=[];
    const model=assets.stories.get_by_story_hash(first);
    const state=()=>({top:sc.scrollTop,read:model.get('read_status'),enabled:assets.preference(pref),
      loading:!!reader.flags.opening_feed,guarded:!!reader.flags.opening_story,at:performance.now()});
    const observe=e=>{
      const p=$(sc).offset(),hit=document.elementFromPoint(p.left+30,p.top+30)?.closest('.NB-story-title-container');
      if(e.type==='scroll' && e.target!==sc) return;
      events.push({...state(),kind:e.type,trusted:e.isTrusted,hit:hit?.dataset.nbStoryHash,delta:e.deltaY||0});
    };
    NEWSBLUR.Preferences[pref]=true;
    const before=state();
    sc.addEventListener('wheel',observe,{capture:true,passive:false});
    sc.addEventListener('scroll',observe,true);
    return ()=>{
      sc.removeEventListener('wheel',observe,true);
      sc.removeEventListener('scroll',observe,true);
      const after=state();
      NEWSBLUR.Preferences[pref]=prior;
      return {before,events,after};
    };
  },first);
  let trace,receipt;
  try {
    await page.mouse.move(195,400);
    await page.mouse.wheel(0,160);
    receipt=await waitForMarkRead(first);
  } finally {
    trace=await probe.evaluate(f=>f());
    await probe.dispose();
  }
  const response=await page.request.get(`${BASE}/reader/feed/${feedId}?page=1&order=newest&read_filter=all`,
    {timeout:5000,maxRedirects:0});
  const server={url:response.url().slice(BASE.length),status:response.status(),
    rows:(await response.json()).stories.map(s=>[s.story_hash,s.read_status])};
  const {before,events,after}=trace;
  const wheel=events.findIndex(e=>e.kind==='wheel' && e.trusted && e.delta>0 && e.read===0 && e.enabled===true);
  check('rtl: real wheel scroll marks the first story read and persists it',
    before.top===0 && before.read===0 && before.enabled===true && !before.loading && !before.guarded &&
    wheel>=0 && events.slice(wheel+1).some(e=>e.kind==='scroll' && e.trusted && e.at>=events[wheel].at && e.top>0 && e.hit===hashes[1] &&
      e.enabled===true && !e.loading && !e.guarded && e.read===0) && after.read===1 && after.top>0 &&
    receipt?.label==='rtl' && markReadResponses.indexOf(receipt)>=start && receipt.request_hashes.includes(first) &&
    receipt.response_hashes.includes(first) && server.status===200 && server.rows.length===6 &&
    server.rows.every(([h,v],i)=>h===hashes[i] && v===(i<2?1:0)),{first,start,trace,receipt,server});
}

// Separate the read-state histories: Magazine #1 stays unread; the RTL keyboard
// check uses #3 after the independent wheel check has marked RTL #1.
async function checkSelectedScroll(page,feedId,hashes,keyboard) {
  const first=hashes[keyboard?2:0], target=hashes[keyboard?3:4];
  if(keyboard){
    await openWithAnchor(page,target);
    if(!await waitForMarkRead(target)) throw new Error('selected keyboard fixture was not marked on open');
    await page.evaluate(()=>{if(document.activeElement!==document.body) document.activeElement.blur();});
  }
  const waitIdle=()=>page.waitForFunction(h=>{
    const r=NEWSBLUR.reader, t=NEWSBLUR.app.story_titles;
    return r.active_story?.get('story_hash')===h && r.active_story.get('selected') && !r.flags.opening_feed &&
      !r.flags.opening_story && !t.release_body_reveal && !r.inline_pending;
  },target,{timeout:8500});
  await waitIdle();
  const probe=await page.evaluateHandle(({first,target,keyboard})=>{
    const r=NEWSBLUR.reader, assets=NEWSBLUR.assets, titles=NEWSBLUR.app.story_titles;
    const sc=document.querySelector('#story_titles'), story=r.active_story, oldRow=story.story_title_view.el;
    const model=assets.stories.get_by_story_hash(first), prefs=NEWSBLUR.Preferences;
    const names=['mark_read_on_scroll_titles','keyboard_verticalarrows','arrow_scroll_spacing'];
    const prior=Object.fromEntries(names.map(k=>[k,prefs[k]]));
    const events=[], inputs=[], selections=[];
    const activeRow=()=>story.story_title_view.el;
    const selection=(m,value)=>selections.push({value,at:performance.now()});
    const state=()=>{
      const p=$(sc).offset(), hit=document.elementFromPoint(p.left+30,p.top+30)?.closest('.NB-story-title-container');
      const row=model.story_title_view.el;
      return {at:performance.now(),width:innerWidth,phone:matchMedia('(max-width: 620px)').matches,
        layout:sc.className,view:r.story_view,active:r.active_story?.get('story_hash'),selected:story.get('selected'),
        sameStory:r.active_story===story && assets.stories.get_by_story_hash(target)===story && titles.collection.get(story)===story,
        sameUnread:assets.stories.get_by_story_hash(first)===model && sc.contains(row),
        rebuilt:activeRow()!==oldRow && !oldRow.isConnected && sc.contains(activeRow()),
        top:sc.scrollTop,baseline:titles.last_scroll_top,hit:hit?.dataset.nbStoryHash,
        guard:!!r.flags.opening_story || !!titles.release_body_reveal,loading:!!r.flags.opening_feed,
        enabled:assets.preference('mark_read_on_scroll_titles'),vertical:assets.preference('keyboard_verticalarrows'),
        body:document.activeElement===document.body,eligible:model.score()>=r.get_unread_view_score() && assets.preference('read_story_delay')===0,
        read:model.get('read_status'),dom:row.querySelector('.NB-story-title').classList.contains('read')};
    };
    const onScroll=e=>{if(e.target===sc) events.push({...state(),trusted:e.isTrusted});};
    const onInput=e=>inputs.push({type:e.type,key:e.key,at:performance.now(),trusted:e.isTrusted,
      body:e.target===document.body && document.activeElement===document.body});
    const onKey=e=>{if(inputs.at(-1)?.type==='keydown') inputs.at(-1).handled=e.defaultPrevented;};
    const types=['wheel','touchstart','touchmove','pointerdown','keydown'];
    sc.addEventListener('scroll',onScroll,true);
    for(const type of types) document.addEventListener(type,onInput,true);
    document.addEventListener('keydown',onKey);
    story.on('change:selected',selection);
    prefs[names[0]]=true;
    if(keyboard) prefs[names[1]]='scroll';
    const before=state();
    return {before, prepare:()=>{
      const top=sc.scrollTop, rowBox=activeRow().getBoundingClientRect(), probeY=$(sc).offset().top+30;
      const wanted=top+rowBox.top-probeY+48, max=sc.scrollHeight-sc.clientHeight;
      if(keyboard){
        // Aim the real global arrow scroll at the selected row, with room for an actual move.
        prefs[names[2]]=Math.round(Math.min(max-top,Math.max(32,wanted-top)));
        return {start:state(),amount:prefs[names[2]],eventCount:events.length};
      }
      const destination=Math.min(max,Math.abs(wanted-top)<16?wanted+32:wanted);
      const start=state(), eventCount=events.length;
      sc.scrollTop=destination;
      return {start,amount:sc.scrollTop-start.top,at:performance.now(),end:sc.scrollTop,eventCount};
    }, finish:()=>{
      const after=state();
      sc.removeEventListener('scroll',onScroll,true);
      for(const type of types) document.removeEventListener(type,onInput,true);
      document.removeEventListener('keydown',onKey);
      story.off('change:selected',selection);
      for(const name of names){if(prior[name]===undefined) delete prefs[name];else prefs[name]=prior[name];}
      return {before,after,events,inputs,selections};
    }};
  },{first,target,keyboard});
  const start=markReadResponses.length;
  let move,trace,receipt=null;
  try {
    if(!keyboard){
      await page.setViewportSize({width:650,height:726});
      await waitForDetail(page,target);
      await waitIdle();
    }
    move=await probe.evaluate(p=>p.prepare());
    if(keyboard){
      await page.keyboard.press('ArrowDown');
      receipt=await waitForMarkRead(first);
    }
    await page.waitForTimeout(350);
  } finally {
    trace=await probe.evaluate(p=>p.finish());
    await probe.dispose();
  }
  const response=await page.request.get(`${BASE}/reader/feed/${feedId}?page=1&order=newest&read_filter=all`,
    {timeout:5000,maxRedirects:0});
  const server={url:response.url().slice(BASE.length),status:response.status(),
    rows:(await response.json()).stories.map(s=>[s.story_hash,s.read_status])};
  const {before,after,events,inputs,selections}=trace, s=move.start;
  const [key]=inputs, matches=r=>r.request_hashes.includes(first)||r.response_hashes.includes(first);
  const selected=x=>x.active===target && x.selected===true && x.sameStory && x.sameUnread && x.enabled===true &&
    x.layout.split(/\s+/).includes('NB-layout-list') && x.view==='text' && !x.loading && !x.guard && x.eligible;
  const reached=x=>selected(x) && x.trusted && x.top!==s.top && x.top!==x.baseline &&
    hashes.indexOf(x.hit)>hashes.indexOf(first) && x.read===0 && !x.dom;
  const expected=keyboard?[1,1,1,1,0,0]:[0,1,1,1,1,0];
  const ok=selected(before) && selected(s) && selected(after) && before.read===0 && !before.dom && s.read===0 && !s.dom &&
    selections.length===0 && before.at<=s.at && s.at<=after.at && !before.rebuilt &&
    server.status===200 && server.rows.length===6 && server.rows.every(([h,v],i)=>h===hashes[i] && v===expected[i]);
  const later=events.slice(move.eventCount);
  if(keyboard){
    check('rtl: selected article BODY ArrowDown scroll marks unread story and persists it',ok && !s.rebuilt && !after.rebuilt &&
      s.body && s.vertical==='scroll' && move.amount>0 && inputs.length===1 && key.type==='keydown' && key.key==='ArrowDown' &&
      key.trusted && key.body && key.handled && s.at<=key.at && after.top>s.top &&
      later.some(e=>reached(e) && e.top>s.top && key.at<e.at && e.at<=after.at) && after.read===1 && after.dom &&
      !markReadResponses.slice(0,start).some(matches) && receipt?.label==='rtl' && markReadResponses.indexOf(receipt)>=start &&
      receipt.request_hashes.includes(first) && receipt.response_hashes.includes(first),{first,target,start,trace,move,receipt,server});
  } else {
    check('magazine: programmatic scroll after 620px rebuild preserves unread state',ok && before.width===390 && before.phone &&
      s.width===650 && after.width===650 && !s.phone && !after.phone && s.rebuilt && after.rebuilt && inputs.length===0 &&
      Math.abs(move.amount)>=16 && move.end===s.top+move.amount &&
      later.some(e=>reached(e) && e.rebuilt && e.width===650 && e.top===move.end && move.at<=e.at && e.at<=after.at) &&
      after.read===0 && !after.dom && !markReadResponses.some(matches),{first,target,start,trace,move,receipt,server});
  }
}

const result = {
  negatives: [],
  schema: 'rc2-astra.mobile_reader_behavior.v1',
  run_identity: runIdentity,
  run_id: process.env.RC2_ASTRA_RUN_ID || runIdentity.run_id || '',
  run_attempt: process.env.RC2_ASTRA_RUN_ATTEMPT || runIdentity.run_attempt || '',
  event_sha: process.env.RC2_ASTRA_EVENT_SHA || runIdentity.event_sha || '',
  parent_sha: runIdentity.parent_sha || '',
  ref: process.env.RC2_ASTRA_REF || runIdentity.ref || '',
  uid: typeof process.getuid === 'function' ? process.getuid() : null,
  base: BASE,
  started_at: new Date().toISOString(),
  checks: [], failures: [], external_requests: [], mark_read_responses: [], feed_responses: [], page2_gates: [], frames: [], late: [], scenarios: [], assets: [], dot: [], feeds: [], rtl: null, edge_swipe: [],
  sheet800: null, magazine_return: null, pagination_touch: null
};
let browser = null;
try {
  const playwrightPath = path.join(NODE_MODULES_DIR, 'playwright-core');
  const pngPath = path.join(NODE_MODULES_DIR, 'pngjs');
  ({ chromium } = require(playwrightPath));
  ({ PNG } = require(pngPath));
  if (!chromium || !PNG) throw new Error('browser test dependencies are missing');
  const checkout = path.resolve(process.cwd()) + path.sep;
  const resolvedPlaywright = require.resolve(playwrightPath);
  const resolvedPng = require.resolve(pngPath);
  const chromeOutside = !!process.env.CHROME_PATH && !path.resolve(CHROME).startsWith(checkout);
  const browsersOutside = !!process.env.PLAYWRIGHT_BROWSERS_PATH && !path.resolve(process.env.PLAYWRIGHT_BROWSERS_PATH).startsWith(checkout);
  check('Node modules resolve from external tool cache outside checkout', !resolvedPlaywright.startsWith(checkout) && !resolvedPng.startsWith(checkout) && !NODE_MODULES_DIR.startsWith(checkout), { NODE_MODULES_DIR, resolvedPlaywright, resolvedPng });
  check('browser executable and browser cache are outside checkout', chromeOutside && browsersOutside, { CHROME, CHROME_PATH: process.env.CHROME_PATH || '', PLAYWRIGHT_BROWSERS_PATH: process.env.PLAYWRIGHT_BROWSERS_PATH || '' });
  if (!runIdentity || !runIdentity.ok) throw new Error('run-identity.json missing or not ok');
  const identityMatches = runIdentity.run_id === process.env.RC2_ASTRA_RUN_ID &&
    runIdentity.run_attempt === process.env.RC2_ASTRA_RUN_ATTEMPT &&
    runIdentity.event_sha === process.env.RC2_ASTRA_EVENT_SHA &&
    runIdentity.ref === process.env.RC2_ASTRA_REF;
  check('browser JSON matches actual run id/attempt/event SHA/ref', identityMatches, { runIdentity, env: { run_id: process.env.RC2_ASTRA_RUN_ID, run_attempt: process.env.RC2_ASTRA_RUN_ATTEMPT, event_sha: process.env.RC2_ASTRA_EVENT_SHA, ref: process.env.RC2_ASTRA_REF } });
  if (!identityMatches) throw new Error('run identity mismatch');
  if (process.getuid && process.getuid() === 0) throw new Error('browser/test process must not run as root');
  check('test process is unprivileged', typeof process.getuid === 'function' && process.getuid() !== 0, { uid: process.getuid && process.getuid() });
  if (!FEED_LIST || !FEED_MAGAZINE || !FEED_PAG_OK || !FEED_PAG_CANCEL || !FEED_RTL ||
      HASHES_LIST.length < 16 || HASHES_MAGAZINE.length < 6 || HASHES_PAG_OK.length < 12 || HASHES_PAG_CANCEL.length < 12 || HASHES_RTL.length < 6) {
    throw new Error('synthetic fixture env is incomplete');
  }
  browser = await chromium.launch({ executablePath: CHROME, headless: true,
    env: { ...process.env, FONTCONFIG_FILE: '/tmp/rc2-astra-tools/fonts.conf' },
    args: ['--no-sandbox', '--disable-dev-shm-usage', '--disable-background-networking'] });

  for (const spec of [
    { feedId: FEED_LIST, hashes: HASHES_LIST, run: runListFeed, label: 'list' },
    { feedId: FEED_MAGAZINE, hashes: HASHES_MAGAZINE, run: runMagazineFeed, label: 'magazine' },
    { feedId: FEED_PAG_OK, hashes: HASHES_PAG_OK, run: runPaginateSuccess, label: 'paginate_ok' },
    { feedId: FEED_PAG_CANCEL, hashes: HASHES_PAG_CANCEL, run: runPaginateCancel, label: 'paginate_cancel' },
    { feedId: FEED_RTL, hashes: HASHES_RTL, run: runRtl, label: 'rtl' }
  ]) {
    const { label } = spec;
    const start = checks.length, errorStart = failures.length, externalStart = externalRequests.length;
    const scenario = { label, feed_id: spec.feedId, hashes: spec.hashes, day:new Date().toISOString().slice(0,10), ok: false };
    result.scenarios.push(scenario);
    let ctx, page;
    try {
      currentLabel=label;
      ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 1, timezoneId:'UTC',
        isMobile: true, hasTouch: true, locale: label === 'rtl' ? 'ar-SA' : 'zh-CN', serviceWorkers: 'block' });
      if (['list', 'paginate_ok', 'paginate_cancel'].includes(label)) armPage2Gate(ctx, spec);
      await blockExternal(ctx);
      page = await ctx.newPage();
      page.scenario=scenario;
      track(page, label);
      await login(page, label === 'rtl' ? RTL_USERNAME : USERNAME, label === 'rtl' ? RTL_PASSWORD : PASSWORD);
      await initialSecondPage(page);
      await spec.run(page, spec.feedId, spec.hashes, result);
      scenario.timestamps=Object.fromEntries(feedResponses.filter(r=>r.label===label && r.feed_id===spec.feedId && r.status===200)
        .flatMap(r=>r.stories.map(s=>[s.story_hash,s.timestamp])));
      scenario.ok = !checks.slice(start).some(c => !c.pass && !c.optional) && externalRequests.length === externalStart &&
        failures.length === errorStart;
    } catch (e) {
      scenario.error = String(e).slice(0, 600);
      check(`${label}: scenario completed`, false, scenario.ask_failure ? {error:scenario.error,ask:scenario.ask_failure} : scenario.error);
    } finally {
      scenario.media = Array.from(page?.imageResponses || [], ([url,r]) => ({url,status:r.status()}));
      if (!scenario.ok) {
        try {
          if (!page || page.isClosed()) throw new Error('page unavailable');
          const name = `failure-${label}.png`;
          await page.screenshot({ path: path.join(EVIDENCE_DIR, name), timeout: 6000 });
          scenario.failure_shot = name;
        } catch (e) {
          scenario.screenshot_error = String(e).slice(0, 200);
          check(`${label}: failure screenshot`, false, scenario.screenshot_error);
        }
      }
      ctx?.__page2Gate?.resolve(false);
      if (ctx) await ctx.close().catch(e => check(`${label}: closed`, false, String(e).slice(0, 150)));
    }
  }

  currentLabel='global';
  check('no external business requests attempted in browser', externalRequests.length === 0, externalRequests);
} catch (e) {
  check('real browser verification completed', false, { error: String(e).slice(0, 900), stack: (e.stack || '').split('\n').slice(0, 8) });
} finally {
  if (browser) await browser.close().catch(() => {});
  result.checks = checks;
  for(const c of checks) if(c.pass) c.binding=frameDigest(JSON.parse(JSON.stringify([c.label,c.name,c.frames,c.detail])));
  result.failures = failures;
  result.external_requests = externalRequests;
  result.mark_read_responses = markReadResponses;
  result.feed_responses = feedResponses;
  result.unexpected_failures = failures;
  result.passed = checks.filter((c) => c.pass).length;
  result.failed = checks.filter((c) => !c.pass && !c.optional).length;
  result.finished_at = new Date().toISOString();
  fs.writeFileSync(path.join(EVIDENCE_DIR, 'rc2-astra-mobile-reader.json'), JSON.stringify(result) + '\n');
  console.log(`SUMMARY ${result.passed}/${checks.length} passed, ${result.failed} failed; failures=${failures.length}; unexpected=${result.unexpected_failures.length}; external=${externalRequests.length}`);
  process.exit(result.failed || result.unexpected_failures.length || externalRequests.length ? 1 : 0);
}
