// R55-B continue reading behavior test.
//
// CI: uses the real dashboard/rail templates, compiled bundles and
//     collectstatic output.  No source injection.
// Local: the shared 8091 stack serves a stale template cache and an older
//     bundle, so R55_ALLOW_TEMPLATE_FALLBACK=1 injects reader_continue.js,
//     r55_continue.css and the rail/card placeholders for behavioral checks.
//     CI deliberately does NOT set that flag and asserts the real elements.

import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const BASE_URL = (process.env.R55_BASE_URL || process.env.R54_BASE_URL || 'http://127.0.0.1:8091').replace(/\/$/, '');
const CHROME = process.env.CHROME_PATH || '/usr/bin/chromium';
const LOCAL_FALLBACK = process.env.R55_ALLOW_TEMPLATE_FALLBACK === '1';

const STORAGE_PREFIX = 'nb-continue-reading:v1:user:';
const NOTICE_PREFIX = 'nb-continue-reading:notice:v1:user:';
const PENDING_KEY = 'nb-continue-reading:pending:v1';
const BLOCK_SELECTOR = 'p, h1, h2, h3, h4, h5, h6, li, blockquote, pre, td, th, figcaption';
const AI_REQUEST = /(translate|translation|ai[-_]?digest|ai[-_]?summary|ai_digest|ai_summary)/i;

const DEFAULTS = {
  r39: { username: 'r39browser', password: 'r39-browser-password', feedId: 2, guid: 'r38-complex-layout' },
  r54: { username: 'r54reader', password: 'r54-reader-password', feedId: 5, guid: 'r54-layout' },
};

function account(prefix, defaults) {
  const feedRaw = process.env[`${prefix}_FEED_ID`] || String(defaults.feedId);
  return {
    key: prefix.toLowerCase(),
    username: process.env[`${prefix}_USERNAME`] || defaults.username,
    password: process.env[`${prefix}_PASSWORD`] || defaults.password,
    feedId: Number(feedRaw),
    guid: process.env[`${prefix}_GUID_LAYOUT`] || process.env[`${prefix}_GUID_A`] || defaults.guid,
    uid: null,
  };
}

const r39 = account('R39', DEFAULTS.r39);
const r54 = account('R54', DEFAULTS.r54);
const primary = (process.env.R39_USERNAME || process.env.R39_FEED_ID) || !(process.env.R54_USERNAME || process.env.R54_FEED_ID) ? r39 : r54;
const secondary = primary === r39 ? r54 : r39;

let checks = 0;
function ok(label) {
  checks += 1;
  console.log(`ok - ${label}`);
}

function localFallbackScript(cssText) {
  const boot = () => {
    if (!document.querySelector('style[data-r55-continue-injected]')) {
      const style = document.createElement('style');
      style.setAttribute('data-r55-continue-injected', '1');
      style.textContent = cssText;
      (document.head || document.documentElement).appendChild(style);
    }
    const rail = document.getElementById('NB-rail');
    if (rail && !document.getElementById('NB-continue-reading')) {
      const item = document.createElement('a');
      item.className = 'NB-rail-item';
      item.id = 'NB-continue-reading';
      item.href = '#';
      item.setAttribute('data-rail-action', 'continue-reading');
      item.hidden = true;
      item.setAttribute('hidden', 'hidden');
      item.innerHTML = '<span class="NB-rail-label">Continue reading</span>';
      const items = rail.querySelector('.NB-rail-items') || rail;
      const first = items.querySelector('.NB-rail-item');
      if (first) first.parentNode.insertBefore(item, first); else items.appendChild(item);
    }
    if (!document.getElementById('NB-continue-reading-card')) {
      const home = document.getElementById('NB-home');
      if (home && home.parentNode) {
        const card = document.createElement('section');
        card.className = 'NB-continue-card';
        card.id = 'NB-continue-reading-card';
        card.hidden = true;
        card.setAttribute('hidden', 'hidden');
        card.setAttribute('aria-live', 'polite');
        home.parentNode.insertBefore(card, home.nextSibling);
      }
    }
  };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
}

async function installLocalFixtures(context) {
  if (!LOCAL_FALLBACK) return;
  const css = fs.readFileSync(path.join(ROOT, 'media/css/reader/r55_continue.css'), 'utf8');
  await context.addInitScript(localFallbackScript, css);
  await context.addInitScript({ path: path.join(ROOT, 'media/js/newsblur/common/reader_continue.js') });
}

async function waitReader(page, requireContinue) {
  await page.waitForFunction((need) => {
    if (!window.NEWSBLUR || !NEWSBLUR.reader || !NEWSBLUR.assets || !NEWSBLUR.Globals) return false;
    if (!NEWSBLUR.Globals.user_id) return false;
    if (need && (!NEWSBLUR.ReaderContinue || !NEWSBLUR.ReaderContinue._state.ready)) return false;
    return true;
  }, requireContinue, { timeout: 60000 });
}

async function login(page, acct, requireContinue = true) {
  await page.goto(BASE_URL + '/', { waitUntil: 'domcontentloaded', timeout: 60000 });
  if (await page.locator('input[name="login-username"]').count()) {
    await page.fill('input[name="login-username"]', acct.username);
    await page.fill('input[name="login-password"]', acct.password);
    await page.locator('input[name="login-password"]').press('Enter');
  }
  await waitReader(page, requireContinue);
  const uid = await page.evaluate(() => String(NEWSBLUR.Globals.user_id));
  acct.uid = uid;
  return uid;
}

function track(page) {
  const state = { requests: [], errors: [] };
  page.on('request', (req) => state.requests.push({ url: req.url(), type: req.resourceType() }));
  page.on('pageerror', (err) => state.errors.push(String(err)));
  return state;
}

async function cardInfo(page) {
  return page.evaluate(() => {
    const card = document.getElementById('NB-continue-reading-card');
    const rail = document.getElementById('NB-continue-reading');
    const text = (el, sel) => {
      const node = el ? el.querySelector(sel) : null;
      return node ? node.textContent.trim() : null;
    };
    return {
      exists: !!card,
      hidden: card ? card.hidden : null,
      visible: !!(card && card.getClientRects().length),
      hash: card ? card.getAttribute('data-continue-hash') : null,
      feed: card ? card.getAttribute('data-continue-feed') : null,
      text: card ? card.innerText : '',
      kicker: text(card, '.NB-continue-card-kicker'),
      title: text(card, '.NB-continue-card-title'),
      source: text(card, '.NB-continue-card-source'),
      position: text(card, '.NB-continue-card-position'),
      time: text(card, '.NB-continue-card-time'),
      empty: text(card, '.NB-continue-card-empty-text'),
      clearButtons: card ? card.querySelectorAll('[data-continue-action="clear"]').length : 0,
      railExists: !!rail,
      railHidden: rail ? rail.hidden : null,
      railVisible: !!(rail && rail.getClientRects().length),
      railHref: rail ? rail.getAttribute('href') : null,
      railAria: rail ? rail.getAttribute('aria-label') : null,
      injectedStyle: !!document.querySelector('style[data-r55-continue-injected]'),
      cssLink: !!document.querySelector('link[href*="r55_continue"]'),
    };
  });
}

async function readRecord(page, key) {
  return page.evaluate((k) => {
    const raw = localStorage.getItem(k);
    return raw ? JSON.parse(raw) : null;
  }, key);
}

async function readNotice(page, key) {
  return page.evaluate((k) => localStorage.getItem(k), key);
}

async function openFeedAndSelect(page, acct) {
  await page.evaluate((id) => NEWSBLUR.reader.open_feed(id, { force: true }), acct.feedId);
  await page.waitForFunction((id) => NEWSBLUR.reader.active_feed === id && NEWSBLUR.assets.stories.length > 0, acct.feedId, { timeout: 30000 });
  await page.evaluate(() => NEWSBLUR.reader.switch_story_layout('split', true));
  await page.waitForFunction(() => Array.from(document.querySelectorAll('.NB-feed-story')).some((el) => el.getClientRects().length > 0), null, { timeout: 30000 });

  const story = await page.evaluate((guid) => {
    const model = NEWSBLUR.assets.stories.find((s) => s.id === guid || s.get('story_guid') === guid);
    if (!model) return null;
    const feed = model.feed();
    return {
      hash: model.get('story_hash'),
      title: model.get('story_title'),
      source: feed ? (feed.get('feed_title') || '') : '',
      guid: model.get('story_guid'),
    };
  }, acct.guid);
  assert.ok(story, `story ${acct.guid} not found in feed ${acct.feedId}`);

  await page.evaluate((hash) => NEWSBLUR.reader.select_story_in_feed({ story_id: hash }), story.hash);
  await page.waitForFunction((hash) => {
    const s = NEWSBLUR.reader.active_story;
    return !!(s && s.get('story_hash') === hash && s.get('selected'));
  }, story.hash, { timeout: 20000 });
  await page.waitForFunction((hash) => {
    const s = NEWSBLUR.reader.active_story;
    if (!s || s.get('story_hash') !== hash) return false;
    const content = s.story_view && s.story_view.$el.find('.NB-feed-story-content').get(0);
    return !!(content && content.querySelectorAll('p, h1, h2, h3, h4, h5, h6, li, blockquote, pre, td, th, figcaption').length);
  }, story.hash, { timeout: 20000 });

  // The reader pins the selected story for two seconds.  Let it finish before
  // scrolling so the captured anchor is the user's real position.
  await page.waitForTimeout(2800);
  story.mode = await page.evaluate((hash) => {
    const s = NEWSBLUR.assets.stories.find((x) => x.get('story_hash') === hash);
    if (!s || !s.story_view) return null;
    return s.story_view._content_mode || s.story_view.$el.attr('data-nb-content-mode') || null;
  }, story.hash);
  return story;
}

async function scrollToAnchor(page) {
  return page.evaluate((selector) => {
    const reader = NEWSBLUR.reader;
    const story = reader.active_story;
    const view = story && story.story_view;
    const content = view && view.$el.find('.NB-feed-story-content').get(0);
    if (!content) return { error: 'no content' };
    const scroller = reader.story_scroller();
    const el = scroller && scroller.jquery ? scroller.get(0) : scroller;
    if (!el) return { error: 'no scroller' };
    const blocks = content.querySelectorAll(selector);
    const sRect = el.getBoundingClientRect();
    const max = Math.max(0, el.scrollHeight - el.clientHeight);
    let choice = null;
    const order = [];
    for (let i = 1; i < blocks.length; i++) order.push(i);
    order.push(0);
    for (const i of order) {
      if (choice) break;
      const rect = blocks[i].getBoundingClientRect();
      if (rect.height <= 0 || rect.width <= 0) continue;
      const blockTop = rect.top - sRect.top + el.scrollTop;
      for (const offset of [0.5, 0.25, 0.75]) {
        const target = blockTop + offset * rect.height - sRect.height * 0.25;
        if (target > 5 && target < max - 5) {
          choice = { paragraph: i, offset: offset, target: target };
          break;
        }
      }
    }
    if (!choice) {
      choice = { paragraph: blocks.length ? blocks.length - 1 : 0, offset: 0, target: Math.min(max, Math.max(0, max * 0.6)) };
    }
    // The product only captures a position after real reader input (wheel,
    // touch, key) so a reload's automatic selection cannot overwrite it.
    // Programmatic scrollTop alone is not user intent; announce one first.
    el.dispatchEvent(new WheelEvent('wheel', { bubbles: true, cancelable: true, deltaY: 120 }));
    el.scrollTop = choice.target;
    return { choice: choice, maxScroll: max, actualScrollTop: el.scrollTop, blockCount: blocks.length };
  }, BLOCK_SELECTOR);
}

async function measure(page, record) {
  return page.evaluate(({ record, selector }) => {
    const reader = NEWSBLUR.reader;
    const story = reader && reader.active_story;
    if (!story) return { active: null };
    const hash = story.get('story_hash');
    const selected = NEWSBLUR.assets.stories.filter((s) => s.get('selected')).map((s) => s.get('story_hash'));
    const view = story.story_view;
    const content = view && view.$el.find('.NB-feed-story-content').get(0);
    const scrollerJq = reader.story_scroller();
    const scroller = scrollerJq && scrollerJq.jquery ? scrollerJq.get(0) : scrollerJq;
    if (!content || !scroller) return { hash, selectedCount: selected.length, selected, error: 'missing content/scroller' };

    const blocks = content.querySelectorAll(selector);
    const sRect = scroller.getBoundingClientRect();
    const lineY = sRect.top + sRect.height * 0.25;
    let first = -1;
    let last = -1;
    let lineBlock = null;
    let lineOffset = 0;
    for (let i = 0; i < blocks.length; i++) {
      const rect = blocks[i].getBoundingClientRect();
      if (rect.height <= 0 || rect.width <= 0) continue;
      if (first === -1) first = i;
      last = i;
      if (lineY >= rect.top && lineY <= rect.bottom) {
        lineBlock = i;
        lineOffset = Math.round(((lineY - rect.top) / rect.height) * 10000) / 10000;
        break;
      }
      if (rect.top > lineY) {
        lineBlock = i;
        lineOffset = 0;
        break;
      }
    }
    let reading = null;
    if (lineBlock !== null) reading = { paragraph: lineBlock, offset: lineOffset };
    else if (last !== -1) {
      if (lineY < blocks[first].getBoundingClientRect().top) reading = { paragraph: first, offset: 0 };
      else reading = { paragraph: last, offset: 1 };
    }

    let expected = null;
    if (record && record.anchor && blocks.length) {
      let idx = Math.min(Math.max(record.anchor.paragraph, 0), blocks.length - 1);
      let block = blocks[idx];
      let rect = block.getBoundingClientRect();
      if (rect.height <= 0) {
        for (let distance = 1; distance < blocks.length; distance++) {
          const after = idx + distance;
          const before = idx - distance;
          if (after < blocks.length && blocks[after].getBoundingClientRect().height > 0) { block = blocks[after]; rect = block.getBoundingClientRect(); break; }
          if (before >= 0 && blocks[before].getBoundingClientRect().height > 0) { block = blocks[before]; rect = block.getBoundingClientRect(); break; }
        }
      }
      if (rect.height > 0) {
        const blockTop = rect.top - sRect.top + scroller.scrollTop;
        const max = Math.max(0, scroller.scrollHeight - scroller.clientHeight);
        expected = blockTop + record.anchor.offset * rect.height - sRect.height * 0.25;
        expected = Math.max(0, Math.min(max, expected));
      }
    }

    return {
      hash: hash,
      selectedCount: selected.length,
      selected: selected,
      scrollTop: scroller.scrollTop,
      scrollHeight: scroller.scrollHeight,
      clientHeight: scroller.clientHeight,
      maxScroll: Math.max(0, scroller.scrollHeight - scroller.clientHeight),
      contentMode: view._content_mode || view.$el.attr('data-nb-content-mode') || null,
      blockCount: blocks.length,
      reading: reading,
      expected: expected,
    };
  }, { record: record, selector: BLOCK_SELECTOR });
}

function assertRecordShape(record, acct, story) {
  assert.deepEqual(Object.keys(record).sort(), ['anchor', 'content_mode', 'feed_id', 'saved_at', 'source', 'story_hash', 'title', 'user_id', 'v']);
  assert.deepEqual(Object.keys(record.anchor).sort(), ['offset', 'paragraph']);
  assert.equal(record.v, 1);
  assert.equal(String(record.user_id), String(acct.uid));
  assert.equal(record.story_hash, story.hash);
  assert.equal(String(record.feed_id), String(acct.feedId));
  assert.equal(record.title, story.title);
  assert.equal(record.source, story.source);
  assert.ok(record.content_mode === 'rss' || record.content_mode === 'fulltext');
  assert.ok(Number.isInteger(record.anchor.paragraph) && record.anchor.paragraph >= 0);
  assert.ok(record.anchor.offset >= 0 && record.anchor.offset <= 1);
  assert.ok(record.saved_at > 0 && record.saved_at <= Date.now() + 5000);
  assert.ok(record.title.length <= 300 && record.source.length <= 120);
}

async function assertCard(page, record, acct) {
  const info = await cardInfo(page);
  assert.equal(info.exists, true);
  assert.equal(info.visible, true);
  assert.equal(info.hash, record.story_hash);
  assert.equal(info.feed, String(record.feed_id));
  assert.equal(info.title, record.title);
  assert.equal(info.source, record.source);
  assert.ok(info.text.includes(record.title));
  assert.ok(info.text.includes(record.source));
  assert.ok(info.position && info.position.includes(String(record.anchor.paragraph + 1)), 'position should name the anchor paragraph');
  assert.ok(info.position && !info.position.includes('%'), 'no fake percentage');
  const localTime = await page.evaluate((ts) => new Date(ts).toLocaleString(), record.saved_at);
  assert.ok(info.time && info.time.includes(localTime), 'card should show the last-read time');
  assert.ok(/device|设备/i.test(info.kicker || ''), 'card should say this device');
  assert.ok(info.clearButtons >= 1);
  assert.equal(info.railExists, true);
  assert.equal(info.railVisible, true);
  assert.equal(info.railHidden, false);
  assert.ok(info.railHref && info.railHref.includes('/site/') && info.railHref.includes('story='));
  assert.ok(info.railAria && info.railAria.includes(record.title));
  assert.ok(info.railAria && /device|设备/i.test(info.railAria));
  return info;
}

async function waitForRestore(page, record) {
  await page.waitForFunction((rec) => {
    if (!window.NEWSBLUR || !NEWSBLUR.reader || !NEWSBLUR.ReaderContinue) return false;
    if (sessionStorage.getItem('nb-continue-reading:pending:v1')) return false;
    const s = NEWSBLUR.reader.active_story;
    return !!(s && s.get('story_hash') === rec.story_hash && s.get('selected'));
  }, record, { timeout: 30000 });
  await page.waitForTimeout(900);
  return measure(page, record);
}

function assertRestored(result, record) {
  assert.equal(result.hash, record.story_hash);
  assert.equal(result.selectedCount, 1, 'restore must not mark multiple stories read');
  assert.ok(result.blockCount > record.anchor.paragraph);
  assert.ok(result.reading, 'reading line should be in a block');
  assert.equal(result.reading.paragraph, record.anchor.paragraph, 'same paragraph after restore');
  assert.ok(Math.abs(result.reading.offset - record.anchor.offset) <= 0.02, 'same relative offset after restore');
  assert.ok(result.expected !== null && Math.abs(result.scrollTop - result.expected) <= 3, 'scrollTop should match the saved anchor');
  assert.equal(result.contentMode, record.content_mode);
}

async function assertNoAI(page, tracker, mark, label) {
  const requests = tracker.requests.slice(mark).filter((r) => (r.type === 'xhr' || r.type === 'fetch') && AI_REQUEST.test(r.url));
  assert.equal(requests.length, 0, `${label}: unexpected AI/translation requests: ${requests.map((r) => r.url).join(', ')}`);
  const dom = await page.evaluate(() => {
    const visible = (el) => !el.hidden && el.getClientRects().length > 0;
    return {
      translations: Array.from(document.querySelectorAll('.NB-ai-translation')).filter(visible).length,
      summaries: Array.from(document.querySelectorAll('.NB-ai-summary-body')).filter(visible).length,
    };
  });
  assert.equal(dom.translations, 0, `${label}: auto translation is visible`);
  assert.equal(dom.summaries, 0, `${label}: auto summary is visible`);
}

async function focusAndEnter(page, selector) {
  const el = page.locator(selector).first();
  await el.focus();
  const active = await page.evaluate(() => {
    const a = document.activeElement;
    return a ? { tag: a.tagName, id: a.id, cls: a.className, action: a.getAttribute('data-continue-action') } : null;
  });
  assert.ok(active, `no active element for ${selector}`);
  await page.keyboard.press('Enter');
}

async function main() {
  console.log(`# R55-B continue reading: ${BASE_URL} (fallback=${LOCAL_FALLBACK})`);
  const browser = await chromium.launch({ executablePath: CHROME, headless: true, args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  const allErrors = [];
  try {
    const secCtx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const secPage = await secCtx.newPage();
    await login(secPage, secondary, false);
    const secondaryUid = secondary.uid;
    await secCtx.close();
    ok(`secondary account ${secondary.username} logged in (uid ${secondaryUid})`);

    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    await installLocalFixtures(context);
    const page = await context.newPage();
    const tracker = track(page);
    page.on('pageerror', (err) => allErrors.push(`primary: ${String(err)}`));

    await login(page, primary);
    ok(`primary account ${primary.username} logged in (uid ${primary.uid})`);

    // focus_mode is a saved account preference and focus mode hides the rail by
    // design (modern.css: body.NB-focus-mode #NB-rail). Earlier suites can leave
    // it on, so start from the normal layout and persist that before any reload.
    const startedInFocus = await page.evaluate(() => !!NEWSBLUR.reader.flags.focus_mode);
    if (startedInFocus) {
        const focusSaved = page.waitForResponse(
            (r) => r.request().method() === 'POST' && r.url().indexOf('/profile/set_preference') >= 0,
            { timeout: 8000 }
        ).catch(() => null);
        await page.evaluate(() => NEWSBLUR.reader.set_focus_mode(false));
        await focusSaved;
        await page.waitForFunction(() => !document.body.classList.contains('NB-focus-mode'), null, { timeout: 5000 });
    }
    ok('normal layout (focus mode off) before the reload check: ' + (startedInFocus ? 'exited saved focus mode' : 'already normal'));

    if (!LOCAL_FALLBACK) {
      const info = await cardInfo(page);
      assert.equal(info.cssLink, true, 'template should link r55_continue.css (hashed or plain)');
      assert.equal(info.injectedStyle, false, 'CI must not inject fallback assets');
      assert.equal(info.railExists, true, 'real rail entry should be server-rendered');
      assert.equal(info.exists, true, 'real dashboard card should be server-rendered');
      ok('real templates/bundles in use (no local fallback)');
    }

    const primaryKey = STORAGE_PREFIX + primary.uid;
    const noticeKey = NOTICE_PREFIX + primary.uid;
    const secondaryKey = STORAGE_PREFIX + secondaryUid;

    let info = await cardInfo(page);
    assert.equal(info.railHidden, true, 'rail entry starts hidden with no record');
    assert.equal(info.hidden, true, 'dashboard card starts hidden with no record');
    ok('empty state hides the entry and the dashboard card');

    const story = await openFeedAndSelect(page, primary);
    const scrollInfo = await scrollToAnchor(page);
    assert.ok(scrollInfo.maxScroll > 0, 'feed scroller must be scrollable');
    await page.waitForTimeout(1700);
    let record = await readRecord(page, primaryKey);
    assert.ok(record, 'a record should be captured after scrolling');
    assertRecordShape(record, primary, story);
    const captured = await measure(page, record);
    assert.equal(captured.reading.paragraph, record.anchor.paragraph, 'captured anchor should match the reading line');
    assert.ok(Math.abs(captured.reading.offset - record.anchor.offset) <= 0.02);
    if (primary.key === 'r39') {
      assert.ok(record.anchor.paragraph >= 1, 'the long fixture should capture a non-first paragraph');
      assert.ok(record.anchor.offset > 0.05, 'the long fixture should capture a real offset');
      assert.ok(captured.scrollTop > 0);
    }
    ok(`captured ${record.story_hash} paragraph ${record.anchor.paragraph + 1} offset ${record.anchor.offset}`);

    await page.reload({ waitUntil: 'domcontentloaded' });
    await waitReader(page, true);
    const afterReload = await readRecord(page, primaryKey);
    assert.ok(afterReload);
    assert.equal(afterReload.story_hash, record.story_hash);
    assert.deepEqual(afterReload.anchor, record.anchor);
    // A reload re-selects the story and the reader scrolls it into view on its
    // own.  That automatic motion must not replace the saved anchor: without
    // reader input (wheel, touch, key) the controller does not save.
    await page.evaluate(() => {
      const el = document.querySelector('.NB-feed-stories-container');
      if (el) el.scrollTop = 0;
    });
    await page.waitForTimeout(1700);
    const afterAutoScroll = await readRecord(page, primaryKey);
    assert.ok(afterAutoScroll);
    assert.deepEqual(afterAutoScroll.anchor, record.anchor, 'automatic scrolling without reader input should not replace the saved anchor');
    ok('automatic reload scrolling leaves the saved anchor untouched');
    // The rail is painted by reader_continue once the reader is ready; wait for
    // the real element (bounded) instead of sampling one instant after reload.
    try {
      await page.waitForFunction(() => {
        const rail = document.getElementById('NB-continue-reading');
        return !!(rail && rail.getClientRects().length);
      }, null, { timeout: 5000 });
    } catch (err) {
      const diag = await page.evaluate(() => {
        const rail = document.getElementById('NB-continue-reading');
        const nav = document.getElementById('NB-rail');
        const cs = (el) => (el ? getComputedStyle(el) : null);
        const rc = window.NEWSBLUR && window.NEWSBLUR.ReaderContinue;
        return {
          url: location.href,
          readyState: document.readyState,
          bodyClass: document.body.className,
          railExists: !!rail,
          railHiddenProp: rail ? rail.hidden : null,
          railHiddenAttr: rail ? rail.getAttribute('hidden') : null,
          railRects: rail ? rail.getClientRects().length : null,
          railDisplay: cs(rail) ? cs(rail).display : null,
          navDisplay: cs(nav) ? cs(nav).display : null,
          uid: window.NEWSBLUR && NEWSBLUR.Globals ? NEWSBLUR.Globals.user_id : null,
          rcReady: rc && rc._state ? rc._state.ready : null,
          rcBooted: rc && rc._state ? rc._state.booted : null,
          storageKeys: Object.keys(localStorage).filter((k) => k.indexOf('nb-continue-reading') === 0),
        };
      });
      console.log('rail-after-reload diagnostics: ' + JSON.stringify(diag));
      throw err;
    }
    info = await cardInfo(page);
    assert.equal(info.railVisible, true, 'rail entry should survive a reload');
    ok('record and rail entry survive a page reload');

    await page.goto(BASE_URL + '/', { waitUntil: 'domcontentloaded' });
    await waitReader(page, true);
    const dashboardRecord = await readRecord(page, primaryKey);
    assert.ok(dashboardRecord);
    assert.equal(dashboardRecord.story_hash, record.story_hash);
    assert.deepEqual(dashboardRecord.anchor, record.anchor);
    record = dashboardRecord;
    await assertCard(page, record, primary);
    ok('dashboard card shows real title, source, time, position, device hint and clear action');

    const focusKept = await page.evaluate(() => {
      const btn = document.querySelector('#NB-continue-reading-card [data-continue-action="clear"]');
      if (!btn) return { ok: false, reason: 'no clear button' };
      btn.focus();
      const before = document.activeElement === btn;
      const key = btn.className;
      NEWSBLUR.ReaderContinue.render();
      const active = document.activeElement;
      return {
        ok: before && !!active && active.getAttribute('data-continue-action') === 'clear' && active.className === key,
        before: before,
        key: key,
        active: active ? active.className : null,
        activeTag: active ? active.tagName : null,
      };
    });
    assert.ok(focusKept.ok, 'card re-render should keep focus on the same action: ' + JSON.stringify(focusKept));
    ok('card re-render keeps keyboard focus on the same action');

    const prefBefore = await page.evaluate(() => {
      if (window.NEWSBLUR && NEWSBLUR.Preferences) return NEWSBLUR.Preferences.mark_read_on_scroll_titles;
      return null;
    });
    let mark = tracker.requests.length;
    await focusAndEnter(page, '#NB-continue-reading');
    await page.waitForFunction(({ feed, hash }) => {
      const u = new URL(location.href);
      return u.pathname.startsWith('/site/' + feed) && u.searchParams.get('story') === hash;
    }, { feed: primary.feedId, hash: record.story_hash }, { timeout: 30000 });
    const restored = await waitForRestore(page, record);
    assertRestored(restored, record);
    await assertNoAI(page, tracker, mark, 'rail restore');
    const prefAfter = await page.evaluate(() => {
      if (window.NEWSBLUR && NEWSBLUR.Preferences) return NEWSBLUR.Preferences.mark_read_on_scroll_titles;
      return null;
    });
    assert.equal(prefAfter, prefBefore, 'single-story read preference must not change');
    ok('keyboard Enter on rail restores the same hash and anchor without auto translation/summary');

    await page.close();

    const page2 = await context.newPage();
    const tracker2 = track(page2);
    page2.on('pageerror', (err) => allErrors.push(`page2: ${String(err)}`));
    await login(page2, primary);
    const card = await cardInfo(page2);
    assert.equal(card.visible, true, 'new page in the same browser should show the card');
    await page2.locator('#NB-continue-reading-card .NB-continue-card-open').click();
    await page2.waitForFunction(({ feed, hash }) => {
      const u = new URL(location.href);
      return u.pathname.startsWith('/site/' + feed) && u.searchParams.get('story') === hash;
    }, { feed: primary.feedId, hash: record.story_hash }, { timeout: 30000 });
    const restored2 = await waitForRestore(page2, record);
    assertRestored(restored2, record);
    ok('closing the page and opening a new one still restores the same story and position');

    await page2.goto(BASE_URL + '/', { waitUntil: 'domcontentloaded' });
    await waitReader(page2, true);
    const seededSecondary = {
      v: 1,
      user_id: String(secondaryUid),
      story_hash: `${secondary.feedId}:cafebabe`,
      feed_id: String(secondary.feedId),
      title: 'Secondary account story',
      source: 'Secondary Feed',
      content_mode: 'rss',
      anchor: { paragraph: 0, offset: 0 },
      saved_at: Date.now() - 120000,
    };
    await page2.evaluate(({ key, rec }) => {
      localStorage.setItem(key, JSON.stringify(rec));
      NEWSBLUR.ReaderContinue.render();
    }, { key: secondaryKey, rec: seededSecondary });
    const stillPrimary = await readRecord(page2, primaryKey);
    assert.ok(stillPrimary && stillPrimary.story_hash === record.story_hash);
    const cardAfterSeed = await cardInfo(page2);
    assert.equal(cardAfterSeed.title, record.title, 'another user record must not replace the current card');
    assert.notEqual(cardAfterSeed.title, seededSecondary.title);
    ok('records are namespaced per user; another account record is invisible');

    // Log out while a story is actively selected; pagehide must not recapture it.
    const activeStory = await openFeedAndSelect(page2, primary);
    assert.equal(activeStory.hash, record.story_hash);
    await page2.waitForTimeout(1000);
    assert.ok(await readRecord(page2, primaryKey), 'active reading should have a record before logout');

    const logout = page2.locator('a[href*="logout"]:visible').first();
    if (await logout.count()) await logout.click();
    else await page2.evaluate(() => NEWSBLUR.reader.logout());
    await page2.waitForFunction(() => !!document.querySelector('input[name="login-username"]'), null, { timeout: 30000 });
    assert.equal(await readRecord(page2, primaryKey), null, 'logout must clear the current user record');
    assert.ok(await readRecord(page2, secondaryKey), 'logout must not clear another user record');
    ok('logout clears only the current user record');

    await login(page2, secondary);
    assert.equal(String(secondary.uid), String(secondaryUid));
    const secondaryCard = await cardInfo(page2);
    assert.equal(secondaryCard.visible, true);
    assert.equal(secondaryCard.title, seededSecondary.title);
    ok('the other account sees its own continue-reading card');

    const missingHash = `${secondary.feedId}:deadbeef`;
    await page2.evaluate(({ key, rec }) => {
      localStorage.setItem(key, JSON.stringify(rec));
      NEWSBLUR.ReaderContinue.render();
    }, {
      key: secondaryKey,
      rec: {
        v: 1,
        user_id: String(secondaryUid),
        story_hash: missingHash,
        feed_id: String(secondary.feedId),
        title: 'Missing story',
        source: 'Secondary Feed',
        content_mode: 'rss',
        anchor: { paragraph: 0, offset: 0 },
        saved_at: Date.now(),
      },
    });
    mark = tracker2.requests.length;
    await page2.locator('#NB-continue-reading').click();
    await page2.waitForFunction(({ feed, hash }) => {
      const u = new URL(location.href);
      return u.pathname.startsWith('/site/' + feed) && u.searchParams.get('story') === hash;
    }, { feed: secondary.feedId, hash: missingHash }, { timeout: 30000 });
    await page2.waitForFunction((key) => {
      const card = document.getElementById('NB-continue-reading-card');
      return !localStorage.getItem(key) && !!(card && card.querySelector('.NB-continue-card-empty-text'));
    }, secondaryKey, { timeout: 25000 });
    const missing = await page2.evaluate(({ key, noticeKey }) => {
      const card = document.getElementById('NB-continue-reading-card');
      const toast = Array.from(document.querySelectorAll('.NB-message-text')).map((el) => el.textContent.trim()).join(' | ');
      const story = NEWSBLUR.reader.active_story;
      return {
        record: localStorage.getItem(key),
        notice: localStorage.getItem(noticeKey),
        empty: card ? (card.querySelector('.NB-continue-card-empty-text') || {}).textContent || '' : '',
        toast: toast,
        active: story ? story.get('story_hash') : null,
        selected: NEWSBLUR.assets.stories.filter((s) => s.get('selected')).length,
      };
    }, { key: secondaryKey, noticeKey: NOTICE_PREFIX + secondaryUid });
    assert.equal(missing.record, null);
    assert.ok(missing.empty.includes('no longer available'), 'empty state should explain the missing story');
    assert.ok(missing.notice && missing.notice.includes('no longer available'));
    assert.ok(missing.toast.includes('no longer available'));
    assert.equal(missing.active, null, 'an invalid story must not open another story');
    assert.equal(missing.selected, 0, 'no other story may be selected');
    const missingRequests = tracker2.requests.slice(mark).filter((r) => r.url.includes('story_changes') && r.url.includes('deadbeef'));
    assert.ok(missingRequests.length >= 1 && missingRequests.length <= 2, `bounded story_changes requests, got ${missingRequests.length}`);
    const missingCard = await cardInfo(page2);
    assert.equal(missingCard.railHidden, true);
    ok('invalid story is cleared with an empty state and does not open another story');

    // The empty state lives on the dashboard.  Return there before exercising
    // its Clear button with the keyboard (the feed page keeps #NB-splash hidden).
    await page2.goto(BASE_URL + '/', { waitUntil: 'domcontentloaded' });
    await waitReader(page2, true);
    await page2.waitForFunction(() => {
      const card = document.getElementById('NB-continue-reading-card');
      return !!(card && card.querySelector('.NB-continue-card-empty-text'));
    }, null, { timeout: 15000 });
    await focusAndEnter(page2, '#NB-continue-reading-card [data-continue-action="clear"]');
    await page2.waitForFunction(() => {
      const card = document.getElementById('NB-continue-reading-card');
      return !card || card.hidden;
    }, null, { timeout: 5000 });
    assert.equal(await readNotice(page2, NOTICE_PREFIX + secondaryUid), null);
    ok('keyboard Clear dismisses the invalid-story empty state');

    const unsubHash = `${primary.feedId}:deadbeef`;
    await page2.evaluate(({ key, rec }) => {
      localStorage.setItem(key, JSON.stringify(rec));
      NEWSBLUR.ReaderContinue.render();
    }, {
      key: secondaryKey,
      rec: {
        v: 1,
        user_id: String(secondaryUid),
        story_hash: unsubHash,
        feed_id: String(primary.feedId),
        title: 'Unsubscribed story',
        source: 'Unsubscribed Feed',
        content_mode: 'rss',
        anchor: { paragraph: 0, offset: 0 },
        saved_at: Date.now(),
      },
    });
    mark = tracker2.requests.length;
    await page2.locator('#NB-continue-reading').click();
    await page2.waitForFunction(({ feed, hash }) => {
      const u = new URL(location.href);
      return u.pathname.startsWith('/site/' + feed) && u.searchParams.get('story') === hash;
    }, { feed: primary.feedId, hash: unsubHash }, { timeout: 30000 });
    await page2.waitForFunction((key) => {
      const card = document.getElementById('NB-continue-reading-card');
      return !localStorage.getItem(key) && !!(card && card.querySelector('.NB-continue-card-empty-text'));
    }, secondaryKey, { timeout: 25000 });
    const unsub = await page2.evaluate(({ key, noticeKey }) => {
      const card = document.getElementById('NB-continue-reading-card');
      const story = NEWSBLUR.reader.active_story;
      return {
        record: localStorage.getItem(key),
        notice: localStorage.getItem(noticeKey),
        empty: card ? (card.querySelector('.NB-continue-card-empty-text') || {}).textContent || '' : '',
        active: story ? story.get('story_hash') : null,
        selected: NEWSBLUR.assets.stories.filter((s) => s.get('selected')).length,
        body: document.body.innerText.slice(0, 500),
      };
    }, { key: secondaryKey, noticeKey: NOTICE_PREFIX + secondaryUid });
    assert.equal(unsub.record, null);
    assert.ok(unsub.empty.includes('no longer available'));
    assert.equal(unsub.active, null);
    assert.equal(unsub.selected, 0);
    const unsubRequests = tracker2.requests.slice(mark).filter((r) => r.url.includes('story_changes') && r.url.includes('deadbeef'));
    assert.ok(unsubRequests.length <= 2, `bounded story_changes requests, got ${unsubRequests.length}`);
    ok('revoked/unsubscribed feed record is cleared without opening another story');

    await page2.goto(BASE_URL + '/', { waitUntil: 'domcontentloaded' });
    await waitReader(page2, true);
    await page2.waitForFunction(() => {
      const card = document.getElementById('NB-continue-reading-card');
      return !!(card && card.querySelector('.NB-continue-card-empty-text'));
    }, null, { timeout: 15000 });
    await focusAndEnter(page2, '#NB-continue-reading-card [data-continue-action="clear"]');
    await page2.waitForFunction(() => {
      const card = document.getElementById('NB-continue-reading-card');
      return !card || card.hidden;
    }, null, { timeout: 5000 });
    ok('keyboard Clear dismisses the revoked-feed empty state');

    assert.deepEqual(tracker.errors, [], 'primary page errors');
    assert.deepEqual(tracker2.errors, [], 'second page errors');
    assert.deepEqual(allErrors, [], 'page errors');
    await context.close();
  } finally {
    await browser.close();
  }
  console.log(`PASS r55_continue_behavior (${checks} checks)`);
}

main().catch((err) => {
  console.error(err && err.stack ? err.stack : err);
  process.exit(1);
});
