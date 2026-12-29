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
function check(name, cond, detail, optional) {
  checks.push({ name, pass: !!cond, detail, optional: !!optional });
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
  await button.focus();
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
  check(`${p.label}: exact held request, response and focus`, passed, p);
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
      ? body.stories.map((story) => ({ story_hash: story.story_hash, read_status: story.read_status }))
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
      return { enabled, displayed, focused: ae === el, points, width:r.width, height:r.height,
        usable: enabled && displayed && r.width >= 44 && r.height >= 44 && points.every(p => p.owned) };
    };
    const controls = { next:control(next), back:control(back), ask:rect(document.querySelector('.NB-ai-ask-floating')),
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
      overflow: document.documentElement.scrollWidth - innerWidth,
      viewport: { w: innerWidth, h: innerHeight }
    };
  });
}
async function anchorOf(page, hash) {
  return page.evaluate((h) => {
    const scroller = document.querySelector('#story_titles');
    const sr = scroller.getBoundingClientRect();
    const row = document.querySelector(`#story_titles .NB-story-title-container[data-nb-story-hash="${h}"]`);
    if (!row) return { hash: h, found: false, scrollTop: scroller.scrollTop };
    const rr = row.getBoundingClientRect();
    const ask = document.querySelector('.NB-ai-ask-floating')?.getBoundingClientRect();
    const rail = document.querySelector('#NB-rail')?.getBoundingClientRect();
    const safeBottom = Math.min(innerHeight,sr.bottom,ask?.height ? ask.top-8 : Infinity,rail?.height ? rail.top : Infinity);
    const link = row.querySelector('a.story_title');
    const title = link?.querySelector('.NB-storytitles-title')?.getBoundingClientRect();
    const hit = title && document.elementFromPoint(title.left+title.width/2,title.top+title.height/2);
    return { hash: h, found: true, scrollTop: scroller.scrollTop, rowTopInView: +(rr.top - sr.top).toFixed(1), rowBottomInView: +(rr.bottom - sr.top).toFixed(1), rowVisible: rr.top >= sr.top - 1 && rr.bottom <= sr.bottom + 1,
      rowTop:rr.top, rowBottom:rr.bottom, scrollerTop:sr.top, safeBottom, titleHit:!!hit && link.contains(hit),
      safe:rr.top >= sr.top-1 && rr.bottom <= safeBottom+1 };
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
  const {x,y} = hit.points[0];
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
  const buf = await page.screenshot({ path: shot });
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
  check(`${label}: ${theme} same-screen read/unread dot visible, read hidden, 2-line clamp`, dotState.bodyDark === (theme === 'dark') && !!dotState.read && !!dotState.unread && dotOk && readOk && outsideTitle && titleOk && dotState.overflow <= 1, { dotState, center, readCenter, dotPx, readPx, rowBg, readBg, dotDist: colorDist(dotPx, rowBg), readDist: colorDist(readPx, readBg), titleOk, outsideTitle, shot });
  return { label, theme, shot, dotState, dotPx, readPx, dotDist: colorDist(dotPx, rowBg), readDist: colorDist(readPx, readBg) };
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
  const state = await rowState(page);
  const file = `${label}-resize-${stage}-${width}.png`;
  const bytes = await page.screenshot({ path: path.join(EVIDENCE_DIR, file) });
  const image = PNG.sync.read(bytes);
  const ok = state.viewport.w === width && state.viewport.h === 844 && state.detail_present &&
    state.selected_hash === hash && state.active_story === hash && state.layout.includes(`NB-layout-${label}`) &&
    image.width === width && image.height === 844;
  result.resize.push({ label, stage, file, width, hash, ok, sha256: createHash('sha256').update(bytes).digest('hex') });
  check(`${label}: ${stage} real viewport and open article`, ok, state);
  return state;
}
async function runListFeed(page, feedId, hashes, result) {
  const label = 'list';
  await openFeed(page, feedId);
  result.assets.push(await checkRuntimeAssets(page, label));
  const nonTarget = await forceNonTargetViaMore(page);
  const switched = await switchViaMoreToTarget(page, 'list');
  check('list: forced non-target -> real More sheet -> list+Text', nonTarget.after.layout.includes('NB-layout-grid') && nonTarget.after.view === 'feed' && switched.layout.includes('NB-layout-list') && switched.view === 'text', { nonTarget, switched });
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

  // 1) touch back with real anchor before open
  const h1 = hashes[1];
  const a1 = await openWithAnchor(page, h1);
  const open1 = await rowState(page);
  const mark1 = await waitForMarkRead(h1);
  check('list: touch text-mode open shows visible back/next inside viewport and single top bar', open1.bar_visible && controlsInViewport(open1) && open1.feedbar_visible === false && open1.north_hidden === true && open1.body_chrome === true && open1.selected_visible === false && Math.abs(open1.scroll_top - a1.scrollTop) <= 2 && mark1, { a1, open1, mark1 });
  await page.screenshot({ path: path.join(EVIDENCE_DIR, 'list-text-open.png') });
  await tapBack(page);
  expectedRead.add(h1);
  const back1 = await rowState(page);
  const a1back = await anchorOf(page, h1);
  check('list: touch back restores top bar/selected row and real same-row anchor', back1.feedbar_visible === true && back1.north_hidden === false && back1.body_chrome === false && back1.selected_count === 0 && a1back.rowVisible === true && Math.abs(a1back.scrollTop - a1.scrollTop) <= 2, { a1, back1, a1back });
  await page.screenshot({ path: path.join(EVIDENCE_DIR, 'list-text-back.png') });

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
  await page.screenshot({ path: path.join(EVIDENCE_DIR, 'list-grid-390.png') });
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
  await tapAtControl(page,afterNext,'back');
  await waitForNoDetail(page);
  const nextBack = await rowState(page);
  const a4back = await anchorOf(page, h4);
  check('list: touch back after next restores next-row visible anchor', nextBack.feedbar_visible === true && nextBack.body_chrome === false && a4back.rowVisible === true && Math.abs(a4back.scrollTop - afterNext.scroll_top) <= 80, { afterNext, nextBack, a4back, scrollDelta: a4back.scrollTop - afterNext.scroll_top });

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
  await page.screenshot({ path: path.join(EVIDENCE_DIR, 'list-paginate-success.png') });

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
  await tapBack(page);
  await page.waitForTimeout(200);

  // 8) resize round-trip 750 -> 800 -> 750 with article kept open
  await page.setViewportSize({ width: 750, height: 844 });
  await page.waitForTimeout(350);
  const aResize = await openWithAnchor(page, hashes[2]);
  const r750a = await resizeShot(page, label, 'before', 750, hashes[2]);
  await page.setViewportSize({ width: 800, height: 844 });
  await page.waitForTimeout(650);
  const r800 = await resizeShot(page, label, 'wide', 800, hashes[2]);
  await page.setViewportSize({ width: 750, height: 844 });
  await page.waitForTimeout(650);
  const r750b = await resizeShot(page, label, 'return', 750, hashes[2]);
  check('list: resize 750->800->750 keeps article open and syncs top bar/selected row/bar', r750a.bar_visible && r750a.feedbar_visible === false && r750a.selected_visible === false && r750a.body_chrome === true && r750a.detail_present === true && r800.feedbar_visible === true && r800.bar_display === 'none' && r800.selected_visible === true && r800.body_chrome === false && r800.detail_present === true && r750b.bar_visible && r750b.feedbar_visible === false && r750b.selected_visible === false && r750b.body_chrome === true && r750b.detail_present === true, { aResize, r750a, r800, r750b });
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
  const sheet = await openMore(page);
  const sheetPanelBox800 = sheet.box;
  const sheetFeedVisible800 = await page.locator('#NB-mobile-sheet [data-sheet-view="feed"]:visible').count();
  result.sheet800 = { ...sheet, sheetFeedVisible800 };
  check('list: 800px visible More sheet exposes Story layout/view segments', !!sheetPanelBox800 && inViewport(sheetPanelBox800, 800, 844) && sheetFeedVisible800 > 0, result.sheet800);
  await page.screenshot({ path: path.join(EVIDENCE_DIR, 'list-more-800.png') });
  await page.locator('#NB-mobile-sheet [data-sheet-view="feed"]').tap();
  await page.waitForTimeout(850);
  await page.waitForFunction(() => NEWSBLUR.reader.story_view === 'feed', null, { timeout: 8000 });
  await waitForAnyDetail(page, hashes[6]);
  const modeFeed800 = await rowState(page);
  check('list: 800px visible More sheet Text->Feed keeps article/top bar/selected row', modeFeed800.story_view === 'feed' && modeFeed800.selected_hash === hashes[6] && modeFeed800.detail_present === true && modeFeed800.feedbar_visible === true && modeFeed800.body_chrome === false && modeFeed800.selected_visible === true && modeFeed800.bar_display === 'none', modeFeed800);
  await page.screenshot({ path: path.join(EVIDENCE_DIR, 'list-feed-800.png') });
  await page.evaluate(() => document.activeElement && document.activeElement.blur && document.activeElement.blur());
  await page.keyboard.press('l');
  await page.waitForFunction(() => NEWSBLUR.reader.story_view === 'text', null, { timeout: 8000 });
  await waitForDetail(page, hashes[6]);
  const modeText800a = await rowState(page);
  check('list: 800px in-reading Feed->Text via global l keeps article/top bar/selected row', modeText800a.story_view === 'text' && modeText800a.selected_hash === hashes[6] && modeText800a.detail_present === true && modeText800a.feedbar_visible === true && modeText800a.body_chrome === false && modeText800a.selected_visible === true && modeText800a.bar_display === 'none', modeText800a);
  await page.keyboard.press('h');
  await page.waitForFunction(() => NEWSBLUR.reader.story_view === 'feed', null, { timeout: 8000 });
  await waitForAnyDetail(page, hashes[6]);
  const modeFeed800b = await rowState(page);
  check('list: 800px in-reading Text->Feed via global h keeps article/top bar/selected row', modeFeed800b.story_view === 'feed' && modeFeed800b.selected_hash === hashes[6] && modeFeed800b.detail_present === true && modeFeed800b.feedbar_visible === true && modeFeed800b.body_chrome === false && modeFeed800b.selected_visible === true && modeFeed800b.bar_display === 'none', modeFeed800b);
  await page.keyboard.press('l');
  await page.waitForFunction(() => NEWSBLUR.reader.story_view === 'text', null, { timeout: 8000 });
  await waitForDetail(page, hashes[6]);
  const modeText800 = await rowState(page);
  check('list: 800px global h/l returns to Text with article/top bar/selected row', modeText800.story_view === 'text' && modeText800.selected_hash === hashes[6] && modeText800.detail_present === true && modeText800.feedbar_visible === true && modeText800.body_chrome === false && modeText800.selected_visible === true && modeText800.bar_display === 'none', modeText800);
  await page.screenshot({ path: path.join(EVIDENCE_DIR, 'list-text-800.png') });
  const popoverGrid = await chooseLayoutViaPopover(page, 'grid');
  const popoverGridVisible = inViewport(popoverGrid.optionBox, 800, 844);
  const modeGrid = await rowState(page);
  const grid800 = await gridMarkerState(page);
  const grid800Baseline = gridBaselineOk(grid800);
  check('list: 800px visible layout popover Grid clears inline selection, keeps top bar and baseline Grid marker/no row dot', popoverGridVisible && modeGrid.layout.includes('NB-layout-grid') && modeGrid.selected_count === 0 && modeGrid.detail_present === false && modeGrid.feedbar_visible === true && modeGrid.body_chrome === false && grid800Baseline.ok, { popoverGrid, popoverGridVisible, modeGrid, grid800, grid800Baseline });
  await page.screenshot({ path: path.join(EVIDENCE_DIR, 'list-grid-800.png') });
  const popoverList = await chooseLayoutViaPopover(page, 'list');
  const popoverListVisible = inViewport(popoverList.optionBox, 800, 844);
  const modeList800 = await rowState(page);
  check('list: 800px visible layout popover List restores list/top bar', popoverListVisible && modeList800.layout.includes('NB-layout-list') && modeList800.feedbar_visible === true && modeList800.body_chrome === false, { popoverList, popoverListVisible, modeList800 });

  // 10) 1200px: visible More sheet enters Split + Text; standalone Text tab unaffected
  await page.setViewportSize({ width: 1200, height: 844 });
  await page.waitForTimeout(400);
  const moreBox1200 = await page.locator('.NB-toolbar-more:visible').first().boundingBox();
  visibleControls.push({ name: 'more_1200', box: moreBox1200 });
  check('list: 1200px visible More button', !!moreBox1200 && inViewport(moreBox1200, 1200, 844), { moreBox1200 });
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
  await page.screenshot({ path: path.join(EVIDENCE_DIR, 'list-split-text-1200.png') });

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
  const initialFeed = await checkServerFeedState('magazine', feedId, [], hashes.slice(0, 6), 0, 'before open');
  const expectedRead = new Set();
  const expectedUnread = new Set([hashes[0], hashes[5]]);

  const h1 = hashes[1];
  const a1 = await openWithAnchor(page, h1);
  await waitForMarkRead(h1);
  const open1 = await rowState(page);
  check('magazine: touch text-mode open shows visible back/next inside viewport and single top bar', open1.bar_visible && controlsInViewport(open1) && open1.feedbar_visible === false && open1.body_chrome === true && open1.selected_visible === false && Math.abs(open1.scroll_top - a1.scrollTop) <= 2, { a1, open1 });
  await page.screenshot({ path: path.join(EVIDENCE_DIR, 'magazine-text-open.png') });
  await tapBack(page);
  expectedRead.add(h1);
  const a1back = await anchorOf(page, h1);
  check('magazine: touch back restores top bar and same-row anchor', a1back.rowVisible === true && Math.abs(a1back.scrollTop - a1.scrollTop) <= 2, { a1, a1back });
  await page.screenshot({ path: path.join(EVIDENCE_DIR, 'magazine-text-back.png') });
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
  const { ask, rail } = afterNext.controls;
  const safeStart = Math.max(0,afterNext.scroller_rect.y);
  const safeEnd = Math.min(afterNext.viewport.h, afterNext.scroller_rect.bottom,
    ask?.h ? ask.y - 8 : Infinity, rail?.h ? rail.y : Infinity);
  // Measure the next card before it is replaced by the article. Reserve its
  // height for Back, bounded by the usable viewport on very small phones.
  const cardHeight = trace.nextCard.rowBottom - trace.nextCard.rowTop;
  const end = Math.max(afterNext.bar_rect.bottom,afterNext.bar_rect.y + Math.min(cardHeight,safeEnd-safeStart));
  trace.nextOffset = nearestOffset(beforeNext.scroll_top,afterNext.scroll_top,afterNext.bar_rect.y,end,safeStart,safeEnd);
  check('magazine: exact next article, only necessary reveal, both controls touchable', afterNext.selected_hash === h4 &&
    afterNext.detail_text.includes('RC2_ASTRA_FULLTEXT_' + h4) && controlsInViewport(afterNext) && afterNext.controls.next.usable &&
    afterNext.controls.back.usable && trace.nextOffset.error <= 2, trace);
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

  // resize round-trip for magazine
  await page.setViewportSize({ width: 750, height: 844 });
  await page.waitForTimeout(350);
  await openWithAnchor(page, h4);
  const r750a = await resizeShot(page, label, 'before', 750, h4);
  await page.setViewportSize({ width: 800, height: 844 });
  await page.waitForTimeout(650);
  const r800 = await resizeShot(page, label, 'wide', 800, h4);
  await page.setViewportSize({ width: 750, height: 844 });
  await page.waitForTimeout(650);
  const r750b = await resizeShot(page, label, 'return', 750, h4);
  check('magazine: resize 750->800->750 keeps article open and syncs chrome', r750a.bar_visible && r750a.feedbar_visible === false && r750a.selected_visible === false && r750a.body_chrome === true && r800.feedbar_visible === true && r800.bar_display === 'none' && r800.selected_visible === true && r800.body_chrome === false && r750b.bar_visible && r750b.feedbar_visible === false && r750b.selected_visible === false && r750b.body_chrome === true, { r750a, r800, r750b });
  await tapBack(page);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.waitForTimeout(350);
  const serverMag = await reloadServerState(page, feedId, [...expectedRead], [...expectedUnread], 'magazine', false);
  result.feeds.push({ label, feedId, nonTarget, switched, expectedRead: [...expectedRead].sort(), expectedUnread: [...expectedUnread].sort(), serverMag });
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
  await page.screenshot({ path: path.join(EVIDENCE_DIR, 'paginate-ok.png') });
  // Touch the very button that received keyboard focus, without locator scrolling.
  await tapAtControl(page,paged,'next');
  await waitForDetail(page,hashes[7]);
  const receipt = await waitForMarkRead(hashes[7]);
  const touched = await rowState(page);
  result.pagination_touch = { from:paged.selected_hash, target:touched.selected_hash, mark_code:receipt?.response_code,
    controls:touched.controls, ok:touched.selected_hash === hashes[7] && touched.active_story === hashes[7] &&
      touched.controls.back.usable && touched.controls.next.usable && receipt?.response_code === 1 };
  check('paginate_ok: physical center tap advances to exact eighth article',result.pagination_touch.ok,result.pagination_touch);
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
  await page.screenshot({ path: path.join(EVIDENCE_DIR, 'paginate-cancel.png') });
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
  const initialFeed = await checkServerFeedState('rtl', feedId, [], hashes.slice(0, 6), 0, 'before open');
  const h1 = hashes[1];
  const a1 = await openWithAnchor(page, h1);
  await waitForMarkRead(h1);
  const open = await rowState(page);
  const drawer = await page.locator('.left-pane').boundingBox();
  check('rtl: closed drawer clears the entire viewport and both controls are touchable',
    drawer && drawer.x >= open.viewport.w && open.controls.back.usable && open.controls.next.usable, { drawer, open });
  check('rtl: text-mode back bar is visible inside viewport and single top bar', open.bar_visible && controlsInViewport(open) && open.feedbar_visible === false && open.body_chrome === true && open.selected_visible === false, { a1, open });
  await page.screenshot({ path: path.join(EVIDENCE_DIR, 'rtl-text-open.png') });
  await tapAtControl(page,open,'back');
  await waitForNoDetail(page);
  const back = await rowState(page);
  const a1back = await anchorOf(page, h1);
  check('rtl: touch back restores top bar and same-row anchor', back.feedbar_visible === true && back.body_chrome === false && a1back.rowVisible === true && Math.abs(a1back.scrollTop - a1.scrollTop) <= 2, { a1, back, a1back });
  await page.screenshot({ path: path.join(EVIDENCE_DIR, 'rtl-text-back.png') });
  result.dot.push(await checkDots(page, 'rtl-dot', 'light', 'rtl-dot'));
  result.dot.push(await checkDots(page, 'rtl-dot', 'dark', 'rtl-dot'));
  await setTheme(page, false);
  const expectedRead = new Set([h1]);
  const expectedUnread = new Set(hashes.slice(0, 6).filter((h) => h !== h1));
  const server = await reloadServerState(page, feedId, [...expectedRead], [...expectedUnread], 'rtl', false);
  result.rtl = { dir, nonTarget, switched, drawer, open, back, a1back, server };
}

const result = {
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
  checks: [], failures: [], external_requests: [], mark_read_responses: [], feed_responses: [], page2_gates: [], resize: [], scenarios: [], assets: [], dot: [], feeds: [], rtl: null, edge_swipe: []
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
    const scenario = { label, feed_id: spec.feedId, hashes: spec.hashes.slice(0,12), ok: false };
    result.scenarios.push(scenario);
    let ctx, page;
    try {
      ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 1,
        isMobile: true, hasTouch: true, locale: label === 'rtl' ? 'ar-SA' : 'zh-CN', serviceWorkers: 'block' });
      if (['list', 'paginate_ok', 'paginate_cancel'].includes(label)) armPage2Gate(ctx, spec);
      await blockExternal(ctx);
      page = await ctx.newPage();
      track(page, label);
      await login(page, label === 'rtl' ? RTL_USERNAME : USERNAME, label === 'rtl' ? RTL_PASSWORD : PASSWORD);
      await initialSecondPage(page);
      await spec.run(page, spec.feedId, spec.hashes, result);
      scenario.ok = !checks.slice(start).some(c => !c.pass && !c.optional) && externalRequests.length === externalStart &&
        failures.length === errorStart;
    } catch (e) {
      scenario.error = String(e).slice(0, 600);
      check(`${label}: scenario completed`, false, scenario.error);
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

  check('no external business requests attempted in browser', externalRequests.length === 0, externalRequests);
} catch (e) {
  check('real browser verification completed', false, { error: String(e).slice(0, 900), stack: (e.stack || '').split('\n').slice(0, 8) });
} finally {
  if (browser) await browser.close().catch(() => {});
  result.checks = checks;
  result.failures = failures;
  result.external_requests = externalRequests;
  result.mark_read_responses = markReadResponses;
  result.feed_responses = feedResponses;
  result.unexpected_failures = failures;
  result.passed = checks.filter((c) => c.pass).length;
  result.failed = checks.filter((c) => !c.pass && !c.optional).length;
  result.finished_at = new Date().toISOString();
  fs.writeFileSync(path.join(EVIDENCE_DIR, 'rc2-astra-mobile-reader.json'), JSON.stringify(result, null, 2) + '\n');
  console.log(`SUMMARY ${result.passed}/${checks.length} passed, ${result.failed} failed; failures=${failures.length}; unexpected=${result.unexpected_failures.length}; external=${externalRequests.length}`);
  process.exit(result.failed || result.unexpected_failures.length || externalRequests.length ? 1 : 0);
}
