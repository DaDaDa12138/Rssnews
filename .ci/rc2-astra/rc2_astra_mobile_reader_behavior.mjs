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
const syntheticHttp = [];
function snapshotSyntheticHttp(group) {
  return {
    id: group.id, scenario: group.scenario, purpose: group.purpose,
    method: group.method, path: group.path, page: group.page,
    expected_status: group.expected_status, expected_count: group.expected_count,
    expected_statuses: [...group.expected_statuses],
    matched_count: group.matched.length,
    actual_statuses: group.matched.map(m => m.status),
    route_fulfilled: group.route_fulfilled,
    closed: group.closed === true,
    closed_at: group.closed_at ?? null,
    aborted_extra: group.aborted_extra || 0,
    expected_exhausted: group.expected_exhausted || 0,
    matched: group.matched.map(m => ({ ...m })),
    requests: (group.requests || []).map(r => ({ ...r }))
  };
}
function beginSyntheticHttp(page, spec, trace = null) {
  if (!page.__httpExpectations) throw new Error('page is missing synthetic HTTP attribution state');
  if (page.__httpExpectations.active) throw new Error('overlapping synthetic HTTP expectation');
  const group = {
    id: spec.id, scenario: spec.scenario || page.__label || currentLabel,
    purpose: spec.purpose, method: spec.method || 'GET', path: spec.path,
    page: spec.page, expected_status: spec.status, expected_count: spec.count,
    expected_statuses: Array(spec.count).fill(spec.status),
    route_fulfilled: 0, matched: [], requests: [], active: true, closed: false,
    closed_at: null, aborted_extra: 0, expected_exhausted: 0,
    requires_held: spec.requires_held === true,
    failure_stage: spec.failure_stage || null,
    trace: trace || null, first_request_trace_seq: null
  };
  syntheticHttp.push(group);
  page.__httpExpectations.active = group;
  return group;
}
function endSyntheticHttp(page, group) {
  if (group && group.closed !== true) {
    group.closed = true;
    group.closed_at = Date.now();
    group.active = false;
  }
  if (page.__httpExpectations && page.__httpExpectations.active === group) {
    page.__httpExpectations.active = null;
  }
}
async function waitForSyntheticHttp(group, timeout = 4000) {
  const deadline = Date.now() + timeout;
  while (Date.now() < deadline) {
    if (group.route_fulfilled >= group.expected_count &&
        group.matched.length >= group.expected_count &&
        group.requests.length >= group.expected_count) {
      return snapshotSyntheticHttp(group);
    }
    await sleep(25);
  }
  return snapshotSyntheticHttp(group);
}
function syntheticReserveRequest(group, request, url, pageNo) {
  const requestIndex = group.requests.length + 1;
  const traceEntry = group.trace && group.trace.bindRequest ? group.trace.bindRequest(request) : null;
  if (traceEntry && group.failure_stage) traceEntry.stage = group.failure_stage;
  const stage = group.failure_stage || (traceEntry && traceEntry.stage) || null;
  const record = { at: Date.now(), request_index: requestIndex,
    trace_request_seq: traceEntry ? traceEntry.seq : null, stage,
    method: request.method(), page: pageNo, url: url.pathname + url.search,
    route_action: 'pending', matched: false, expected_exhausted: false,
    group_active: group.active === true, opening_feed: null,
    page_load_guard: null, counts_page: null, scrollTop: null };
  group.requests.push(record);
  if (requestIndex === 1) group.first_request_trace_seq = record.trace_request_seq;
  return record;
}
async function syntheticRequestState(page) {
  try {
    return await page.evaluate(() => {
      const r = NEWSBLUR.reader, sc = document.querySelector('#story_titles');
      return { opening_feed: !!r.flags.opening_feed, page_load_guard: !!r.page_load_guard,
        counts_page: r.counts.page || 1,
        scrollTop: sc ? +sc.scrollTop.toFixed(1) : null };
    });
  } catch (e) {
    return { opening_feed: null, page_load_guard: null, counts_page: null,
      scrollTop: null, state_error: String(e).slice(0, 80) };
  }
}
function syntheticRouteDecision(group, requestIndex, holdFirst, heldRoute, firstObserved) {
  if (!group || group.active !== true || !Number.isInteger(requestIndex) ||
      requestIndex < 1 || requestIndex > group.expected_count) return 'aborted_extra';
  const first = Array.isArray(group.requests)
    ? group.requests.find(r => r.request_index === 1) : null;
  if (!first || !Number.isInteger(first.trace_request_seq)) return 'aborted_extra';
  if (requestIndex === 1) {
    if (holdFirst === true && heldRoute === null) return 'held';
    if (holdFirst === false && heldRoute === null) return 'fulfilled_500';
    return 'aborted_extra';
  }
  if (requestIndex !== 2) return 'aborted_extra';
  if (group.requires_held ? first.route_action !== 'held' : first.route_action !== 'fulfilled_500')
    return 'aborted_extra';
  if (holdFirst === true || heldRoute !== null) return 'aborted_extra';
  if (firstObserved !== true) return 'aborted_extra';
  return 'fulfilled_500';
}
function syntheticFeedPathInfo(url, feedId) {
  if (typeof url !== 'string') return null;
  let u; try { u = new URL(url, BASE); } catch (e) { return null; }
  const rawPath = url.split(/[?#]/, 1)[0];
  const feedPath = `/reader/feed/${feedId}`;
  if (u.origin !== BASE || (rawPath !== feedPath && rawPath !== feedPath + '/')) return null;
  const pages = u.searchParams.getAll('page');
  if (pages.length !== 1 || !/^[1-9][0-9]*$/.test(pages[0])) return null;
  return { page: Number(pages[0]) };
}
function syntheticFeedLike(url, feedId) {
  if (typeof url !== 'string') return false;
  let u; try { u = new URL(url, BASE); } catch (e) { return false; }
  const feedPath = `/reader/feed/${feedId}`;
  return u.pathname === feedPath || u.pathname.startsWith(feedPath + '/');
}
function syntheticRecoveryPairsOk(events, feedId, stage, pages) {
  if (!Array.isArray(events) || !events.length || typeof stage !== 'string' || !stage ||
      !Array.isArray(pages) || !pages.length) return null;
  const seenSeq = new Set();
  let lastSeq = 0;
  for (const e of events) {
    if (!e || !Number.isInteger(e.seq) || e.seq <= 0 || e.seq <= lastSeq ||
        seenSeq.has(e.seq)) return null;
    lastSeq = e.seq;
    seenSeq.add(e.seq);
    if ((e.kind !== 'request' && e.kind !== 'response') || e.stage !== stage) return null;
  }
  const feedReq = [], feedRes = [];
  for (const e of events) {
    if (!syntheticFeedLike(e.url, feedId)) continue;
    const info = syntheticFeedPathInfo(e.url, feedId);
    if (!info || e.method !== 'GET') return null;
    if (e.kind === 'request') feedReq.push({ e, info });
    else feedRes.push({ e, info });
  }
  if (feedReq.length !== pages.length || feedRes.length !== pages.length) return null;
  const pairs = [];
  let prevSeq = -1;
  for (let i = 0; i < pages.length; i++) {
    const expected = pages[i];
    if (!expected || !Number.isInteger(expected.page) || expected.page <= 0 ||
        !Number.isInteger(expected.stories) || expected.stories < 0) return null;
    const req = feedReq[i], res = feedRes[i];
    if (req.info.page !== expected.page || res.info.page !== expected.page) return null;
    if (!(prevSeq < req.e.seq && req.e.seq < res.e.seq)) return null;
    prevSeq = res.e.seq;
    if (res.e.request_seq !== req.e.seq || res.e.url !== req.e.url ||
        res.e.status !== 200 || !Array.isArray(res.e.stories) ||
        res.e.stories.length !== expected.stories) return null;
    pairs.push({ stage, page: expected.page, stories: expected.stories,
      req: req.e, res: res.e });
  }
  return pairs;
}
function syntheticRecoveryStageOk(events, feedId, stage, pages, previousEvents) {
  const pairs = syntheticRecoveryPairsOk(events, feedId, stage, pages);
  if (!pairs) return false;
  if (previousEvents === undefined || previousEvents === null) return true;
  if (!Array.isArray(previousEvents) || !previousEvents.length) return false;
  const prevSeqs = new Set();
  for (const e of previousEvents) {
    if (!e || !Number.isInteger(e.seq) || e.seq <= 0 || prevSeqs.has(e.seq)) return false;
    prevSeqs.add(e.seq);
  }
  const maxPrev = Math.max(...prevSeqs);
  const minCur = Math.min(...events.map(e => e.seq));
  return minCur > maxPrev;
}
function syntheticTraceOk(snapshot, events, feedId, page, failureStage, recoveryStage = null,
                          recoveryEvents = null, recoveryPages = []) {
  if (!snapshot || !Array.isArray(events) || !events.length ||
      typeof failureStage !== 'string' || !failureStage ||
      !Array.isArray(snapshot.requests) || !Array.isArray(snapshot.matched) ||
      snapshot.requests.length !== snapshot.expected_count ||
      snapshot.matched.length !== snapshot.expected_count ||
      !Array.isArray(recoveryPages)) return false;
  let recoveryPairs = [];
  if (recoveryPages.length) {
    if (typeof recoveryStage !== 'string' || !recoveryStage) return false;
    recoveryPairs = syntheticRecoveryPairsOk(recoveryEvents, feedId, recoveryStage, recoveryPages);
    if (!recoveryPairs) return false;
  } else if ((recoveryStage !== null && recoveryStage !== undefined) ||
             (recoveryEvents !== null && recoveryEvents !== undefined &&
              (!Array.isArray(recoveryEvents) || recoveryEvents.length))) {
    return false;
  }
  const seqSeen = new Set();
  let lastEventSeq = 0;
  for (const e of events) {
    if (!e || !Number.isInteger(e.seq) || e.seq <= 0 || e.seq <= lastEventSeq ||
        seqSeen.has(e.seq)) return false;
    lastEventSeq = e.seq;
    seqSeen.add(e.seq);
  }
  const reqs = snapshot.requests, mats = snapshot.matched;
  const seenReq = new Set(), seenRes = new Set();
  for (let i = 0; i < reqs.length; i++) {
    const q = reqs[i], m = mats[i];
    if (!q || q.request_index !== i + 1 || !Number.isInteger(q.trace_request_seq) ||
        seenReq.has(q.trace_request_seq) || q.stage !== failureStage) return false;
    seenReq.add(q.trace_request_seq);
    const qi = syntheticFeedPathInfo(q.url, feedId);
    if (!qi || qi.page !== page || q.method !== 'GET') return false;
    const re = events.find(e => e.seq === q.trace_request_seq);
    const rei = re && syntheticFeedPathInfo(re.url, feedId);
    if (!re || re.kind !== 'request' || re.method !== 'GET' || re.url !== q.url ||
        re.stage !== failureStage || !rei || rei.page !== page) return false;
    if (!m || m.request_index !== i + 1 || m.trace_request_seq !== q.trace_request_seq ||
        !Number.isInteger(m.trace_response_seq) || seenRes.has(m.trace_response_seq) ||
        m.status !== snapshot.expected_status || m.method !== 'GET' || m.url !== q.url ||
        m.stage !== failureStage) return false;
    seenRes.add(m.trace_response_seq);
    const res = events.find(e => e.seq === m.trace_response_seq);
    const resi = res && syntheticFeedPathInfo(res.url, feedId);
    if (!res || res.kind !== 'response' || res.status !== snapshot.expected_status ||
        res.method !== 'GET' || res.url !== q.url || res.request_seq !== q.trace_request_seq ||
        res.stage !== failureStage || !resi || resi.page !== page) return false;
    if (!(q.trace_request_seq < res.seq)) return false;
    if (i > 0 && !(mats[i - 1].trace_response_seq < q.trace_request_seq)) return false;
    if (i > 0 && !(reqs[i - 1].trace_request_seq < q.trace_request_seq)) return false;
    if (i > 0 && !(mats[i - 1].trace_response_seq < m.trace_response_seq)) return false;
  }
  const matchedReqSeqs = new Set(reqs.map(q => q.trace_request_seq));
  const matchedResSeqs = new Set(mats.map(m => m.trace_response_seq));
  const lastMatchedResSeq = mats.length ? mats[mats.length - 1].trace_response_seq : 0;
  const allowedReq = new Map(), allowedRes = new Map();
  for (const q of reqs) allowedReq.set(q.trace_request_seq, failureStage);
  for (const m of mats) allowedRes.set(m.trace_response_seq, failureStage);
  let prevSeq = lastMatchedResSeq;
  for (const pair of recoveryPairs) {
    if (matchedReqSeqs.has(pair.req.seq) || matchedResSeqs.has(pair.res.seq)) return false;
    const mr = events.find(e => e.seq === pair.req.seq);
    const ms = events.find(e => e.seq === pair.res.seq);
    const mri = mr && syntheticFeedPathInfo(mr.url, feedId);
    const msi = ms && syntheticFeedPathInfo(ms.url, feedId);
    if (!mr || mr.kind !== 'request' || mr.method !== 'GET' || mr.url !== pair.req.url ||
        mr.stage !== recoveryStage || !mri || mri.page !== pair.page) return false;
    if (!ms || ms.kind !== 'response' || ms.method !== 'GET' || ms.url !== pair.req.url ||
        ms.status !== 200 || ms.stage !== recoveryStage || ms.request_seq !== mr.seq ||
        !msi || msi.page !== pair.page) return false;
    if (!Array.isArray(ms.stories) || ms.stories.length !== pair.stories ||
        JSON.stringify(ms.stories) !== JSON.stringify(pair.res.stories)) return false;
    if (!(prevSeq < mr.seq && mr.seq < ms.seq)) return false;
    prevSeq = ms.seq;
    allowedReq.set(mr.seq, recoveryStage);
    allowedRes.set(ms.seq, recoveryStage);
  }
  const relevantPages = new Set([page, ...recoveryPages.map(p => p.page)]);
  for (const e of events) {
    if (e.kind !== 'request' && e.kind !== 'response') return false;
    if (!syntheticFeedLike(e.url, feedId)) continue;
    const info = syntheticFeedPathInfo(e.url, feedId);
    if (!info) return false;
    if (!recoveryPages.length && info.page !== page) return false;
    if (!relevantPages.has(info.page)) continue;
    if (e.method !== 'GET') return false;
    if (e.kind === 'request') {
      if (!allowedReq.has(e.seq) || allowedReq.get(e.seq) !== e.stage) return false;
    } else {
      if (!allowedRes.has(e.seq) || allowedRes.get(e.seq) !== e.stage) return false;
    }
  }
  return reqs.length > 0 && reqs.every(q => events.some(e => e.kind === 'request' && e.seq === q.trace_request_seq));
}
function visibleDisplacementOk(reg, selectedHash) {
  return !!reg && reg.ok === true &&
    reg.target_visible === true && reg.fallback_used === false &&
    typeof reg.target_hash === 'string' && reg.target_hash &&
    reg.target_hash !== selectedHash &&
    reg.target_matches_row === true && reg.target_in_scroll_range === true &&
    reg.row_before && reg.row_before.display !== 'none' &&
    reg.row_before.rects > 0 && reg.row_before.visible === true &&
    reg.visibility_bounds && reg.available_viewport && reg.scroller_rect && reg.scroll_range &&
    reg.scroll_range.max === reg.max_scroll_top &&
    reg.scroll_range.scroll_height === reg.scroll_height &&
    reg.scroll_range.client_height === reg.client_height &&
    reg.scroll_range.scroll_height - reg.scroll_range.client_height === reg.max_scroll_top &&
    reg.row_before.position_top != null &&
    Math.abs(reg.target_computed - (reg.row_before.position_top + reg.start_scroll_top)) <= 0.01 &&
    Math.abs(reg.expected_delta - (reg.target_computed - reg.start_scroll_top)) <= 0.01 &&
    reg.start_scroll_top === reg.base_scroll_top &&
    Math.abs(reg.expected_delta) >= 40 && Math.abs(reg.actual_delta) >= 40 &&
    Math.sign(reg.actual_delta) === Math.sign(reg.expected_delta) &&
    Math.abs(reg.actual_delta - reg.expected_delta) <= 1 &&
    reg.end_scroll_top - reg.start_scroll_top === reg.actual_delta &&
    reg.animated_started === true && reg.animated_finished === true &&
    reg.animated_sample_count >= 1 && reg.moving_sample_count >= 1 &&
    reg.guard_started === true && reg.guard_released === true &&
    reg.duration_ms >= 200 && reg.duration_ms < 1500 &&
    reg.restored_scroll_top === reg.base_scroll_top;
}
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
const DIAGNOSTIC_SCHEMA = 'rc2-astra.failure_diagnostic.v1';
const DIAGNOSTIC_MAX_CHARS = 24000;
function sanitizeDiagnosticString(value) {
  let text = String(value == null ? '' : value);
  text = text.replace(/[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}/g, '[REDACTED_EMAIL]');
  text = text.replace(/(password|passwd|secret|cookie|authorization|sessionid|session_id|api_key)(\s*[:=]\s*)([^\s,;"']+)/gi, '$1$2[REDACTED]');
  return text.length > 600 ? text.slice(0, 597) + '...' : text;
}
function sanitizeDiagnostic(value, depth = 0, seen = new WeakSet()) {
  if (value === null || typeof value === 'boolean') return value;
  if (typeof value === 'number') return Number.isFinite(value) ? value : null;
  if (typeof value === 'string') return sanitizeDiagnosticString(value);
  if (typeof value !== 'object') return null;
  if (seen.has(value)) return '[CIRCULAR]';
  if (depth >= 6) return '[DEPTH_LIMIT]';
  seen.add(value);
  try {
    if (Array.isArray(value)) {
      return value.slice(0, 24).map(item => sanitizeDiagnostic(item, depth + 1, seen));
    }
    const out = {};
    const keys = Object.keys(value).slice(0, 48);
    for (const key of keys) {
      if (/^(password|passwd|secret|secret_key|cookie|authorization|sessionid|session_id|api_key|access_token|refresh_token|csrf)$/i.test(key)) {
        out[key] = '[REDACTED]';
      } else {
        out[sanitizeDiagnosticString(key).slice(0, 80)] = sanitizeDiagnostic(value[key], depth + 1, seen);
      }
    }
    if (Object.keys(value).length > keys.length) out['__truncated_keys'] = Object.keys(value).length - keys.length;
    return out;
  } finally {
    seen.delete(value);
  }
}
function diagnosticError(message, kind, diagnostic, cause) {
  const error = new Error(String(message == null ? '' : message).slice(0, 500));
  error.diagnostic = {
    kind: String(kind || 'diagnostic'),
    diagnostic: diagnostic && typeof diagnostic === 'object' ? diagnostic : { value: diagnostic },
    cause: cause ? String(cause.message || cause).slice(0, 500) : ''
  };
  return error;
}
function boundedFailureDiagnostic(error) {
  const raw = error && error.diagnostic;
  const summary = sanitizeDiagnosticString(error && error.message || error).slice(0, 600);
  let kind = 'unclassified_error';
  let data = { message: summary };
  let cause = '';
  if (raw && typeof raw === 'object' && raw.kind) {
    kind = sanitizeDiagnosticString(raw.kind).slice(0, 80);
    data = sanitizeDiagnostic(raw.diagnostic);
    cause = sanitizeDiagnosticString(raw.cause || '').slice(0, 600);
  }
  let payload = { schema: DIAGNOSTIC_SCHEMA, kind, summary, cause, diagnostic: data, bounded_chars: 0 };
  const measure = (obj) => JSON.stringify(obj).length;
  let size = measure(payload);
  if (size > DIAGNOSTIC_MAX_CHARS) {
    // Preserve scalar top-level fields while shrinking only oversized arrays /
    // long strings inside the diagnostic object; never drop trailing fields.
    const shrink = (value, depth = 0) => {
      if (typeof value === 'string') return value.slice(0, 120);
      if (Array.isArray(value)) return value.slice(0, 8).map(v => shrink(v, depth + 1));
      if (value && typeof value === 'object') {
        const out = {};
        for (const [k, v] of Object.entries(value)) out[k] = shrink(v, depth + 1);
        return out;
      }
      return value;
    };
    data = shrink(data);
    payload = { ...payload, diagnostic: data, bounded_chars: 0 };
    size = measure(payload);
  }
  for (let i = 0; i < 6 && payload.bounded_chars !== size; i++) {
    payload.bounded_chars = size;
    size = measure(payload);
  }
  return payload;
}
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
  page.__label = label;
  page.__httpExpectations = { active: null };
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
  page.on('response', (r) => {
    if (!r.url().startsWith(BASE) || r.status() < 400) return;
    let parsed = null;
    try { parsed = new URL(r.url()); } catch (e) {
      failures.push({ label, kind: 'http', status: r.status(), url: r.url().slice(0, 200) });
      return;
    }
    const exp = page.__httpExpectations.active;
    const urlPath = parsed.pathname + parsed.search;
    let traceRequest = null, traceResponse = null;
    if (exp && exp.trace && exp.trace.bindRequest && exp.trace.bindResponse) {
      traceRequest = exp.trace.bindRequest(r.request());
      traceResponse = exp.trace.bindResponse(r);
    }
    const attribution = exp && traceRequest
      ? exp.requests.find(q => q.trace_request_seq === traceRequest.seq) || null : null;
    const requestIndex = attribution ? attribution.request_index : null;
    const target = exp && r.status() === exp.expected_status &&
      r.request().method() === exp.method && parsed.origin === BASE &&
      parsed.pathname === exp.path &&
      (parsed.searchParams.get('page') || '1') === String(exp.page);
    const counted = target && attribution && traceRequest && traceResponse &&
      traceResponse.request_seq === traceRequest.seq &&
      traceRequest.seq === attribution.trace_request_seq &&
      requestIndex <= exp.expected_count && exp.active === true &&
      exp.matched.length < exp.expected_count;
    if (counted) {
      exp.matched.push({
        at: Date.now(), scenario: exp.scenario, purpose: exp.purpose,
        status: r.status(), method: r.request().method(), url: urlPath,
        page: Number(parsed.searchParams.get('page') || 1),
        request_index: requestIndex,
        trace_request_seq: traceRequest.seq,
        trace_response_seq: traceResponse.seq,
        stage: traceResponse.stage || null,
        route_action: attribution.route_action, matched: true,
        expected_exhausted: false, group_active: exp.active === true,
        opening_feed: attribution.opening_feed,
        page_load_guard: attribution.page_load_guard,
        counts_page: attribution.counts_page, scrollTop: attribution.scrollTop
      });
      return;
    }
    failures.push({ label, kind: 'http', status: r.status(), url: parsed.pathname,
      ...(exp ? { expected_id: exp.id,
        expected_exhausted: target || (requestIndex != null && requestIndex > exp.expected_count),
        matched: false, request_index: requestIndex,
        trace_request_seq: traceRequest ? traceRequest.seq : null,
        trace_response_seq: traceResponse ? traceResponse.seq : null,
        route_action: attribution ? attribution.route_action : null,
        group_active: exp.active === true,
        opening_feed: attribution ? attribution.opening_feed : null,
        page_load_guard: attribution ? attribution.page_load_guard : null,
        counts_page: attribution ? attribution.counts_page : null,
        scrollTop: attribution ? attribution.scrollTop : null } : {}) });
  });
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
async function runtimeDebugMode(page) {
  return page.evaluate(() => {
    const value = NEWSBLUR && NEWSBLUR.Globals ? NEWSBLUR.Globals.debug : undefined;
    return {
      debug_global: typeof value === 'boolean' ? value : null,
      debug_type: typeof value,
      retry_mode: value === false ? 'standard_retry' : 'debug_no_retry'
    };
  });
}
async function detailTimeoutDiagnostic(page, hash, mode) {
  return page.evaluate(({ h, mode }) => {
    const r = NEWSBLUR.reader;
    const sc = document.querySelector('#story_titles');
    const textPane = document.querySelector('#story_pane .NB-text-view');
    const contentText = (el) => el?.querySelector('.NB-feed-story-content')?.innerText || '';
    const box = (el) => {
      if (!el) return null;
      const b = el.getBoundingClientRect();
      return { top: +b.top.toFixed(1), bottom: +b.bottom.toFixed(1), left: +b.left.toFixed(1), right: +b.right.toFixed(1),
        w: +b.width.toFixed(1), h: +b.height.toFixed(1), rects: el.getClientRects().length, display: getComputedStyle(el).display };
    };
    const selectedEls = [...document.querySelectorAll('#story_titles .NB-story-title.NB-selected')];
    const selectedRows = selectedEls.map(el => ({
      row_hash: el.closest('.NB-story-title-container')?.getAttribute('data-nb-story-hash') || null,
      display: getComputedStyle(el).display,
      rects: el.getClientRects().length,
      next_sibling: el.nextElementSibling ? { tag: el.nextElementSibling.tagName, cls: String(el.nextElementSibling.className || '') } : null,
      next_detail_present: !!(el.nextElementSibling && el.nextElementSibling.matches('.NB-story-detail') && el.nextElementSibling.querySelector('.NB-feed-story'))
    }));
    // Mirror the actual waitForDetail / waitForAnyDetail querySelector chain:
    // the first selected row in document order controls both queries.
    const firstSel = document.querySelector('#story_titles .NB-story-title.NB-selected');
    const firstSelHash = firstSel?.closest('.NB-story-title-container')?.getAttribute('data-nb-story-hash') || null;
    const firstDetail = document.querySelector('#story_titles .NB-story-title.NB-selected + .NB-story-detail .NB-feed-story');
    const firstContent = contentText(firstDetail);
    const firstTextOk = firstContent.includes('RC2_ASTRA_FULLTEXT_' + h);
    const targetRow = document.querySelector(`#story_titles .NB-story-title-container[data-nb-story-hash="${h}"]`);
    const targetTitle = targetRow ? targetRow.querySelector('.NB-story-title') : null;
    const targetSelected = !!(targetTitle && targetTitle.classList.contains('NB-selected'));
    const targetAdjacentDetail = targetSelected && targetTitle.nextElementSibling && targetTitle.nextElementSibling.matches('.NB-story-detail')
      ? targetTitle.nextElementSibling.querySelector('.NB-feed-story') : null;
    const targetDetail = targetRow ? targetRow.querySelector('.NB-story-detail .NB-feed-story') : null;
    const targetContent = contentText(targetDetail);
    const targetTextOk = targetContent.includes('RC2_ASTRA_FULLTEXT_' + h);
    const inlineDetails = [...document.querySelectorAll('#story_titles .NB-story-detail .NB-feed-story')].map(d => ({
      hash: d.getAttribute('data-nb-story-hash') || null,
      content_ok: contentText(d).includes('RC2_ASTRA_FULLTEXT_' + h),
      text_len: contentText(d).length
    }));
    const paneDetails = textPane ? [...textPane.querySelectorAll('.NB-feed-story[data-nb-story-hash]')].map(d => ({
      hash: d.getAttribute('data-nb-story-hash') || null,
      content_ok: contentText(d).includes('RC2_ASTRA_FULLTEXT_' + h),
      text_len: contentText(d).length
    })) : [];
    const layer = firstDetail ? 'inline_story_titles' : (paneDetails.some(d => d.hash === h && d.content_ok) ? 'right_text_pane' : 'none');
    const predicateSatisfied = mode === 'inline_selected_adjacent_any'
      ? !!(firstSel && firstSelHash === h && firstDetail)
      : !!(firstSel && firstSelHash === h && firstDetail && firstTextOk);
    let reason;
    if (!firstSel) reason = 'selection_invalidated';
    else if (firstSelHash !== h) reason = selectedEls.length > 1 ? 'wrong_first_selected_row_multi_select' : 'wrong_selected_row';
    else if (!firstDetail) reason = 'detail_selector_or_adjacency_missing';
    else if (!firstTextOk) reason = 'detail_content_missing_or_wrong';
    else reason = 'predicate_true_after_timeout';
    if (mode === 'inline_selected_adjacent_any') {
      if (!firstSel) reason = 'selection_invalidated';
      else if (firstSelHash !== h) reason = selectedEls.length > 1 ? 'wrong_first_selected_row_multi_select' : 'wrong_selected_row';
      else if (!firstDetail) reason = 'detail_selector_or_adjacency_missing';
      else reason = 'predicate_true_after_timeout';
    }
    return {
      hash: h, mode, reason, layer,
      predicate_satisfied: predicateSatisfied,
      first_selected_present: !!firstSel, first_selected_hash: firstSelHash,
      first_adjacent_detail_present: !!firstDetail,
      first_adjacent_detail_hash: firstDetail?.getAttribute('data-nb-story-hash') || null,
      first_adjacent_content_ok: firstTextOk,
      first_adjacent_text_snippet: firstContent.slice(0, 160),
      selected_rows: selectedRows, selected_count: selectedEls.length,
      target_row_present: !!targetRow, target_title_present: !!targetTitle, target_selected: targetSelected,
      target_adjacent_detail_present: !!targetAdjacentDetail,
      target_detail_present: !!targetDetail, target_detail_content_ok: targetTextOk,
      target_detail_text_snippet: targetContent.slice(0, 160),
      inline_detail_hashes: inlineDetails.map(d => d.hash),
      inline_detail_count: inlineDetails.length,
      inline_detail_content_matches: inlineDetails.filter(d => d.content_ok).map(d => d.hash),
      text_pane_present: !!textPane, text_pane_detail_hashes: paneDetails.map(d => d.hash),
      text_pane_content_matches: paneDetails.filter(d => d.content_ok).map(d => d.hash),
      active_story: r.active_story ? r.active_story.get('story_hash') : null,
      active_selected: !!(r.active_story && r.active_story.get('selected')),
      layout: sc ? sc.className : '', view: r.story_view,
      inline_pending: !!r.inline_pending, opening_story: !!r.flags.opening_story,
      opening_story_guard: !!(NEWSBLUR.app.story_titles && NEWSBLUR.app.story_titles.opening_story_guard),
      scroll: sc ? { top: sc.scrollTop, clientHeight: sc.clientHeight, scrollHeight: sc.scrollHeight } : null,
      scroller_box: box(sc), detail_box: box(firstDetail || targetDetail),
      body_chrome: document.body.classList.contains('NB-mobile-story-chrome')
    };
  }, { h: hash, mode });
}
async function waitForDetail(page, hash, timeout = 8000) {
  try {
    await page.waitForFunction((h) => {
      const sel = document.querySelector('#story_titles .NB-story-title.NB-selected');
      const detail = document.querySelector('#story_titles .NB-story-title.NB-selected + .NB-story-detail .NB-feed-story');
      const text = detail?.querySelector('.NB-feed-story-content')?.innerText || '';
      return sel && sel.closest('.NB-story-title-container')?.getAttribute('data-nb-story-hash') === h && detail && text.includes('RC2_ASTRA_FULLTEXT_' + h);
    }, hash, { timeout });
  } catch (e) {
    const diagnostic = await detailTimeoutDiagnostic(page, hash, 'inline_selected_adjacent_detail').catch(err => ({ diagnostic_error: String(err).slice(0, 200) }));
    throw diagnosticError(`inline detail timeout for ${hash}`, 'waitForDetail_timeout', diagnostic, e);
  }
  await page.waitForTimeout(100);
}
async function waitForNoDetail(page, timeout = 6000) {
  try {
    await page.waitForFunction(() => !document.querySelector('#story_titles .NB-story-detail .NB-feed-story'), null, { timeout });
  } catch (e) {
    const diagnostic = await page.evaluate(() => {
      const r = NEWSBLUR.reader, sc = document.querySelector('#story_titles');
      const details = [...document.querySelectorAll('#story_titles .NB-story-detail .NB-feed-story')];
      return {
        reason: details.length ? 'inline_detail_not_cleared' : 'predicate_true_after_timeout',
        predicate_satisfied: details.length === 0,
        detail_count: details.length,
        detail_hashes: details.map(d => d.getAttribute('data-nb-story-hash') || null),
        selected_count: document.querySelectorAll('#story_titles .NB-story-title.NB-selected').length,
        active: r.active_story ? r.active_story.get('story_hash') : null,
        active_selected: !!(r.active_story && r.active_story.get('selected')),
        opening_story: !!r.flags.opening_story,
        opening_story_guard: !!(NEWSBLUR.app.story_titles && NEWSBLUR.app.story_titles.opening_story_guard),
        layout: sc ? sc.className : '', view: r.story_view,
        body_chrome: document.body.classList.contains('NB-mobile-story-chrome')
      };
    }).catch(err => ({ diagnostic_error: String(err).slice(0, 200) }));
    throw diagnosticError('no-detail timeout', 'waitForNoDetail_timeout', diagnostic, e);
  }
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
  try {
    await page.waitForFunction((h) => {
      const sel = document.querySelector('#story_titles .NB-story-title.NB-selected');
      const detail = document.querySelector('#story_titles .NB-story-title.NB-selected + .NB-story-detail .NB-feed-story');
      return sel && sel.closest('.NB-story-title-container')?.getAttribute('data-nb-story-hash') === h && detail;
    }, hash, { timeout });
  } catch (e) {
    const diagnostic = await detailTimeoutDiagnostic(page, hash, 'inline_selected_adjacent_any').catch(err => ({ diagnostic_error: String(err).slice(0, 200) }));
    throw diagnosticError(`inline any-detail timeout for ${hash}`, 'waitForAnyDetail_timeout', diagnostic, e);
  }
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
  info.server_fallback_language = process.env.LANGUAGE_CODE || null;
  info.expected_fallback_language = 'zh-hans';
  info.expected_locale = label === 'rtl' ? 'ar-SA' : 'zh-CN';
  info.ok = info.lang === language && info.dir === direction && info.direction === direction &&
    info.registered.includes(language) && info.detected === language &&
    info.preference === language && info.language === language && info.resolved === language && info.code === 1 &&
    info.catalog?.startsWith(`/jsi18n/${language}/`) && info.catalog_status === 200 && info.catalog_language === language &&
    info.server_fallback_language === info.expected_fallback_language &&
    info.locale === info.expected_locale &&
    info.fonts.some(f => /Noto.*CJK/i.test(f.familyName) && f.glyphCount > 1);
  check(`${label}: server preference, document direction and rendered CJK glyphs`, info.ok, info);
  return info;
}
async function rtlLanguageBinding(page,label,hash,assets){
  const typ=assets?.typography||{};
  const published=await page.evaluate(()=>{
    const el=document.querySelector('#story_titles .NB-story-detail .NB-feed-story-date');
    return el ? String(el.textContent||'').replace(/\s+/g,' ').trim() : '';
  });
  const stories=feedResponses.filter(r=>r.label===label&&r.status===200)
    .flatMap(r=>r.stories||[]);
  const story=[...stories].reverse().find(s=>s.story_hash===hash);
  const day=new Date().toISOString().slice(0,10);
  let expectedPrefix=null,dateDay=null,days=null;
  if(story&&Number.isFinite(story.timestamp)){
    const date=new Date(story.timestamp*1000);
    dateDay=date.toISOString().slice(0,10);
    days=Math.round((Date.parse(day+'T00:00:00Z')-Date.parse(dateDay+'T00:00:00Z'))/86400000);
    expectedPrefix=days===0?'今天，':days===1?'昨天，':null;
  }
  const actualPrefix=(published.match(/^(今天，|昨天，|Today,|Yesterday,)/)||[])[1]||null;
  const months=['يناير','فبراير','مارس','أبريل','مايو','يونيو','يوليو','أغسطس','سبتمبر','أكتوبر','نوفمبر','ديسمبر'];
  let expectedText=null, expectedNormalized=null;
  if(story&&Number.isFinite(story.timestamp)&&expectedPrefix){
    const date=new Date(story.timestamp*1000);
    const clock=String(date.getUTCHours()).padStart(2,'0')+':'+String(date.getUTCMinutes()).padStart(2,'0');
    expectedText=expectedPrefix+`${date.getUTCDate()} ${months[date.getUTCMonth()]} ${date.getUTCFullYear()} ${clock}`;
    expectedNormalized=expectedText.replace(/[\u200e\u200f]/g,'').replace(/\s+/g,'');
  }
  const normalize=(value)=>String(value||'').replace(/[\u200e\u200f]/g,'').replace(/\s+/g,'');
  const publishedNormalized=normalize(published);
  const binding={configured_fallback:process.env.LANGUAGE_CODE||null,expected_fallback:'zh-hans',
    locale:typ.locale||null,expected_locale:'ar-SA',
    document_lang:typ.lang||null,document_dir:typ.dir||null,catalog:typ.catalog||null,
    catalog_language:typ.catalog_language||null,published_text:published,
    published_normalized:publishedNormalized,expected_text:expectedText,
    expected_normalized:expectedNormalized,normalized_matches:!!expectedNormalized&&publishedNormalized===expectedNormalized,
    tested_utc_day:day,timestamp_day:dateDay,days_ago:days,expected_prefix:expectedPrefix,
    actual_prefix:actualPrefix,prefix_matches:!!expectedPrefix&&published.startsWith(expectedPrefix)};
  binding.ok=binding.configured_fallback==='zh-hans'&&binding.expected_fallback==='zh-hans'&&
    binding.locale==='ar-SA'&&binding.expected_locale==='ar-SA'&&
    binding.document_lang==='ar'&&binding.document_dir==='rtl'&&
    typeof binding.catalog==='string'&&binding.catalog.startsWith('/jsi18n/ar/')&&
    binding.catalog_language==='ar'&&binding.prefix_matches&&binding.normalized_matches&&
    binding.actual_prefix===binding.expected_prefix;
  return binding;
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
async function inlineAnchorDiagnostic(page, hash, width, stage, phase, previous) {
  return page.evaluate(({ h, width, stage, phase, previous }) => {
    const r = NEWSBLUR.reader, sc = document.querySelector('#story_titles');
    const a = r.inline_reading_anchor;
    const sel = document.querySelector('#story_titles .NB-story-title.NB-selected');
    const detail = document.querySelector('#story_titles .NB-story-title.NB-selected + .NB-story-detail .NB-feed-story');
    const headline = detail?.querySelector('.NB-feed-story-title');
    const bar = detail?.querySelector('.NB-story-mobile-bar');
    const box = (el) => { if (!el) return null; const b = el.getBoundingClientRect(); return { top: +b.top.toFixed(1), bottom: +b.bottom.toFixed(1), left: +b.left.toFixed(1), right: +b.right.toFixed(1), w: +b.width.toFixed(1), h: +b.height.toFixed(1), rects: el.getClientRects().length, display: getComputedStyle(el).display }; };
    const cycle = r.inline_cycle || null;
    const bodyTextOk = !!(a && typeof a.text === 'string' && a.text.includes(`RC2_BODY_${h}_`));
    const offsetPositive = !!(a && a.offset > 0);
    const checks = {
      anchor_present: !!a,
      hash_matches: !!a && a.hash === h,
      not_inline_pending: !r.inline_pending,
      width_matches: innerWidth === width,
      headline_block_zero: !!a && a.block === 0,
      body_text_matches: bodyTextOk,
      offset_positive: offsetPositive,
      inline_locked: !!r.inline_locked,
      generation_advanced: !!r.inline_generation && r.inline_generation > previous,
      cycle_present: !!cycle,
      cycle_width_matches: !!(cycle && cycle.width === width),
      cycle_restored_generation: !!(cycle && cycle.restored === r.inline_generation),
      cycle_layout_generation: !!(cycle && cycle.layout === r.inline_generation)
    };
    let reason;
    if (phase === 'before_headline_initial') {
      if (!checks.anchor_present) reason = 'anchor_missing';
      else if (!checks.hash_matches) reason = 'anchor_wrong_hash';
      else if (!checks.not_inline_pending) reason = 'inline_pending_not_converged';
      else if (!checks.headline_block_zero) reason = 'anchor_block_not_headline';
      else reason = 'predicate_true_after_timeout';
    } else if (phase === 'before_body_after_scroll') {
      if (!checks.anchor_present) reason = 'anchor_missing';
      else if (!checks.hash_matches) reason = 'anchor_wrong_hash';
      else if (!checks.not_inline_pending) reason = 'inline_pending_not_converged';
      else if (!checks.width_matches) reason = 'viewport_width_mismatch';
      else if (!checks.body_text_matches) reason = 'anchor_not_target_body';
      else if (!checks.offset_positive) reason = 'anchor_offset_not_positive';
      else reason = 'predicate_true_after_timeout';
    } else {
      if (!checks.anchor_present) reason = 'anchor_missing';
      else if (!checks.hash_matches) reason = 'anchor_wrong_hash';
      else if (!checks.not_inline_pending) reason = 'inline_pending_not_converged';
      else if (!checks.width_matches) reason = 'viewport_width_mismatch';
      else if (!checks.body_text_matches) reason = 'anchor_not_target_body';
      else if (!checks.offset_positive) reason = 'anchor_offset_not_positive';
      else if (!checks.inline_locked) reason = 'inline_not_locked';
      else if (!checks.generation_advanced) reason = 'inline_generation_not_advanced';
      else if (!checks.cycle_present) reason = 'inline_cycle_missing';
      else if (!checks.cycle_width_matches) reason = 'inline_cycle_width_mismatch';
      else if (!checks.cycle_restored_generation) reason = 'inline_restore_not_restored';
      else if (!checks.cycle_layout_generation) reason = 'inline_layout_not_settled';
      else reason = 'predicate_true_after_timeout';
    }
    return { hash: h, width, innerWidth, stage, phase, previous, reason, checks,
      layout: sc ? sc.className : '', view: r.story_view,
      selected_hash: sel?.closest('.NB-story-title-container')?.getAttribute('data-nb-story-hash') || null,
      selected_count: document.querySelectorAll('#story_titles .NB-story-title.NB-selected').length,
      active: r.active_story ? r.active_story.get('story_hash') : null,
      active_selected: !!(r.active_story && r.active_story.get('selected')),
      detail_present: !!detail, detail_hash: detail?.getAttribute('data-nb-story-hash') || null,
      headline_present: !!headline, headline_box: box(headline), bar_box: box(bar), scroller_box: box(sc),
      scroll: sc ? { top: +sc.scrollTop.toFixed(1), clientHeight: sc.clientHeight, scrollHeight: sc.scrollHeight } : null,
      anchor: a ? { hash: a.hash, block: a.block, text: (a.text || '').slice(0, 80), offset: a.offset, y: +a.y.toFixed(1) } : null,
      inline_pending: !!r.inline_pending, inline_locked: !!r.inline_locked, inline_status: r.inline_restore_status || null,
      inline_generation: r.inline_generation || 0,
      inline_cycle: cycle ? { resize: cycle.resize, layout: cycle.layout, restored: cycle.restored, width: cycle.width, cause: cycle.cause } : null,
      opening_story: !!r.flags.opening_story, opening_story_guard: !!(NEWSBLUR.app.story_titles && NEWSBLUR.app.story_titles.opening_story_guard),
      animated: sc ? $(sc).is(':animated') : false, body_chrome: document.body.classList.contains('NB-mobile-story-chrome')
    };
  }, { h: hash, width, stage, phase, previous });
}
async function resizeShot(page, label, stage, width, hash) {
  if (stage === 'before') {
    const phase = 'before_headline_initial';
    try {
      await page.waitForFunction(h => {
        const a = NEWSBLUR.reader.inline_reading_anchor;
        return a?.hash === h && a.block === 0 && !NEWSBLUR.reader.inline_pending;
      }, hash, { timeout: 8000 });
    } catch (e) {
      const diagnostic = await inlineAnchorDiagnostic(page, hash, width, stage, phase, -1).catch(err => ({ diagnostic_error: String(err).slice(0, 200) }));
      throw diagnosticError(`resizeShot ${phase} timeout for ${hash} at ${width}`, 'resizeShot_anchor_timeout', diagnostic, e);
    }
    await capture(page, null, page.scenario.hashes.indexOf(hash), 'title', 'headline');
    // Deliberate reader scroll once, before taking the reference sample. No
    // correction by the harness between widths. Start midway through a body.
    await page.evaluate(() => {
      const sc = document.querySelector('#story_titles');
      const paragraph = sc.querySelectorAll('.NB-story-detail .NB-feed-story-content p')[6];
      sc.scrollTop += paragraph.getBoundingClientRect().top - sc.getBoundingClientRect().top + 38;
    });
  }
  const previous = result.frames.filter(f => f.meta.label === label && f.meta.mode === 'resize').at(-1)?.before.cycle.generation ?? -1;
  const phase = stage === 'before' ? 'before_body_after_scroll' : `${stage}_restore`;
  try {
    await page.waitForFunction(({ hash, width, stage, previous }) => {
      const r = NEWSBLUR.reader, a = r.inline_reading_anchor;
      return innerWidth === width && !r.inline_pending && a?.hash === hash && a.text.includes(`RC2_BODY_${hash}_`) &&
        a.offset > 0 && (stage === 'before' || (r.inline_locked && r.inline_generation > previous && r.inline_cycle.width === width &&
          r.inline_cycle.restored === r.inline_generation && r.inline_cycle.layout === r.inline_generation));
    }, { hash, width, stage, previous }, { timeout: 9000 });
  } catch (e) {
    const diagnostic = await inlineAnchorDiagnostic(page, hash, width, stage, phase, previous).catch(err => ({ diagnostic_error: String(err).slice(0, 200) }));
    throw diagnosticError(`resizeShot ${phase} timeout for ${hash} at ${width}`, 'resizeShot_anchor_timeout', diagnostic, e);
  }
  const file = ['rapid', 'late'].includes(stage) ? null : `${label}-resize-${stage}-${width}.png`;
  const { before, id } = await capture(page, file, page.scenario.hashes.indexOf(hash), 'resize', stage);
  const state = await rowState(page);
  const first = result.frames.find(f => f.meta.label === label && f.meta.stage === 'before').before;
  const same = ['hash', 'block', 'text', 'offset', 'y'].every(k => first.anchor[k] === before.anchor[k]);
  const scrollDelta = Math.abs(first.scrollTop - before.scrollTop);
  // The vertical rail changes the line wrapping and the height above the anchor.
  const reflow = stage === 'wide' && first.viewport[2] !== width &&
    first.client[2] - first.client[0] !== before.client[2] - before.client[0];
  const scrollOk = stage === 'return' ? scrollDelta <= 2 : reflow || scrollDelta < 844;
  check(`${label}: ${stage} same character and safe offset`, same && before.selected[0] === hash && before.active === hash &&
    before.layout === `NB-layout-${label}` && before.viewport[2] === width && before.viewport[3] === 844 &&
    Math.abs(first.anchor.relative - before.anchor.relative) <= 2 && scrollOk,
    { id, anchor: before.anchor }, false, [id]);
  state.frame = id;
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
function traceGenerationHeader(headers, name) {
  const raw = headers ? headers[name] : undefined;
  if (raw === undefined || raw === null || raw === '') return null;
  return /^\d+$/.test(String(raw)) ? Number(raw) : null;
}
async function enableGenerationTrace(page, enabled) {
  await page.evaluate((on) => {
    if (!window.__rc2GenPrefilterInstalled) {
      $.ajaxPrefilter((options) => {
        if (!window.__rc2GenCapture) return;
        let u; try { u = new URL(options.url, location.href); } catch (e) { return; }
        if (u.origin !== location.origin) return;
        options.headers = Object.assign({}, options.headers, {
          'x-rc2-view-generation': String(NEWSBLUR.reader.view_generation || 0),
          'x-rc2-feed-open-token': String(NEWSBLUR.reader.feed_open_token || 0),
          'x-rc2-active-feed': String(NEWSBLUR.reader.active_feed)
        });
      });
      window.__rc2GenPrefilterInstalled = true;
    }
    window.__rc2GenCapture = !!on;
  }, enabled);
}
function startNetworkTrace(page, feedId) {
  const events = [];
  let seq = 0;
  let currentStage = null;
  const pending = [];
  const requests = new Map();
  const responses = new Map();
  const feedPath = `/reader/feed/${feedId}`;
  const relevant = (u) => u.origin === BASE && (
    u.pathname === feedPath || u.pathname === feedPath + '/' ||
    u.pathname === '/reader/refresh_feeds' || u.pathname === '/reader/exception_retry' ||
    u.pathname === '/reader/mark_story_hashes_as_read');
  const record = (entry) => { entry.stage = currentStage; events.push(entry); return entry; };
  const bindRequest = (request) => {
    if (!request) return null;
    if (requests.has(request)) return requests.get(request);
    let u; try { u = new URL(request.url()); } catch (e) { return null; }
    if (!relevant(u)) return null;
    const headers = request.headers();
    const entry = record({ seq: ++seq, kind: 'request', method: request.method(),
      url: u.pathname + u.search, at: Date.now(), post_hashes: [],
      view_generation: traceGenerationHeader(headers, 'x-rc2-view-generation'),
      feed_open_token: traceGenerationHeader(headers, 'x-rc2-feed-open-token'),
      active_feed: headers['x-rc2-active-feed'] ?? null });
    requests.set(request, entry);
    if (u.pathname === '/reader/mark_story_hashes_as_read') {
      try {
        const params = new URLSearchParams(request.postData() || '');
        entry.post_hashes = [...params.getAll('story_hash'), ...params.getAll('story_hash[]')];
      } catch (e) {}
    }
    return entry;
  };
  const bindResponse = (response) => {
    if (!response) return null;
    if (responses.has(response)) return responses.get(response);
    let u; try { u = new URL(response.url()); } catch (e) { return null; }
    if (!relevant(u)) return null;
    const requestEntry = bindRequest(response.request());
    const headers = response.request().headers();
    const entry = record({ seq: ++seq, kind: 'response', status: response.status(),
      method: response.request().method(), url: u.pathname + u.search, at: Date.now(),
      request_seq: requestEntry ? requestEntry.seq : null,
      view_generation: traceGenerationHeader(headers, 'x-rc2-view-generation'),
      feed_open_token: traceGenerationHeader(headers, 'x-rc2-feed-open-token'),
      active_feed: headers['x-rc2-active-feed'] ?? null });
    responses.set(response, entry);
    if (u.pathname === '/reader/mark_story_hashes_as_read') {
      pending.push(response.json().then(body => {
        entry.code = body && body.code;
        entry.response_hashes = (body && body.story_hashes) || [];
      }).catch(() => {}));
    } else if (u.pathname === feedPath || u.pathname === feedPath + '/') {
      pending.push(response.json().then(body => {
        entry.page = Number(u.searchParams.get('page') || 1);
        entry.stories = ((body && body.stories) || []).map(s => ({
          story_hash: s.story_hash, read_status: s.read_status }));
      }).catch(() => {}));
    } else if (u.pathname === '/reader/refresh_feeds' || u.pathname === '/reader/exception_retry') {
      pending.push(response.json().then(body => { entry.code = body && body.code; }).catch(() => {}));
    }
    return entry;
  };
  const onRequest = (request) => { bindRequest(request); };
  const onResponse = (response) => { bindResponse(response); };
  page.on('request', onRequest);
  page.on('response', onResponse);
  return {
    events,
    bindRequest,
    bindResponse,
    requestEntry: bindRequest,
    responseEntry: bindResponse,
    observedResponseForRequestSeq: (requestSeq, status) => events.find(e =>
      e.kind === 'response' && e.request_seq === requestSeq && e.status === status) || null,
    setStage: (stage) => {
      if (typeof stage !== 'string' || !stage) throw new Error('trace stage must be a non-empty string');
      currentStage = stage;
      return currentStage;
    },
    checkpoint: async () => {
      await Promise.all(pending);
      return events.map(e => ({ ...e }));
    },
    stop: async () => {
      page.off('request', onRequest);
      page.off('response', onResponse);
      await Promise.all(pending);
      return events.map(e => ({ ...e }));
    }
  };
}
function summarizeTrace(events) {
  return events.map(e => ({
    seq: e.seq, kind: e.kind, method: e.method || null, status: e.status ?? null,
    url: e.url, at: e.at, post_hashes: e.post_hashes || [],
    response_hashes: e.response_hashes || [], code: e.code ?? null, page: e.page ?? null,
    stories: e.stories || null, request_seq: e.request_seq ?? null,
    stage: e.stage ?? null,
    view_generation: e.view_generation ?? null,
    feed_open_token: e.feed_open_token ?? null,
    active_feed: e.active_feed ?? null
  }));
}
function eventPageNumber(event) {
  try { return Number(new URL(event.url, BASE).searchParams.get('page') || 1); }
  catch (e) { return null; }
}
async function waitForRefreshConvergence(page, feedId, trace, options = {}) {
  const started = Date.now();
  const deadline = started + 12000;
  const minStories = options.minStories || 12;
  let quietSince = null, lastCount = -1, stable = null;
  while (Date.now() < deadline) {
    const state = await page.evaluate(() => ({
      opening_feed: !!NEWSBLUR.reader.flags.opening_feed,
      opening_story: !!NEWSBLUR.reader.flags.opening_story,
      inline_pending: !!NEWSBLUR.reader.inline_pending,
      stories: NEWSBLUR.assets.stories.length,
      dom_rows: document.querySelectorAll('#story_titles .NB-story-title-container').length,
      active: NEWSBLUR.reader.active_story ? NEWSBLUR.reader.active_story.get('story_hash') : null,
      active_selected: !!(NEWSBLUR.reader.active_story && NEWSBLUR.reader.active_story.get('selected')),
      selected_count: document.querySelectorAll('#story_titles .NB-story-title.NB-selected').length,
      page: NEWSBLUR.reader.counts.page || 1,
      no_more_stories: !!NEWSBLUR.assets.stories.no_more_stories,
      layout: document.querySelector('#story_titles')?.className || '',
      view: NEWSBLUR.reader.story_view,
      generation: NEWSBLUR.reader.view_generation || 0,
      feed_open_token: NEWSBLUR.reader.feed_open_token || 0
    }));
    const count = trace.events.length;
    const feedResponses = trace.events.filter(e => e.kind === 'response' && e.status === 200 &&
      (e.url.startsWith(`/reader/feed/${feedId}?`) || e.url.startsWith(`/reader/feed/${feedId}/?`)));
    const refreshResponse = trace.events.some(e => e.kind === 'response' && e.status === 200 &&
      e.url.startsWith('/reader/refresh_feeds'));
    const page1 = feedResponses.some(e => eventPageNumber(e) === 1);
    const page2 = options.requirePage2 === false || feedResponses.some(e => eventPageNumber(e) === 2);
    const ready = !state.opening_feed && !state.opening_story && !state.inline_pending &&
      state.stories >= minStories && state.dom_rows >= minStories &&
      (!options.requireRefresh || refreshResponse) && page1 && page2;
    if (ready) {
      if (quietSince === null || count !== lastCount) {
        quietSince = Date.now();
        lastCount = count;
      }
      if (Date.now() - quietSince >= 450) {
        stable = { ...state, waited_ms: Date.now() - started, quiet_ms: Date.now() - quietSince };
        break;
      }
    } else {
      quietSince = null;
      lastCount = count;
    }
    await sleep(80);
  }
  if (!stable) {
    stable = { timeout: true, waited_ms: Date.now() - started,
      state: await page.evaluate(() => ({
        opening_feed: !!NEWSBLUR.reader.flags.opening_feed,
        opening_story: !!NEWSBLUR.reader.flags.opening_story,
        inline_pending: !!NEWSBLUR.reader.inline_pending,
        stories: NEWSBLUR.assets.stories.length,
        page: NEWSBLUR.reader.counts.page || 1,
        active: NEWSBLUR.reader.active_story ? NEWSBLUR.reader.active_story.get('story_hash') : null,
        generation: NEWSBLUR.reader.view_generation || 0,
        feed_open_token: NEWSBLUR.reader.feed_open_token || 0
      })) };
  }
  await page.waitForTimeout(250);
  return stable;
}
async function collectReaderState(page, feedId, hashes) {
  return page.evaluate(({ feedId, hashes }) => {
    const rows = {};
    for (const hash of hashes) {
      const model = NEWSBLUR.assets.stories.get_by_story_hash(hash);
      const row = document.querySelector(`#story_titles .NB-story-title-container[data-nb-story-hash="${hash}"] .NB-story-title`);
      rows[hash] = {
        in_collection: !!model,
        model_read: model ? model.get('read_status') : null,
        in_dom: !!row,
        dom_read: row ? row.classList.contains('read') : null,
        dom_selected: !!row && row.classList.contains('NB-selected')
      };
    }
    const active = NEWSBLUR.reader.active_story;
    return {
      feed: NEWSBLUR.reader.active_feed,
      viewport: { w: innerWidth, h: innerHeight },
      layout: document.querySelector('#story_titles')?.className || '',
      view: NEWSBLUR.reader.story_view,
      active: active ? active.get('story_hash') : null,
      active_selected: !!(active && active.get('selected')),
      selected_count: document.querySelectorAll('#story_titles .NB-story-title.NB-selected').length,
      story_count: NEWSBLUR.assets.stories.length,
      dom_rows: document.querySelectorAll('#story_titles .NB-story-title-container').length,
      page: NEWSBLUR.reader.counts.page || 1,
      no_more_stories: !!NEWSBLUR.assets.stories.no_more_stories,
      opening_feed: !!NEWSBLUR.reader.flags.opening_feed,
      opening_story: !!NEWSBLUR.reader.flags.opening_story,
      inline_pending: !!NEWSBLUR.reader.inline_pending,
      generation: NEWSBLUR.reader.view_generation || 0,
      feed_open_token: NEWSBLUR.reader.feed_open_token || 0,
      feed_open_state: NEWSBLUR.reader.feed_open_state ? {
        token: NEWSBLUR.reader.feed_open_state.token,
        internal: NEWSBLUR.reader.feed_open_state.internal,
        restored: NEWSBLUR.reader.feed_open_state.restored,
        restore_pages: NEWSBLUR.reader.feed_open_state.restore_pages
      } : null,
      page_load_guard: !!NEWSBLUR.reader.page_load_guard,
      rows
    };
  }, { feedId, hashes });
}
async function serverFeedReadback(page, feedId) {
  const pages = [];
  for (const pageNo of [1, 2]) {
    const response = await page.request.get(`${BASE}/reader/feed/${feedId}?page=${pageNo}&order=newest&read_filter=all`,
      { timeout: 5000, maxRedirects: 0 });
    const body = await response.json();
    pages.push({ page: pageNo, status: response.status(), url: response.url().slice(BASE.length),
      rows: (body.stories || []).map(s => [s.story_hash, s.read_status]) });
  }
  return pages;
}
function phaseDetail(kind, markStart, events, converged, state, server, hashes, markReadResponses) {
  const unread = hashes.slice(7, 12);
  const markRequests = events.filter(e => e.kind === 'request' &&
    e.url.startsWith('/reader/mark_story_hashes_as_read'));
  const markResponses = events.filter(e => e.kind === 'response' &&
    e.url.startsWith('/reader/mark_story_hashes_as_read'));
  return {
    kind, mark_start: markStart, events: summarizeTrace(events), converged, state, server,
    targets: unread.map(hash => ({
      hash,
      in_collection: state.rows[hash]?.in_collection,
      in_dom: state.rows[hash]?.in_dom,
      model_read: state.rows[hash]?.model_read,
      dom_read: state.rows[hash]?.dom_read,
      mark_requests: markRequests.filter(e => (e.post_hashes || []).includes(hash)).map(e => e.seq),
      mark_responses: markResponses.filter(e => (e.response_hashes || []).includes(hash)).map(e => e.seq),
      receipts: markReadResponses.slice(markStart).filter(r =>
        r.request_hashes.includes(hash) || r.response_hashes.includes(hash)).map(r => ({
          status: r.status, code: r.response_code,
          request_hashes: r.request_hashes, response_hashes: r.response_hashes
        }))
    }))
  };
}
async function selectedUnreadSnapshot(page, feedId, hashes, target) {
  return page.evaluate(({ feedId, hashes, target }) => {
    const r = NEWSBLUR.reader;
    const model = NEWSBLUR.assets.stories.get_by_story_hash(target);
    const row = model?.story_title_view?.el?.querySelector('.NB-story-title');
    const details = [...document.querySelectorAll(`.NB-feed-story[data-nb-story-hash="${target}"]`)];
    const detail = details[0] || null;
    const content = detail?.querySelector('.NB-feed-story-content')?.innerText || '';
    const rowState = hash => {
      const m = NEWSBLUR.assets.stories.get_by_story_hash(hash);
      const rr = m?.story_title_view?.el?.querySelector('.NB-story-title');
      return { in_collection: !!m, model_read: m ? m.get('read_status') : null,
        in_dom: !!rr, dom_read: !!rr && rr.classList.contains('read'),
        dom_selected: !!rr && rr.classList.contains('NB-selected') };
    };
    const rows = {};
    for (const hash of [hashes[0], hashes[1], hashes[2], hashes[3], hashes[4], hashes[5], hashes[6], hashes[7], hashes[8], hashes[9], hashes[10], hashes[11]]) rows[hash] = rowState(hash);
    return {
      feed: r.active_feed,
      active: r.active_story ? r.active_story.get('story_hash') : null,
      active_selected: !!(r.active_story && r.active_story.get('selected')),
      selected_count: document.querySelectorAll('#story_titles .NB-story-title.NB-selected').length,
      model_read: model ? model.get('read_status') : null,
      row_dom_read: !!row && row.classList.contains('read'),
      row_dom_selected: !!row && row.classList.contains('NB-selected'),
      detail_count: details.length,
      detail_read: details.map(d => d.classList.contains('read')),
      detail_text_ok: content.includes('RC2_ASTRA_FULLTEXT_' + target),
      detail_html_present: !!detail,
      layout: document.querySelector('#story_titles')?.className || '',
      view: r.story_view,
      page: r.counts.page || 1,
      story_count: NEWSBLUR.assets.stories.length,
      dom_rows: document.querySelectorAll('#story_titles .NB-story-title-container').length,
      no_more_stories: !!NEWSBLUR.assets.stories.no_more_stories,
      opening_feed: !!r.flags.opening_feed,
      opening_story: !!r.flags.opening_story,
      opening_story_guard: !!NEWSBLUR.app.story_titles.opening_story_guard,
      inline_pending: !!r.inline_pending,
      rows
    };
  }, { feedId, hashes, target });
}
async function checkSelectedUnreadRefresh(page, feedId, hashes) {
  const target = hashes[7];
  const start = markReadResponses.length;
  const priorDelay = await page.evaluate(() => NEWSBLUR.Preferences.read_story_delay);
  const delayValue = priorDelay === undefined ? 0 : priorDelay;
  const selectTrace = startNetworkTrace(page, feedId);
  await page.evaluate(() => { NEWSBLUR.Preferences.read_story_delay = -1; });
  await tapRow(page, target);
  await page.waitForFunction(h => {
    const r = NEWSBLUR.reader;
    const detail = document.querySelector(`.NB-feed-story[data-nb-story-hash="${h}"]`);
    const content = detail?.querySelector('.NB-feed-story-content')?.innerText || '';
    return r.active_story && r.active_story.get('story_hash') === h && r.active_story.get('selected') &&
      detail && content.includes('RC2_ASTRA_FULLTEXT_' + h);
  }, target, { timeout: 12000 });
  await page.waitForFunction(() => !NEWSBLUR.reader.flags.opening_feed &&
    !NEWSBLUR.reader.flags.opening_story && !NEWSBLUR.reader.inline_pending, null, { timeout: 8000 });
  await page.waitForTimeout(200);
  const selectEvents = await selectTrace.stop();
  const selected = await selectedUnreadSnapshot(page, feedId, hashes, target);
  const selectServer = await serverFeedReadback(page, feedId);
  const selectReceipts = markReadResponses.slice(start);
  // Restore normal read delay before refresh: internal restore must still keep
  // the selected unread story unread without issuing a mark-read request.
  await page.evaluate(({ value }) => { NEWSBLUR.Preferences.read_story_delay = value; }, { value: delayValue });

  const refreshMarkStart = markReadResponses.length;
  const refreshTrace = startNetworkTrace(page, feedId);
  await page.evaluate(id => { NEWSBLUR.reader.force_feed_refresh(id); }, feedId);
  const refreshConverged = await waitForRefreshConvergence(page, feedId, refreshTrace,
    { requireRefresh: true, requirePage2: true });
  await page.waitForFunction(h => {
    const r = NEWSBLUR.reader;
    const detail = document.querySelector(`.NB-feed-story[data-nb-story-hash="${h}"]`);
    const content = detail?.querySelector('.NB-feed-story-content')?.innerText || '';
    return r.active_story && r.active_story.get('story_hash') === h && r.active_story.get('selected') &&
      detail && content.includes('RC2_ASTRA_FULLTEXT_' + h) && !r.flags.opening_feed &&
      !r.flags.opening_story && !r.inline_pending;
  }, target, { timeout: 12000 });
  await page.waitForTimeout(180);
  const refreshEvents = await refreshTrace.stop();
  const refreshed = await selectedUnreadSnapshot(page, feedId, hashes, target);
  const refreshServer = await serverFeedReadback(page, feedId);
  const refreshReceipts = markReadResponses.slice(refreshMarkStart);

  const reopenMarkStart = markReadResponses.length;
  const reopenTrace = startNetworkTrace(page, feedId);
  await page.evaluate(() => { NEWSBLUR.reader.reload_feed({ force: true }); });
  const reopenConverged = await waitForRefreshConvergence(page, feedId, reopenTrace,
    { requireRefresh: false, requirePage2: true });
  await page.waitForFunction(h => {
    const r = NEWSBLUR.reader;
    const detail = document.querySelector(`.NB-feed-story[data-nb-story-hash="${h}"]`);
    const content = detail?.querySelector('.NB-feed-story-content')?.innerText || '';
    return r.active_story && r.active_story.get('story_hash') === h && r.active_story.get('selected') &&
      detail && content.includes('RC2_ASTRA_FULLTEXT_' + h) && !r.flags.opening_feed &&
      !r.flags.opening_story && !r.inline_pending;
  }, target, { timeout: 12000 });
  await page.waitForTimeout(180);
  const reopenEvents = await reopenTrace.stop();
  const reopened = await selectedUnreadSnapshot(page, feedId, hashes, target);
  const reopenServer = await serverFeedReadback(page, feedId);
  const reopenReceipts = markReadResponses.slice(reopenMarkStart);
  await page.evaluate(({ value }) => { NEWSBLUR.Preferences.read_story_delay = value; }, { value: delayValue });

  const snapshotOk = (snap, server) => {
    const serverRows = [...(server[0]?.rows || []), ...(server[1]?.rows || [])];
    const row = snap.rows[target];
    return snap.feed === feedId && snap.active === target && snap.active_selected === true &&
      snap.selected_count === 1 && snap.model_read === 0 && snap.row_dom_read === false &&
      snap.row_dom_selected === true && snap.detail_count >= 1 && snap.detail_html_present === true &&
      snap.detail_text_ok === true && snap.detail_read.every(v => v === false) &&
      snap.layout.split(/\s+/).includes('NB-layout-split') && snap.view === 'text' &&
      snap.opening_feed === false && snap.opening_story === false && snap.opening_story_guard === false &&
      snap.inline_pending === false && snap.page >= 2 && snap.story_count >= 12 && snap.dom_rows >= 12 &&
      row && row.in_collection === true && row.in_dom === true && row.model_read === 0 &&
      row.dom_read === false && row.dom_selected === true &&
      hashes.slice(0, 7).every(h => snap.rows[h]?.model_read === 1 && snap.rows[h]?.dom_read === true) &&
      hashes.slice(8, 12).every(h => snap.rows[h]?.model_read === 0 && snap.rows[h]?.dom_read === false) &&
      server[0]?.status === 200 && server[1]?.status === 200 && serverRows.length === 12 &&
      serverRows.every(([h, v], i) => h === hashes[i] && v === (i <= 6 ? 1 : 0));
  };
  const markEventsOk = events => !events.some(e =>
    (e.kind === 'request' || e.kind === 'response') &&
    (e.url || '').startsWith('/reader/mark_story_hashes_as_read') &&
    ((e.post_hashes || []).includes(target) || (e.response_hashes || []).includes(target)));
  const receiptsOk = (sliceStart) => !markReadResponses.slice(sliceStart).some(r =>
    r.request_hashes.includes(target) || r.response_hashes.includes(target));
  const detail = {
    feedId, target, mark_start: start, prior_delay: delayValue,
    selected, select_events: summarizeTrace(selectEvents), select_server: selectServer,
    select_receipts: selectReceipts,
    select_ok: snapshotOk(selected, selectServer) && markEventsOk(selectEvents) && receiptsOk(start),
    refresh: { events: summarizeTrace(refreshEvents), converged: refreshConverged, state: refreshed,
      server: refreshServer, mark_start: refreshMarkStart, receipts: refreshReceipts },
    refresh_ok: snapshotOk(refreshed, refreshServer) && markEventsOk(refreshEvents) &&
      !refreshConverged.timeout && refreshConverged.opening_feed === false &&
      refreshConverged.opening_story === false && refreshConverged.inline_pending === false &&
      receiptsOk(refreshMarkStart),
    reopen: { events: summarizeTrace(reopenEvents), converged: reopenConverged, state: reopened,
      server: reopenServer, mark_start: reopenMarkStart, receipts: reopenReceipts },
    reopen_ok: snapshotOk(reopened, reopenServer) && markEventsOk(reopenEvents) &&
      !reopenConverged.timeout && reopenConverged.opening_feed === false &&
      reopenConverged.opening_story === false && reopenConverged.inline_pending === false &&
      receiptsOk(reopenMarkStart)
  };
  check('list: internal refresh preserves a selected unread article across model, list DOM, detail DOM and server',
    detail.select_ok && detail.refresh_ok && detail.reopen_ok, detail);
}
async function checkInternalRefreshAndExplicitOpen(page, feedId, hashes, result) {
  await page.setViewportSize({ width: 1200, height: 844 });
  await page.waitForTimeout(550);
  await page.waitForFunction(() => !NEWSBLUR.reader.flags.opening_feed &&
    !NEWSBLUR.reader.flags.opening_story && !NEWSBLUR.reader.inline_pending, null, { timeout: 8000 });
  let layout = await page.evaluate(() => document.querySelector('#story_titles')?.className || '');
  if (!layout.includes('NB-layout-split')) {
    await tapMore(page, 'data-sheet-layout', 'split');
    await page.waitForFunction(() => (document.querySelector('#story_titles')?.className || '').includes('NB-layout-split'), null, { timeout: 8000 });
    await page.waitForTimeout(450);
  }
  let view = await page.evaluate(() => NEWSBLUR.reader.story_view);
  if (view !== 'text') {
    await tapMore(page, 'data-sheet-view', 'text');
    await page.waitForFunction(() => NEWSBLUR.reader.story_view === 'text', null, { timeout: 8000 });
    await page.waitForTimeout(450);
  }
  await page.waitForFunction(({ feedId, target }) => {
    const model = NEWSBLUR.assets.stories.get_by_story_hash(target);
    return NEWSBLUR.reader.active_feed === feedId && model &&
      !!document.querySelector(`#story_titles .NB-story-title-container[data-nb-story-hash="${target}"]`);
  }, { feedId, target: hashes[7] }, { timeout: 10000 });
  // Deterministically load every page (through the empty tail page) so the
  // internal refresh/reopen must restore an exact known page count.
  for (let i = 0; i < 10; i++) {
    const st = await page.evaluate(() => ({
      noMore: !!NEWSBLUR.assets.stories.no_more_stories,
      opening: !!NEWSBLUR.reader.flags.opening_feed,
      page: NEWSBLUR.reader.counts.page || 1
    }));
    if (st.noMore && !st.opening) break;
    if (!st.opening) await page.evaluate(() => NEWSBLUR.reader.load_page_of_feed_stories({ scroll_to_loadbar: false }));
    await page.waitForTimeout(120);
  }
  await page.waitForFunction(() => NEWSBLUR.assets.stories.no_more_stories &&
    !NEWSBLUR.reader.flags.opening_feed && NEWSBLUR.reader.counts.page >= 2, null, { timeout: 12000 });
  // Keep a read story selected so the refresh/reopen path must preserve it.
  const selectedHash = hashes[2];
  await tapRow(page, selectedHash);
  await page.waitForFunction(h => {
    const active = NEWSBLUR.reader.active_story;
    return active && active.get('story_hash') === h && active.get('selected');
  }, selectedHash, { timeout: 8000 });
  await page.waitForFunction(() => !NEWSBLUR.reader.flags.opening_feed &&
    !NEWSBLUR.reader.flags.opening_story && !NEWSBLUR.reader.inline_pending, null, { timeout: 8000 });
  await page.waitForTimeout(350);

  const capturePages = () => page.evaluate(() => ({
    page: NEWSBLUR.reader.counts.page || 1,
    story_count: NEWSBLUR.assets.stories.length,
    dom_rows: document.querySelectorAll('#story_titles .NB-story-title-container').length,
    no_more_stories: !!NEWSBLUR.assets.stories.no_more_stories
  }));
  await enableGenerationTrace(page, true);
  let refreshMarkStart, refreshTrace, refreshConverged, refreshEvents, refreshState, refreshServer, refreshPhase;
  let reopenMarkStart, reopenTrace, reopenConverged, reopenEvents, reopenState, reopenServer, reopenPhase;
  let refreshPagesBefore, reopenPagesBefore;
  try {
    refreshPagesBefore = await capturePages();
    refreshMarkStart = markReadResponses.length;
    refreshTrace = startNetworkTrace(page, feedId);
    await page.evaluate(id => { NEWSBLUR.reader.force_feed_refresh(id); }, feedId);
    refreshConverged = await waitForRefreshConvergence(page, feedId, refreshTrace,
      { requireRefresh: true, requirePage2: true });
    refreshEvents = await refreshTrace.stop();
    refreshState = await collectReaderState(page, feedId, hashes);
    refreshServer = await serverFeedReadback(page, feedId);
    refreshPhase = phaseDetail('force_feed_refresh', refreshMarkStart, refreshEvents,
      refreshConverged, refreshState, refreshServer, hashes, markReadResponses);
    refreshPhase.pages_before = refreshPagesBefore;
    refreshPhase.target_page = 2;
    refreshPhase.restore_pages = await page.evaluate(() =>
      NEWSBLUR.reader.feed_open_state ? NEWSBLUR.reader.feed_open_state.restore_pages : null);

    reopenPagesBefore = await capturePages();
    reopenMarkStart = markReadResponses.length;
    reopenTrace = startNetworkTrace(page, feedId);
    await page.evaluate(() => { NEWSBLUR.reader.reload_feed({ force: true }); });
    reopenConverged = await waitForRefreshConvergence(page, feedId, reopenTrace,
      { requireRefresh: false, requirePage2: true });
    reopenEvents = await reopenTrace.stop();
    reopenState = await collectReaderState(page, feedId, hashes);
    reopenServer = await serverFeedReadback(page, feedId);
    reopenPhase = phaseDetail('reload_feed', reopenMarkStart, reopenEvents,
      reopenConverged, reopenState, reopenServer, hashes, markReadResponses);
    reopenPhase.pages_before = reopenPagesBefore;
    reopenPhase.target_page = 2;
    reopenPhase.restore_pages = await page.evaluate(() =>
      NEWSBLUR.reader.feed_open_state ? NEWSBLUR.reader.feed_open_state.restore_pages : null);
  } finally {
    await enableGenerationTrace(page, false);
  }

  const singleEventPage = (event) => {
    try {
      const parsed = new URL(event.url, BASE);
      const pages = parsed.searchParams.getAll('page');
      return pages.length === 1 && /^[1-9]\d*$/.test(pages[0]) ? Number(pages[0]) : null;
    } catch (e) { return null; }
  };
  const isFeedTraceEvent = (event) => {
    try {
      const parsed = new URL(event.url, BASE);
      return parsed.origin === BASE &&
        (parsed.pathname === `/reader/feed/${feedId}` || parsed.pathname === `/reader/feed/${feedId}/`);
    } catch (e) { return false; }
  };
  const phaseOk = (phase, requireRefresh) => {
    const events = phase.events;
    const feedEvents = events.filter(isFeedTraceEvent);
    const requests = feedEvents.filter(e => e.kind === 'request');
    const responses = feedEvents.filter(e => e.kind === 'response');
    const expectedPages = Array.from({ length: Math.max(0, Number(phase.restore_pages) || 0) }, (_, i) => i + 1);
    const requestPages = requests.map(singleEventPage);
    const responsePages = responses.map(singleEventPage);
    const pagesCountOk = expectedPages.length >= 2 && phase.target_page === 2;
    const requestListOk = pagesCountOk && requests.length === expectedPages.length &&
      requests.every((e, i) => e.method === 'GET' && requestPages[i] === expectedPages[i]);
    const responseListOk = pagesCountOk && responses.length === expectedPages.length &&
      responses.every((e, i) => e.method === 'GET' && e.status === 200 && responsePages[i] === expectedPages[i]);
    let linkOk = requestListOk && responseListOk;
    let previousSeq = -1;
    if (linkOk) {
      for (let i = 0; i < expectedPages.length; i++) {
        const req = requests[i], res = responses[i];
        if (!(previousSeq < req.seq && req.seq < res.seq &&
              res.request_seq === req.seq && res.url === req.url)) { linkOk = false; break; }
        previousSeq = res.seq;
      }
    }
    const refreshReqs = events.filter(e => e.kind === 'request' && (e.url || '').startsWith('/reader/refresh_feeds'));
    const refreshResps = events.filter(e => e.kind === 'response' && (e.url || '').startsWith('/reader/refresh_feeds'));
    const refreshOk = requireRefresh
      ? refreshReqs.length === 1 && refreshResps.length === 1 && refreshResps[0].status === 200 &&
        refreshReqs[0].seq < refreshResps[0].seq &&
        (requests.length === 0 || refreshResps[0].seq < requests[0].seq)
      : refreshReqs.length === 0 && refreshResps.length === 0;
    const conv = phase.converged, state = phase.state;
    const identityOk = conv.generation === conv.feed_open_token &&
      state.generation === conv.generation && state.feed_open_token === conv.feed_open_token &&
      state.feed_open_state && state.feed_open_state.token === conv.feed_open_token &&
      requests.length === expectedPages.length && responses.length === expectedPages.length &&
      requests.every(e => e.view_generation === conv.generation &&
        e.feed_open_token === conv.feed_open_token && e.active_feed === String(feedId)) &&
      responses.every(e => e.view_generation === conv.generation &&
        e.feed_open_token === conv.feed_open_token && e.active_feed === String(feedId));
    const statePages = phase.state;
    const beforePages = phase.pages_before || null;
    const pagesOk = !!beforePages && beforePages.page >= 2 && beforePages.no_more_stories === true &&
      beforePages.story_count >= 12 && beforePages.dom_rows >= 12 &&
      phase.restore_pages === beforePages.page &&
      statePages.page === beforePages.page &&
      statePages.story_count === beforePages.story_count &&
      statePages.dom_rows === beforePages.dom_rows &&
      statePages.no_more_stories === beforePages.no_more_stories &&
      hashes.slice(6, 12).every(h => statePages.rows[h]?.in_collection === true && statePages.rows[h]?.in_dom === true);
    const serverPage = (n) => phase.server.find(p => p.page === n);
    const serverOk = serverPage(1)?.status === 200 && serverPage(2)?.status === 200 &&
      serverPage(1).rows.length === 6 && serverPage(2).rows.length === 6 &&
      serverPage(1).rows.every(([h, v], i) => h === hashes[i] && v === (i <= 6 ? 1 : 0)) &&
      serverPage(2).rows.every(([h, v], i) => h === hashes[6 + i] && v === (i === 0 ? 1 : 0));
    return {
      converged: !phase.converged.timeout && phase.converged.opening_feed === false &&
        phase.converged.opening_story === false && phase.converged.inline_pending === false,
      selection: state.active === selectedHash && state.active_selected === true &&
        state.selected_count === 1 && state.rows[selectedHash]?.dom_selected === true &&
        state.rows[selectedHash]?.model_read === 1 && state.rows[selectedHash]?.dom_read === true,
      page2: state.story_count >= 12 && state.dom_rows >= 12 &&
        hashes.slice(7, 12).every(h => state.rows[h]?.in_collection === true && state.rows[h]?.in_dom === true),
      targets: phase.targets.every(t => t.in_collection === true && t.in_dom === true &&
        t.model_read === 0 && t.dom_read === false && t.mark_requests.length === 0 &&
        t.mark_responses.length === 0 && t.receipts.length === 0),
      order: refreshOk && requestListOk && responseListOk && linkOk,
      identity: identityOk,
      pagination: pagesCountOk && requestListOk && responseListOk && linkOk &&
        JSON.stringify(requestPages) === JSON.stringify(expectedPages) &&
        JSON.stringify(responsePages) === JSON.stringify(expectedPages),
      pages: pagesOk,
      server: serverOk,
      viewport: state.viewport.w === 1200 && state.viewport.h === 844 &&
        state.layout.split(/\s+/).includes('NB-layout-split') && state.view === 'text'
    };
  };
  const refreshOk = phaseOk(refreshPhase, true);
  const reopenOk = phaseOk(reopenPhase, false);
  const refreshDetail = {
    feedId, selected_hash: selectedHash,
    viewport: { w: 1200, h: 844 }, layout: 'NB-layout-split', view: 'text',
    unread_targets: hashes.slice(7, 12),
    refresh: refreshPhase, reopen: reopenPhase,
    refresh_ok: refreshOk, reopen_ok: reopenOk
  };
  check('list: 1200px Split background refresh and same-feed reopen preserve selection and unread page 2',
    Object.values(refreshOk).every(Boolean) && Object.values(reopenOk).every(Boolean), refreshDetail);

  await checkSelectedUnreadRefresh(page, feedId, hashes);

  // Explicit desktop open still follows the existing open_feed_action=newest
  // preference and marks the newest unread story (index 7) read.
  const explicitMarkStart = markReadResponses.length;
  const explicitTrace = startNetworkTrace(page, feedId);
  const feedRow = page.locator(`#feed_list .feed[data-id="${feedId}"]`).first();
  const feedRowVisible = await feedRow.isVisible();
  const feedRowBox = await feedRow.boundingBox().catch(() => null);
  await feedRow.click();
  await page.waitForFunction(h => {
    const active = NEWSBLUR.reader.active_story;
    return active && active.get('story_hash') === h && active.get('selected');
  }, hashes[7], { timeout: 12000 });
  const explicitReceipt = await waitForMarkRead(hashes[7]);
  const explicitConverged = await waitForRefreshConvergence(page, feedId, explicitTrace,
    { requireRefresh: false, requirePage2: true });
  const explicitEvents = await explicitTrace.stop();
  const explicitState = await collectReaderState(page, feedId, hashes);
  const explicitServer = await serverFeedReadback(page, feedId);
  const explicitTargets = hashes.slice(8, 12).map(hash => ({
    hash,
    in_collection: explicitState.rows[hash]?.in_collection,
    in_dom: explicitState.rows[hash]?.in_dom,
    model_read: explicitState.rows[hash]?.model_read,
    dom_read: explicitState.rows[hash]?.dom_read,
    mark_requests: explicitEvents.filter(e => e.kind === 'request' &&
      (e.url || '').startsWith('/reader/mark_story_hashes_as_read') &&
      (e.post_hashes || []).includes(hash)).map(e => e.seq),
    mark_responses: explicitEvents.filter(e => e.kind === 'response' &&
      (e.url || '').startsWith('/reader/mark_story_hashes_as_read') &&
      (e.response_hashes || []).includes(hash)).map(e => e.seq),
    receipts: markReadResponses.slice(explicitMarkStart).filter(r =>
      r.request_hashes.includes(hash) || r.response_hashes.includes(hash)).map(r => ({
        status: r.status, code: r.response_code,
        request_hashes: r.request_hashes, response_hashes: r.response_hashes
      }))
  }));
  const explicitServerRows = [...explicitServer[0].rows, ...explicitServer[1].rows];
  const explicitOrder = explicitEvents.filter(e => (e.url || '').startsWith(`/reader/feed/${feedId}?`) ||
    (e.url || '').startsWith('/reader/mark_story_hashes_as_read'));
  const explicitPage1 = explicitOrder.find(e => e.kind === 'response' && e.status === 200 && eventPageNumber(e) === 1);
  const explicitPage2 = explicitOrder.find(e => e.kind === 'response' && e.status === 200 && eventPageNumber(e) === 2);
  const explicitMarkReq = explicitOrder.find(e => e.kind === 'request' &&
    (e.url || '').startsWith('/reader/mark_story_hashes_as_read') && (e.post_hashes || []).includes(hashes[7]));
  const explicitMarkRes = explicitOrder.find(e => e.kind === 'response' && e.status === 200 &&
    (e.url || '').startsWith('/reader/mark_story_hashes_as_read') && (e.response_hashes || []).includes(hashes[7]));
  const explicitDetail = {
    feedId, target: hashes[7], mark_start: explicitMarkStart,
    preference: await page.evaluate(() => NEWSBLUR.assets.preference('open_feed_action')),
    feed_row: { visible: feedRowVisible, box: feedRowBox },
    events: summarizeTrace(explicitEvents), converged: explicitConverged,
    state: explicitState, server: explicitServer, receipt: explicitReceipt,
    remaining_unread: explicitTargets
  };
  const explicitOk =
    explicitDetail.preference === 'newest' && feedRowVisible === true && !!feedRowBox &&
    !explicitConverged.timeout && explicitConverged.opening_feed === false &&
    explicitState.viewport.w === 1200 && explicitState.viewport.h === 844 &&
    explicitState.layout.split(/\s+/).includes('NB-layout-split') && explicitState.view === 'text' &&
    explicitState.active === hashes[7] && explicitState.active_selected === true &&
    explicitState.selected_count === 1 && explicitState.rows[hashes[7]]?.dom_selected === true &&
    explicitState.rows[hashes[7]]?.model_read === 1 && explicitState.rows[hashes[7]]?.dom_read === true &&
    explicitState.story_count >= 12 && explicitState.dom_rows >= 12 &&
    explicitReceipt && explicitReceipt.label === 'list' && explicitReceipt.status === 200 &&
    explicitReceipt.response_code === 1 && explicitReceipt.request_hashes.includes(hashes[7]) &&
    explicitReceipt.response_hashes.includes(hashes[7]) &&
    markReadResponses.indexOf(explicitReceipt) >= explicitMarkStart &&
    explicitPage1 && explicitPage2 && explicitPage1.seq < explicitPage2.seq &&
    explicitMarkReq && explicitMarkRes && explicitMarkReq.seq < explicitMarkRes.seq &&
    explicitPage2.seq < explicitMarkReq.seq &&
    explicitServer[0].status === 200 && explicitServer[1].status === 200 &&
    explicitServerRows.length === 12 &&
    explicitServerRows.every(([h, v], i) => h === hashes[i] && v === (i <= 7 ? 1 : 0)) &&
    explicitTargets.every(t => t.in_collection === true && t.in_dom === true &&
      t.model_read === 0 && t.dom_read === false && t.mark_requests.length === 0 &&
      t.mark_responses.length === 0 && t.receipts.length === 0);
  check('list: explicit desktop feed open still selects newest unread and persists it',
    explicitOk, explicitDetail);
}
async function checkFailedFeedOpenRecovery(page, feedId, hashes) {
  const name = 'list: failed feed open clears opening state and later feed open still works';
  const unread = hashes.slice(7, 12);
  const readStory = hashes[2];
  await page.waitForFunction(() => !NEWSBLUR.reader.flags.opening_feed &&
    !NEWSBLUR.reader.flags.opening_story && !NEWSBLUR.reader.inline_pending, null, { timeout: 8000 });
  await page.waitForTimeout(150);
  const before = await page.evaluate(() => ({
    active_feed: NEWSBLUR.reader.active_feed,
    active: NEWSBLUR.reader.active_story ? NEWSBLUR.reader.active_story.get('story_hash') : null,
    token: NEWSBLUR.reader.feed_open_token,
    generation: NEWSBLUR.reader.view_generation,
    page: NEWSBLUR.reader.counts.page || 1,
    story_count: NEWSBLUR.assets.stories.length
  }));
  const runtime = await runtimeDebugMode(page);
  const markStart = markReadResponses.length;
  const trace = startNetworkTrace(page, feedId);
  const synthetic = beginSyntheticHttp(page, {
    id: 'list:failed_feed_open_page1', scenario: 'list',
    purpose: 'failed_feed_open_recovery', path: `/reader/feed/${feedId}`,
    page: 1, status: 500, count: 2, failure_stage: 'failed_open_failure'
  }, trace);
  let failed = 0;
  const pattern = `**/reader/feed/${feedId}*`;
  const handler = async route => {
    const u = new URL(route.request().url());
    if (route.request().method() === 'GET' && u.origin === BASE &&
        u.pathname.replace(/\/$/, '') === `/reader/feed/${feedId}` &&
        (u.searchParams.get('page') || '1') === '1') {
      const record = syntheticReserveRequest(synthetic, route.request(), u, 1);
      const state = await syntheticRequestState(page);
      record.group_active = synthetic.active === true;
      record.opening_feed = state.opening_feed;
      record.page_load_guard = state.page_load_guard;
      record.counts_page = state.counts_page;
      record.scrollTop = state.scrollTop;
      const first = synthetic.requests.find(r => r.request_index === 1);
      const firstObserved = !!(first && Number.isInteger(first.trace_request_seq) &&
        synthetic.trace && synthetic.trace.observedResponseForRequestSeq &&
        synthetic.trace.observedResponseForRequestSeq(first.trace_request_seq, synthetic.expected_status));
      const decision = syntheticRouteDecision(synthetic, record.request_index, false, null, firstObserved);
      if (decision === 'aborted_extra') {
        Object.assign(record, { route_action: 'aborted_extra', matched: false, expected_exhausted: true });
        synthetic.aborted_extra += 1;
        synthetic.expected_exhausted += 1;
        failures.push({ label: page.__label || currentLabel, kind: 'http', status: null,
          url: u.pathname, expected_id: synthetic.id, expected_exhausted: true,
          aborted_extra: true, matched: false, request_index: record.request_index,
          trace_request_seq: record.trace_request_seq, trace_response_seq: null,
          route_action: 'aborted_extra',
          group_active: synthetic.active === true, opening_feed: record.opening_feed,
          page_load_guard: record.page_load_guard, counts_page: record.counts_page,
          scrollTop: record.scrollTop });
        await route.abort().catch(() => {});
        return;
      }
      Object.assign(record, { route_action: decision, matched: true, expected_exhausted: false });
      failed += 1;
      synthetic.route_fulfilled += 1;
      await route.fulfill({ status: 500, contentType: 'application/json',
        body: JSON.stringify({ code: -1, message: 'synthetic open failure' }) });
    } else {
      await route.continue();
    }
  };
  await page.route(pattern, handler);
  let converged = null, failureState = null, failureEvents = [], expectedHttp = null;
  try {
    trace.setStage('failed_open_failure');
    await page.evaluate(() => { NEWSBLUR.reader.reload_feed({ force: true }); });
    const deadline = Date.now() + 8000;
    while (Date.now() < deadline) {
      const st = await page.evaluate(() => ({
        opening_feed: !!NEWSBLUR.reader.flags.opening_feed,
        opening_story: !!NEWSBLUR.reader.flags.opening_story,
        inline_pending: !!NEWSBLUR.reader.inline_pending,
        feed_open_state: NEWSBLUR.reader.feed_open_state,
        token: NEWSBLUR.reader.feed_open_token,
        generation: NEWSBLUR.reader.view_generation,
        active_feed: NEWSBLUR.reader.active_feed,
        active: NEWSBLUR.reader.active_story ? NEWSBLUR.reader.active_story.get('story_hash') : null,
        story_count: NEWSBLUR.assets.stories.length,
        page: NEWSBLUR.reader.counts.page || 1
      }));
      if (failed > 0 && !st.opening_feed) { converged = { ...st, failed, waited_ms: Date.now() - (deadline - 8000) }; break; }
      await sleep(60);
    }
    if (!converged) {
      converged = { timeout: true, failed,
        state: await page.evaluate(() => ({
          opening_feed: !!NEWSBLUR.reader.flags.opening_feed,
          opening_story: !!NEWSBLUR.reader.flags.opening_story,
          inline_pending: !!NEWSBLUR.reader.inline_pending,
          feed_open_state: NEWSBLUR.reader.feed_open_state,
          token: NEWSBLUR.reader.feed_open_token,
          generation: NEWSBLUR.reader.view_generation
        })) };
    }
    await page.waitForTimeout(220);
    failureState = await page.evaluate(() => ({
      opening_feed: !!NEWSBLUR.reader.flags.opening_feed,
      opening_story: !!NEWSBLUR.reader.flags.opening_story,
      opening_story_guard: !!NEWSBLUR.app.story_titles.opening_story_guard,
      inline_pending: !!NEWSBLUR.reader.inline_pending,
      feed_open_state: NEWSBLUR.reader.feed_open_state,
      token: NEWSBLUR.reader.feed_open_token,
      generation: NEWSBLUR.reader.view_generation,
      active_feed: NEWSBLUR.reader.active_feed,
      active: NEWSBLUR.reader.active_story ? NEWSBLUR.reader.active_story.get('story_hash') : null,
      story_count: NEWSBLUR.assets.stories.length,
      page: NEWSBLUR.reader.counts.page || 1
    }));
    await waitForSyntheticHttp(synthetic);
    endSyntheticHttp(page, synthetic);
    expectedHttp = snapshotSyntheticHttp(synthetic);
    failureEvents = (await trace.checkpoint()).filter(e => e.stage === 'failed_open_failure');
  } finally {
    endSyntheticHttp(page, synthetic);
    await page.unroute(pattern, handler).catch(() => {});
  }
  const expectedHttpOk = expectedHttp &&
    expectedHttp.id === 'list:failed_feed_open_page1' && expectedHttp.scenario === 'list' &&
    expectedHttp.purpose === 'failed_feed_open_recovery' && expectedHttp.method === 'GET' &&
    expectedHttp.path === `/reader/feed/${feedId}` && expectedHttp.page === 1 &&
    expectedHttp.expected_status === 500 && expectedHttp.expected_count === 2 &&
    JSON.stringify(expectedHttp.expected_statuses) === JSON.stringify([500, 500]) &&
    expectedHttp.matched_count === 2 && expectedHttp.route_fulfilled === 2 &&
    expectedHttp.matched.length === 2 && expectedHttp.closed === true &&
    expectedHttp.aborted_extra === 0 && expectedHttp.expected_exhausted === 0 &&
    expectedHttp.requests.length === 2 &&
    expectedHttp.requests.every((q, i) => q.request_index === i + 1 &&
      Number.isInteger(q.trace_request_seq) &&
      q.route_action === 'fulfilled_500' && q.matched === true && q.expected_exhausted === false &&
      q.group_active === true && q.opening_feed === true && q.page_load_guard === false &&
      q.counts_page === 1 && q.scrollTop != null && q.page === 1 &&
      q.method === 'GET' && q.url.startsWith(`/reader/feed/${feedId}?`)) &&
    JSON.stringify(expectedHttp.actual_statuses) === JSON.stringify([500, 500]) &&
    expectedHttp.matched.every((m, i) => m.scenario === 'list' && m.purpose === 'failed_feed_open_recovery' &&
      m.status === 500 && m.method === 'GET' && m.page === 1 &&
      m.request_index === i + 1 && m.trace_request_seq === expectedHttp.requests[i].trace_request_seq &&
      Number.isInteger(m.trace_response_seq) && m.route_action === 'fulfilled_500' &&
      m.matched === true && m.expected_exhausted === false && m.group_active === true &&
      m.opening_feed === true && m.page_load_guard === false && m.counts_page === 1 &&
      m.scrollTop != null && m.url.startsWith(`/reader/feed/${feedId}?`)) &&
    syntheticTraceOk(expectedHttp, failureEvents, feedId, 1,
      'failed_open_failure', null, [], []) &&
    failed === expectedHttp.route_fulfilled;
  const failureReceipts = markReadResponses.slice(markStart).filter(r =>
    unread.some(h => r.request_hashes.includes(h) || r.response_hashes.includes(h)));
  const failureNoMark = !failureEvents.some(e =>
    (e.kind === 'request' || e.kind === 'response') &&
    (e.url || '').startsWith('/reader/mark_story_hashes_as_read') &&
    [...(e.post_hashes || []), ...(e.response_hashes || [])].some(h => unread.includes(h)));

  const recoveryMarkStart = markReadResponses.length;
  trace.setStage('failed_open_recovery');
  await page.evaluate(() => { NEWSBLUR.reader.reload_feed({ force: true }); });
  const recoveryConverged = await waitForRefreshConvergence(page, feedId, trace,
    { requireRefresh: false, requirePage2: false, minStories: 6 });
  await page.waitForFunction(() => !NEWSBLUR.reader.flags.opening_feed &&
    !NEWSBLUR.reader.flags.opening_story && !NEWSBLUR.reader.inline_pending &&
    NEWSBLUR.assets.stories.length >= 6, null, { timeout: 10000 });
  await page.waitForTimeout(200);
  const recoveryEvents = (await trace.stop()).filter(e => e.stage === 'failed_open_recovery');
  await tapRow(page, readStory);
  await page.waitForFunction(h => {
    const r = NEWSBLUR.reader;
    const detail = document.querySelector(`.NB-feed-story[data-nb-story-hash="${h}"]`);
    return r.active_story && r.active_story.get('story_hash') === h && r.active_story.get('selected') &&
      !!detail && !r.flags.opening_feed && !r.flags.opening_story && !r.inline_pending;
  }, readStory, { timeout: 10000 });
  await page.waitForTimeout(200);
  const recovery = await page.evaluate(({ readStory }) => {
    const r = NEWSBLUR.reader;
    const model = NEWSBLUR.assets.stories.get_by_story_hash(readStory);
    const row = model?.story_title_view?.el?.querySelector('.NB-story-title');
    const detail = document.querySelector(`.NB-feed-story[data-nb-story-hash="${readStory}"]`);
    return {
      active_feed: r.active_feed,
      layout: document.querySelector('#story_titles')?.className || '',
      view: r.story_view,
      opening_feed: !!r.flags.opening_feed,
      opening_story: !!r.flags.opening_story,
      opening_story_guard: !!NEWSBLUR.app.story_titles.opening_story_guard,
      inline_pending: !!r.inline_pending,
      active: r.active_story ? r.active_story.get('story_hash') : null,
      active_selected: !!(r.active_story && r.active_story.get('selected')),
      selected_count: document.querySelectorAll('#story_titles .NB-story-title.NB-selected').length,
      model_read: model ? model.get('read_status') : null,
      row_dom_read: !!row && row.classList.contains('read'),
      row_dom_selected: !!row && row.classList.contains('NB-selected'),
      detail_present: !!detail,
      detail_read: !!detail && detail.classList.contains('read'),
      story_count: NEWSBLUR.assets.stories.length,
      dom_rows: document.querySelectorAll('#story_titles .NB-story-title-container').length,
      page: r.counts.page || 1,
      feed_open_state: r.feed_open_state ? { token: r.feed_open_state.token,
        internal: r.feed_open_state.internal, restored: r.feed_open_state.restored } : null
    };
  }, { readStory });
  const recoveryServer = await serverFeedReadback(page, feedId);
  const recoveryReceipts = markReadResponses.slice(recoveryMarkStart).filter(r =>
    unread.some(h => r.request_hashes.includes(h) || r.response_hashes.includes(h)));
  const recoveryNoMark = !recoveryEvents.some(e =>
    (e.kind === 'request' || e.kind === 'response') &&
    (e.url || '').startsWith('/reader/mark_story_hashes_as_read') &&
    [...(e.post_hashes || []), ...(e.response_hashes || [])].some(h => unread.includes(h)));
  const serverRows = [...recoveryServer[0].rows, ...recoveryServer[1].rows];
  const detail = {
    feedId, before, mark_start: markStart, failed, expected_http_ok: expectedHttpOk, runtime,
    failure: { converged, state: failureState, events: summarizeTrace(failureEvents),
      receipts: failureReceipts, expected_http: expectedHttp },
    recovery: { converged: recoveryConverged, events: summarizeTrace(recoveryEvents),
      state: recovery, server: recoveryServer, mark_start: recoveryMarkStart,
      receipts: recoveryReceipts }
  };
  const ok = runtime && runtime.debug_global === false && runtime.retry_mode === 'standard_retry' &&
    failed >= 1 && expectedHttpOk && converged && converged.timeout !== true &&
    converged.opening_feed === false && converged.opening_story === false &&
    converged.inline_pending === false && converged.feed_open_state === null &&
    converged.token !== before.token && converged.generation > before.generation &&
    failureState && failureState.opening_feed === false &&
    failureState.opening_story === false && failureState.opening_story_guard === false &&
    failureState.inline_pending === false && failureState.feed_open_state === null &&
    failureState.token === converged.token && failureState.generation === converged.generation &&
    failureState.token !== before.token && failureReceipts.length === 0 && failureNoMark &&
    recoveryConverged && recoveryConverged.timeout !== true &&
    recoveryConverged.opening_feed === false && recoveryConverged.opening_story === false &&
    recoveryConverged.inline_pending === false && recoveryConverged.stories >= 6 &&
    recovery.active_feed === feedId && recovery.layout.split(/\s+/).includes('NB-layout-split') &&
    recovery.view === 'text' && recovery.opening_feed === false && recovery.opening_story === false &&
    recovery.opening_story_guard === false && recovery.inline_pending === false &&
    recovery.active === readStory && recovery.active_selected === true &&
    recovery.selected_count === 1 && recovery.model_read === 1 && recovery.row_dom_read === true &&
    recovery.row_dom_selected === true && recovery.detail_present === true && recovery.detail_read === true &&
    recovery.story_count >= 6 && recovery.dom_rows >= 6 &&
    recovery.feed_open_state && typeof recovery.feed_open_state.token === 'number' &&
    recoveryReceipts.length === 0 && recoveryNoMark &&
    syntheticRecoveryStageOk(recoveryEvents, feedId, 'failed_open_recovery',
      [{ page: 1, stories: 6 }], failureEvents) &&
    recoveryServer[0].status === 200 && recoveryServer[1].status === 200 &&
    serverRows.length === 12 &&
    serverRows.every(([h, v], i) => h === hashes[i] && v === (i <= 7 ? 1 : 0));
  check(name, ok, detail);
}

async function checkRapidVirtualSwitchStaleResponse(page, feedId, hashes) {
  const name = 'list: rapid virtual view switch discards stale responses without collection or read-state side effects';
  const unread = hashes.slice(8, 12);
  const priorAction = await page.evaluate(() => NEWSBLUR.Preferences.open_feed_action);
  const actionValue = priorAction === undefined ? 'newest' : priorAction;
  await page.evaluate(() => { NEWSBLUR.Preferences.open_feed_action = 0; });
  // Establish the explicit precondition through the real feed-list entry and
  // a real row tap instead of inheriting the previous check's selection.
  const preconditionStory = hashes[2];
  const feedRow = page.locator(`#feed_list .feed[data-id="${feedId}"]`).first();
  await feedRow.click();
  await page.waitForFunction(id => NEWSBLUR.reader.active_feed === id &&
    !NEWSBLUR.reader.flags.opening_feed && !NEWSBLUR.reader.flags.opening_story &&
    !NEWSBLUR.reader.inline_pending && NEWSBLUR.assets.stories.length >= 6, feedId, { timeout: 12000 });
  await page.waitForTimeout(200);
  await tapRow(page, preconditionStory);
  await waitForTextPaneDetail(page, preconditionStory);
  const initial = await page.evaluate(({ feedId, preconditionStory }) => {
    const r = NEWSBLUR.reader;
    const sc = document.querySelector('#story_titles');
    const sel = document.querySelector('#story_titles .NB-story-title.NB-selected');
    const pane = document.querySelector('#story_pane .NB-text-view');
    const paneDetail = pane ? pane.querySelector(`.NB-feed-story[data-nb-story-hash="${preconditionStory}"]`) : null;
    const content = paneDetail?.querySelector('.NB-feed-story-content')?.innerText || '';
    return {
      active_feed: r.active_feed,
      layout: sc ? sc.className : '', view: r.story_view,
      viewport: { w: innerWidth, h: innerHeight },
      open_feed_action: NEWSBLUR.Preferences.open_feed_action,
      preference: NEWSBLUR.assets.preference('open_feed_action'),
      active: r.active_story ? r.active_story.get('story_hash') : null,
      active_selected: !!(r.active_story && r.active_story.get('selected')),
      selected_count: document.querySelectorAll('#story_titles .NB-story-title.NB-selected').length,
      selected_row_hash: sel?.closest('.NB-story-title-container')?.getAttribute('data-nb-story-hash') || null,
      right_pane_detail_present: !!paneDetail,
      right_pane_content_ok: content.includes('RC2_ASTRA_FULLTEXT_' + preconditionStory),
      inline_detail_present: !!document.querySelector('#story_titles .NB-story-detail .NB-feed-story'),
      workbench_intent: NEWSBLUR.reader_workbench && NEWSBLUR.reader_workbench.get_intent ? NEWSBLUR.reader_workbench.get_intent() : null,
      feed_id: feedId
    };
  }, { feedId, preconditionStory });
  const markStart = markReadResponses.length;
  const trace = startNetworkTrace(page, feedId);
  let heldRoute = null, heldResponse = null, heldBodyText = null;
  let releaseHold = null, heldSeenResolve = null, heldFulfilledResolve = null;
  const holdPromise = new Promise(resolve => { releaseHold = resolve; });
  const heldSeen = new Promise(resolve => { heldSeenResolve = resolve; });
  const heldFulfilled = new Promise(resolve => { heldFulfilledResolve = resolve; });
  const pattern = '**/reader/river_stories*';
  const handler = async route => {
    if (heldRoute) { await route.continue(); return; }
    heldRoute = route;
    try {
      heldResponse = await route.fetch();
      heldBodyText = await heldResponse.text();
      heldSeenResolve();
      await holdPromise;
      const headers = Object.fromEntries(Object.entries(heldResponse.headers())
        .filter(([k]) => !['content-encoding', 'content-length', 'transfer-encoding'].includes(k.toLowerCase())));
      await route.fulfill({ status: heldResponse.status(), headers, body: heldBodyText });
    } catch (e) {
      try { await route.abort(); } catch (ignored) {}
    } finally {
      heldFulfilledResolve();
    }
  };
  await page.route(pattern, handler);
  let heldInfo = null, gapState = null, finalState = null, finalEvents = [];
  let virtualReload = null;
  try {
    await page.evaluate(() => {
      NEWSBLUR.reader.open_river_stories(null, NEWSBLUR.assets.folders, { silent: true });
    });
    await Promise.race([heldSeen, sleep(8000)]);
    if (!heldResponse) throw new Error('river request was not held');
    const heldBody = JSON.parse(heldBodyText);
    const heldStories = (heldBody.stories || []).map(s => s.story_hash);
    heldInfo = {
      status: heldResponse.status(),
      url: heldResponse.url().slice(BASE.length),
      story_hashes: heldStories,
      foreign_hashes: heldStories.filter(h => !h.startsWith(`${feedId}:`))
    };
    await page.evaluate(id => {
      NEWSBLUR.reader.open_feed(id, { force: true, delay: 500, silent: true });
    }, feedId);
    releaseHold();
    await Promise.race([heldFulfilled, sleep(5000)]);
    await page.waitForTimeout(100);
    gapState = await page.evaluate(({ feedId, heldStories }) => {
      const r = NEWSBLUR.reader;
      const stories = NEWSBLUR.assets.stories;
      const collectionHashes = stories.map(s => s.get('story_hash'));
      return {
        active_feed: r.active_feed,
        model_feed_id: NEWSBLUR.assets.feed_id,
        opening_feed: !!r.flags.opening_feed,
        active: r.active_story ? r.active_story.get('story_hash') : null,
        selected_count: document.querySelectorAll('#story_titles .NB-story-title.NB-selected').length,
        story_count: stories.length,
        dom_rows: document.querySelectorAll('#story_titles .NB-story-title-container').length,
        page: r.counts.page || 1,
        collection_hashes: collectionHashes,
        held_present: heldStories.filter(h => collectionHashes.includes(h)),
        generation: r.view_generation,
        token: r.feed_open_token,
        workbench_intent: NEWSBLUR.reader_workbench && NEWSBLUR.reader_workbench.get_intent ? NEWSBLUR.reader_workbench.get_intent() : null
      };
    }, { feedId, heldStories });
    const converged = await waitForRefreshConvergence(page, feedId, trace,
      { requireRefresh: false, requirePage2: false, minStories: 6 });
    await page.waitForFunction(() => !NEWSBLUR.reader.flags.opening_feed &&
      !NEWSBLUR.reader.flags.opening_story && !NEWSBLUR.reader.inline_pending, null, { timeout: 10000 });
    for (let i = 0; i < 10; i++) {
      const st = await page.evaluate(() => ({
        noMore: !!NEWSBLUR.assets.stories.no_more_stories,
        opening: !!NEWSBLUR.reader.flags.opening_feed,
        page: NEWSBLUR.reader.counts.page || 1
      }));
      if (st.noMore && !st.opening) break;
      if (!st.opening) await page.evaluate(() => NEWSBLUR.reader.load_page_of_feed_stories({ scroll_to_loadbar: false }));
      await page.waitForTimeout(120);
    }
    await page.waitForFunction(() => NEWSBLUR.assets.stories.no_more_stories &&
      !NEWSBLUR.reader.flags.opening_feed && NEWSBLUR.reader.counts.page >= 2, null, { timeout: 12000 });
    await page.waitForTimeout(200);
    finalEvents = await trace.stop();
    finalState = await page.evaluate(({ feedId, heldForeign, hashes }) => {
      const r = NEWSBLUR.reader;
      const stories = NEWSBLUR.assets.stories;
      const hashesInCollection = stories.map(s => s.get('story_hash'));
      const rows = {};
      for (const hash of hashes) {
        const m = stories.get_by_story_hash(hash);
        const rr = m?.story_title_view?.el?.querySelector('.NB-story-title');
        rows[hash] = { in_collection: !!m, model_read: m ? m.get('read_status') : null,
          in_dom: !!rr, dom_read: !!rr && rr.classList.contains('read') };
      }
      return {
        active_feed: r.active_feed,
        model_feed_id: NEWSBLUR.assets.feed_id,
        layout: document.querySelector('#story_titles')?.className || '',
        view: r.story_view,
        opening_feed: !!r.flags.opening_feed,
        opening_story: !!r.flags.opening_story,
        opening_story_guard: !!NEWSBLUR.app.story_titles.opening_story_guard,
        inline_pending: !!r.inline_pending,
        active: r.active_story ? r.active_story.get('story_hash') : null,
        selected_count: document.querySelectorAll('#story_titles .NB-story-title.NB-selected').length,
        story_count: stories.length,
        dom_rows: document.querySelectorAll('#story_titles .NB-story-title-container').length,
        page: r.counts.page || 1,
        collection_hashes: hashesInCollection,
        foreign_present: hashesInCollection.filter(h => !h.startsWith(`${feedId}:`)),
        held_foreign_present: hashesInCollection.filter(h => heldForeign.includes(h)),
        workbench_intent: NEWSBLUR.reader_workbench && NEWSBLUR.reader_workbench.get_intent ? NEWSBLUR.reader_workbench.get_intent() : null,
        rows
      };
    }, { feedId, heldForeign: heldInfo.foreign_hashes, hashes });
    await page.evaluate(({ value }) => { NEWSBLUR.Preferences.open_feed_action = value; }, { value: actionValue });
    // Targeted virtual-view internal-reload regression: an internal read-view
    // reload must keep the explicit workbench target, not treat it as an
    // explicit cross-view switch. The selected story is already read, so no
    // read-state or mark-read side effect is possible.
    await page.evaluate(() => { NEWSBLUR.Preferences.open_feed_action = 0; });
    await page.evaluate(() => { NEWSBLUR.reader.open_read_stories({ silent: true }); });
    await page.waitForFunction(() => NEWSBLUR.reader.active_feed === 'read' &&
      !NEWSBLUR.reader.flags.opening_feed && !NEWSBLUR.reader.flags.opening_story &&
      NEWSBLUR.assets.stories.length > 0, null, { timeout: 12000 });
    let readLayout = await page.evaluate(() => document.querySelector('#story_titles')?.className || '');
    if (!readLayout.split(/\s+/).includes('NB-layout-split')) {
      await tapMore(page, 'data-sheet-layout', 'split');
      await page.waitForFunction(() => (document.querySelector('#story_titles')?.className || '').includes('NB-layout-split'), null, { timeout: 8000 });
      await page.waitForTimeout(450);
    }
    await page.waitForFunction(h => !!NEWSBLUR.assets.stories.get_by_story_hash(h) &&
      !!document.querySelector(`#story_titles .NB-story-title-container[data-nb-story-hash="${h}"]`),
    preconditionStory, { timeout: 10000 });
    await tapRow(page, preconditionStory);
    await page.waitForFunction(h => {
      const r = NEWSBLUR.reader;
      return r.active_story && r.active_story.get('story_hash') === h && r.active_story.get('selected') &&
        !r.flags.opening_feed && !r.flags.opening_story && !r.inline_pending;
    }, preconditionStory, { timeout: 10000 });
    await page.waitForTimeout(180);
    const virtualBefore = await page.evaluate(({ h }) => {
      const r = NEWSBLUR.reader;
      return {
        feed: r.active_feed,
        active: r.active_story ? r.active_story.get('story_hash') : null,
        active_selected: !!(r.active_story && r.active_story.get('selected')),
        selected_count: document.querySelectorAll('#story_titles .NB-story-title.NB-selected').length,
        layout: document.querySelector('#story_titles')?.className || '',
        workbench_intent: NEWSBLUR.reader_workbench && NEWSBLUR.reader_workbench.get_intent ? NEWSBLUR.reader_workbench.get_intent() : null,
        target: h
      };
    }, { h: preconditionStory });
    await page.evaluate(() => { NEWSBLUR.reader.reload_feed({ force: true }); });
    await page.waitForFunction(h => {
      const r = NEWSBLUR.reader;
      return r.active_feed === 'read' && !r.flags.opening_feed && !r.flags.opening_story &&
        r.active_story && r.active_story.get('story_hash') === h && r.active_story.get('selected') &&
        !r.inline_pending;
    }, preconditionStory, { timeout: 12000 });
    await page.waitForTimeout(180);
    const virtualAfter = await page.evaluate(({ h }) => {
      const r = NEWSBLUR.reader;
      const model = NEWSBLUR.assets.stories.get_by_story_hash(h);
      return {
        feed: r.active_feed,
        active: r.active_story ? r.active_story.get('story_hash') : null,
        active_selected: !!(r.active_story && r.active_story.get('selected')),
        selected_count: document.querySelectorAll('#story_titles .NB-story-title.NB-selected').length,
        in_collection: !!model,
        model_read: model ? model.get('read_status') : null,
        layout: document.querySelector('#story_titles')?.className || '',
        workbench_intent: NEWSBLUR.reader_workbench && NEWSBLUR.reader_workbench.get_intent ? NEWSBLUR.reader_workbench.get_intent() : null,
        target: h
      };
    }, { h: preconditionStory });
    await page.evaluate(() => { NEWSBLUR.Preferences.open_feed_action = 0; });
    await feedRow.click();
    await page.waitForFunction(id => NEWSBLUR.reader.active_feed === id &&
      !NEWSBLUR.reader.flags.opening_feed && !NEWSBLUR.reader.flags.opening_story &&
      !NEWSBLUR.reader.inline_pending && NEWSBLUR.assets.stories.length >= 6, feedId, { timeout: 12000 });
    await page.waitForTimeout(180);
    await page.evaluate(({ value }) => { NEWSBLUR.Preferences.open_feed_action = value; }, { value: actionValue });
    virtualReload = {
      target: preconditionStory, before: virtualBefore, after: virtualAfter,
      ok: virtualBefore.feed === 'read' && virtualBefore.active === preconditionStory &&
        virtualBefore.active_selected === true && virtualBefore.selected_count === 1 &&
        virtualBefore.layout.split(/\s+/).includes('NB-layout-split') &&
        virtualBefore.workbench_intent && virtualBefore.workbench_intent.story_hash === preconditionStory &&
        virtualAfter.feed === 'read' && virtualAfter.active === preconditionStory &&
        virtualAfter.active_selected === true && virtualAfter.selected_count === 1 &&
        virtualAfter.in_collection === true && virtualAfter.model_read === 1 &&
        virtualAfter.layout.split(/\s+/).includes('NB-layout-split') &&
        virtualAfter.workbench_intent && virtualAfter.workbench_intent.story_hash === preconditionStory
    };
  } finally {
    releaseHold();
    await page.unroute(pattern, handler).catch(() => {});
    await page.evaluate(({ value }) => { NEWSBLUR.Preferences.open_feed_action = value; }, { value: actionValue }).catch(() => {});
  }
  const server = await serverFeedReadback(page, feedId);
  const receipts = markReadResponses.slice(markStart).filter(r =>
    unread.some(h => r.request_hashes.includes(h) || r.response_hashes.includes(h)));
  const noMark = !finalEvents.some(e =>
    (e.kind === 'request' || e.kind === 'response') &&
    (e.url || '').startsWith('/reader/mark_story_hashes_as_read') &&
    [...(e.post_hashes || []), ...(e.response_hashes || [])].some(h => unread.includes(h)));
  const serverRows = [...server[0].rows, ...server[1].rows];
  const detail = {
    feedId, precondition_story: preconditionStory, initial, mark_start: markStart, held: heldInfo, gap: gapState,
    final: finalState, virtual_reload: virtualReload, events: summarizeTrace(finalEvents), receipts, server
  };
  const ok = initial && initial.feed_id === feedId && initial.active_feed === feedId &&
    initial.layout.split(/\s+/).includes('NB-layout-split') && initial.view === 'text' &&
    initial.open_feed_action === 0 && initial.preference === 0 &&
    initial.active === preconditionStory && initial.active_selected === true &&
    initial.selected_count === 1 && initial.selected_row_hash === preconditionStory &&
    initial.right_pane_detail_present === true && initial.right_pane_content_ok === true &&
    initial.inline_detail_present === false &&
    initial.workbench_intent && initial.workbench_intent.story_hash === preconditionStory &&
    initial.workbench_intent.source === 'click' &&
    heldInfo && heldInfo.status === 200 && heldInfo.story_hashes.length > 0 &&
    heldInfo.foreign_hashes.length > 0 &&
    gapState && gapState.active_feed === feedId && gapState.model_feed_id === 'river:' &&
    gapState.opening_feed === true && gapState.active === null && gapState.selected_count === 0 &&
    gapState.story_count === 0 && gapState.dom_rows === 0 && gapState.page === 1 &&
    gapState.held_present.length === 0 && gapState.workbench_intent === null &&
    finalState && finalState.active_feed === feedId && finalState.model_feed_id === feedId &&
    finalState.layout.split(/\s+/).includes('NB-layout-split') && finalState.view === 'text' &&
    finalState.opening_feed === false && finalState.opening_story === false &&
    finalState.opening_story_guard === false && finalState.inline_pending === false &&
    finalState.active === null && finalState.selected_count === 0 &&
    finalState.workbench_intent === null &&
    finalState.story_count >= 6 && finalState.dom_rows >= 6 &&
    finalState.foreign_present.length === 0 && finalState.held_foreign_present.length === 0 &&
    finalState.collection_hashes.every(h => h.startsWith(`${feedId}:`)) &&
    virtualReload && virtualReload.ok === true &&
    hashes.slice(0, 8).every(h => finalState.rows[h]?.in_collection === true &&
      finalState.rows[h]?.model_read === 1 && finalState.rows[h]?.dom_read === true) &&
    unread.every(h => finalState.rows[h]?.in_collection === true &&
      finalState.rows[h]?.model_read === 0 && finalState.rows[h]?.dom_read === false) &&
    receipts.length === 0 && noMark &&
    server[0].status === 200 && server[1].status === 200 && serverRows.length === 12 &&
    serverRows.every(([h, v], i) => h === hashes[i] && v === (i <= 7 ? 1 : 0));
  check(name, ok, detail);
}

async function checkFailedPaginationOwnership(page, feedId, hashes, result) {
  const name = 'list: pagination failure preserves reading restore, title animation ownership and later pages';
  const selectedRead = hashes[2];
  const unread = hashes.slice(8, 12);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.waitForTimeout(400);
  const view = await page.evaluate(() => ({
    layout: document.querySelector('#story_titles')?.className || '',
    view: NEWSBLUR.reader.story_view
  }));
  if (!view.layout.split(/\s+/).includes('NB-layout-list') || view.view !== 'text') {
    await switchViaMoreToTarget(page, 'list');
  }
  const prefs = await page.evaluate(() => {
    const p = NEWSBLUR.Preferences;
    const names = ['open_feed_action', 'read_story_delay', 'animations', 'mark_read_on_scroll_titles'];
    return Object.fromEntries(names.map(k => [k, p[k]]));
  });
  await page.evaluate(() => {
    NEWSBLUR.Preferences.open_feed_action = 0;
    NEWSBLUR.Preferences.read_story_delay = 0;
    NEWSBLUR.Preferences.animations = true;
    NEWSBLUR.Preferences.mark_read_on_scroll_titles = false;
  });
  await page.evaluate(() => {
    window.__r9nSnapshot = (hash) => {
      const r = NEWSBLUR.reader, t = NEWSBLUR.app.story_titles, sc = document.querySelector('#story_titles');
      const active = r.active_story;
      const model = active ? NEWSBLUR.assets.stories.get_by_story_hash(active.get('story_hash')) : null;
      const row = active && active.story_title_view ? active.story_title_view.el.querySelector('.NB-story-title') : null;
      const detail = sc ? sc.querySelector('.NB-story-title.NB-selected + .NB-story-detail .NB-feed-story') : null;
      const content = detail ? (detail.querySelector('.NB-feed-story-content')?.innerText || '') : '';
      const missingRow = sc ? sc.querySelector(`.NB-story-title-container[data-nb-story-hash="${hash}"] .NB-story-title`) : null;
      return {
        active: active ? active.get('story_hash') : null,
        active_selected: !!(active && active.get('selected')),
        selected_count: sc ? sc.querySelectorAll('.NB-story-title.NB-selected').length : 0,
        model_read: model ? model.get('read_status') : null,
        row_dom_read: !!row && row.classList.contains('read'),
        row_dom_selected: !!row && row.classList.contains('NB-selected'),
        detail_present: !!detail,
        detail_text_ok: !!detail && content.includes('RC2_ASTRA_FULLTEXT_' + hash),
        missing_row_present: !!missingRow,
        layout: sc ? sc.className : '',
        view: r.story_view,
        page: r.counts.page || 1,
        story_count: NEWSBLUR.assets.stories.length,
        dom_rows: sc ? sc.querySelectorAll('.NB-story-title-container').length : 0,
        no_more_stories: !!NEWSBLUR.assets.stories.no_more_stories,
        end_line_count: document.querySelectorAll('.NB-end-line').length,
        stories_error_present: !!document.querySelector('.NB-taskbar-info .NB-feed-error'),
        stories_error_text: (document.querySelector('.NB-taskbar-info .NB-feed-error-text')?.innerText || '').trim().slice(0, 200),
        opening_feed: !!r.flags.opening_feed,
        opening_story: !!r.flags.opening_story,
        opening_story_guard: !!t.opening_story_guard,
        inline_pending: !!r.inline_pending,
        inline_locked: !!r.inline_locked,
        inline_status: r.inline_restore_status || null,
        inline_generation: r.inline_generation || 0,
        inline_anchor: r.inline_reading_anchor ? r.inline_reading_anchor.hash : null,
        page_load_guard: !!r.page_load_guard,
        view_generation: r.view_generation || 0,
        feed_open_token: r.feed_open_token || 0,
        feed_open_state_token: r.feed_open_state ? r.feed_open_state.token : null
      };
    };
  });
  const snapshot = (hash) => page.evaluate((hash) => window.__r9nSnapshot(hash), hash);
  await enableGenerationTrace(page, true);
  const markStart = markReadResponses.length;
  const trace = startNetworkTrace(page, feedId);
  const routePattern = `**/reader/feed/${feedId}*`;
  const control = { failPage: null, group: null, holdFirst: false, heldRoute: null, resolveHeld: null,
    pausePage: null, pausedRoute: null, resolvePaused: null };
  let heldPromise = new Promise(resolve => { control.resolveHeld = resolve; });
  let pausedPromise = new Promise(resolve => { control.resolvePaused = resolve; });
  const resetHeld = () => {
    control.heldRoute = null;
    control.holdFirst = true;
    heldPromise = new Promise(resolve => { control.resolveHeld = resolve; });
  };
  const resetPaused = (page) => {
    control.pausePage = page;
    control.pausedRoute = null;
    pausedPromise = new Promise(resolve => { control.resolvePaused = resolve; });
  };
  const handler = async route => {
    const u = new URL(route.request().url());
    if (route.request().method() === 'GET' && u.origin === BASE &&
        u.pathname.replace(/\/$/, '') === `/reader/feed/${feedId}`) {
      const pageNo = Number(u.searchParams.get('page') || '1');
      if (control.group && pageNo === control.failPage) {
        const group = control.group;
        const record = syntheticReserveRequest(group, route.request(), u, pageNo);
        const state = await syntheticRequestState(page);
        record.group_active = group.active === true;
        record.opening_feed = state.opening_feed;
        record.page_load_guard = state.page_load_guard;
        record.counts_page = state.counts_page;
        record.scrollTop = state.scrollTop;
        const first = group.requests.find(r => r.request_index === 1);
        const firstObserved = !!(first && Number.isInteger(first.trace_request_seq) &&
          group.trace && group.trace.observedResponseForRequestSeq &&
          group.trace.observedResponseForRequestSeq(first.trace_request_seq, group.expected_status));
        const decision = syntheticRouteDecision(group, record.request_index,
          control.holdFirst, control.heldRoute, firstObserved);
        if (decision === 'aborted_extra') {
          Object.assign(record, { route_action: 'aborted_extra', matched: false, expected_exhausted: true });
          group.aborted_extra += 1;
          group.expected_exhausted += 1;
          failures.push({ label: page.__label || currentLabel, kind: 'http', status: null,
            url: u.pathname, expected_id: group.id, expected_exhausted: true,
            aborted_extra: true, matched: false, request_index: record.request_index,
            trace_request_seq: record.trace_request_seq, trace_response_seq: null,
            route_action: 'aborted_extra',
            group_active: group.active === true, opening_feed: record.opening_feed,
            page_load_guard: record.page_load_guard, counts_page: record.counts_page,
            scrollTop: record.scrollTop });
          await route.abort().catch(() => {});
          return;
        }
        if (decision === 'held') {
          Object.assign(record, { route_action: 'held', matched: true, expected_exhausted: false });
          control.heldRoute = route;
          if (control.resolveHeld) control.resolveHeld(true);
          return;
        }
        Object.assign(record, { route_action: decision, matched: true, expected_exhausted: false });
        group.route_fulfilled += 1;
        await route.fulfill({ status: 500, contentType: 'application/json',
          body: JSON.stringify({ code: -1, message: `synthetic pagination failure page ${pageNo}` }) });
        return;
      }
      if (control.pausePage && pageNo === control.pausePage && control.pausedRoute === null) {
        control.pausedRoute = route;
        if (control.resolvePaused) control.resolvePaused(true);
        return;
      }
    }
    await route.continue();
  };
  await page.route(routePattern, handler);
  let phase2Group = null, phase3Group = null, expectedHttp2 = null, expectedHttp3 = null;
  let selectionBefore = null, inlinePending = null, inlineAfterError = null, inlineRestored = null;
  let afterPage2 = null, displacementRegression = null, animationStart = null, errorState = null, animationEnd = null;
  let page3Nonempty = null, afterPage3 = null;
  let page2SuccessEvents = null, page3SuccessEvents = null;
  const runtime = await runtimeDebugMode(page);
  const controlSummary = () => ({
    failPage: control.failPage, holdFirst: control.holdFirst,
    heldRoute: control.heldRoute !== null, pausedPage: control.pausePage,
    pausedRoute: control.pausedRoute !== null,
    group: control.group ? { id: control.group.id, expected: control.group.expected_count,
      matched: control.group.matched.length, fulfilled: control.group.route_fulfilled } : null,
    phase2_http: expectedHttp2 ? { id: expectedHttp2.id, matched: expectedHttp2.matched_count,
      fulfilled: expectedHttp2.route_fulfilled, statuses: expectedHttp2.actual_statuses } : null,
    phase3_http: expectedHttp3 ? { id: expectedHttp3.id, matched: expectedHttp3.matched_count,
      fulfilled: expectedHttp3.route_fulfilled, statuses: expectedHttp3.actual_statuses } : null
  });
  const scrollDiagnostic = async () => page.evaluate(() => {
    const sc = document.querySelector('#story_titles');
    const r = sc ? sc.getBoundingClientRect() : null;
    const rail = document.querySelector('#NB-rail');
    const rb = rail ? rail.getBoundingClientRect() : null;
    const vw = innerWidth, vh = innerHeight;
    let top = r ? Math.max(0, r.top) : 0, bottom = r ? Math.min(vh, r.bottom) : vh;
    if (rb && rb.width > rb.height && rb.bottom >= vh - 1) bottom = Math.min(bottom, rb.top);
    const x = r ? Math.max(1, Math.min(vw - 2, r.left + r.width / 2)) : null;
    const y = r ? Math.max(top + 2, Math.min(Math.max(top + 2, bottom - 2), (top + bottom) / 2)) : null;
    const hit = x != null && y != null ? document.elementFromPoint(x, y) : null;
    const rr = NEWSBLUR.reader;
    const sel = document.querySelector('#story_titles .NB-story-title.NB-selected');
    return {
      viewport: { w: vw, h: vh },
      layout: sc ? sc.className : '', view: rr.story_view,
      scroller: sc ? { top: +r.top.toFixed(1), bottom: +r.bottom.toFixed(1), left: +r.left.toFixed(1),
        right: +r.right.toFixed(1), width: +r.width.toFixed(1), height: +r.height.toFixed(1),
        clientWidth: sc.clientWidth, clientHeight: sc.clientHeight, scrollHeight: sc.scrollHeight,
        scrollTop: +sc.scrollTop.toFixed(1), overflowY: getComputedStyle(sc).overflowY } : null,
      wheel_point: x == null ? null : { x: +x.toFixed(1), y: +y.toFixed(1),
        hit: hit ? { tag: hit.tagName, id: hit.id, cls: String(hit.className || '').slice(0, 120),
          in_scroller: sc ? sc.contains(hit) : false,
          in_detail: !!(hit.closest && hit.closest('.NB-story-detail')),
          in_row: !!(hit.closest && hit.closest('.NB-story-title-container')) } : null },
      rail: rb ? { top: +rb.top.toFixed(1), bottom: +rb.bottom.toFixed(1), width: +rb.width.toFixed(1), height: +rb.height.toFixed(1) } : null,
      selected_hash: sel?.closest('.NB-story-title-container')?.getAttribute('data-nb-story-hash') || null,
      selected_count: document.querySelectorAll('#story_titles .NB-story-title.NB-selected').length,
      active: rr.active_story ? rr.active_story.get('story_hash') : null,
      active_selected: !!(rr.active_story && rr.active_story.get('selected')),
      opening_feed: !!rr.flags.opening_feed, opening_story: !!rr.flags.opening_story,
      opening_story_guard: !!(NEWSBLUR.app.story_titles && NEWSBLUR.app.story_titles.opening_story_guard),
      page: rr.counts.page || 1, story_count: NEWSBLUR.assets.stories.length,
      dom_rows: document.querySelectorAll('#story_titles .NB-story-title-container').length,
      no_more_stories: !!NEWSBLUR.assets.stories.no_more_stories,
      end_line_count: document.querySelectorAll('.NB-end-line').length,
      stories_error_present: !!document.querySelector('.NB-taskbar-info .NB-feed-error'),
      stories_error_text: (document.querySelector('.NB-taskbar-info .NB-feed-error-text')?.innerText || '').trim().slice(0, 160),
      page_load_guard: !!rr.page_load_guard,
      view_generation: rr.view_generation || 0, feed_open_token: rr.feed_open_token || 0,
      feed_open_state_token: rr.feed_open_state ? rr.feed_open_state.token : null,
      inline_pending: !!rr.inline_pending, inline_locked: !!rr.inline_locked,
      inline_status: rr.inline_restore_status || null,
      inline_anchor: rr.inline_reading_anchor ? rr.inline_reading_anchor.hash : null,
      animated: sc ? $(sc).is(':animated') : false,
      body_chrome: document.body.classList.contains('NB-mobile-story-chrome')
    };
  });
  const paginationDiagnostic = async (extra = {}) => {
    const [scroll, controlState] = await Promise.all([
      scrollDiagnostic().catch(err => ({ diagnostic_error: String(err).slice(0, 200) })),
      Promise.resolve(controlSummary())
    ]);
    return { runtime, scroll, control: controlState, ...extra };
  };
  const waitPagination = async (label, fn, arg, timeout, extra = {}) => {
    try {
      await page.waitForFunction(fn, arg, { timeout });
    } catch (e) {
      const diagnostic = await paginationDiagnostic({ stage_label: label, ...extra });
      throw diagnosticError(`pagination ${label} timeout`, 'pagination_wait_timeout', diagnostic, e);
    }
  };
  const wheelUntil = async (check, maxSteps = 6) => {
    const metrics = await page.evaluate(() => {
      const sc = document.querySelector('#story_titles');
      if (!sc) return null;
      const r = sc.getBoundingClientRect();
      const rail = document.querySelector('#NB-rail');
      const rb = rail ? rail.getBoundingClientRect() : null;
      const vw = innerWidth, vh = innerHeight;
      let top = Math.max(0, r.top), bottom = Math.min(vh, r.bottom);
      if (rb && rb.width > rb.height && rb.bottom >= vh - 1) bottom = Math.min(bottom, rb.top);
      const x = Math.max(1, Math.min(vw - 2, r.left + r.width / 2));
      const y = Math.max(top + 2, Math.min(Math.max(top + 2, bottom - 2), (top + bottom) / 2));
      const hit = document.elementFromPoint(x, y);
      return { x, y, top, bottom, scrollTop: sc.scrollTop, scrollHeight: sc.scrollHeight,
        clientHeight: sc.clientHeight, in_scroller: !!hit && sc.contains(hit),
        hit_tag: hit ? hit.tagName : null };
    });
    if (!metrics) throw new Error('story titles unavailable for wheel scroll');
    await page.mouse.move(metrics.x, metrics.y);
    const remaining = Math.max(0, metrics.scrollHeight - metrics.clientHeight - metrics.scrollTop);
    // Traverse the actual scroller content height with real wheel input rather
    // than stopping after a fixed pixel budget on an expanded article.
    const steps = Math.max(maxSteps, Math.ceil(remaining / 420) + 2);
    for (let i = 0; i < steps; i++) {
      await page.mouse.wheel(0, i === 0 ? -140 : 420);
      await page.waitForTimeout(90);
      if (await check()) return true;
    }
    return await check();
  };
  let paginationFailure = null;
  try {
    phase2Group = beginSyntheticHttp(page, {
      id: 'list:pagination_failure_page2', scenario: 'list',
      purpose: 'pagination_failure_page2', path: `/reader/feed/${feedId}`,
      page: 2, status: 500, count: 2, requires_held: true,
      failure_stage: 'failure_page2'
    }, trace);
    control.failPage = 2;
    control.group = phase2Group;
    resetHeld();
    trace.setStage('failure_page2');
    await page.evaluate(id => { NEWSBLUR.reader.open_feed(id, { force: true, silent: true }); }, feedId);
    await page.waitForFunction(id => NEWSBLUR.reader.active_feed === id &&
      NEWSBLUR.assets.stories.length === 6 && !NEWSBLUR.reader.flags.opening_story, feedId, { timeout: 10000 });
    let held = await Promise.race([heldPromise.then(() => true), sleep(400).then(() => false)]);
    if (!held) {
      await wheelUntil(() => Promise.resolve(control.heldRoute !== null), 4);
      await Promise.race([heldPromise, sleep(3000)]);
    }
    if (!control.heldRoute) {
      const diagnostic = await paginationDiagnostic({ stage: 'page2_initial_hold' });
      throw diagnosticError('page2 request was not held', 'pagination_request_not_held', diagnostic);
    }
    await waitPagination('page2 held ownership', () => NEWSBLUR.reader.counts.page === 2 &&
      NEWSBLUR.reader.flags.opening_feed === true, null, 5000, { stage: 'page2_initial_hold' });
    await tapRow(page, selectedRead);
    await waitForDetail(page, selectedRead);
    await waitPagination('selected read row', h => {
      const r = NEWSBLUR.reader;
      const m = NEWSBLUR.assets.stories.get_by_story_hash(h);
      return r.active_story && r.active_story.get('story_hash') === h && r.active_story.get('selected') &&
        m && m.get('read_status') === 1 && !!document.querySelector(`.NB-feed-story[data-nb-story-hash="${h}"]`);
    }, selectedRead, 8000, { stage: 'page2_selected_read' });
    await page.waitForFunction(() => !NEWSBLUR.reader.flags.opening_story &&
      !NEWSBLUR.app.story_titles.opening_story_guard, null, { timeout: 3000 });
    await page.waitForFunction(h => NEWSBLUR.reader.inline_reading_anchor &&
      NEWSBLUR.reader.inline_reading_anchor.hash === h, selectedRead, { timeout: 4000 });
    await page.waitForTimeout(80);
    selectionBefore = await snapshot(selectedRead);
    await page.setViewportSize({ width: 400, height: 844 });
    await waitPagination('inline restore pending', () => NEWSBLUR.reader.inline_pending &&
      NEWSBLUR.reader.inline_restore_status === 'pending', null, 2000, { stage: 'inline_pending' });
    inlinePending = await snapshot(selectedRead);
    const heldRoute = control.heldRoute;
    control.heldRoute = null;
    control.holdFirst = false;
    phase2Group.route_fulfilled += 1;
    await heldRoute.fulfill({ status: 500, contentType: 'application/json',
      body: JSON.stringify({ code: -1, message: 'synthetic pagination failure page 2' }) });
    await waitPagination('page2 failure cleanup', () => !NEWSBLUR.reader.flags.opening_feed &&
      !NEWSBLUR.reader.page_load_guard && (NEWSBLUR.reader.counts.page || 1) === 1, null, 5000, { stage: 'page2_failure_cleanup' });
    await waitForSyntheticHttp(phase2Group);
    endSyntheticHttp(page, phase2Group);
    expectedHttp2 = snapshotSyntheticHttp(phase2Group);
    control.failPage = null;
    control.group = null;
    inlineAfterError = await snapshot(selectedRead);
    await waitPagination('page2 inline restore', () => !NEWSBLUR.reader.inline_pending &&
      NEWSBLUR.reader.inline_locked === true &&
      NEWSBLUR.reader.inline_restore_status === 'restored', null, 5000, { stage: 'page2_inline_restore' });
    inlineRestored = await snapshot(selectedRead);
    phase3Group = beginSyntheticHttp(page, {
      id: 'list:pagination_failure_page3', scenario: 'list',
      purpose: 'pagination_failure_page3', path: `/reader/feed/${feedId}`,
      page: 3, status: 500, count: 2, requires_held: true,
      failure_stage: 'failure_page3'
    }, trace);
    control.failPage = 3;
    control.group = phase3Group;
    resetHeld();
    trace.setStage('recovery_page2');
    await wheelUntil(async () => await page.evaluate(() =>
      NEWSBLUR.assets.stories.length >= 12 &&
      document.querySelectorAll('#story_titles .NB-story-title-container').length >= 12), 6);
    await waitPagination('page2 success 12 rows', () => NEWSBLUR.assets.stories.length === 12 &&
      document.querySelectorAll('#story_titles .NB-story-title-container').length === 12,
      null, 8000, { stage: 'page2_success' });
    trace.setStage('failure_page3');
    await page.waitForTimeout(80);
    afterPage2 = await snapshot(selectedRead);
    let page3Held = await Promise.race([heldPromise.then(() => true), sleep(400).then(() => false)]);
    if (!page3Held) {
      await wheelUntil(() => Promise.resolve(control.heldRoute !== null), 4);
      await Promise.race([heldPromise, sleep(3000)]);
    }
    if (!control.heldRoute) {
      const diagnostic = await paginationDiagnostic({ stage: 'page3_hold' });
      throw diagnosticError('page3 request was not held', 'pagination_request_not_held', diagnostic);
    }
    await waitPagination('page3 held ownership', () => NEWSBLUR.reader.counts.page === 3 &&
      NEWSBLUR.reader.flags.opening_feed === true, null, 5000, { stage: 'page3_hold' });
    displacementRegression = await page.evaluate(async ({ selectedRead }) => {
      const r = NEWSBLUR.reader, t = NEWSBLUR.app.story_titles, sc = document.querySelector('#story_titles');
      const baseScrollTop = sc.scrollTop;
      const maxScrollTop = Math.max(0, sc.scrollHeight - sc.clientHeight);
      const scRect = sc.getBoundingClientRect();
      const scrollerRect = { top: +scRect.top.toFixed(1), bottom: +scRect.bottom.toFixed(1),
        left: +scRect.left.toFixed(1), right: +scRect.right.toFixed(1),
        width: +scRect.width.toFixed(1), height: +scRect.height.toFixed(1) };
      const bar = document.querySelector('#story_titles .NB-story-detail .NB-story-mobile-bar');
      const bounds = NEWSBLUR.reader.inline_bounds(sc, bar);
      const visibility = { left: +bounds.left.toFixed(1), top: +bounds.top.toFixed(1),
        right: +bounds.right.toFixed(1), bottom: +bounds.bottom.toFixed(1) };
      const availableViewport = { width: innerWidth, height: innerHeight };
      const scrollRange = { min: 0, max: maxScrollTop, client_height: sc.clientHeight,
        scroll_height: sc.scrollHeight, viewport_height: $(sc).outerHeight() };
      const intersects = (rect, box) => rect.width > 0 && rect.height > 0 &&
        rect.right > box.left && rect.left < box.right && rect.bottom > box.top && rect.top < box.bottom;
      const chooseVisibleDisplacementCandidate = (rows) => {
        const eligible = rows.filter(c => c.visible === true && c.in_range === true &&
          c.target != null && Math.abs(c.delta) >= 40);
        if (!eligible.length) return null;
        const preferred = eligible.filter(c => Math.abs(c.delta) >= 120);
        const pool = preferred.length ? preferred : eligible;
        return pool.slice().sort((a, b) => Math.abs(b.delta) - Math.abs(a.delta) ||
          String(a.hash).localeCompare(String(b.hash)))[0];
      };
      const candidates = [];
      for (const story of NEWSBLUR.assets.stories.models) {
        if (!story.story_title_view || !story.story_title_view.el) continue;
        const $row = story.story_title_view.$el.children('.NB-story-title').first();
        if (!$row.length) continue;
        const el = $row[0];
        const display = getComputedStyle(el).display;
        const rects = el.getClientRects().length;
        if (display === 'none' || rects === 0) continue;
        const rect = el.getBoundingClientRect();
        const positionTop = $row.position().top;
        const outerHeight = $row.outerHeight();
        const target = NEWSBLUR.story_titles_scroll_utils.compute_selected_story_scroll_position({
          element_top: positionTop, element_height: outerHeight,
          viewport_height: $(sc).outerHeight(), container_scroll: sc.scrollTop,
          force: true, always_scroll: true });
        const inRange = target != null && target >= 0 && target <= maxScrollTop;
        const delta = target == null ? null : target - sc.scrollTop;
        const visible = intersects(rect, visibility);
        candidates.push({ hash: story.get('story_hash'), target, delta, in_range: inRange, visible,
          display, rects, rect: { top: +rect.top.toFixed(1), bottom: +rect.bottom.toFixed(1),
            left: +rect.left.toFixed(1), right: +rect.right.toFixed(1), width: +rect.width.toFixed(1), height: +rect.height.toFixed(1) },
          position_top: +positionTop.toFixed(2), outer_height: +outerHeight.toFixed(2) });
      }
      const chosen = chooseVisibleDisplacementCandidate(candidates);
      if (!chosen) return { ok: false, reason: 'no_visible_eligible_row',
        target_visible: false, fallback_used: false,
        base_scroll_top: baseScrollTop, max_scroll_top: maxScrollTop, scroll_range: scrollRange,
        visibility_bounds: visibility, available_viewport: availableViewport,
        scroller_rect: scrollerRect, candidates };
      const story = NEWSBLUR.assets.stories.get_by_story_hash(chosen.hash);
      const $row = story.story_title_view.$el.children('.NB-story-title').first();
      const rowElement = $row[0];
      const rowRectRaw = rowElement.getBoundingClientRect();
      const rowBefore = {
        display: getComputedStyle(rowElement).display, rects: rowElement.getClientRects().length,
        position_top: $row.position().top, outer_height: $row.outerHeight(),
        visible: intersects(rowRectRaw, visibility),
        rect: { top: +rowRectRaw.top.toFixed(1), bottom: +rowRectRaw.bottom.toFixed(1),
          left: +rowRectRaw.left.toFixed(1), right: +rowRectRaw.right.toFixed(1),
          width: +rowRectRaw.width.toFixed(1), height: +rowRectRaw.height.toFixed(1) }
      };
      const computed = NEWSBLUR.story_titles_scroll_utils.compute_selected_story_scroll_position({
        element_top: rowBefore.position_top, element_height: rowBefore.outer_height,
        viewport_height: $(sc).outerHeight(), container_scroll: sc.scrollTop,
        force: true, always_scroll: true });
      const geometryStable = rowBefore.display !== 'none' && rowBefore.rects > 0 &&
        rowBefore.visible === true && computed != null && computed === chosen.target;
      if (!geometryStable) return { ok: false, reason: 'chosen_row_geometry_changed',
        target_visible: rowBefore.visible === true, fallback_used: false,
        target_hash: chosen.hash, row_before: rowBefore, target_computed: computed,
        chosen_target: chosen.target, target_matches_row: computed === chosen.target,
        base_scroll_top: baseScrollTop, max_scroll_top: maxScrollTop, scroll_range: scrollRange,
        visibility_bounds: visibility, available_viewport: availableViewport,
        scroller_rect: scrollerRect, candidates };
      const startedAt = performance.now();
      const startScroll = sc.scrollTop;
      t.scroll_to_selected_story(story, { force: true });
      const guard = t.opening_story_guard;
      const guardStarted = !!guard && r.flags.opening_story === guard && t.opening_story_guard === guard;
      const animatedStarted = $(sc).is(':animated');
      const samples = [];
      const sample = () => {
        samples.push({ at: +(performance.now() - startedAt).toFixed(1), scrollTop: sc.scrollTop,
          animated: $(sc).is(':animated'),
          guard_same: !!guard && r.flags.opening_story === guard && t.opening_story_guard === guard });
      };
      sample();
      await new Promise(resolve => {
        const tick = () => {
          sample();
          const elapsed = performance.now() - startedAt;
          if (samples.length < 60 && elapsed < 900 && ($(sc).is(':animated') || elapsed < 80)) {
            requestAnimationFrame(tick);
          } else resolve();
        };
        requestAnimationFrame(tick);
      });
      const endScroll = sc.scrollTop;
      const endedAt = performance.now();
      const animatedFinished = !$(sc).is(':animated');
      const guardReleased = r.flags.opening_story === false && !t.opening_story_guard;
      sc.scrollTop = baseScrollTop;
      t.last_scroll_top = sc.scrollTop;
      await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
      return {
        ok: true, target_hash: chosen.hash, target_visible: true, fallback_used: false,
        row_before: rowBefore, target_computed: computed,
        target_matches_row: computed === chosen.target,
        target_in_scroll_range: computed != null && computed >= 0 && computed <= maxScrollTop,
        max_scroll_top: maxScrollTop, scroll_range: scrollRange,
        visibility_bounds: visibility, available_viewport: availableViewport,
        scroller_rect: scrollerRect,
        scroll_height: sc.scrollHeight, client_height: sc.clientHeight,
        start_scroll_top: startScroll, end_scroll_top: endScroll,
        expected_delta: computed - startScroll, actual_delta: endScroll - startScroll,
        animated_started: animatedStarted, animated_finished: animatedFinished,
        guard_started: guardStarted, guard_released: guardReleased,
        duration_ms: +(endedAt - startedAt).toFixed(1),
        sample_count: samples.length,
        animated_sample_count: samples.filter(s => s.animated).length,
        moving_sample_count: samples.filter(s => s.scrollTop !== startScroll).length,
        samples,
        base_scroll_top: baseScrollTop, restored_scroll_top: sc.scrollTop
      };
    }, { selectedRead });
    await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(() => setTimeout(resolve, 0)))));
    animationStart = await page.evaluate(({ selectedRead }) => {
      const r = NEWSBLUR.reader, t = NEWSBLUR.app.story_titles, sc = document.querySelector('#story_titles');
      const base = window.__r9nSnapshot(selectedRead);
      const story = r.active_story;
      const max = Math.max(0, sc.scrollHeight - sc.clientHeight);
      const fixtureAnchorScrollTop = sc.scrollTop;
      sc.scrollTop = Math.max(0, Math.min(max, fixtureAnchorScrollTop > 80 ? fixtureAnchorScrollTop - 80 : Math.min(max, fixtureAnchorScrollTop + 80)));
      const fixtureScrollTopBefore = sc.scrollTop;
      const $selectedRow = story.story_title_view.$el.children('.NB-story-title').first();
      const selectedRow = {
        display: getComputedStyle($selectedRow[0]).display,
        rects: $selectedRow[0].getClientRects().length,
        position_top: +$selectedRow.position().top.toFixed(2),
        outer_height: +$selectedRow.outerHeight().toFixed(2)
      };
      const viewportHeight = $(sc).outerHeight();
      const productTarget = NEWSBLUR.story_titles_scroll_utils.compute_selected_story_scroll_position({
        element_top: selectedRow.position_top,
        element_height: selectedRow.outer_height,
        viewport_height: viewportHeight,
        container_scroll: sc.scrollTop,
        force: true,
        always_scroll: true
      });
      const spy = { errors: [], stops: [], releases: [] };
      const origError = NEWSBLUR.app.taskbar_info.show_stories_error;
      const origStop = t.stop_scroll_animation, origRelease = t.release_opening_story;
      NEWSBLUR.app.taskbar_info.show_stories_error = function () {
        spy.errors.push({ at: performance.now(), guard_present: !!r.flags.opening_story,
          guard_owned: !!t.opening_story_guard,
          guard_same: !!window.__r9mPageGuard && r.flags.opening_story === window.__r9mPageGuard,
          animated: $(sc).is(':animated'), scrollTop: sc.scrollTop,
          page: r.counts.page || 1, opening_feed: !!r.flags.opening_feed,
          view_generation: r.view_generation, feed_open_token: r.feed_open_token,
          feed_open_state_token: r.feed_open_state ? r.feed_open_state.token : null });
        return origError.apply(this, arguments);
      };
      t.stop_scroll_animation = function () {
        spy.stops.push({ at: performance.now(),
          guard_same: !!window.__r9mPageGuard && t.opening_story_guard === window.__r9mPageGuard });
        return origStop.apply(this, arguments);
      };
      t.release_opening_story = function (g) {
        spy.releases.push({ at: performance.now(),
          guard_same: !!window.__r9mPageGuard && r.flags.opening_story === window.__r9mPageGuard });
        return origRelease.apply(this, arguments);
      };
      window.__r9mPageRestore = () => {
        NEWSBLUR.app.taskbar_info.show_stories_error = origError;
        t.stop_scroll_animation = origStop;
        t.release_opening_story = origRelease;
      };
      window.__r9mPageSpy = spy;
      const scrollBefore = sc.scrollTop;
      const startedAt = performance.now();
      t.scroll_to_selected_story(story, { force: true });
      const guard = r.flags.opening_story;
      window.__r9mPageGuard = guard;
      spy.releases.length = 0;
      spy.stops.length = 0;
      window.__r9mPageFrames = [];
      const sample = () => {
        window.__r9mPageFrames.push({ at: performance.now(), animated: $(sc).is(':animated'),
          guard_same: r.flags.opening_story === guard,
          guard_owned_same: t.opening_story_guard === guard,
          scrollTop: sc.scrollTop });
        if (window.__r9mPageFrames.length < 160) window.__r9mPageFrame = requestAnimationFrame(sample);
      };
      window.__r9mPageFrame = requestAnimationFrame(sample);
      return Object.assign({}, base, {
        selected_hash: story ? story.get('story_hash') : null,
        started_at: startedAt, guard_present: !!guard, guard_owned: !!t.opening_story_guard,
        guard_same_flags: r.flags.opening_story === guard && t.opening_story_guard === guard,
        guard_is_object: !!guard && typeof guard === 'object', animated: $(sc).is(':animated'),
        fixture_anchor_scroll_top: fixtureAnchorScrollTop,
        fixture_scroll_top_before: fixtureScrollTopBefore,
        scrollTop_before: scrollBefore,
        product_target: productTarget,
        product_target_formula: 'story_titles_scroll_utils.compute_selected_story_scroll_position',
        selected_row: selectedRow,
        scroll_range: { min: 0, max: max, client_height: sc.clientHeight, scroll_height: sc.scrollHeight,
          viewport_height: viewportHeight },
        scrollTop_current: sc.scrollTop,
        page: r.counts.page || 1, opening_feed: !!r.flags.opening_feed,
        view_generation: r.view_generation, feed_open_token: r.feed_open_token,
        feed_open_state_token: r.feed_open_state ? r.feed_open_state.token : null,
        natural_deadline_at: startedAt + 260 });
    }, { selectedRead });
    await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(() => setTimeout(resolve, 0)))));
    const held3 = control.heldRoute;
    control.heldRoute = null;
    control.holdFirst = false;
    phase3Group.route_fulfilled += 1;
    await held3.fulfill({ status: 500, contentType: 'application/json',
      body: JSON.stringify({ code: -1, message: 'synthetic pagination failure page 3' }) });
    await waitPagination('page3 failure cleanup', () => !NEWSBLUR.reader.flags.opening_feed &&
      !NEWSBLUR.reader.page_load_guard && (NEWSBLUR.reader.counts.page || 1) === 2, null, 5000, { stage: 'page3_failure_cleanup' });
    await waitForSyntheticHttp(phase3Group);
    endSyntheticHttp(page, phase3Group);
    expectedHttp3 = snapshotSyntheticHttp(phase3Group);
    control.failPage = null;
    control.group = null;
    errorState = await snapshot(selectedRead);
    await page.waitForFunction(() => {
      const r = NEWSBLUR.reader, t = NEWSBLUR.app.story_titles, sc = document.querySelector('#story_titles');
      return !r.flags.opening_story && !t.opening_story_guard && !$(sc).is(':animated');
    }, null, { timeout: 2500 });
    animationEnd = await page.evaluate(({ selectedRead }) => {
      const r = NEWSBLUR.reader, t = NEWSBLUR.app.story_titles, sc = document.querySelector('#story_titles');
      const spy = window.__r9mPageSpy || { errors: [], stops: [], releases: [] };
      const frames = (window.__r9mPageFrames || []).map(f => ({ ...f }));
      frames.push({ at: performance.now(), animated: $(sc).is(':animated'),
        guard_same: !!window.__r9mPageGuard && r.flags.opening_story === window.__r9mPageGuard,
        guard_owned_same: !!window.__r9mPageGuard && t.opening_story_guard === window.__r9mPageGuard,
        scrollTop: sc.scrollTop });
      const base = window.__r9nSnapshot(selectedRead);
      const result = Object.assign({}, base, {
        spy: { errors: spy.errors.map(e => ({ ...e })), stops: spy.stops.map(e => ({ ...e })),
          releases: spy.releases.map(e => ({ ...e })) },
        frames,
        at: performance.now(),
        guard: !!r.flags.opening_story, guard_owned: !!t.opening_story_guard,
        animated: $(sc).is(':animated'), scrollTop: sc.scrollTop
      });
      if (window.__r9mPageFrame) cancelAnimationFrame(window.__r9mPageFrame);
      if (window.__r9mPageRestore) window.__r9mPageRestore();
      delete window.__r9mPageGuard; delete window.__r9mPageSpy;
      delete window.__r9mPageFrames; delete window.__r9mPageRestore; delete window.__r9mPageFrame;
      return result;
    }, { selectedRead });
    resetPaused(4);
    trace.setStage('recovery_page3');
    await wheelUntil(async () => await page.evaluate(() =>
      NEWSBLUR.assets.stories.length >= 16 &&
      document.querySelectorAll('#story_titles .NB-story-title-container').length >= 16), 6);
    await waitPagination('page3 success 16 rows', () => NEWSBLUR.assets.stories.length === 16 &&
      document.querySelectorAll('#story_titles .NB-story-title-container').length === 16,
      null, 8000, { stage: 'page3_success' });
    let page4Paused = await Promise.race([pausedPromise.then(() => true), sleep(400).then(() => false)]);
    if (!page4Paused) {
      await wheelUntil(() => Promise.resolve(control.pausedRoute !== null), 4);
      await Promise.race([pausedPromise, sleep(3000)]);
    }
    if (!control.pausedRoute) {
      const diagnostic = await paginationDiagnostic({ stage: 'page4_pause' });
      throw diagnosticError('page4 empty-tail request was not paused', 'pagination_request_not_paused', diagnostic);
    }
    await waitPagination('page4 paused ownership', () => NEWSBLUR.reader.counts.page === 4 &&
      NEWSBLUR.reader.flags.opening_feed === true, null, 5000, { stage: 'page4_pause' });
    page3Nonempty = await snapshot(selectedRead);
    const pausedRoute = control.pausedRoute;
    control.pausedRoute = null;
    control.pausePage = null;
    await pausedRoute.continue();
    await waitPagination('empty tail convergence', () => {
      const r = NEWSBLUR.reader;
      return !r.flags.opening_feed && !r.page_load_guard &&
        NEWSBLUR.assets.stories.no_more_stories === true &&
        (r.counts.page || 1) === 4 && NEWSBLUR.assets.stories.length === 16;
    }, null, 8000, { stage: 'empty_tail' });
    await page.waitForTimeout(120);
    afterPage3 = await snapshot(selectedRead);
  } catch (e) {
    paginationFailure = boundedFailureDiagnostic(e);
  } finally {
    if (phase2Group) endSyntheticHttp(page, phase2Group);
    if (phase3Group) endSyntheticHttp(page, phase3Group);
    if (control.heldRoute) await control.heldRoute.abort().catch(() => {});
    if (control.pausedRoute) await control.pausedRoute.abort().catch(() => {});
    await page.unroute(routePattern, handler).catch(() => {});
    await enableGenerationTrace(page, false);
  }
  const rawEvents = await trace.stop();
  const events = summarizeTrace(rawEvents);
  page2SuccessEvents = summarizeTrace(rawEvents.filter(e => e.stage === 'recovery_page2'));
  page3SuccessEvents = summarizeTrace(rawEvents.filter(e => e.stage === 'recovery_page3'));
  await page.evaluate(({ prefs }) => {
    const p = NEWSBLUR.Preferences;
    for (const [k, v] of Object.entries(prefs)) {
      if (v === undefined) delete p[k]; else p[k] = v;
    }
  }, { prefs });
  const receipts = markReadResponses.slice(markStart);
  const server = await serverFeedReadback(page, feedId);
  const detail = {
    feedId, selected_hash: selectedRead, prefs, runtime,
    selected_before: selectionBefore,
    pending: inlinePending, after_error: inlineAfterError, restored: inlineRestored,
    page2_success: afterPage2, page2_success_events: page2SuccessEvents,
    displacement_regression: displacementRegression,
    animation_start: animationStart, error_state: errorState, animation_end: animationEnd,
    page3_nonempty: page3Nonempty, page3_success: afterPage3, page3_success_events: page3SuccessEvents,
    page2_failure: { expected_http: expectedHttp2 },
    page3_failure: { expected_http: expectedHttp3 },
    pagination_error: paginationFailure,
    events, receipts, server
  };
  const serverRows = [...(server[0]?.rows || []), ...(server[1]?.rows || [])];
  const readOk = (s) => s && s.active === selectedRead && s.active_selected === true &&
    s.selected_count === 1 && s.model_read === 1 && s.row_dom_read === true &&
    s.detail_present === true && s.detail_text_ok === true && s.layout.split(/\s+/).includes('NB-layout-list') &&
    s.view === 'text';
  const expectedHttpOk = (g, id, page) => g && g.id === id && g.scenario === 'list' &&
    g.purpose === `pagination_failure_page${page}` && g.method === 'GET' &&
    g.path === `/reader/feed/${feedId}` && g.page === page && g.expected_status === 500 &&
    g.expected_count === 2 && JSON.stringify(g.expected_statuses) === JSON.stringify([500, 500]) &&
    g.matched_count === 2 && g.route_fulfilled === 2 && g.matched.length === 2 &&
    g.closed === true && typeof g.closed_at === 'number' &&
    g.aborted_extra === 0 && g.expected_exhausted === 0 &&
    Array.isArray(g.requests) && g.requests.length === 2 &&
    g.requests.every((q, i) => q.request_index === i + 1 &&
      Number.isInteger(q.trace_request_seq) &&
      q.route_action === (i === 0 ? 'held' : 'fulfilled_500') &&
      q.matched === true && q.expected_exhausted === false && q.group_active === true &&
      q.opening_feed === true && q.page_load_guard === true && q.counts_page === page &&
      q.scrollTop != null && q.method === 'GET' && q.page === page &&
      q.url.startsWith(`/reader/feed/${feedId}?`)) &&
    JSON.stringify(g.actual_statuses) === JSON.stringify([500, 500]) &&
    g.matched.every((m, i) => m.scenario === 'list' && m.purpose === `pagination_failure_page${page}` &&
      m.status === 500 && m.method === 'GET' && m.page === page &&
      m.request_index === i + 1 && m.trace_request_seq === g.requests[i].trace_request_seq &&
      Number.isInteger(m.trace_response_seq) &&
      m.route_action === (i === 0 ? 'held' : 'fulfilled_500') &&
      m.matched === true && m.expected_exhausted === false && m.group_active === true &&
      m.opening_feed === true && m.page_load_guard === true && m.counts_page === page &&
      m.scrollTop != null && m.url.startsWith(`/reader/feed/${feedId}?`)) &&
    syntheticTraceOk(g, events, feedId, page,
      page === 2 ? 'failure_page2' : 'failure_page3',
      page === 2 ? 'recovery_page2' : 'recovery_page3',
      page === 2 ? page2SuccessEvents : page3SuccessEvents,
      page === 2 ? [{ page: 2, stories: 6 }]
        : [{ page: 3, stories: 4 }, { page: 4, stories: 0 }]);
  const errorSpy = animationEnd && animationEnd.spy ? animationEnd.spy.errors[0] : null;
  const ok = paginationFailure === null &&
    runtime && runtime.debug_global === false && runtime.retry_mode === 'standard_retry' &&
    readOk(selectionBefore) && readOk(inlinePending) && readOk(inlineAfterError) &&
    readOk(inlineRestored) && readOk(afterPage2) && readOk(animationEnd) &&
    readOk(page3Nonempty) && readOk(afterPage3) &&
    selectionBefore && selectionBefore.inline_pending === false &&
    selectionBefore.no_more_stories === false &&
    selectionBefore.page === 2 && selectionBefore.opening_feed === true &&
    selectionBefore.page_load_guard === true &&
    selectionBefore.view_generation === selectionBefore.feed_open_token &&
    selectionBefore.feed_open_state_token === selectionBefore.feed_open_token &&
    inlinePending && inlinePending.inline_pending === true && inlinePending.inline_status === 'pending' &&
    inlinePending.no_more_stories === false &&
    inlinePending.page === 2 && inlinePending.opening_feed === true &&
    inlinePending.page_load_guard === true && inlinePending.feed_open_state_token === inlinePending.feed_open_token &&
    inlinePending.inline_anchor === selectedRead &&
    inlineAfterError && inlineAfterError.inline_pending === true &&
    inlineAfterError.inline_status === 'pending' &&
    inlineAfterError.no_more_stories === false && inlineAfterError.end_line_count === 0 &&
    inlineAfterError.stories_error_present === true && typeof inlineAfterError.stories_error_text === 'string' &&
    inlineAfterError.inline_generation === inlinePending.inline_generation &&
    inlineAfterError.page === 1 && inlineAfterError.opening_feed === false &&
    inlineAfterError.page_load_guard === false &&
    inlineAfterError.view_generation === inlinePending.view_generation &&
    inlineAfterError.feed_open_token === inlinePending.feed_open_token &&
    inlineAfterError.feed_open_state_token === inlinePending.feed_open_state_token &&
    inlineRestored && inlineRestored.inline_pending === false &&
    inlineRestored.inline_locked === true && inlineRestored.inline_status === 'restored' &&
    inlineRestored.no_more_stories === false && inlineRestored.end_line_count === 0 &&
    inlinePending.inline_generation > selectionBefore.inline_generation &&
    inlineRestored.inline_generation === inlinePending.inline_generation &&
    inlineRestored.inline_anchor === selectedRead && inlineRestored.page === 1 &&
    inlineRestored.view_generation === inlinePending.view_generation &&
    inlineRestored.feed_open_token === inlinePending.feed_open_token &&
    inlineRestored.feed_open_state_token === inlinePending.feed_open_state_token &&
    afterPage2 && afterPage2.story_count === 12 &&
    afterPage2.dom_rows === 12 && afterPage2.page >= 2 &&
    afterPage2.no_more_stories === false &&
    afterPage2.view_generation === inlinePending.view_generation &&
    afterPage2.feed_open_token === inlinePending.feed_open_token &&
    afterPage2.feed_open_state_token === inlinePending.feed_open_state_token &&
    expectedHttpOk(expectedHttp2, 'list:pagination_failure_page2', 2) &&
    animationStart && animationStart.selected_hash === selectedRead &&
    animationStart.no_more_stories === false &&
    animationStart.guard_present === true && animationStart.guard_owned === true &&
    animationStart.guard_same_flags === true && animationStart.guard_is_object === true &&
    animationStart.animated === true && animationStart.page === 3 &&
    animationStart.opening_feed === true &&
    animationStart.view_generation === inlinePending.view_generation &&
    animationStart.feed_open_token === inlinePending.feed_open_token &&
    animationStart.feed_open_state_token === inlinePending.feed_open_state_token &&
    animationStart.fixture_anchor_scroll_top !== animationStart.fixture_scroll_top_before &&
    animationStart.scrollTop_before === animationStart.fixture_scroll_top_before &&
    animationStart.selected_row && animationStart.selected_row.display === 'none' &&
    animationStart.selected_row.rects === 0 &&
    animationStart.product_target === animationStart.scrollTop_before &&
    animationStart.scroll_range && animationStart.scroll_range.max >= animationStart.scrollTop_before &&
    visibleDisplacementOk(displacementRegression, selectedRead) &&
    expectedHttpOk(expectedHttp3, 'list:pagination_failure_page3', 3) &&
    errorState && errorState.page === 2 && errorState.opening_feed === false &&
    errorState.page_load_guard === false && errorState.no_more_stories === false &&
    errorState.end_line_count === 0 && errorState.stories_error_present === true &&
    typeof errorState.stories_error_text === 'string' &&
    errorState.view_generation === inlinePending.view_generation &&
    errorState.feed_open_token === inlinePending.feed_open_token &&
    errorState.feed_open_state_token === inlinePending.feed_open_state_token &&
    animationEnd && animationEnd.guard === false && animationEnd.guard_owned === false &&
    animationEnd.animated === false && animationEnd.page === 2 &&
    animationEnd.opening_feed === false && animationEnd.page_load_guard === false &&
    animationEnd.no_more_stories === false && animationEnd.end_line_count === 0 &&
    animationEnd.stories_error_present === true && typeof animationEnd.stories_error_text === 'string' &&
    animationEnd.view_generation === inlinePending.view_generation &&
    animationEnd.feed_open_token === inlinePending.feed_open_token &&
    animationEnd.feed_open_state_token === inlinePending.feed_open_state_token &&
    animationEnd.scrollTop === animationStart.scrollTop_before &&
    animationEnd.at >= animationStart.started_at + 200 &&
    animationEnd.at - animationStart.started_at < 2500 &&
    animationEnd.frames.length >= 2 &&
    animationEnd.frames.every(f => f.scrollTop === animationStart.scrollTop_before) &&
    animationEnd.spy.stops.length === 0 && animationEnd.spy.releases.length === 0 &&
    errorSpy && errorSpy.guard_present === true && errorSpy.guard_owned === true &&
    errorSpy.guard_same === true && errorSpy.animated === true &&
    errorSpy.page === 2 && errorSpy.opening_feed === false &&
    errorSpy.view_generation === animationStart.view_generation &&
    errorSpy.feed_open_token === animationStart.feed_open_token &&
    errorSpy.feed_open_state_token === animationStart.feed_open_state_token &&
    errorSpy.at >= animationStart.started_at && errorSpy.at < animationStart.started_at + 260 &&
    animationEnd.frames.length >= 2 &&
    animationEnd.frames.some(f => f.guard_same === true && f.animated === true) &&
    animationEnd.frames.some(f => f.at >= errorSpy.at && f.guard_same === false && f.animated === false) &&
    animationEnd.spy.errors.length === 1 &&
    page3Nonempty && page3Nonempty.page === 4 && page3Nonempty.opening_feed === true &&
    page3Nonempty.page_load_guard === true && page3Nonempty.no_more_stories === false &&
    page3Nonempty.end_line_count === 1 && page3Nonempty.story_count === 16 &&
    page3Nonempty.dom_rows === 16 &&
    page3Nonempty.view_generation === inlinePending.view_generation &&
    page3Nonempty.feed_open_token === inlinePending.feed_open_token &&
    page3Nonempty.feed_open_state_token === inlinePending.feed_open_state_token &&
    afterPage3 && afterPage3.page === 4 && afterPage3.no_more_stories === true &&
    afterPage3.story_count === 16 && afterPage3.dom_rows === 16 &&
    afterPage3.opening_feed === false && afterPage3.page_load_guard === false &&
    afterPage3.view_generation === inlinePending.view_generation &&
    afterPage3.feed_open_token === inlinePending.feed_open_token &&
    afterPage3.feed_open_state_token === inlinePending.feed_open_state_token &&
    receipts.length === 0 &&
    !events.some(e => (e.kind === 'request' || e.kind === 'response') &&
      (e.url || '').startsWith('/reader/mark_story_hashes_as_read') &&
      [...(e.post_hashes || []), ...(e.response_hashes || [])].some(h => unread.includes(h))) &&
    server[0]?.status === 200 && server[1]?.status === 200 &&
    serverRows.length === 12 &&
    serverRows.every(([h, v], i) => h === hashes[i] && v === (i <= 7 ? 1 : 0)) &&
    page2SuccessEvents && page2SuccessEvents.filter(e => e.kind === 'response' &&
      e.status === 200 && e.page === 2 && e.url.startsWith(`/reader/feed/${feedId}`)).length === 1 &&
    page3SuccessEvents && page3SuccessEvents.filter(e => e.kind === 'response' &&
      e.status === 200 && e.page === 3 && e.url.startsWith(`/reader/feed/${feedId}`) &&
      Array.isArray(e.stories) && e.stories.length === 4).length === 1 &&
    page3SuccessEvents.filter(e => e.kind === 'response' &&
      e.status === 200 && e.page === 4 && e.url.startsWith(`/reader/feed/${feedId}`) &&
      Array.isArray(e.stories) && e.stories.length === 0).length === 1;
  check(name, ok, detail);
}

async function waitForTextPaneDetail(page, hash, timeout = 8000) {
  try {
    await page.waitForFunction((h) => {
      const r = NEWSBLUR.reader;
      const pane = document.querySelector('#story_pane .NB-text-view');
      const detail = pane ? pane.querySelector(`.NB-feed-story[data-nb-story-hash="${h}"]`) : null;
      const content = detail ? (detail.querySelector('.NB-feed-story-content')?.innerText || '') : '';
      const sel = document.querySelector('#story_titles .NB-story-title.NB-selected');
      const rowHash = sel?.closest('.NB-story-title-container')?.getAttribute('data-nb-story-hash') || null;
      const tv = NEWSBLUR.app && NEWSBLUR.app.text_tab_view;
      return !!(pane && detail && content.includes('RC2_ASTRA_FULLTEXT_' + h) &&
        detail.getAttribute('data-nb-story-hash') === h &&
        pane.getClientRects().length > 0 && detail.getClientRects().length > 0 &&
        r.active_story && r.active_story.get('story_hash') === h && r.active_story.get('selected') &&
        rowHash === h && tv && tv.story === r.active_story && tv.story_detail &&
        tv.story_detail.model === r.active_story && tv.story_detail.el === detail &&
        pane.contains(detail));
    }, hash, { timeout });
  } catch (e) {
    const diagnostic = await page.evaluate((h) => {
      const r = NEWSBLUR.reader;
      const pane = document.querySelector('#story_pane .NB-text-view');
      const details = pane ? [...pane.querySelectorAll('.NB-feed-story[data-nb-story-hash]')] : [];
      const target = pane ? pane.querySelector(`.NB-feed-story[data-nb-story-hash="${h}"]`) : null;
      const selectedEls = [...document.querySelectorAll('#story_titles .NB-story-title.NB-selected')];
      const sel = selectedEls[0] || null;
      const selHash = sel?.closest('.NB-story-title-container')?.getAttribute('data-nb-story-hash') || null;
      const inline = document.querySelector('#story_titles .NB-story-detail .NB-feed-story');
      const tv = NEWSBLUR.app && NEWSBLUR.app.text_tab_view;
      const content = target?.querySelector('.NB-feed-story-content')?.innerText || '';
      const checks = {
        pane_present: !!pane,
        pane_visible: !!pane && pane.getClientRects().length > 0,
        target_detail_present: !!target,
        target_hash_exact: !!(target && target.getAttribute('data-nb-story-hash') === h),
        target_visible: !!target && target.getClientRects().length > 0,
        target_content_ok: content.includes('RC2_ASTRA_FULLTEXT_' + h),
        active_hash_matches: !!(r.active_story && r.active_story.get('story_hash') === h),
        active_selected: !!(r.active_story && r.active_story.get('selected')),
        first_selected_hash_matches: selHash === h,
        single_selected: selectedEls.length === 1,
        tv_story_matches: !!(tv && r.active_story && tv.story === r.active_story),
        tv_detail_model_matches: !!(tv && tv.story_detail && r.active_story && tv.story_detail.model === r.active_story),
        tv_detail_el_matches: !!(tv && tv.story_detail && target && tv.story_detail.el === target),
        pane_contains_target: !!(pane && target && pane.contains(target))
      };
      const reason = !checks.pane_present ? 'missing_right_text_pane'
        : !checks.first_selected_hash_matches ? (selectedEls.length > 1 ? 'wrong_first_selected_row_multi_select' : 'wrong_selected_row')
        : !checks.target_detail_present || !checks.target_hash_exact ? 'target_detail_not_in_right_pane'
        : !checks.target_content_ok ? 'right_pane_content_missing_or_wrong'
        : !checks.active_hash_matches || !checks.active_selected ? 'selection_invalidated'
        : !checks.tv_story_matches || !checks.tv_detail_model_matches || !checks.tv_detail_el_matches ||
          !checks.pane_contains_target ? 'text_view_ownership_mismatch'
        : !checks.pane_visible || !checks.target_visible ? 'right_pane_not_visible'
        : 'predicate_true_after_timeout';
      return {
        reason, checks, layer: target ? 'right_text_pane' : (inline ? 'inline_story_titles' : 'none'),
        active: r.active_story ? r.active_story.get('story_hash') : null,
        active_selected: !!(r.active_story && r.active_story.get('selected')),
        selected_row_hash: selHash, selected_count: selectedEls.length,
        pane_present: !!pane, pane_visible: !!pane && pane.getClientRects().length > 0,
        detail_hashes: details.map(d => d.getAttribute('data-nb-story-hash')),
        target_detail_present: !!target, target_detail_visible: !!target && target.getClientRects().length > 0,
        target_content: content.slice(0, 200),
        target_content_ok: content.includes('RC2_ASTRA_FULLTEXT_' + h),
        inline_detail_present: !!inline,
        tv_story_hash: tv && tv.story ? tv.story.get('story_hash') : null,
        tv_detail_hash: tv && tv.story_detail && tv.story_detail.model ? tv.story_detail.model.get('story_hash') : null,
        tv_detail_el_matches_target: checks.tv_detail_el_matches,
        layout: document.querySelector('#story_titles')?.className || '', view: r.story_view
      };
    }, hash).catch(err => ({ diagnostic_error: String(err).slice(0, 200) }));
    throw diagnosticError(`right-pane detail timeout for ${hash}`, 'waitForTextPaneDetail_timeout', diagnostic, e);
  }
  await page.waitForTimeout(100);
}

async function checkMissingSelectedRefresh(page, feedId, hashes) {
  const name = 'list: internal refresh missing the previously selected article clears selection without side effects';
  const missing = hashes[7];
  const selectedRead = hashes[2];
  const priorPrefs = await page.evaluate(() => ({
    open_feed_action: NEWSBLUR.Preferences.open_feed_action
  }));
  const priorPreference = await page.evaluate(() => {
    const value = NEWSBLUR.assets.preference('open_feed_action');
    return value === undefined ? null : value;
  });
  const priorViewport = page.viewportSize();
  const markStart = markReadResponses.length;
  let before = null, events = [], state = null, server = null, converged = null;
  let pattern = null, handler = null, filtered = 0;
  await enableGenerationTrace(page, true);
  try {
    await page.evaluate(() => { NEWSBLUR.Preferences.open_feed_action = 0; });
    await page.setViewportSize({ width: 1200, height: 844 });
    await page.waitForTimeout(500);
    let layout = await page.evaluate(() => document.querySelector('#story_titles')?.className || '');
    if (!layout.split(/\s+/).includes('NB-layout-split')) {
      await tapMore(page, 'data-sheet-layout', 'split');
      await page.waitForFunction(() => (document.querySelector('#story_titles')?.className || '').includes('NB-layout-split'), null, { timeout: 8000 });
      await page.waitForTimeout(450);
    }
    const view = await page.evaluate(() => NEWSBLUR.reader.story_view);
    if (view !== 'text') {
      await tapMore(page, 'data-sheet-view', 'text');
      await page.waitForFunction(() => NEWSBLUR.reader.story_view === 'text', null, { timeout: 8000 });
      await page.waitForTimeout(450);
    }
    await page.evaluate(id => { NEWSBLUR.reader.open_feed(id, { force: true, silent: true }); }, feedId);
    await page.waitForFunction(id => NEWSBLUR.reader.active_feed === id && !NEWSBLUR.reader.flags.opening_feed &&
      NEWSBLUR.assets.stories.length >= 6, feedId, { timeout: 10000 });
    for (let i = 0; i < 10; i++) {
      const st = await page.evaluate(() => ({
        noMore: !!NEWSBLUR.assets.stories.no_more_stories,
        opening: !!NEWSBLUR.reader.flags.opening_feed
      }));
      if (st.noMore && !st.opening) break;
      if (!st.opening) await page.evaluate(() => NEWSBLUR.reader.load_page_of_feed_stories({ scroll_to_loadbar: false }));
      await page.waitForTimeout(120);
    }
    await page.waitForFunction(() => NEWSBLUR.assets.stories.no_more_stories &&
      !NEWSBLUR.reader.flags.opening_feed, null, { timeout: 12000 });
    await page.evaluate(() => { NEWSBLUR.Preferences.open_feed_action = 'newest'; });
    await tapRow(page, missing);
    await waitForTextPaneDetail(page, missing);
    await page.waitForFunction(h => {
      const r = NEWSBLUR.reader;
      const m = NEWSBLUR.assets.stories.get_by_story_hash(h);
      return r.active_story && r.active_story.get('story_hash') === h && r.active_story.get('selected') &&
        m && m.get('read_status') === 1;
    }, missing, { timeout: 8000 });
    await page.waitForFunction(() => !NEWSBLUR.reader.flags.opening_story &&
      !NEWSBLUR.app.story_titles.opening_story_guard, null, { timeout: 3000 });
    await page.waitForTimeout(120);
    before = await page.evaluate(({ feedId, missing, hashes }) => {
      const r = NEWSBLUR.reader;
      const sc = document.querySelector('#story_titles');
      const preference = NEWSBLUR.assets.preference('open_feed_action');
      const unread = hashes.filter(h => {
        const m = NEWSBLUR.assets.stories.get_by_story_hash(h);
        return m && m.get('read_status') === 0;
      });
      const textPane = document.querySelector('#story_pane .NB-text-view');
      const textDetails = textPane ? [...textPane.querySelectorAll('.NB-feed-story[data-nb-story-hash]')] : [];
      const targetDetail = textPane ? textPane.querySelector(`.NB-feed-story[data-nb-story-hash="${missing}"]`) : null;
      const targetContent = targetDetail?.querySelector('.NB-feed-story-content')?.innerText || '';
      const selectedRow = sc.querySelector('.NB-story-title.NB-selected');
      const selectedRowHash = selectedRow?.closest('.NB-story-title-container')?.getAttribute('data-nb-story-hash') || null;
      const tv = NEWSBLUR.app && NEWSBLUR.app.text_tab_view;
      return {
        active_feed: r.active_feed,
        page: r.counts.page || 1,
        story_count: NEWSBLUR.assets.stories.length,
        dom_rows: sc.querySelectorAll('.NB-story-title-container').length,
        no_more_stories: !!NEWSBLUR.assets.stories.no_more_stories,
        active: r.active_story ? r.active_story.get('story_hash') : null,
        active_selected: !!(r.active_story && r.active_story.get('selected')),
        selected_count: sc.querySelectorAll('.NB-story-title.NB-selected').length,
        selected_row_hash: selectedRowHash,
        missing_read: NEWSBLUR.assets.stories.get_by_story_hash(missing)?.get('read_status'),
        preference: preference === undefined ? null : preference,
        raw_preference: NEWSBLUR.Preferences.open_feed_action === undefined ? null : NEWSBLUR.Preferences.open_feed_action,
        viewport: { w: innerWidth, h: innerHeight },
        layout: sc.className,
        view: r.story_view,
        text_pane_present: !!textPane,
        text_pane_visible: !!textPane && textPane.getClientRects().length > 0,
        detail_present: !!targetDetail,
        detail_text_ok: !!targetDetail && targetContent.includes('RC2_ASTRA_FULLTEXT_' + missing),
        detail_hash: targetDetail ? targetDetail.getAttribute('data-nb-story-hash') : null,
        target_detail_present: !!targetDetail,
        target_detail_visible: !!targetDetail && targetDetail.getClientRects().length > 0,
        right_pane_detail_count: textDetails.length,
        right_pane_detail_hashes: textDetails.map(d => d.getAttribute('data-nb-story-hash')),
        right_pane_content_present: !!(textPane && textPane.querySelector('.NB-feed-story-content')?.innerText.trim()),
        inline_detail_present: !!sc.querySelector('.NB-story-detail .NB-feed-story'),
        text_view_story_hash: tv && tv.story ? tv.story.get('story_hash') : null,
        text_view_detail_hash: tv && tv.story_detail && tv.story_detail.model ? tv.story_detail.model.get('story_hash') : null,
        unread_hashes: unread,
        newest_unread_hash: unread.length ? unread[0] : null,
        generation: r.view_generation || 0,
        token: r.feed_open_token || 0,
        feed_state: r.feed_open_state ? { token: r.feed_open_state.token, internal: r.feed_open_state.internal,
          restore_pages: r.feed_open_state.restore_pages } : null
      };
    }, { feedId, missing, hashes });
    pattern = `**/reader/feed/${feedId}*`;
    handler = async route => {
      const u = new URL(route.request().url());
      if (route.request().method() === 'GET' && u.origin === BASE &&
          u.pathname.replace(/\/$/, '') === `/reader/feed/${feedId}` &&
          Number(u.searchParams.get('page') || '1') === 2) {
        const response = await route.fetch();
        const body = await response.json();
        body.stories = (body.stories || []).filter(s => s.story_hash !== missing);
        filtered += 1;
        const headers = Object.fromEntries(Object.entries(response.headers())
          .filter(([k]) => !['content-encoding', 'content-length', 'transfer-encoding'].includes(k.toLowerCase())));
        await route.fulfill({ status: response.status(), headers, body: JSON.stringify(body) });
      } else {
        await route.continue();
      }
    };
    await page.route(pattern, handler);
    const trace = startNetworkTrace(page, feedId);
    await page.evaluate(id => { NEWSBLUR.reader.force_feed_refresh(id); }, feedId);
    converged = await waitForRefreshConvergence(page, feedId, trace,
      { requireRefresh: true, requirePage2: true, minStories: 15 });
    await page.waitForFunction(() => !NEWSBLUR.reader.flags.opening_feed &&
      !NEWSBLUR.reader.flags.opening_story && !NEWSBLUR.reader.inline_pending &&
      NEWSBLUR.assets.stories.length === 15, null, { timeout: 10000 });
    await page.waitForTimeout(180);
    events = summarizeTrace(await trace.stop());
    state = await page.evaluate(({ missing, hashes }) => {
      const r = NEWSBLUR.reader;
      const sc = document.querySelector('#story_titles');
      const preference = NEWSBLUR.assets.preference('open_feed_action');
      const unread = hashes.filter(h => {
        const m = NEWSBLUR.assets.stories.get_by_story_hash(h);
        return m && m.get('read_status') === 0;
      });
      const rows = {};
      for (const h of hashes) {
        const m = NEWSBLUR.assets.stories.get_by_story_hash(h);
        const row = sc.querySelector(`.NB-story-title-container[data-nb-story-hash="${h}"] .NB-story-title`);
        rows[h] = { in_collection: !!m, model_read: m ? m.get('read_status') : null,
          in_dom: !!row, dom_read: !!row && row.classList.contains('read') };
      }
      const textPane = document.querySelector('#story_pane .NB-text-view');
      const textDetails = textPane ? [...textPane.querySelectorAll('.NB-feed-story[data-nb-story-hash]')] : [];
      const targetDetail = textPane ? textPane.querySelector(`.NB-feed-story[data-nb-story-hash="${missing}"]`) : null;
      const targetContent = targetDetail?.querySelector('.NB-feed-story-content')?.innerText || '';
      const selectedRow = sc.querySelector('.NB-story-title.NB-selected');
      const selectedRowHash = selectedRow?.closest('.NB-story-title-container')?.getAttribute('data-nb-story-hash') || null;
      const tv = NEWSBLUR.app && NEWSBLUR.app.text_tab_view;
      return {
        active_feed: r.active_feed,
        layout: sc.className,
        view: r.story_view,
        preference: preference === undefined ? null : preference,
        raw_preference: NEWSBLUR.Preferences.open_feed_action === undefined ? null : NEWSBLUR.Preferences.open_feed_action,
        viewport: { w: innerWidth, h: innerHeight },
        unread_hashes: unread,
        newest_unread_hash: unread.length ? unread[0] : null,
        opening_feed: !!r.flags.opening_feed,
        opening_story: !!r.flags.opening_story,
        opening_story_guard: !!NEWSBLUR.app.story_titles.opening_story_guard,
        inline_pending: !!r.inline_pending,
        page: r.counts.page || 1,
        story_count: NEWSBLUR.assets.stories.length,
        dom_rows: sc.querySelectorAll('.NB-story-title-container').length,
        no_more_stories: !!NEWSBLUR.assets.stories.no_more_stories,
        active: r.active_story ? r.active_story.get('story_hash') : null,
        active_selected: !!(r.active_story && r.active_story.get('selected')),
        selected_count: sc.querySelectorAll('.NB-story-title.NB-selected').length,
        selected_row_hash: selectedRowHash,
        missing_row: !!sc.querySelector(`.NB-story-title-container[data-nb-story-hash="${missing}"]`),
        text_pane_present: !!textPane,
        text_pane_visible: !!textPane && textPane.getClientRects().length > 0,
        detail_present: !!targetDetail,
        detail_text_ok: !!targetDetail && targetContent.includes('RC2_ASTRA_FULLTEXT_' + missing),
        detail_hash: targetDetail ? targetDetail.getAttribute('data-nb-story-hash') : null,
        target_detail_present: !!targetDetail,
        target_detail_visible: !!targetDetail && targetDetail.getClientRects().length > 0,
        right_pane_detail_count: textDetails.length,
        right_pane_detail_hashes: textDetails.map(d => d.getAttribute('data-nb-story-hash')),
        right_pane_content_present: !!(textPane && textPane.querySelector('.NB-feed-story-content')?.innerText.trim()),
        inline_detail_present: !!sc.querySelector('.NB-story-detail .NB-feed-story'),
        text_view_story_hash: tv && tv.story ? tv.story.get('story_hash') : null,
        text_view_detail_hash: tv && tv.story_detail && tv.story_detail.model ? tv.story_detail.model.get('story_hash') : null,
        generation: r.view_generation || 0,
        token: r.feed_open_token || 0,
        feed_state: r.feed_open_state ? { token: r.feed_open_state.token, internal: r.feed_open_state.internal,
          restore_pages: r.feed_open_state.restore_pages, restored: r.feed_open_state.restored } : null,
        rows
      };
    }, { missing, hashes });
    server = await serverFeedReadback(page, feedId);
  } finally {
    await enableGenerationTrace(page, false).catch(() => {});
    if (pattern && handler) await page.unroute(pattern, handler).catch(() => {});
    await page.evaluate(({ prefs }) => {
      const p = NEWSBLUR.Preferences;
      for (const [k, v] of Object.entries(prefs)) {
        if (v === undefined) delete p[k]; else p[k] = v;
      }
    }, { prefs: priorPrefs }).catch(() => {});
    if (priorViewport) await page.setViewportSize(priorViewport).catch(() => {});
    await page.waitForTimeout(200);
  }
  const afterRestore = await page.evaluate(() => {
    const preference = NEWSBLUR.assets.preference('open_feed_action');
    return {
      preference: preference === undefined ? null : preference,
      raw_preference: NEWSBLUR.Preferences.open_feed_action === undefined ? null : NEWSBLUR.Preferences.open_feed_action,
      viewport: { w: innerWidth, h: innerHeight }
    };
  });
  const receipts = markReadResponses.slice(markStart);
  const priorPrefRecorded = priorPrefs.open_feed_action === undefined ? null : priorPrefs.open_feed_action;
  const detail = { feedId, missing_hash: missing, selected_read_hash: selectedRead,
    prior_prefs: { open_feed_action: priorPrefRecorded }, prior_preference: priorPreference,
    prior_viewport: priorViewport, after_restore: afterRestore,
    before, filtered_page2_responses: filtered, converged, events, state, server, receipts };
  const serverRows = [...(server[0]?.rows || []), ...(server[1]?.rows || [])];
  const expectedUnread = hashes.slice(8);
  const unreadOk = (snap) => snap && Array.isArray(snap.unread_hashes) &&
    snap.unread_hashes.length > 0 &&
    JSON.stringify(snap.unread_hashes) === JSON.stringify(expectedUnread) &&
    snap.newest_unread_hash === hashes[8];
  const ok = before.active_feed === feedId && before.page === 4 && before.no_more_stories === true &&
    before.story_count === 16 && before.dom_rows === 16 && before.active === missing &&
    before.active_selected === true && before.selected_count === 1 && before.missing_read === 1 &&
    before.preference === 'newest' && before.raw_preference === 'newest' &&
    before.viewport.w === 1200 && before.viewport.h === 844 &&
    before.layout.split(/\s+/).includes('NB-layout-split') && before.view === 'text' &&
    before.selected_row_hash === missing &&
    before.text_pane_present === true && before.text_pane_visible === true &&
    before.detail_present === true && before.detail_text_ok === true &&
    before.detail_hash === missing && before.target_detail_present === true &&
    before.target_detail_visible === true &&
    before.right_pane_detail_count === 1 &&
    JSON.stringify(before.right_pane_detail_hashes) === JSON.stringify([missing]) &&
    before.right_pane_content_present === true &&
    before.inline_detail_present === false &&
    before.text_view_story_hash === missing && before.text_view_detail_hash === missing &&
    unreadOk(before) &&
    filtered === 1 && !converged.timeout && converged.opening_feed === false &&
    converged.opening_story === false && converged.inline_pending === false &&
    state.active_feed === feedId && state.layout.split(/\s+/).includes('NB-layout-split') &&
    state.view === 'text' && state.preference === 'newest' && state.raw_preference === 'newest' &&
    state.viewport.w === 1200 && state.viewport.h === 844 && unreadOk(state) &&
    state.opening_feed === false && state.opening_story === false &&
    state.opening_story_guard === false && state.inline_pending === false &&
    state.page === before.page &&
    state.feed_state && state.feed_state.restore_pages === before.page &&
    state.feed_state.restored === true &&
    state.story_count === 15 && state.dom_rows === 15 && state.no_more_stories === true &&
    state.active === null && state.active_selected === false && state.selected_count === 0 &&
    state.selected_row_hash === null &&
    state.missing_row === false &&
    state.text_pane_present === true &&
    state.detail_present === false && state.detail_text_ok === false &&
    state.detail_hash === null && state.target_detail_present === false &&
    state.target_detail_visible === false && state.right_pane_detail_count === 0 &&
    state.right_pane_detail_hashes.length === 0 &&
    state.right_pane_content_present === false &&
    state.inline_detail_present === false &&
    state.rows[missing].in_collection === false && state.rows[missing].in_dom === false &&
    state.rows[missing].model_read === null &&
    hashes.filter(h => h !== missing).every(h => state.rows[h].in_collection === true &&
      state.rows[h].in_dom === true && state.rows[h].model_read === (hashes.indexOf(h) <= 7 ? 1 : 0) &&
      state.rows[h].dom_read === (hashes.indexOf(h) <= 7)) &&
    state.feed_state && state.feed_state.token === state.token &&
    state.generation === before.generation + 1 && state.token === state.generation &&
    receipts.length === 0 &&
    !events.some(e => (e.kind === 'request' || e.kind === 'response') &&
      (e.url || '').startsWith('/reader/mark_story_hashes_as_read') &&
      [...(e.post_hashes || []), ...(e.response_hashes || [])].some(h => hashes.includes(h))) &&
    !events.some(e => e.kind === 'response' && e.status >= 400) &&
    afterRestore.viewport.w === priorViewport.width && afterRestore.viewport.h === priorViewport.height &&
    afterRestore.raw_preference === priorPrefRecorded && afterRestore.preference === priorPreference &&
    server[0]?.status === 200 && server[1]?.status === 200 && serverRows.length === 12 &&
    serverRows.every(([h, v], i) => h === hashes[i] && v === (i <= 7 ? 1 : 0));
  check(name, ok, detail);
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
  await checkInternalRefreshAndExplicitOpen(page, feedId, hashes, result);
  await checkFailedFeedOpenRecovery(page, feedId, hashes);
  await checkRapidVirtualSwitchStaleResponse(page, feedId, hashes);
  await checkFailedPaginationOwnership(page, feedId, hashes, result);
  await checkMissingSelectedRefresh(page, feedId, hashes);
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
  await checkScrollAnimationGuard(page,feedId,hashes);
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
  const assets = await checkRuntimeAssets(page, label);
  result.assets.push(assets);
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
  const languageBinding = await rtlLanguageBinding(page, label, h1, assets);
  const drawer = await page.locator('.left-pane').boundingBox();
  check('rtl: closed drawer clears the entire viewport and both controls are touchable',
    drawer && drawer.x >= open.viewport.w && open.controls.back.usable && open.controls.next.usable, { drawer, open });
  check('rtl: text-mode back bar is visible inside viewport and single top bar',
    open.bar_visible && controlsInViewport(open) && open.feedbar_visible === false && open.body_chrome === true && open.selected_visible === false && languageBinding.ok,
    { a1, open, language_binding: languageBinding });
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
  result.rtl = { dir, nonTarget, switched, drawer, open, back, a1back, server, language_binding: languageBinding };
  await checkUserScrollRead(page,feedId,hashes);
  await checkSelectedScroll(page,feedId,hashes,true);
}

// A different feed, after its original reload proof: the first row is still
// unread and the second was explicitly opened. Scroll with bounded real wheel
// input until the probe reaches a later row; never assign scrollTop directly.
async function checkUserScrollRead(page,feedId,hashes) {
  const first=hashes[0], start=markReadResponses.length;
  await page.waitForFunction(()=>NEWSBLUR.assets.stories.length>=12 && !NEWSBLUR.reader.flags.opening_feed &&
    !NEWSBLUR.reader.flags.opening_story && !document.querySelector('#story_titles .NB-story-title.NB-selected'),null,{timeout:8000});
  const probe=await page.evaluateHandle(({first,laterHash})=>{
    const sc=document.querySelector('#story_titles'),reader=NEWSBLUR.reader,assets=NEWSBLUR.assets;
    const pref='mark_read_on_scroll_titles',prior=NEWSBLUR.Preferences[pref],events=[];
    const model=assets.stories.get_by_story_hash(first);
    const rect=el=>{if(!el)return null;const r=el.getBoundingClientRect();
      return {x:+r.x.toFixed(2),y:+r.y.toFixed(2),w:+r.width.toFixed(2),h:+r.height.toFixed(2),
        right:+r.right.toFixed(2),bottom:+r.bottom.toFixed(2)};};
    const rowOf=hash=>sc.querySelector(`.NB-story-title-container[data-nb-story-hash="${hash}"]`);
    const probePoint=()=>{const p=$(sc).offset();return {x:p.left+30,y:p.top+30};};
    const hitAt=()=>{const point=probePoint(),el=document.elementFromPoint(point.x,point.y);
      const row=el?.closest('.NB-story-title-container');
      return {point,hit:row?.dataset.nbStoryHash||null,row:rect(row),
        rowTitle:row?rect(row.querySelector('.NB-storytitles-title')):null};};
    const state=()=>{const h=hitAt(),row=model.story_title_view?.el;
      return {top:sc.scrollTop,read:model.get('read_status'),enabled:assets.preference(pref),
        loading:!!reader.flags.opening_feed,guarded:!!reader.flags.opening_story,at:performance.now(),
        hit:h.hit,point:h.point,row:h.row,rowTitle:h.rowTitle,
        first_row:rect(rowOf(first)),later_row:rect(rowOf(laterHash)),
        scroller:rect(sc),viewport:{w:innerWidth,h:innerHeight},
        dom:!!row&&row.querySelector('.NB-story-title').classList.contains('read')};};
    const observe=e=>{
      if(e.type==='scroll' && e.target!==sc) return;
      events.push({...state(),kind:e.type,trusted:e.isTrusted,delta:e.deltaY||0});
    };
    NEWSBLUR.Preferences[pref]=true;
    const before=state();
    sc.addEventListener('wheel',observe,{capture:true,passive:false});
    sc.addEventListener('scroll',observe,true);
    return {before,geometry:()=>state(),eventCount:()=>events.length,
      eventsFrom:i=>events.slice(i),finish:()=>{
        sc.removeEventListener('wheel',observe,true);
        sc.removeEventListener('scroll',observe,true);
        const after=state();
        NEWSBLUR.Preferences[pref]=prior;
        return {before,events,after};
      }};
  },{first,laterHash:hashes[1]});
  const steps=[];
  let trace=null,receipt=null,failure=null,reached=false;
  try {
    const initial=await probe.evaluate(p=>p.geometry());
    const scRect=initial.scroller;
    if (scRect && scRect.w>1 && scRect.h>1) {
      await page.mouse.move(scRect.x+scRect.w/2, scRect.y+Math.min(scRect.h/2, 320));
    }
    for (let attempt=0; attempt<6; attempt++) {
      const geo=await probe.evaluate(p=>p.geometry());
      if (hashes.indexOf(geo.hit)>0) { reached=true; break; }
      const later=geo.later_row;
      if (!later || !(later.h>1)) {
        failure={reason:'missing later row geometry',attempt,geo};
        break;
      }
      const margin=Math.max(8,Math.min(24,Math.round(later.h*0.2)));
      let requested=Math.ceil(later.y-(geo.point.y-margin));
      if (!(requested>0)) requested=Math.ceil(later.bottom-(geo.point.y+margin));
      if (!(requested>0)) {
        failure={reason:'computed nonpositive wheel delta',attempt,geo,margin,requested};
        break;
      }
      const delta=Math.max(24,Math.min(600,requested));
      const eventStart=await probe.evaluate(p=>p.eventCount());
      const beforeTop=geo.top;
      await page.mouse.wheel(0,delta);
      let moved=false;
      const deadline=Date.now()+1200;
      while (Date.now()<deadline) {
        const cur=await probe.evaluate(p=>p.geometry());
        if (cur.top!==beforeTop) { moved=true; break; }
        await sleep(30);
      }
      await page.waitForTimeout(160);
      const after=await probe.evaluate(p=>p.geometry());
      const stepEvents=await probe.evaluate((p,from)=>p.eventsFrom(from), eventStart);
      const stepWheel=stepEvents.find(e=>e.kind==='wheel' && e.trusted && e.delta>0);
      const stepScroll=stepEvents.find(e=>e.kind==='scroll' && e.trusted && e.top!==beforeTop);
      const hitEvent=stepEvents.find(e=>e.kind==='scroll' && e.trusted && e.top!==beforeTop &&
        hashes.indexOf(e.hit)>0 && e.row && e.point &&
        e.point.x>=e.row.x && e.point.x<=e.row.right &&
        e.point.y>=e.row.y && e.point.y<=e.row.bottom) || null;
      steps.push({attempt,requested_delta:requested,delta,margin,before:geo,after,moved,
        wheel_trusted:!!stepWheel,scroll_trusted:!!stepScroll,hit_event:hitEvent,
        hit_pre_read:hitEvent?hitEvent.read:null,hit_pre_dom:hitEvent?hitEvent.dom:null,
        after_read:after.read,after_dom:after.dom,events:stepEvents});
      if (!moved) { failure={reason:'wheel produced no actual scroll displacement',attempt,delta,before:geo,after}; break; }
      if (hashes.indexOf(after.hit)>0) { reached=true; break; }
    }
    if (reached) receipt=await waitForMarkRead(first);
    else if (!failure) failure={reason:'bounded wheel loop did not reach a later row',steps,last:await probe.evaluate(p=>p.geometry())};
  } finally {
    trace=await probe.evaluate(p=>p.finish());
    await probe.dispose();
  }
  const response=await page.request.get(`${BASE}/reader/feed/${feedId}?page=1&order=newest&read_filter=all`,
    {timeout:5000,maxRedirects:0});
  const server={url:response.url().slice(BASE.length),status:response.status(),
    rows:(await response.json()).stories.map(s=>[s.story_hash,s.read_status])};
  const {before,events,after}=trace;
  const wheel=events.findIndex(e=>e.kind==='wheel' && e.trusted && e.delta>0 && e.read===0 && e.enabled===true);
  const reachedEvent=events.slice(Math.max(0,wheel+1)).find(e=>e.kind==='scroll' && e.trusted &&
    e.top>before.top && hashes.indexOf(e.hit)>0 && e.hit!==first && e.enabled===true &&
    !e.loading && !e.guarded && e.read===0 && !e.dom &&
    e.row && e.point && e.point.x>=e.row.x && e.point.x<=e.row.right &&
    e.point.y>=e.row.y && e.point.y<=e.row.bottom);
  const lastStep=steps.length?steps[steps.length-1]:null;
  const reachedStep=lastStep && lastStep.moved && lastStep.wheel_trusted && lastStep.scroll_trusted &&
    lastStep.after && hashes.indexOf(lastStep.after.hit)>0 &&
    lastStep.after.point.x>=lastStep.after.row.x && lastStep.after.point.x<=lastStep.after.row.right &&
    lastStep.after.point.y>=lastStep.after.row.y && lastStep.after.point.y<=lastStep.after.row.bottom &&
    lastStep.hit_event && lastStep.hit_pre_read===0 && lastStep.hit_pre_dom===false &&
    lastStep.after_read===1 && lastStep.after_dom===true;
  check('rtl: real wheel scroll marks the first story read and persists it',
    before.top===0 && before.read===0 && before.enabled===true && !before.loading && !before.guarded && !before.dom &&
    wheel>=0 && reached && !failure && steps.length>=1 && steps.length<=6 && reachedEvent && reachedStep &&
    steps.every(s=>s.moved && s.after.top!==s.before.top) &&
    after.read===1 && after.dom===true && after.top>0 &&
    receipt?.label==='rtl' && markReadResponses.indexOf(receipt)>=start && receipt.request_hashes.includes(first) &&
    receipt.response_hashes.includes(first) && server.status===200 && server.rows.length===6 &&
    server.rows.every(([h,v],i)=>h===hashes[i] && v===(i<2?1:0)),
    {first,start,trace,steps,failure,receipt,server});
}

async function selectedScrollIdleDiagnostic(page,target){
  return page.evaluate(h=>{
    const r=NEWSBLUR.reader,t=NEWSBLUR.app.story_titles,sc=document.querySelector('#story_titles');
    const rect=el=>{if(!el)return null;const b=el.getBoundingClientRect();
      return {x:+b.x.toFixed(2),y:+b.y.toFixed(2),w:+b.width.toFixed(2),h:+b.height.toFixed(2),
        right:+b.right.toFixed(2),bottom:+b.bottom.toFixed(2)};};
    const row=sc?.querySelector(`.NB-story-title-container[data-nb-story-hash="${h}"]`);
    const guard=r.flags.opening_story;
    return {target:h,active:r.active_story?.get('story_hash')||null,
      selected:!!(r.active_story&&r.active_story.get('selected')),
      selected_count:sc?sc.querySelectorAll('.NB-story-title.NB-selected').length:0,
      opening_feed:!!r.flags.opening_feed,
      opening_story:!!guard,
      opening_story_kind:guard===true?'true':guard?'guard':'false',
      opening_story_guard:!!t.opening_story_guard,
      release_body_reveal:!!t.release_body_reveal,
      inline_pending:!!r.inline_pending,
      inline_restore_status:r.inline_restore_status||null,
      inline_cycle:r.inline_cycle?JSON.parse(JSON.stringify(r.inline_cycle)):null,
      inline_locked:!!r.inline_locked,
      inline_generation:r.inline_generation||0,
      scrollTop:sc?sc.scrollTop:null,
      layout:sc?sc.className:'',view:r.story_view,
      target_row:rect(row),active_row:rect(r.active_story?.story_title_view?.el),
      detail:rect(sc?.querySelector('.NB-story-detail .NB-feed-story')),
      bar:rect(sc?.querySelector('.NB-story-mobile-bar')),
      scroller:rect(sc),viewport:{w:innerWidth,h:innerHeight},at:performance.now()};
  },target);
}
async function waitSelectedScrollIdle(page,target){
  try {
    await page.waitForFunction(h=>{
      const r=NEWSBLUR.reader,t=NEWSBLUR.app.story_titles;
      return r.active_story?.get('story_hash')===h && r.active_story.get('selected') &&
        !r.flags.opening_feed && !r.flags.opening_story && !t.opening_story_guard &&
        !t.release_body_reveal && !r.inline_pending;
    },target,{timeout:8500});
    return null;
  } catch(e) {
    return {error:String(e.message||e).slice(0,300),
      diagnostic:await selectedScrollIdleDiagnostic(page,target)};
  }
}
async function checkScrollAnimationGuard(page,feedId,hashes){
  const target=hashes[4], first=hashes[0];
  const start=markReadResponses.length;
  const name='magazine: cancelled and superseded title scroll animation releases opening_story guard';
  const idle=await waitSelectedScrollIdle(page,target);
  if(idle){ check(name,false,{target,first,stage:'initial',timeout:idle}); return; }
  const setup=await page.evaluate(({target})=>{
    const r=NEWSBLUR.reader,t=NEWSBLUR.app.story_titles,sc=document.querySelector('#story_titles'),story=r.active_story;
    const prefs=NEWSBLUR.Preferences,names=['keyboard_verticalarrows','arrow_scroll_spacing','animations','mark_read_on_scroll_titles'];
    const prior=Object.fromEntries(names.map(k=>[k,prefs[k]]));
    prefs.mark_read_on_scroll_titles=false;
    const state=()=>({at:performance.now(),guard:!!r.flags.opening_story,guard_owned:!!t.opening_story_guard,
      animated:$(sc).is(':animated'),scrollTop:sc.scrollTop,opening_feed:!!r.flags.opening_feed,
      release_body_reveal:!!t.release_body_reveal,active:r.active_story?.get('story_hash')||null,
      selected:!!(r.active_story&&r.active_story.get('selected')),
      selected_count:sc.querySelectorAll('.NB-story-title.NB-selected').length});
    const before=state();
    prefs.animations=true;
    t.scroll_to_selected_story(story,{force:true});
    const a=state(),aAt=performance.now(),guardA=r.flags.opening_story;
    t.scroll_to_selected_story(story,{force:true});
    const b=state(),bAt=performance.now(),guardB=r.flags.opening_story;
    t.release_opening_story(guardA);
    const afterOldRelease=state();
    const identity={a:!!guardA,b:!!guardB,different:guardA!==guardB,
      currentIsB:r.flags.opening_story===guardB,ownedIsB:t.opening_story_guard===guardB,
      oldReleaseKeptB:!!r.flags.opening_story&&r.flags.opening_story===guardB&&t.opening_story_guard===guardB,
      guards_are_objects:!!guardA&&typeof guardA==='object'&&!!guardB&&typeof guardB==='object'};
    t.stop_scroll_animation();
    const afterStop=state();
    return {before,a,b,a_at:aAt,b_at:bAt,after_old_release:afterOldRelease,after_stop:afterStop,
      prior,identity,animated_duration_ms:260};
  },{target});
  const install=await page.evaluate(()=>{
    const r=NEWSBLUR.reader,t=NEWSBLUR.app.story_titles,sc=document.querySelector('#story_titles'),story=r.active_story;
    const prefs=NEWSBLUR.Preferences;
    const state=()=>({at:performance.now(),guard:!!r.flags.opening_story,guard_owned:!!t.opening_story_guard,
      animated:$(sc).is(':animated'),scrollTop:sc.scrollTop,opening_feed:!!r.flags.opening_feed,
      release_body_reveal:!!t.release_body_reveal,active:r.active_story?.get('story_hash')||null,
      selected:!!(r.active_story&&r.active_story.get('selected')),
      selected_count:sc.querySelectorAll('.NB-story-title.NB-selected').length});
    if(document.activeElement!==document.body) document.activeElement.blur();
    prefs.keyboard_verticalarrows='scroll';
    prefs.animations=true;
    const rec={release_calls:[],stop_calls:[],frames:[]};
    const origRelease=t.release_opening_story,origStop=t.stop_scroll_animation,
      origJqStop=$.fn.stop,origScrollInStory=r.scroll_in_story;
    t.release_opening_story=function(guard){
      const oldGuard=window.__r9kCancelGuard;
      const call={at:performance.now(),guard_arg:!!guard,
        old_guard_before:!!oldGuard&&t.opening_story_guard===oldGuard,
        flags_same_before:!!oldGuard&&r.flags.opening_story===oldGuard,
        animated_before:$(sc).is(':animated')};
      const ret=origRelease.apply(this,arguments);
      call.after_guard_owned=!!t.opening_story_guard;
      call.after_flags_same=!!oldGuard&&r.flags.opening_story===oldGuard;
      rec.release_calls.push(call);
      return ret;
    };
    t.stop_scroll_animation=function(){
      rec.stop_calls.push({at:performance.now(),kind:'stop_scroll_animation',
        guard_owned_before:!!t.opening_story_guard,animated_before:$(sc).is(':animated')});
      return origStop.apply(this,arguments);
    };
    $.fn.stop=function(){
      if(this&&this[0]===sc){
        const call={at:performance.now(),kind:'jquery_stop',
          guard_owned_before:!!t.opening_story_guard,animated_before:$(sc).is(':animated')};
        const ret=origJqStop.apply(this,arguments);
        call.animated_after=$(sc).is(':animated');
        rec.stop_calls.push(call);
        return ret;
      }
      return origJqStop.apply(this,arguments);
    };
    r.scroll_in_story=function(amount,direction,key_scroll){
      const oldGuard=window.__r9kCancelGuard;
      const call={at:performance.now(),amount,direction,key_scroll:!!key_scroll,
        guard_before_same:!!oldGuard&&r.flags.opening_story===oldGuard,
        animated_before:$(sc).is(':animated'),scrollTop_before:sc.scrollTop};
      rec.scroll_in_story=call;
      const ret=origScrollInStory.apply(this,arguments);
      call.after_at=performance.now();
      call.guard_after=!!r.flags.opening_story;
      call.guard_owned_after=!!t.opening_story_guard;
      call.old_guard_same_after=!!oldGuard&&r.flags.opening_story===oldGuard;
      call.animated_after=$(sc).is(':animated');
      call.scrollTop_after=sc.scrollTop;
      return ret;
    };
    const capture=e=>{
      if(e.key!=='ArrowDown'||rec.capture) return;
      rec.capture={at:performance.now(),trusted:e.isTrusted,body:e.target===document.body,key:e.key,
        defaultPrevented:e.defaultPrevented,scrollTop:sc.scrollTop,
        guard_before:!!r.flags.opening_story,guard_owned_before:!!t.opening_story_guard};
      const startedAt=performance.now();
      t.scroll_to_selected_story(story,{force:true});
      const guardC=r.flags.opening_story;
      rec.started={at:startedAt,guard:!!guardC,guard_owned:!!t.opening_story_guard,
        animated:$(sc).is(':animated'),scrollTop:sc.scrollTop,
        guard_is_object:!!guardC&&typeof guardC==='object',animated_duration_ms:260,
        natural_deadline_at:startedAt+260};
      window.__r9kCancelGuard=guardC;
      rec.release_calls=[];rec.stop_calls=[];
      const sample=()=>{
        rec.frames.push({at:performance.now(),scrollTop:sc.scrollTop,
          animated:$(sc).is(':animated'),guard_present:!!r.flags.opening_story,
          guard_same_old:r.flags.opening_story===guardC,
          guard_owned_same:t.opening_story_guard===guardC});
        if(rec.frames.length<160) rec.frame_handle=requestAnimationFrame(sample);
      };
      rec.frame_handle=requestAnimationFrame(sample);
    };
    const bubble=e=>{
      if(e.key!=='ArrowDown'||!rec.capture||rec.after_keydown) return;
      const guardC=window.__r9kCancelGuard;
      rec.after_keydown={at:performance.now(),elapsed_ms:performance.now()-rec.started.at,
        handled:e.defaultPrevented,trusted:e.isTrusted,body:e.target===document.body,key:e.key,
        guard:!!r.flags.opening_story,guard_owned:!!t.opening_story_guard,
        old_guard_same:r.flags.opening_story===guardC,
        animated:$(sc).is(':animated'),scrollTop:sc.scrollTop,
        old_natural_deadline_hit:performance.now()>=rec.started.natural_deadline_at,
        release_calls:rec.release_calls.map(c=>({...c})),
        stop_calls:rec.stop_calls.map(c=>({...c})),
        scroll_in_story:rec.scroll_in_story?{...rec.scroll_in_story}:null};
    };
    document.addEventListener('keydown',capture,true);
    document.addEventListener('keydown',bubble,false);
    window.__r9kCancelRec=rec;
    window.__r9kCancelCleanup=()=>{
      document.removeEventListener('keydown',capture,true);
      document.removeEventListener('keydown',bubble,false);
      if(rec.frame_handle) cancelAnimationFrame(rec.frame_handle);
      t.release_opening_story=origRelease;
      t.stop_scroll_animation=origStop;
      $.fn.stop=origJqStop;
      r.scroll_in_story=origScrollInStory;
      delete window.__r9kCancelGuard;
    };
    return {before:state()};
  });
  await page.keyboard.press('ArrowDown');
  await page.waitForFunction(()=>{
    const r=NEWSBLUR.reader,t=NEWSBLUR.app.story_titles,sc=document.querySelector('#story_titles');
    const rec=window.__r9kCancelRec;
    if(!rec||!rec.after_keydown) return false;
    const idle=!$(sc).is(':animated')&&!r.flags.opening_story&&!t.opening_story_guard;
    if(idle) rec.idle_frames=(rec.idle_frames||0)+1; else rec.idle_frames=0;
    return rec.idle_frames>=2;
  },null,{timeout:1800,polling:'raf'});
  const cancel=await page.evaluate(async()=>{
    const r=NEWSBLUR.reader,t=NEWSBLUR.app.story_titles,sc=document.querySelector('#story_titles');
    const rec=window.__r9kCancelRec;
    const state=()=>({at:performance.now(),guard:!!r.flags.opening_story,guard_owned:!!t.opening_story_guard,
      animated:$(sc).is(':animated'),scrollTop:sc.scrollTop,opening_feed:!!r.flags.opening_feed,
      release_body_reveal:!!t.release_body_reveal,active:r.active_story?.get('story_hash')||null,
      selected:!!(r.active_story&&r.active_story.get('selected')),
      selected_count:sc.querySelectorAll('.NB-story-title.NB-selected').length});
    const settled=await new Promise(resolve=>requestAnimationFrame(()=>resolve(state())));
    settled.elapsed_since_start_ms=settled.at-rec.started.at;
    const result={capture:rec.capture,started:rec.started,after_keydown:rec.after_keydown,
      scroll_in_story:rec.scroll_in_story?{...rec.scroll_in_story}:null,
      release_calls:rec.release_calls.map(c=>({...c})),
      stop_calls:rec.stop_calls.map(c=>({...c})),
      frames:rec.frames.map(f=>({...f})),idle_frames:rec.idle_frames||0,settled};
    window.__r9kCancelCleanup();
    delete window.__r9kCancelRec;
    return result;
  });
  const naturalStart=await page.evaluate(async()=>{
    const r=NEWSBLUR.reader,t=NEWSBLUR.app.story_titles,sc=document.querySelector('#story_titles'),story=r.active_story;
    const prefs=NEWSBLUR.Preferences;
    prefs.animations=true;
    prefs.mark_read_on_scroll_titles=false;
    t.stop_scroll_animation();
    const fixtureAnchorScrollTop=sc.scrollTop;
    const max=Math.max(0,sc.scrollHeight-sc.clientHeight);
    let offset=fixtureAnchorScrollTop>80?fixtureAnchorScrollTop-80:Math.min(max,fixtureAnchorScrollTop+80);
    if(offset===fixtureAnchorScrollTop) offset=Math.max(0,fixtureAnchorScrollTop-40);
    sc.scrollTop=offset;
    const row=story.story_title_view?.$el?.children('.NB-story-title').first();
    const rowEl=row&&row[0];
    const selectedRow={display:rowEl?getComputedStyle(rowEl).display:null,
      rects:rowEl?rowEl.getClientRects().length:0,
      position_top:row?row.position().top:null,outer_height:row?row.outerHeight():null};
    const scrollRange={min:0,max,client_height:sc.clientHeight,scroll_height:sc.scrollHeight,
      viewport_height:$(sc).outerHeight()};
    const productTarget=NEWSBLUR.story_titles_scroll_utils.compute_selected_story_scroll_position({
      element_top:selectedRow.position_top,element_height:selectedRow.outer_height,
      viewport_height:scrollRange.viewport_height,container_scroll:sc.scrollTop,
      force:true,always_scroll:true});
    const guardBeforeOffset=!!r.flags.opening_story||!!t.opening_story_guard;
    const calls=[];
    const origRelease=t.release_opening_story,origStop=t.stop_scroll_animation,origJqStop=$.fn.stop;
    t.release_opening_story=function(){calls.push({kind:'release',at:performance.now()});return origRelease.apply(this,arguments);};
    t.stop_scroll_animation=function(){calls.push({kind:'stop_scroll_animation',at:performance.now()});return origStop.apply(this,arguments);};
    $.fn.stop=function(){if(this&&this[0]===sc) calls.push({kind:'jquery_stop',at:performance.now(),animated_before:$(sc).is(':animated')});return origJqStop.apply(this,arguments);};
    window.__r9mNaturalRestore=()=>{t.release_opening_story=origRelease;t.stop_scroll_animation=origStop;$.fn.stop=origJqStop;};
    window.__r9mNaturalCalls=calls;
    const startedAt=performance.now();
    t.scroll_to_selected_story(story,{force:true});
    calls.length=0;
    const guard=r.flags.opening_story;
    window.__r9mNaturalGuard=guard;
    return {at:startedAt,observed_at:performance.now(),guard:!!guard,guard_owned:!!t.opening_story_guard,
      guard_is_object:!!guard&&typeof guard==='object',
      guard_flags_same:r.flags.opening_story===guard&&t.opening_story_guard===guard,
      animated:$(sc).is(':animated'),guard_before_offset:guardBeforeOffset,
      fixture_anchor_scroll_top:fixtureAnchorScrollTop,fixture_scroll_top_before:offset,
      scrollTop_before:offset,target_scroll_top:productTarget,product_target:productTarget,
      product_target_formula:'story_titles_scroll_utils.compute_selected_story_scroll_position',
      selected_row:selectedRow,scroll_range:scrollRange,observed_scrollTop:sc.scrollTop,
      animated_duration_ms:260,natural_deadline_at:startedAt+260};
  });
  let naturalCompleted=false,naturalCompletion=null;
  try {
    await page.waitForFunction(()=>{
      const r=NEWSBLUR.reader,t=NEWSBLUR.app.story_titles,sc=document.querySelector('#story_titles');
      return !r.flags.opening_story&&!t.opening_story_guard&&!$(sc).is(':animated');
    },null,{timeout:2500});
    naturalCompleted=true;
  } catch(e) {
    naturalCompletion=await selectedScrollIdleDiagnostic(page,target);
  }
  const naturalEnd=await page.evaluate(({startAt})=>{
    const r=NEWSBLUR.reader,t=NEWSBLUR.app.story_titles,sc=document.querySelector('#story_titles');
    const guard=window.__r9mNaturalGuard;
    const calls=(window.__r9mNaturalCalls||[]).map(c=>({...c}));
    const result={at:performance.now(),elapsed_ms:performance.now()-startAt,
      guard:!!r.flags.opening_story,guard_owned:!!t.opening_story_guard,
      old_guard_same:!!guard&&(r.flags.opening_story===guard||t.opening_story_guard===guard),
      animated:$(sc).is(':animated'),scrollTop:sc.scrollTop,external_calls:calls};
    if(window.__r9mNaturalRestore) window.__r9mNaturalRestore();
    delete window.__r9mNaturalGuard; delete window.__r9mNaturalCalls; delete window.__r9mNaturalRestore;
    return result;
  },{startAt:naturalStart.at});
  const visibleDisplacement=await page.evaluate(async()=>{
    const r=NEWSBLUR.reader,t=NEWSBLUR.app.story_titles,sc=document.querySelector('#story_titles');
    const activeHash=r.active_story?r.active_story.get('story_hash'):null;
    const baseScrollTop=sc.scrollTop;
    const maxScrollTop=Math.max(0,sc.scrollHeight-sc.clientHeight);
    const scRect=sc.getBoundingClientRect();
    const scrollerRect={top:+scRect.top.toFixed(1),bottom:+scRect.bottom.toFixed(1),
      left:+scRect.left.toFixed(1),right:+scRect.right.toFixed(1),
      width:+scRect.width.toFixed(1),height:+scRect.height.toFixed(1)};
    const bar=document.querySelector('#story_titles .NB-story-detail .NB-story-mobile-bar');
    const bounds=NEWSBLUR.reader.inline_bounds(sc,bar);
    const visibility={left:+bounds.left.toFixed(1),top:+bounds.top.toFixed(1),
      right:+bounds.right.toFixed(1),bottom:+bounds.bottom.toFixed(1)};
    const availableViewport={width:innerWidth,height:innerHeight};
    const scrollRange={min:0,max:maxScrollTop,client_height:sc.clientHeight,
      scroll_height:sc.scrollHeight,viewport_height:$(sc).outerHeight()};
    const intersects=(rect,box)=>rect.width>0&&rect.height>0&&
      rect.right>box.left&&rect.left<box.right&&rect.bottom>box.top&&rect.top<box.bottom;
    const chooseVisibleDisplacementCandidate=(rows)=>{
      const eligible=rows.filter(c=>c.visible===true&&c.in_range===true&&
        c.target!=null&&Math.abs(c.delta)>=40);
      if(!eligible.length) return null;
      const preferred=eligible.filter(c=>Math.abs(c.delta)>=120);
      const pool=preferred.length?preferred:eligible;
      return pool.slice().sort((a,b)=>Math.abs(b.delta)-Math.abs(a.delta)||
        String(a.hash).localeCompare(String(b.hash)))[0];
    };
    const candidates=[];
    for(const story of NEWSBLUR.assets.stories.models){
      if(story.get('story_hash')===activeHash) continue;
      if(!story.story_title_view||!story.story_title_view.el) continue;
      const $row=story.story_title_view.$el.children('.NB-story-title').first();
      if(!$row.length) continue;
      const el=$row[0];
      const display=getComputedStyle(el).display;
      const rects=el.getClientRects().length;
      if(display==='none'||rects===0) continue;
      const rect=el.getBoundingClientRect();
      const positionTop=$row.position().top;
      const outerHeight=$row.outerHeight();
      const target=NEWSBLUR.story_titles_scroll_utils.compute_selected_story_scroll_position({
        element_top:positionTop,element_height:outerHeight,
        viewport_height:$(sc).outerHeight(),container_scroll:sc.scrollTop,
        force:true,always_scroll:true});
      const inRange=target!=null&&target>=0&&target<=maxScrollTop;
      const delta=target==null?null:target-sc.scrollTop;
      const visible=intersects(rect,visibility);
      candidates.push({hash:story.get('story_hash'),target,delta,in_range:inRange,visible,
        display,rects,rect:{top:+rect.top.toFixed(1),bottom:+rect.bottom.toFixed(1),
          left:+rect.left.toFixed(1),right:+rect.right.toFixed(1),width:+rect.width.toFixed(1),height:+rect.height.toFixed(1)},
        position_top:+positionTop.toFixed(2),outer_height:+outerHeight.toFixed(2)});
    }
    const chosen=chooseVisibleDisplacementCandidate(candidates);
    if(!chosen) return {ok:false,reason:'no_visible_eligible_row',target_visible:false,fallback_used:false,
      base_scroll_top:baseScrollTop,max_scroll_top:maxScrollTop,scroll_range:scrollRange,
      visibility_bounds:visibility,available_viewport:availableViewport,
      scroller_rect:scrollerRect,candidates};
    const story=NEWSBLUR.assets.stories.get_by_story_hash(chosen.hash);
    const $row=story.story_title_view.$el.children('.NB-story-title').first();
    const rowElement=$row[0];
    const rowRectRaw=rowElement.getBoundingClientRect();
    const rowBefore={display:getComputedStyle(rowElement).display,rects:rowElement.getClientRects().length,
      position_top:$row.position().top,outer_height:$row.outerHeight(),
      visible:intersects(rowRectRaw,visibility),
      rect:{top:+rowRectRaw.top.toFixed(1),bottom:+rowRectRaw.bottom.toFixed(1),
        left:+rowRectRaw.left.toFixed(1),right:+rowRectRaw.right.toFixed(1),
        width:+rowRectRaw.width.toFixed(1),height:+rowRectRaw.height.toFixed(1)}};
    const computed=NEWSBLUR.story_titles_scroll_utils.compute_selected_story_scroll_position({
      element_top:rowBefore.position_top,element_height:rowBefore.outer_height,
      viewport_height:$(sc).outerHeight(),container_scroll:sc.scrollTop,
      force:true,always_scroll:true});
    const geometryStable=rowBefore.display!=='none'&&rowBefore.rects>0&&
      rowBefore.visible===true&&computed!=null&&computed===chosen.target;
    if(!geometryStable) return {ok:false,reason:'chosen_row_geometry_changed',
      target_visible:rowBefore.visible===true,fallback_used:false,
      target_hash:chosen.hash,row_before:rowBefore,target_computed:computed,
      chosen_target:chosen.target,target_matches_row:computed===chosen.target,
      base_scroll_top:baseScrollTop,max_scroll_top:maxScrollTop,scroll_range:scrollRange,
      visibility_bounds:visibility,available_viewport:availableViewport,
      scroller_rect:scrollerRect,candidates};
    const startedAt=performance.now();
    const startScroll=sc.scrollTop;
    t.scroll_to_selected_story(story,{force:true});
    const guard=t.opening_story_guard;
    const guardStarted=!!guard&&r.flags.opening_story===guard&&t.opening_story_guard===guard;
    const animatedStarted=$(sc).is(':animated');
    const samples=[];
    const sample=()=>{
      samples.push({at:+(performance.now()-startedAt).toFixed(1),scrollTop:sc.scrollTop,
        animated:$(sc).is(':animated'),
        guard_same:!!guard&&r.flags.opening_story===guard&&t.opening_story_guard===guard});
    };
    sample();
    await new Promise(resolve=>{
      const tick=()=>{
        sample();
        const elapsed=performance.now()-startedAt;
        if(samples.length<60&&elapsed<900&&($(sc).is(':animated')||elapsed<80)) requestAnimationFrame(tick);
        else resolve();
      };
      requestAnimationFrame(tick);
    });
    const endScroll=sc.scrollTop;
    const endedAt=performance.now();
    const animatedFinished=!$(sc).is(':animated');
    const guardReleased=r.flags.opening_story===false&&!t.opening_story_guard;
    sc.scrollTop=baseScrollTop;
    t.last_scroll_top=sc.scrollTop;
    await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
    return {ok:true,target_hash:chosen.hash,target_visible:true,fallback_used:false,
      row_before:rowBefore,target_computed:computed,target_matches_row:computed===chosen.target,
      target_in_scroll_range:computed!=null&&computed>=0&&computed<=maxScrollTop,
      max_scroll_top:maxScrollTop,scroll_range:scrollRange,
      visibility_bounds:visibility,available_viewport:availableViewport,scroller_rect:scrollerRect,
      scroll_height:sc.scrollHeight,client_height:sc.clientHeight,
      start_scroll_top:startScroll,end_scroll_top:endScroll,
      expected_delta:computed-startScroll,actual_delta:endScroll-startScroll,
      animated_started:animatedStarted,animated_finished:animatedFinished,
      guard_started:guardStarted,guard_released:guardReleased,
      duration_ms:+(endedAt-startedAt).toFixed(1),
      sample_count:samples.length,
      animated_sample_count:samples.filter(s=>s.animated).length,
      moving_sample_count:samples.filter(s=>s.scrollTop!==startScroll).length,
      samples,base_scroll_top:baseScrollTop,restored_scroll_top:sc.scrollTop};
  });
  const final=await page.evaluate(({prior,first})=>{
    const r=NEWSBLUR.reader,t=NEWSBLUR.app.story_titles,sc=document.querySelector('#story_titles'),prefs=NEWSBLUR.Preferences;
    for(const name of Object.keys(prior)){
      if(prior[name]===undefined) delete prefs[name]; else prefs[name]=prior[name];
    }
    const model=NEWSBLUR.assets.stories.get_by_story_hash(first);
    const row=model?.story_title_view?.el?.querySelector('.NB-story-title');
    return {guard:!!r.flags.opening_story,guard_owned:!!t.opening_story_guard,
      release_body_reveal:!!t.release_body_reveal,opening_feed:!!r.flags.opening_feed,
      active:r.active_story?.get('story_hash')||null,selected:!!(r.active_story&&r.active_story.get('selected')),
      selected_count:sc.querySelectorAll('.NB-story-title.NB-selected').length,
      scrollTop:sc.scrollTop,
      first:{read:model?model.get('read_status'):null,dom:!!row&&row.classList.contains('read')}};
  },{prior:setup.prior,first});
  const response=await page.request.get(`${BASE}/reader/feed/${feedId}?page=1&order=newest&read_filter=all`,
    {timeout:5000,maxRedirects:0});
  const server={url:response.url().slice(BASE.length),status:response.status(),
    rows:(await response.json()).stories.map(s=>[s.story_hash,s.read_status])};
  const firstReceipts=markReadResponses.slice(start).filter(r=>
    r.request_hashes.includes(first)||r.response_hashes.includes(first));
  const cancelDeadlineOk=(c)=>c.at>=cancel.started.at&&c.at<cancel.started.natural_deadline_at;
  const ok=setup.before.guard===false&&setup.before.guard_owned===false&&
    setup.a.guard===true&&setup.a.guard_owned===true&&setup.a.animated===true&&
    setup.b.guard===true&&setup.b.guard_owned===true&&setup.b.animated===true&&
    Object.values(setup.identity).every(Boolean)&&
    setup.after_old_release.guard===true&&setup.after_old_release.guard_owned===true&&
    setup.after_old_release.animated===true&&
    setup.after_stop.guard===false&&setup.after_stop.guard_owned===false&&
    install.before.guard===false&&install.before.guard_owned===false&&
    cancel.capture&&cancel.capture.trusted===true&&cancel.capture.body===true&&
    cancel.capture.key==='ArrowDown'&&cancel.capture.defaultPrevented===false&&
    cancel.capture.guard_before===false&&cancel.capture.guard_owned_before===false&&
    cancel.started.guard===true&&cancel.started.guard_owned===true&&
    cancel.started.animated===true&&cancel.started.guard_is_object===true&&
    cancel.started.animated_duration_ms===260&&
    cancel.started.natural_deadline_at===cancel.started.at+260&&
    cancel.after_keydown&&cancel.after_keydown.handled===true&&
    cancel.after_keydown.trusted===true&&cancel.after_keydown.body===true&&
    cancel.after_keydown.key==='ArrowDown'&&
    cancel.after_keydown.elapsed_ms>=0&&cancel.after_keydown.elapsed_ms<260&&
    cancel.after_keydown.old_natural_deadline_hit===false&&
    cancel.after_keydown.guard===false&&cancel.after_keydown.guard_owned===false&&
    cancel.after_keydown.old_guard_same===false&&cancel.after_keydown.animated===true&&
    cancel.scroll_in_story&&cancel.scroll_in_story.amount>0&&cancel.scroll_in_story.direction===1&&
    cancel.scroll_in_story.key_scroll===true&&cancel.scroll_in_story.guard_before_same===true&&
    cancel.scroll_in_story.animated_before===true&&cancel.scroll_in_story.guard_after===false&&
    cancel.scroll_in_story.guard_owned_after===false&&cancel.scroll_in_story.old_guard_same_after===false&&
    cancel.scroll_in_story.animated_after===true&&
    cancel.release_calls.some(c=>cancelDeadlineOk(c)&&c.old_guard_before===true&&
      c.flags_same_before===true&&c.animated_before===true&&c.after_guard_owned===false&&
      c.after_flags_same===false)&&
    cancel.stop_calls.some(c=>c.kind==='jquery_stop'&&cancelDeadlineOk(c)&&
      c.animated_before===true&&c.guard_owned_before===false)&&
    cancel.after_keydown.release_calls.some(c=>cancelDeadlineOk(c)&&c.old_guard_before===true&&
      c.animated_before===true)&&
    cancel.after_keydown.stop_calls.some(c=>c.kind==='jquery_stop'&&cancelDeadlineOk(c)&&
      c.animated_before===true)&&
    cancel.settled.guard===false&&cancel.settled.guard_owned===false&&
    cancel.settled.animated===false&&cancel.settled.opening_feed===false&&
    cancel.settled.release_body_reveal===false&&
    cancel.settled.active===target&&cancel.settled.selected===true&&cancel.settled.selected_count===1&&
    cancel.settled.scrollTop>cancel.capture.scrollTop&&
    cancel.frames.length>=2&&
    cancel.frames.some(f=>f.animated===true&&f.guard_present===false&&f.scrollTop>cancel.capture.scrollTop)&&
    cancel.frames.some(f=>f.at>cancel.after_keydown.at&&f.animated===false&&f.guard_present===false)&&
    naturalStart.guard_before_offset===false&&
    naturalStart.guard===true&&naturalStart.guard_owned===true&&naturalStart.guard_flags_same===true&&
    naturalStart.animated===true&&naturalStart.guard_is_object===true&&
    naturalStart.animated_duration_ms===260&&
    naturalStart.selected_row&&naturalStart.selected_row.display==='none'&&
    naturalStart.selected_row.rects===0&&
    naturalStart.product_target===naturalStart.scrollTop_before&&
    naturalStart.target_scroll_top===naturalStart.product_target&&
    Math.abs(naturalStart.product_target-
      (naturalStart.selected_row.position_top+naturalStart.scrollTop_before))<=0.01&&
    naturalStart.observed_scrollTop===naturalStart.scrollTop_before&&
    naturalStart.fixture_scroll_top_before===naturalStart.scrollTop_before&&
    naturalCompleted===true&&naturalCompletion===null&&
    naturalEnd.guard===false&&naturalEnd.guard_owned===false&&naturalEnd.old_guard_same===false&&
    naturalEnd.animated===false&&naturalEnd.elapsed_ms>=200&&naturalEnd.elapsed_ms<2500&&
    naturalEnd.external_calls.length===0&&
    Math.abs(naturalEnd.scrollTop-naturalStart.scrollTop_before)<=0.01&&
    Math.abs(naturalEnd.scrollTop-naturalStart.product_target)<=0.01&&
    visibleDisplacementOk(visibleDisplacement,target)&&
    final.guard===false&&final.guard_owned===false&&
    final.release_body_reveal===false&&final.opening_feed===false&&
    final.active===target&&final.selected===true&&final.selected_count===1&&
    final.first.read===0&&final.first.dom===false&&firstReceipts.length===0&&
    server.status===200&&server.rows.length===6&&
    server.rows.every(([h,v],i)=>h===hashes[i]&&v===(i===0||i===5?0:1));
  check(name,ok,{target,first,start,setup,install,cancel,natural_start:naturalStart,
    natural_completed:naturalCompleted,natural_completion:naturalCompletion,
    natural_end:naturalEnd,visible_displacement:visibleDisplacement,final,first_receipts:firstReceipts,server});
  await page.waitForTimeout(120);
}

// Separate the read-state histories: Magazine #1 stays unread; the RTL keyboard
// check uses #3 after the independent wheel check has marked RTL #1.
async function checkSelectedScroll(page,feedId,hashes,keyboard) {
  const first=hashes[keyboard?2:0], target=hashes[keyboard?3:4];
  const name=keyboard?'rtl: selected article BODY ArrowDown scroll marks unread story and persists it':
    'magazine: programmatic scroll after 620px rebuild preserves unread state';
  if(keyboard){
    await openWithAnchor(page,target);
    if(!await waitForMarkRead(target)) throw new Error('selected keyboard fixture was not marked on open');
    await page.evaluate(()=>{if(document.activeElement!==document.body) document.activeElement.blur();});
  }
  const initialIdle=await waitSelectedScrollIdle(page,target);
  if(initialIdle){
    check(name,false,{first,target,keyboard,stage:'before-probe',timeout:initialIdle});
    return;
  }
  const probe=await page.evaluateHandle(({first,target,keyboard})=>{
    const r=NEWSBLUR.reader, assets=NEWSBLUR.assets, titles=NEWSBLUR.app.story_titles;
    const sc=document.querySelector('#story_titles'), story=r.active_story, oldRow=story.story_title_view.el;
    const model=assets.stories.get_by_story_hash(first), prefs=NEWSBLUR.Preferences;
    const names=['mark_read_on_scroll_titles','keyboard_verticalarrows','arrow_scroll_spacing'];
    const prior=Object.fromEntries(names.map(k=>[k,prefs[k]]));
    const events=[], inputs=[], selections=[];
    const activeRow=()=>story.story_title_view.el;
    const rect=el=>{if(!el)return null;const b=el.getBoundingClientRect();
      return {x:+b.x.toFixed(2),y:+b.y.toFixed(2),w:+b.width.toFixed(2),h:+b.height.toFixed(2),
        right:+b.right.toFixed(2),bottom:+b.bottom.toFixed(2)};};
    const geometry=()=>{
      const row=activeRow(), p=row?.querySelector('.NB-story-detail .NB-feed-story-content p');
      let firstLine=null;
      if(p){
        const range=document.createRange(); range.selectNodeContents(p);
        const line=[...range.getClientRects()].find(x=>x.width&&x.height);
        if(line) firstLine=rect({getBoundingClientRect:()=>line});
      }
      return {width:innerWidth,height:innerHeight,phone:matchMedia('(max-width: 620px)').matches,
        layout:sc.className,row:rect(row),scroller:rect(sc),firstLine,
        row_connected:!!row&&row.isConnected,old_row_connected:oldRow.isConnected,
        row_replaced:row!==oldRow};
    };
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
    const geometry_before=geometry();
    const before=state();
    return {before, geometry, prepare:()=>{
      const top=sc.scrollTop, rowBox=activeRow().getBoundingClientRect(), probeY=$(sc).offset().top+30;
      const wanted=top+rowBox.top-probeY+48, max=sc.scrollHeight-sc.clientHeight;
      if(keyboard){
        // Aim the real global arrow scroll at the selected row, with room for an actual move.
        prefs[names[2]]=Math.round(Math.min(max-top,Math.max(32,wanted-top)));
        return {start:state(),amount:prefs[names[2]],eventCount:events.length,geometry:geometry()};
      }
      const destination=Math.min(max,Math.abs(wanted-top)<16?wanted+32:wanted);
      const start=state(), eventCount=events.length;
      sc.scrollTop=destination;
      return {start,amount:sc.scrollTop-start.top,at:performance.now(),end:sc.scrollTop,eventCount,geometry:geometry()};
    }, finish:()=>{
      const after=state();
      const geometry_after=geometry();
      sc.removeEventListener('scroll',onScroll,true);
      for(const type of types) document.removeEventListener(type,onInput,true);
      document.removeEventListener('keydown',onKey);
      story.off('change:selected',selection);
      for(const name of names){if(prior[name]===undefined) delete prefs[name];else prefs[name]=prior[name];}
      return {before,after,events,inputs,selections,geometry_before,geometry_after};
    }};
  },{first,target,keyboard});
  const start=markReadResponses.length;
  let move=null,trace=null,receipt=null,idleFailure=null;
  try {
    if(!keyboard){
      try {
        await page.setViewportSize({width:650,height:726});
        await waitForDetail(page,target);
        idleFailure=await waitSelectedScrollIdle(page,target);
      } catch(e) {
        idleFailure={error:String(e.message||e).slice(0,300),stage:'after-620-detail',
          diagnostic:await selectedScrollIdleDiagnostic(page,target)};
      }
    }
    if(!idleFailure){
      move=await probe.evaluate(p=>p.prepare());
      if(keyboard){
        await page.keyboard.press('ArrowDown');
        receipt=await waitForMarkRead(first);
      }
      await page.waitForTimeout(350);
    }
  } finally {
    trace=await probe.evaluate(p=>p.finish());
    await probe.dispose();
  }
  if(idleFailure){
    check(name,false,{first,target,keyboard,stage:keyboard?'initial':'after-620',
      timeout:idleFailure,trace,move});
    return;
  }
  const response=await page.request.get(`${BASE}/reader/feed/${feedId}?page=1&order=newest&read_filter=all`,
    {timeout:5000,maxRedirects:0});
  const server={url:response.url().slice(BASE.length),status:response.status(),
    rows:(await response.json()).stories.map(s=>[s.story_hash,s.read_status])};
  const {before,after,events,inputs,selections}=trace, s=move.start;
  const geoBefore=trace.geometry_before, geoAfter=trace.geometry_after;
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
    check(name,ok && !s.rebuilt && !after.rebuilt &&
      s.body && s.vertical==='scroll' && move.amount>0 && inputs.length===1 && key.type==='keydown' && key.key==='ArrowDown' &&
      key.trusted && key.body && key.handled && s.at<=key.at && after.top>s.top &&
      later.some(e=>reached(e) && e.top>s.top && key.at<e.at && e.at<=after.at) && after.read===1 && after.dom &&
      !markReadResponses.slice(0,start).some(matches) && receipt?.label==='rtl' && markReadResponses.indexOf(receipt)>=start &&
      receipt.request_hashes.includes(first) && receipt.response_hashes.includes(first),
      {first,target,start,trace,move,receipt,server,geometry:{before:geoBefore,after:geoAfter}});
  } else {
    check(name,ok && before.width===390 && before.phone &&
      s.width===650 && after.width===650 && !s.phone && !after.phone && s.rebuilt && after.rebuilt && inputs.length===0 &&
      Math.abs(move.amount)>=16 && move.end===s.top+move.amount &&
      geoBefore.width===390 && geoAfter.width===650 &&
      geoBefore.row && geoAfter.row && geoAfter.row.w>geoBefore.row.w &&
      geoBefore.scroller && geoAfter.scroller && geoAfter.scroller.w>geoBefore.scroller.w &&
      geoBefore.row_connected===true && geoBefore.old_row_connected===true && geoBefore.row_replaced===false &&
      geoAfter.row_connected===true && geoAfter.old_row_connected===false && geoAfter.row_replaced===true &&
      geoBefore.firstLine && geoAfter.firstLine && geoAfter.firstLine.w>geoBefore.firstLine.w &&
      move.geometry && move.geometry.width===650 && move.geometry.row && move.geometry.row.w===geoAfter.row.w &&
      later.some(e=>reached(e) && e.rebuilt && e.width===650 && e.top===move.end && move.at<=e.at && e.at<=after.at) &&
      after.read===0 && !after.dom && !markReadResponses.some(matches),
      {first,target,start,trace,move,receipt,server,geometry:{before:geoBefore,after:geoAfter}});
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
  sheet800: null, magazine_return: null, pagination_touch: null,
  synthetic_http: syntheticHttp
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
      scenario.ok = !checks.slice(start).some(c => !c.pass && !c.optional) && externalRequests.length === externalStart &&
        failures.length === errorStart;
    } catch (e) {
      const failure = boundedFailureDiagnostic(e);
      scenario.error = failure.summary;
      scenario.error_cause = failure.cause;
      scenario.failure_diagnostic = failure;
      const completionDetail = { error: scenario.error, cause: failure.cause, diagnostic: failure };
      if (scenario.ask_failure) completionDetail.ask = scenario.ask_failure;
      check(`${label}: scenario completed`, false, completionDetail);
    } finally {
      scenario.timestamps=Object.fromEntries(feedResponses.filter(r=>r.label===label && r.feed_id===spec.feedId && r.status===200)
        .flatMap(r=>r.stories.map(s=>[s.story_hash,s.timestamp])));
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
  result.synthetic_http = syntheticHttp.map(snapshotSyntheticHttp);
  result.unexpected_failures = failures;
  result.passed = checks.filter((c) => c.pass).length;
  result.failed = checks.filter((c) => !c.pass && !c.optional).length;
  result.finished_at = new Date().toISOString();
  fs.writeFileSync(path.join(EVIDENCE_DIR, 'rc2-astra-mobile-reader.json'), JSON.stringify(result) + '\n');
  console.log(`SUMMARY ${result.passed}/${checks.length} passed, ${result.failed} failed; failures=${failures.length}; unexpected=${result.unexpected_failures.length}; external=${externalRequests.length}`);
  process.exit(result.failed || result.unexpected_failures.length || externalRequests.length ? 1 : 0);
}
