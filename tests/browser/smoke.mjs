// Browser smoke tests for the reader shell.
//
// These drive a real Chrome over the DevTools protocol instead of Django's test
// client, so the things only a browser can catch fail the build: a pane that
// covers the feed list (media/css/reader/core/07-panes.css), a layout switch
// that leaves the reading pane off screen, a theme that does not survive a
// reload, and any uncaught exception from media/js/newsblur/reader/reader.js.
//
// There is no npm dependency on purpose: this repo ships no node_modules, and
// the protocol surface used here is small. Chrome is whatever CHROME_BIN points
// at, or the first of the usual names found on PATH.
//
// Usage:
//   make smoke
//   SMOKE_BASE_URL=https://newsblur.example.com SMOKE_USER=reader node tests/browser/smoke.mjs
//   SMOKE_AUTOLOGIN_PATH='/reader/autologin/reader/TOKEN/?next=/reader/' ...
//
// The reader must be reachable and DEBUG must be on so /reader/dev/autologin/
// can sign the user in; see apps/reader/views/pages.py.

import { spawn } from 'node:child_process';
import { mkdtempSync, mkdirSync, readdirSync, readFileSync, rmSync, statSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

const BASE_URL = (process.env.SMOKE_BASE_URL || 'http://localhost:8080').replace(/\/$/, '');
const USER = process.env.SMOKE_USER || 'reader';
const HEADLESS = process.env.SMOKE_HEADLESS !== '0';
const SHOT_DIR = process.env.SMOKE_SHOTS || '';
const CHROME_CANDIDATES = [
  process.env.CHROME_BIN,
  'google-chrome',
  'google-chrome-stable',
  'chromium',
  'chromium-browser',
  '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
].filter(Boolean);

const AUTOLOGIN_PATH = process.env.SMOKE_AUTOLOGIN_PATH || '';
const STORY_HASH = process.env.SMOKE_STORY_HASH || '';
const AUTOLOGIN_ENDPOINT = AUTOLOGIN_PATH
  ? `${BASE_URL}${AUTOLOGIN_PATH.startsWith('/') ? '' : '/'}${AUTOLOGIN_PATH.split('?')[0]}`
  : `${BASE_URL}/reader/dev/autologin/${USER}/`;
const READER_URL = AUTOLOGIN_PATH
  ? `${BASE_URL}${AUTOLOGIN_PATH.startsWith('/') ? '' : '/'}${AUTOLOGIN_PATH}`
  : `${AUTOLOGIN_ENDPOINT}?next=${encodeURIComponent('/reader/')}`;
const R24_AUTOLOGIN_PATH = process.env.SMOKE_R24_AUTOLOGIN_PATH || '';
const R24_READER_URL = R24_AUTOLOGIN_PATH
  ? `${BASE_URL}${R24_AUTOLOGIN_PATH.startsWith('/') ? '' : '/'}${R24_AUTOLOGIN_PATH}`
  : READER_URL;
const VIEWPORT = { width: 1440, height: 900 };
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

class Failure extends Error {}

function assert(condition, message) {
  if (!condition) throw new Failure(message);
}

function rgb(value) {
  const parts = String(value).match(/\d+/g);
  return parts ? parts.slice(0, 3).map(Number) : [0, 0, 0];
}

function luma(value) {
  const [r, g, b] = rgb(value);
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

// Launches Chrome and returns a session that speaks the few CDP methods the
// flows need. Everything is awaited in order, so a failed navigation surfaces
// as the assertion that follows it rather than a timeout somewhere else.
async function openBrowser() {
  const port = 9500 + Math.floor(Math.random() * 400);
  const profile = mkdtempSync(join(tmpdir(), 'nb-smoke-'));
  const args = [
    `--remote-debugging-port=${port}`,
    `--user-data-dir=${profile}`,
    `--window-size=${VIEWPORT.width},${VIEWPORT.height}`,
    '--no-first-run',
    '--no-default-browser-check',
    '--disable-gpu',
    '--disable-dev-shm-usage',
    '--hide-scrollbars',
    ...(process.env.SMOKE_NO_SANDBOX === '1' ? ['--no-sandbox', '--disable-setuid-sandbox'] : []),
    ...(process.env.SMOKE_UNSAFE_ORIGIN ? [`--unsafely-treat-insecure-origin-as-secure=${process.env.SMOKE_UNSAFE_ORIGIN}`] : []),
    ...(HEADLESS ? ['--headless=new'] : []),
    'about:blank',
  ];

  let child = null;
  let lastError = null;
  for (const binary of CHROME_CANDIDATES) {
    try {
      child = spawn(binary, args, { stdio: ['ignore', 'ignore', 'pipe'] });
      await new Promise((resolve, reject) => {
        child.once('error', reject);
        child.once('spawn', resolve);
      });
      break;
    } catch (error) {
      lastError = error;
      child = null;
    }
  }
  if (!child) {
    rmSync(profile, { recursive: true, force: true });
    throw new Failure(`could not start Chrome (${lastError && lastError.message}); set CHROME_BIN`);
  }

  let target = null;
  for (let attempt = 0; attempt < 80 && !target; attempt += 1) {
    try {
      const list = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
      target = list.find((entry) => entry.type === 'page');
    } catch (error) {
      // Chrome has not opened the debugging port yet.
    }
    if (!target) await sleep(250);
  }
  if (!target) {
    child.kill('SIGKILL');
    rmSync(profile, { recursive: true, force: true });
    throw new Failure('Chrome never opened its debugging port');
  }

  const ws = new WebSocket(target.webSocketDebuggerUrl);
  const pending = new Map();
  const consoleErrors = [];
  const networkLog = [];
  let nextId = 0;

  ws.addEventListener('message', (event) => {
    const message = JSON.parse(event.data);
    if (message.id && pending.has(message.id)) {
      pending.get(message.id)(message);
      pending.delete(message.id);
      return;
    }
    if (message.method === 'Network.requestWillBeSent') {
      networkLog.push({ id: message.params.requestId, kind: 'request', url: message.params.request.url, method: message.params.request.method });
    }
    if (message.method === 'Network.responseReceived') {
      networkLog.push({ id: message.params.requestId, kind: 'response', url: message.params.response.url, status: message.params.response.status });
    }
    if (message.method === 'Network.loadingFailed') {
      networkLog.push({ id: message.params.requestId, kind: 'failed', error: message.params.errorText, canceled: message.params.canceled });
    }
    if (message.method === 'Runtime.exceptionThrown') {
      const details = message.params.exceptionDetails;
      consoleErrors.push((details.exception && details.exception.description) || details.text);
    }
    if (message.method === 'Runtime.consoleAPICalled' && message.params.type === 'error') {
      const text = message.params.args.map((arg) => arg.value || arg.description || '').join(' ');
      if (!/favicon\.ico/.test(text)) consoleErrors.push(text);
    }
  });
  await new Promise((resolve) => ws.addEventListener('open', resolve));

  const send = (method, params = {}, sessionId = undefined) => new Promise((resolve) => {
    const id = ++nextId;
    pending.set(id, resolve);
    const message = { id, method, params };
    if (sessionId) message.sessionId = sessionId;
    ws.send(JSON.stringify(message));
  });

  const evaluate = async (expression) => {
    const reply = await send('Runtime.evaluate', {
      expression,
      returnByValue: true,
      awaitPromise: true,
    });
    const result = reply.result && reply.result.result;
    if (reply.result && reply.result.exceptionDetails) {
      throw new Failure(`page threw: ${(reply.result.exceptionDetails.exception && reply.result.exceptionDetails.exception.description) || reply.result.exceptionDetails.text} in ${expression.slice(0, 80)}`);
    }
    return result ? result.value : undefined;
  };

  const waitFor = async (expression, { timeout = 15000, interval = 150, describe = expression } = {}) => {
    const deadline = Date.now() + timeout;
    let value;
    while (Date.now() < deadline) {
      value = await evaluate(expression);
      if (value) return value;
      await sleep(interval);
    }
    let where = '';
    try {
      where = await evaluate('location.href');
    } catch (error) {
      where = 'unavailable';
    }
    throw new Failure(`timed out waiting for ${describe} at ${where} console=${JSON.stringify(consoleErrors.slice(-3))}`);
  };

  const navigate = async (url) => {
    const loaded = new Promise((resolve) => {
      const listener = (event) => {
        const message = JSON.parse(event.data);
        if (message.method === 'Page.loadEventFired') {
          ws.removeEventListener('message', listener);
          resolve();
        }
      };
      ws.addEventListener('message', listener);
    });
    await send('Page.navigate', { url });
    await Promise.race([loaded, sleep(20000)]);
  };

  const click = async (x, y) => {
    const point = { x: Math.round(x), y: Math.round(y) };
    await send('Input.dispatchMouseEvent', { type: 'mouseMoved', ...point, button: 'none' });
    await send('Input.dispatchMouseEvent', { type: 'mousePressed', ...point, button: 'left', clickCount: 1 });
    await send('Input.dispatchMouseEvent', { type: 'mouseReleased', ...point, button: 'left', clickCount: 1 });
  };

  const insertText = async (text) => {
    await send('Input.insertText', { text });
  };

  const pressKey = async (key, code, modifiers = 0, virtualKeyCode = 0) => {
    await send('Input.dispatchKeyEvent', {
      type: 'keyDown', key, code, modifiers,
      windowsVirtualKeyCode: virtualKeyCode, nativeVirtualKeyCode: virtualKeyCode,
    });
    await send('Input.dispatchKeyEvent', {
      type: 'keyUp', key, code, modifiers,
      windowsVirtualKeyCode: virtualKeyCode, nativeVirtualKeyCode: virtualKeyCode,
    });
  };

  const screenshot = async (name) => {
    if (!SHOT_DIR) return;
    const reply = await send('Page.captureScreenshot', { format: 'png' });
    writeFileSync(join(SHOT_DIR, `smoke-${name}.png`), Buffer.from(reply.result.data, 'base64'));
  };

  await send('Page.enable');
  await send('Runtime.enable');
  await send('Network.enable');
  await send('Target.setDiscoverTargets', { discover: true });

  let serviceWorkerSession = null;
  const attachServiceWorker = async () => {
    const targets = await send('Target.getTargets');
    const worker = (targets.result.targetInfos || []).find(
      (info) => info.type === 'service_worker' && info.url.indexOf('/service-worker.js') !== -1,
    );
    if (!worker) return null;
    const attached = await send('Target.attachToTarget', { targetId: worker.targetId, flatten: true });
    const sessionId = attached.result && attached.result.sessionId;
    if (!sessionId) return null;
    await send('Network.enable', {}, sessionId);
    return sessionId;
  };

  const blockUrls = async (urls) => {
    await send('Network.setBlockedURLs', { urls });
    if (urls.length && !serviceWorkerSession) {
      serviceWorkerSession = await attachServiceWorker();
    }
    if (serviceWorkerSession) {
      await send('Network.setBlockedURLs', { urls }, serviceWorkerSession);
    }
  };

  const setPageScale = async (scale) => {
    await send('Emulation.setPageScaleFactor', { pageScaleFactor: scale });
  };

  const setDownloadDir = async (dir) => {
    mkdirSync(dir, { recursive: true });
    await send('Page.setDownloadBehavior', { behavior: 'allow', downloadPath: dir });
  };

  const setViewport = async (width, height, mobile = false) => {
    await send('Emulation.setDeviceMetricsOverride', {
      width,
      height,
      mobile,
      deviceScaleFactor: 1,
    });
  };

  return {
    evaluate,
    waitFor,
    navigate,
    click,
    pressKey,
    insertText,
    screenshot,
    setPageScale,
    setDownloadDir,
    setViewport,
    blockUrls,
    consoleErrors,
    networkLog,
    close() {
      try { ws.close(); } catch (error) { /* already gone */ }
      child.kill('SIGKILL');
      try { rmSync(profile, { recursive: true, force: true, maxRetries: 5, retryDelay: 100 }); } catch (error) { /* best-effort cleanup */ }
    },
  };
}

// Waits for the reader shell to finish its first story load. #story_titles is
// filled by media/js/newsblur/reader/story_titles.js.
async function openReader(browser) {
  await browser.navigate(READER_URL);
  await browser.waitFor('document.body && document.body.classList.contains("NB-is-authenticated")', {
    describe: 'the reader to sign in (is DEBUG on?)',
  });
  // A fresh account can land on the dashboard with no feed selected, so the
  // story column stays empty until something is opened. A real reader clicks a
  // feed; do the same here instead of assuming a stored active feed.
  await browser.waitFor('Boolean(document.querySelector("#feed_list li.feed[data-id]"))', {
    describe: 'the feed list',
  });
  const hasTitles = await browser.evaluate('document.querySelectorAll("#story_titles .NB-story-title").length > 0');
  if (!hasTitles) {
    await browser.evaluate('(() => { const feed = document.querySelector("#feed_list li.feed[data-id]"); if (feed) feed.click(); })()');
  }
  await browser.waitFor('document.querySelectorAll("#story_titles .NB-story-title").length > 0', {
    describe: 'story titles',
  });
}

async function clickTarget(browser, expression, describe) {
  const target = await browser.evaluate(`(() => {
    const el = (${expression});
    if (!el) return null;
    el.scrollIntoView({ block: 'center', inline: 'center' });
    const box = el.getBoundingClientRect();
    const x = box.left + box.width / 2;
    const y = box.top + box.height / 2;
    const hit = document.elementFromPoint(x, y);
    return {
      x: x, y: y, width: box.width, height: box.height,
      hit: hit ? hit.tagName + '.' + String(hit.className || '') : 'none',
      inside: Boolean(hit && (hit === el || el.contains(hit) || hit.contains(el))),
    };
  })()`);
  assert(target, `${describe} was not found`);
  assert(target.width > 0 && target.height > 0, `${describe} is not visible: ${JSON.stringify(target)}`);
  assert(target.inside, `${describe} is covered at its click point: ${target.hit}`);
  await browser.click(target.x, target.y);
}

async function resetReaderSession(browser, readerUrl = READER_URL) {
  await browser.navigate(`${BASE_URL}/account/logout/`);
  await browser.navigate(readerUrl);
  await browser.waitFor('document.body && document.body.classList.contains("NB-is-authenticated")', {
    describe: 'the reader session to sign in',
  });
  await browser.waitFor(`(() => {
    const loader = document.querySelector('.NB-feeds-list-loader');
    if (!loader) return true;
    const style = getComputedStyle(loader);
    return style.display === 'none' || style.visibility === 'hidden' || parseFloat(style.opacity) === 0;
  })()`, {
    describe: 'the feed list loader to finish',
  });
}

async function closeModal(browser) {
  await browser.evaluate(`(() => {
    try { if (window.jQuery && jQuery.modal) jQuery.modal.close(); } catch (ignored) {}
  })()`);
}

const flows = [];
const flow = (name, run) => flows.push({ name, run });

flow('static login page loads without the reader bundle', async (browser) => {
  await browser.navigate(`${BASE_URL}/account/logout/`);
  await browser.navigate(`${BASE_URL}/account/login/`);
  await browser.evaluate('localStorage.removeItem("newsblur:theme")');
  await browser.navigate(`${BASE_URL}/account/login/`);
  await browser.waitFor('document.querySelector(".NB-static-card")', {
    describe: 'the login card',
  });
  const state = await browser.evaluate(`(() => ({
    scripts: Array.from(document.querySelectorAll("script[src]")).map((script) => script.getAttribute("src")),
    focused: document.activeElement && document.activeElement.name,
    toggles: document.querySelectorAll(".NB-theme-toggle").length,
    modules: Boolean(window.NEWSBLUR_MODULES && window.NEWSBLUR_MODULES.theme),
  }))()`);
  assert(state.scripts.some((src) => /\/js\/static\.[^/]+\.js/.test(src)), 'login page did not load the static bundle');
  assert(!state.scripts.some((src) => /\/js\/common(_vendor)?\./.test(src)), 'login page still loads the reader bundle');
  assert(state.focused === 'username', 'the username field did not receive focus');
  assert(state.toggles === 1, 'the theme toggle is missing');
  assert(state.modules, 'the static bundle did not expose the theme module');

  // The top splash is hidden on public pages, so click the toggle in the DOM
  // instead of at screen coordinates. The handler is the part under test.
  await browser.evaluate('document.querySelector(".NB-theme-toggle").click()');
  await browser.waitFor('document.body.classList.contains("NB-dark")', {
    describe: 'the dark theme',
  });

  await browser.navigate(`${BASE_URL}/account/login/`);
  await browser.waitFor('document.body.classList.contains("NB-dark")', {
    describe: 'the stored dark theme after reload',
  });

  // These pages share base_static.html and the strict style-src policy. A
  // blocked inline style shows up as a console error, and a missing stylesheet
  // leaves the card at 0px wide, so check the rendered result instead of just
  // the element's presence.
  for (const path of ['/account/signup/', '/welcome/', '/profile/forgot_password/']) {
    await browser.navigate(`${BASE_URL}${path}`);
    const card = await browser.waitFor(`(() => {
      const element = document.querySelector(".NB-static-card");
      if (!element) return null;
      const box = element.getBoundingClientRect();
      const radius = getComputedStyle(element).borderRadius;
      return box.width > 300 && radius !== "0px" ? { width: box.width, radius } : null;
    })()`, { describe: `the styled static card on ${path}` });
    assert(card.width > 300, `${path} card collapsed to ${card.width}px`);
    assert(card.radius !== '0px', `${path} card lost its rounded corners`);
  }
});

flow('reader shell loads', async (browser) => {
  await openReader(browser);
  const state = await browser.evaluate(`(() => ({
    feeds: document.querySelectorAll("#feed_list li.feed").length,
    titles: document.querySelectorAll("#story_titles .NB-story-title").length,
    layout: document.querySelector("#story_titles").className,
    dark: document.body.classList.contains("NB-dark"),
  }))()`);
  assert(state.feeds > 0, 'the feed list is empty');
  assert(state.titles > 0, 'no story titles rendered');
  assert(/NB-layout-/.test(state.layout), `#story_titles is missing its layout class: ${state.layout}`);
  await browser.screenshot('reader');
});

// The regression this suite exists for: the hidden reading pane used to sit on
// top of the feed list at the same coordinates, so a real mouse click landed on
// an invisible element and the story list never changed.
flow('feed list takes the click', async (browser) => {
  await openReader(browser);
  const target = await browser.evaluate(`(() => {
    const item = document.querySelector("#feed_list li.feed");
    if (!item) return null;
    const title = item.querySelector(".feed_title") || item;
    const box = title.getBoundingClientRect();
    const hit = document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2);
    return {
      id: Number(item.dataset.id),
      x: box.x + box.width / 2,
      y: box.y + box.height / 2,
      hit: hit ? hit.tagName + "." + String(hit.className).split(" ").slice(0, 2).join(".") : "none",
      inside: Boolean(hit && item.contains(hit)),
    };
  })()`);
  assert(target, 'no feed in the sidebar to click');
  assert(target.inside, `another element covers the feed list: ${target.hit}`);
  await browser.click(target.x, target.y);
  await browser.waitFor(
    `window.NEWSBLUR.reader.active_feed === ${target.id} && document.querySelectorAll("#story_titles .NB-story-title").length > 0`,
    { describe: `feed ${target.id} to load its stories` },
  );
  await browser.screenshot('feed');
});

flow('layout switch keeps both panes on screen', async (browser) => {
  await openReader(browser);
  await browser.evaluate('NEWSBLUR.reader.switch_story_layout("split")');
  const split = await browser.waitFor(`(() => {
    const pane = document.querySelector("#story_pane");
    const titles = document.querySelector("#story_titles");
    const paneBox = pane.getBoundingClientRect();
    const titleBox = titles.getBoundingClientRect();
    if (getComputedStyle(pane).display === "none" || paneBox.width < 300) return null;
    return {
      pane: [Math.round(paneBox.x), Math.round(paneBox.y), Math.round(paneBox.width), Math.round(paneBox.height)],
      titles: [Math.round(titleBox.x), Math.round(titleBox.y), Math.round(titleBox.width), Math.round(titleBox.height)],
    };
  })()`, { describe: 'the split layout to place the reading pane' });
  assert(split.titles[2] > 200, `the title column collapsed to ${split.titles[2]}px`);
  assert(split.pane[0] >= split.titles[0] + split.titles[2], 'the reading pane overlaps the title column');
  assert(split.pane[1] >= 0 && split.pane[1] < VIEWPORT.height, 'the reading pane sits off screen');
  await browser.screenshot('split');

  await browser.evaluate('NEWSBLUR.reader.switch_story_layout("list")');
  const list = await browser.waitFor(`(() => {
    const pane = document.querySelector("#story_pane");
    const titles = document.querySelector("#story_titles");
    if (getComputedStyle(pane).display !== "none") return null;
    return { width: Math.round(titles.getBoundingClientRect().width) };
  })()`, { describe: 'the list layout to hide the reading pane' });
  assert(list.width > 600, `the title column is only ${list.width}px wide in list layout`);
});

flow('theme survives a reload', async (browser) => {
  await openReader(browser);
  await browser.evaluate('NEWSBLUR.reader.switch_theme("dark")');
  // The theme crossfades for a second (media/css/reader/dark/01-base.css), so
  // wait for the painted colour rather than for the class alone.
  const dark = await browser.waitFor(`(() => {
    if (!document.body.classList.contains("NB-dark")) return null;
    const colour = getComputedStyle(document.body).backgroundColor;
    const [r, g, b] = colour.match(/\\d+/g).map(Number);
    return r + g + b < 200 ? colour : null;
  })()`, { describe: 'the dark theme to paint', timeout: 8000 });
  assert(/^rgb/.test(dark), `unexpected dark background: ${dark}`);

  await browser.navigate(READER_URL);
  await browser.waitFor('document.body && document.body.classList.contains("NB-is-authenticated")', {
    describe: 'the reader after reload',
  });
  await browser.waitFor('document.body.classList.contains("NB-dark")', {
    describe: 'the dark theme after a reload (see apps/profile/preferences.py)',
  });

  await browser.evaluate('NEWSBLUR.reader.switch_theme("light")');
  await browser.waitFor('!document.body.classList.contains("NB-dark")', { describe: 'the light theme' });
});

// The dark stylesheet is a separate 3,000 line layer over the reader. A rule
// that is deleted there does not fail any Python test, so paint the surfaces
// that share those selectors and assert they stay dark and legible.
flow('dark theme keeps reader and dialogs legible', async (browser) => {
  await openReader(browser);
  await browser.evaluate('NEWSBLUR.reader.switch_theme("dark")');
  await browser.waitFor(`(() => {
    if (!document.body.classList.contains("NB-dark")) return false;
    const colour = getComputedStyle(document.body).backgroundColor;
    const [r, g, b] = colour.match(/\\d+/g).map(Number);
    return r + g + b < 200;
  })()`, { describe: 'the dark reader to paint', timeout: 8000 });
  // The theme crossfades for a second (media/css/reader/dark/01-base.css).
  await sleep(1200);

  const reader = await browser.evaluate(`(() => {
    const read = (selector) => {
      const node = document.querySelector(selector);
      if (!node) return null;
      const style = getComputedStyle(node);
      return { background: style.backgroundColor, colour: style.color };
    };
    return {
      body: read("body"),
      feedList: read("#feed_list"),
      titles: read("#story_titles"),
      story: read("#story_pane"),
    };
  })()`);
  assert(luma(reader.body.background) < 120, `the dark reader body is ${reader.body.background}`);
  assert(luma(reader.feedList.background) < 140, `the dark feed list is ${reader.feedList.background}`);
  assert(luma(reader.body.colour) > 140, `the dark reader text is ${reader.body.colour}`);
  await browser.screenshot('dark-reader');

  await browser.evaluate('NEWSBLUR.reader.open_preferences_modal()');
  await browser.waitFor('document.querySelector(".simplemodal-container")', {
    describe: 'the preferences modal in dark mode',
  });
  await sleep(600);
  const modal = await browser.evaluate(`(() => {
    const dialog = document.querySelector(".simplemodal-container");
    const title = dialog.querySelector(".NB-modal-title");
    const read = (node) => {
      if (!node) return null;
      const style = getComputedStyle(node);
      return { background: style.backgroundColor, colour: style.color };
    };
    return { dialog: read(dialog), title: read(title) };
  })()`);
  assert(luma(modal.dialog.background) < 100, `the dark dialog is ${modal.dialog.background}`);
  assert(luma(modal.dialog.colour) > 140, `the dark dialog text is ${modal.dialog.colour}`);
  assert(luma(modal.title.colour) > 140, `the dark dialog title is ${modal.title.colour}`);
  await browser.screenshot('dark-preferences');
  await browser.evaluate('$.modal.close()');
  await browser.waitFor('!document.querySelector(".simplemodal-container")', {
    describe: 'the preferences modal to close',
  });

  await browser.evaluate('NEWSBLUR.reader.open_add_feed_modal()');
  await browser.waitFor('document.querySelector(".NB-add-popover-container")', {
    describe: 'the add feed popover in dark mode',
  });
  await sleep(400);
  const popover = await browser.evaluate(`(() => {
    const node = document.querySelector(".NB-add-popover-container");
    const style = getComputedStyle(node);
    return { background: style.backgroundColor, colour: style.color };
  })()`);
  assert(luma(popover.background) < 100, `the dark add feed popover is ${popover.background}`);
  assert(luma(popover.colour) > 140, `the dark add feed text is ${popover.colour}`);
  await browser.screenshot('dark-add-feed');
  await browser.evaluate('NEWSBLUR.add_feed.close()');

  await browser.evaluate('NEWSBLUR.reader.switch_story_layout("split")');
  await browser.waitFor('getComputedStyle(document.querySelector("#story_pane")).display !== "none"', {
    describe: 'the dark split layout',
  });
  await sleep(400);
  await browser.screenshot('dark-split');

  await browser.setViewport(390, 844, true);
  await browser.navigate(READER_URL);
  await browser.waitFor('document.body && document.body.classList.contains("NB-is-authenticated")', {
    describe: 'the mobile reader',
  });
  await browser.evaluate('NEWSBLUR.reader.switch_theme("dark")');
  await browser.waitFor('document.body.classList.contains("NB-dark")', { describe: 'the mobile dark theme' });
  await browser.evaluate('NEWSBLUR.reader.switch_story_layout("list")');
  await sleep(400);
  await browser.screenshot('dark-mobile');
  await browser.setViewport(1440, 900, false);

  await browser.evaluate('NEWSBLUR.reader.switch_theme("light")');
  await browser.waitFor('!document.body.classList.contains("NB-dark")', { describe: 'the light theme' });
});

// The installable shell is an enhancement, but its failure modes are silent:
// a worker that never activates, a cache that misses a bundle, or a navigation
// that shows a blank page instead of the offline shell. Drive the real browser
// through install, a controlled reload, and an offline navigation.
flow('installable shell registers and falls back offline', async (browser) => {
  const pwaUrl = `${AUTOLOGIN_ENDPOINT}?next=${encodeURIComponent('/reader/?pwa=1')}`;
  await browser.navigate(pwaUrl);
  await browser.waitFor('document.body && document.body.classList.contains("NB-is-authenticated")', {
    describe: 'the reader to sign in for the PWA check',
  });
  await browser.waitFor(
    'navigator.serviceWorker.ready.then((registration) => Boolean(registration.active))',
    { describe: 'the service worker to activate', timeout: 30000 },
  );
  await browser.waitFor(
    'caches.keys().then((names) => names.some((name) => name.indexOf("newsblur-shell-") === 0))',
    { describe: 'the shell cache to be created', timeout: 30000 },
  );

  const cached = await browser.evaluate(`caches.keys().then(async (names) => {
    const name = names.find((entry) => entry.indexOf("newsblur-shell-") === 0);
    const cache = await caches.open(name);
    const requests = await cache.keys();
    return requests.map((request) => new URL(request.url).pathname);
  })`);
  assert(cached.some((path) => path.indexOf('/static/css/common.') === 0), 'common CSS is not precached');
  assert(cached.some((path) => path.indexOf('/static/js/common.') === 0), 'common JS is not precached');
  assert(cached.includes('/offline'), 'the offline shell is not precached');

  // Reload once so clients.claim() takes effect for this page.
  await browser.navigate(`${BASE_URL}/reader/`);
  await browser.waitFor('navigator.serviceWorker.controller !== null', {
    describe: 'the service worker to control the reader',
  });

  // A real HTTP error is not an offline state. If the worker treats every
  // non-OK response as a network failure, a missing page tells the reader to
  // check a connection that is working.
  await browser.navigate(`${BASE_URL}/pwa-404-probe-${Date.now()}/`);
  await browser.waitFor('document.title.indexOf("Page not found") === 0 || document.title.indexOf("404") === 0', {
    describe: 'the 404 page to pass through the worker',
    timeout: 15000,
  });
  assert(
    await browser.evaluate('document.querySelector(".NB-offline") === null'),
    'a 404 was replaced with the offline shell',
  );

  // A navigation that redirects must keep working while the worker controls
  // the page. The autologin route is a deterministic same-origin 302, so this
  // catches a worker that mistakes an opaqueredirect for a network failure.
  await browser.navigate(`${AUTOLOGIN_ENDPOINT}?next=${encodeURIComponent('/reader/')}`);
  await browser.waitFor('document.body && document.body.classList.contains("NB-is-authenticated")', {
    describe: 'the reader after a redirect through the service worker',
  });
  const redirected_path = await browser.evaluate('location.pathname');
  assert(redirected_path === '/reader/' || redirected_path === '/', `redirect ended at ${redirected_path}`);

  // Only a rejected fetch should show the offline shell. DevTools offline
  // emulation does not fail the service worker's own fetch, so block the probe
  // URL at the network layer instead. That makes the worker's fetch reject the
  // same way an unreachable network does.
  await browser.blockUrls(['*pwa-offline-probe*']);
  try {
    await browser.navigate(`${BASE_URL}/pwa-offline-probe-${Date.now()}/`);
    await browser.waitFor('document.querySelector(".NB-offline")', {
      describe: 'the offline shell when the network is unavailable',
      timeout: 15000,
    });
    const radius = await browser.evaluate(
      'getComputedStyle(document.querySelector(".NB-offline")).borderRadius',
    );
    assert(radius === '18px', `offline shell CSS did not load (border-radius ${radius})`);
  } finally {
    await browser.blockUrls([]);
  }

  await browser.navigate(`${BASE_URL}/reader/`);
  await browser.waitFor('document.body && document.body.classList.contains("NB-is-authenticated")', {
    describe: 'the reader after the offline shell',
  });
});

flow('add feed popover opens without the removed chosen plugin', async (browser) => {
  await openReader(browser);
  await browser.evaluate('NEWSBLUR.reader.open_add_feed_modal()');
  await browser.waitFor('document.querySelectorAll(".NB-add-popover-container .NB-add-url").length > 0', {
    describe: 'the add feed popover',
  });
  const input = await browser.evaluate(`(() => {
    const field = document.querySelector('.NB-add-url');
    return { tag: field.tagName, autocomplete: field.getAttribute('autocomplete') };
  })()`);
  assert(input.tag === 'INPUT', `add feed field is ${input.tag}, not an input`);
  await browser.evaluate('NEWSBLUR.add_feed.close()');
  await browser.waitFor('document.querySelector(".NB-add-popover-container") === null', {
    describe: 'the add feed popover to close',
  });
});

flow('preferences modal opens and closes', async (browser) => {
  await openReader(browser);
  await browser.evaluate(`(() => {
    const trigger = document.querySelector("#feed_list li.feed .feed_title");
    trigger.tabIndex = 0;
    trigger.focus();
    NEWSBLUR.reader.open_preferences_modal();
  })()`);
  await browser.waitFor('Boolean(document.querySelector(".simplemodal-container"))', {
    describe: 'the preferences modal',
  });
  await browser.waitFor('(() => { const dialog = document.querySelector(".simplemodal-container"); return Boolean(dialog && dialog.contains(document.activeElement)); })()', {
    describe: 'focus inside the preferences modal',
  });

  const opened = await browser.evaluate(`(() => {
    const dialog = document.querySelector(".simplemodal-container");
    const labelledby = dialog.getAttribute("aria-labelledby");
    const label = labelledby && document.getElementById(labelledby);
    return {
      modal: dialog.getAttribute("aria-modal"),
      label: label ? label.textContent.trim() : "",
      focusInside: dialog.contains(document.activeElement),
      readerInert: Boolean(document.querySelector("#feed_list").closest("[inert]")),
    };
  })()`);
  assert(opened.modal === 'true', 'the dialog is missing aria-modal="true": ' + JSON.stringify(opened));
  assert(opened.label.length > 0, 'the dialog has no accessible name');
  assert(opened.focusInside, 'focus did not move into the dialog');
  assert(opened.readerInert === true, 'the page behind the dialog is still reachable');

  await browser.evaluate('$.modal.close()');
  await browser.waitFor('!document.querySelector(".simplemodal-container")', {
    describe: 'the preferences modal to close',
  });

  const closed = await browser.evaluate(`(() => {
    const trigger = document.querySelector("#feed_list li.feed .feed_title");
    const active = document.activeElement;
    return {
      focusRestored: active === trigger || Boolean(active && active.closest && active.closest('#feed_list')),
      readerInert: Boolean(document.querySelector("#feed_list").closest("[inert]")),
    };
  })()`);
  assert(closed.focusRestored, 'focus did not return to the control that opened the dialog');
  assert(closed.readerInert === false, 'the page behind the dialog is still inert');
});

if (process.env.SMOKE_R18 === '1') {
  flow('digest preview snapshots a selection and marks the rail', async (browser) => {
    await browser.navigate(`${BASE_URL}/digest`);
    await browser.waitFor('document.querySelector(".NB-digest-picker")', {
      describe: 'the digest picker',
    });
    await browser.waitFor('document.querySelector(".NB-digest-feed")', {
      describe: 'a digest feed row',
    });
    await browser.evaluate('document.querySelector(".NB-digest-feed").click()');
    await browser.waitFor('document.querySelector(".NB-digest-generate")', {
      describe: 'the preview button',
    });
    await browser.evaluate('document.querySelector(".NB-digest-generate").click()');
    await browser.waitFor('document.querySelector(".NB-digest-preview-stats")', {
      describe: 'the structured preview',
    });
    const state = await browser.evaluate(`(() => {
      const active = document.querySelector('#NB-rail .NB-rail-item.NB-active');
      const view = NEWSBLUR.app && NEWSBLUR.app.ai_digest;
      return {
        rail: active && active.getAttribute('data-rail-action'),
        aria: active && active.getAttribute('aria-current'),
        token: Boolean(view && view.preview_token),
        stats: document.querySelector('.NB-digest-preview-stats').innerText,
        snapshot: document.querySelector('.NB-digest-snapshot-note') && document.querySelector('.NB-digest-snapshot-note').innerText,
      };
    })()`);
    assert(state.rail === 'digest', `digest rail is not active: ${state.rail}`);
    assert(state.aria === 'page', 'digest rail lacks aria-current=page');
    assert(state.token, 'preview did not return a bounded snapshot token');
    assert(/Picked|已选/.test(state.stats), 'preview stats are missing');
    assert(/Preview snapshot|预览快照/.test(state.snapshot || ''), 'preview snapshot note is missing');
  });

  flow('briefs history tab and saved knowledge are reachable', async (browser) => {
    await browser.navigate(`${BASE_URL}/reader/briefs/?tab=history`);
    await browser.waitFor('document.querySelector("#NB-briefs-history")', {
      describe: 'the history tab panel',
    });
    const briefs = await browser.evaluate(`(() => ({
      panel: Boolean(document.querySelector('#NB-briefs-history')),
      current: document.querySelector('#NB-rail .NB-rail-item.NB-active')?.getAttribute('data-rail-action'),
      tab: document.querySelector('.NB-briefs-tabs a[aria-current="page"]')?.getAttribute('href'),
    }))()`);
    assert(briefs.panel, 'history panel is missing');
    assert(briefs.current === 'briefs', `briefs rail is not active: ${briefs.current}`);
    assert(/tab=history/.test(briefs.tab || ''), `history tab is not selected: ${briefs.tab}`);

    await browser.navigate(`${BASE_URL}/saved`);
    await browser.waitFor('document.body.innerText.includes("Grid stable after the storm")', {
      describe: 'the seeded saved story',
    });
    assert(STORY_HASH, 'SMOKE_STORY_HASH is required for the R18 knowledge flow');
    const knowledge = await browser.evaluate(`fetch('/reader/knowledge/highlights?story_hash=' + encodeURIComponent(${JSON.stringify(STORY_HASH)})).then((r) => r.json())`);
    assert(knowledge.code === 1 && knowledge.highlights.some((item) => item.note === 'Check the substation count later.'), 'saved highlight note is not exposed by the knowledge API');
  });
}

async function startDigestGeneration(browser, hours) {
  await browser.navigate(`${BASE_URL}/digest`);
  await browser.waitFor('document.querySelector(".NB-digest-picker")', {
    describe: 'the digest picker',
  });
  if (hours) {
    await browser.evaluate(`document.querySelector('.NB-digest-window[data-hours="${hours}"]').click()`);
    await browser.waitFor('document.querySelector(".NB-digest-feed")', {
      describe: 'a digest feed row',
    });
  }
  await browser.waitFor('document.querySelector(".NB-digest-feed")', {
    describe: 'a digest feed row',
  });
  await browser.evaluate(`(() => {
    const row = document.querySelector('.NB-digest-feed');
    if (row && !row.classList.contains('NB-selected')) row.click();
  })()`);
  await browser.waitFor('document.querySelector(".NB-digest-generate")', {
    describe: 'the preview button',
  });
  await browser.evaluate('document.querySelector(".NB-digest-generate").click()');
  await browser.waitFor('document.querySelector(".NB-digest-preview-stats")', {
    describe: 'the digest preview stats',
  });
}

if (process.env.SMOKE_R19_STREAM === '1') {
  flow('digest streams live text, resumes after reload and cancels', async (browser) => {
    await startDigestGeneration(browser);
    await browser.evaluate(`(() => {
      const p = NEWSBLUR.ReaderAIDigest.prototype;
      if (p.__smokePatched) return;
      p.__smokePatched = true;
      const original = p.set_stream_text;
      p.set_stream_text = function (text) {
        if (text) window.__r19SawStreamText = true;
        return original.apply(this, arguments);
      };
    })()`);
    await browser.evaluate('document.querySelector(".NB-digest-generate").click()');
    await browser.waitFor('document.querySelector(".NB-digest-state")', {
      describe: 'the completed digest',
      timeout: 25000,
    });
    const completed = await browser.evaluate(`(() => {
      const view = NEWSBLUR.app.ai_digest;
      const result = view && view.result;
      return {
        streamed: Boolean(window.__r19SawStreamText),
        state: document.querySelector('.NB-digest-state').innerText,
        digestId: result && result.id,
        sent: result && result.options && result.options.sent,
        audit: result && result.options && result.options.citation_audit,
        active: localStorage.getItem('nb-digest-active-job:' + ((NEWSBLUR.Globals && NEWSBLUR.Globals.user_id) || 'anonymous')),
        status: document.querySelector('.NB-digest-status').innerText,
      };
    })()`);
    assert(completed.streamed, 'live stream text was never rendered');
    assert(/Completed|已完成/.test(completed.state), 'the digest did not finish: ' + completed.state);
    assert(completed.digestId, 'the digest id is missing');
    assert(completed.sent && completed.sent.sent_count > 0, 'streamed digest did not persist sent stories');
    assert(completed.audit, 'streamed digest did not persist citation audit');
    assert(completed.active === null, 'the active job was not cleared');

    // Reload in the middle of a slow stream: the page must reconnect to the
    // background task instead of starting another provider request.
    await startDigestGeneration(browser, 24);
    await browser.evaluate('document.querySelector(".NB-digest-generate").click()');
    await browser.waitFor('document.querySelector(".NB-digest-stream-text") && document.querySelector(".NB-digest-stream-text").innerText.length > 0', {
      describe: 'live text before reload',
    });
    await browser.navigate(`${BASE_URL}/digest`);
    await browser.waitFor('document.querySelector(".NB-digest-state")', {
      describe: 'the resumed digest',
      timeout: 25000,
    });
    const resumed = await browser.evaluate(`(() => ({
      status: document.querySelector('.NB-digest-status').innerText,
      state: document.querySelector('.NB-digest-state').innerText,
      active: localStorage.getItem('nb-digest-active-job:' + ((NEWSBLUR.Globals && NEWSBLUR.Globals.user_id) || 'anonymous')),
    }))()`);
    assert(/Completed|已完成/.test(resumed.state), 'the resumed digest did not finish: ' + resumed.state);
    assert(resumed.active === null, 'the resumed job left active state behind');

    await startDigestGeneration(browser, 72);
    await browser.evaluate('document.querySelector(".NB-digest-generate").click()');
    await browser.waitFor('document.querySelector(".NB-digest-stream-text") && document.querySelector(".NB-digest-stream-text").innerText.length > 0', {
      describe: 'the streaming digest before cancel',
    });
    await browser.evaluate('document.querySelector(".NB-digest-generate").click()');
    await browser.waitFor('document.querySelector(".NB-digest-status") && /cancelled|已取消/i.test(document.querySelector(".NB-digest-status").innerText)', {
      describe: 'the cancelled digest status',
      timeout: 15000,
    });
    const cancelled = await browser.evaluate(`(() => ({
      status: document.querySelector('.NB-digest-status').innerText,
      active: localStorage.getItem('nb-digest-active-job:' + ((NEWSBLUR.Globals && NEWSBLUR.Globals.user_id) || 'anonymous')),
    }))()`);
    assert(/cancelled|已取消/i.test(cancelled.status), 'cancel did not reach the UI: ' + cancelled.status);
    assert(cancelled.active === null, 'cancel left the active job behind');
  });
}

if (process.env.SMOKE_R19 === '1') {
  flow('knowledge workspace searches, saves a note and adds a tag', async (browser) => {
    await browser.navigate(`${BASE_URL}/saved/knowledge`);
    await browser.waitFor('document.querySelector(".NB-knowledge-item")', {
      describe: 'the knowledge workspace item',
    });
    const initial = await browser.evaluate(`(() => ({
      text: document.querySelector('.NB-knowledge-item').innerText,
      anchored: document.querySelector('.NB-knowledge-anchor-state').innerText,
      count: document.querySelector('#NB-knowledge-count').innerText,
    }))()`);
    assert(/Engineers restored two substations/.test(initial.text), 'seeded highlight quote is missing');
    assert(/Original position saved|已保存原始位置/.test(initial.anchored), 'anchored state is missing: ' + initial.anchored);
    assert(/2 saved|已保存 2 项/.test(initial.count), 'knowledge count is wrong: ' + initial.count);

    await browser.evaluate(`(() => {
      const input = document.querySelector('#NB-knowledge-search');
      input.value = 'substation';
      input.dispatchEvent(new Event('input', { bubbles: true }));
    })()`);
    await browser.waitFor('document.querySelector(".NB-knowledge-item")', {
      describe: 'the filtered knowledge item',
    });
    await browser.evaluate(`(() => {
      const input = document.querySelector('#NB-knowledge-search');
      input.value = '';
      input.dispatchEvent(new Event('input', { bubbles: true }));
    })()`);
    await sleep(500);
    await browser.evaluate('document.querySelector(".NB-knowledge-edit-toggle").click()');
    await browser.waitFor('document.querySelector(".NB-knowledge-editor") && !document.querySelector(".NB-knowledge-editor").hidden', {
      describe: 'the opened knowledge editor',
    });
    await browser.waitFor('document.querySelector(".NB-knowledge-note")', {
      describe: 'the article note field',
    });
    await browser.evaluate(`(() => {
      const note = document.querySelector('.NB-knowledge-note');
      note.value = 'Smoke note from the knowledge workspace.';
      document.querySelector('.NB-knowledge-note-save').click();
    })()`);
    await browser.waitFor('document.querySelector(".NB-knowledge-feedback")', {
      describe: 'the saved note feedback',
    });
    await browser.evaluate(`(() => {
      const tag = document.querySelector('.NB-knowledge-tag-input');
      tag.value = 'smoke-tag';
      document.querySelector('.NB-knowledge-tag-add').click();
    })()`);
    await browser.waitFor('document.body.innerText.includes("smoke-tag")', {
      describe: 'the new tag in the workspace',
    });
    const saved = await browser.evaluate(`fetch('/reader/knowledge/library').then((r) => r.json())`);
    assert(saved.code === 1 && saved.items[0].note === 'Smoke note from the knowledge workspace.', 'saved article note is missing from the library API');
    assert(saved.items[0].tags.includes('smoke-tag'), 'saved tag is missing from the library API');
  });
}

if (process.env.SMOKE_R20 === '1') {
  flow('unified search finds a saved highlight and locates it in the article', async (browser) => {
    await browser.navigate(`${BASE_URL}/search/?q=substations&scope=saved`);
    await browser.waitFor('document.querySelector(".NB-search-result")', {
      describe: 'a saved search result',
    });
    const found = await browser.evaluate(`(() => ({
      text: document.querySelector('.NB-search-results').innerText,
      locate: document.querySelector('.NB-search-locate') && document.querySelector('.NB-search-locate').getAttribute('href'),
      api: fetch('/reader/search?q=substations&scope=saved').then((r) => r.json()),
    }))()`);
    const api = await browser.evaluate('fetch("/reader/search?q=substations&scope=saved").then((r) => r.json())');
    assert(api.ai_calls === 0, 'search called an AI provider: ' + api.ai_calls);
    assert(api.results && api.results.length > 0, 'search API returned no saved results');
    assert(found.text.includes('Engineers restored two substations'), 'saved highlight evidence is missing: ' + found.text);
    assert(found.locate && found.locate.includes('highlight='), 'locate link is missing a highlight id: ' + found.locate);
    await browser.evaluate('document.querySelector(".NB-search-locate").click()');
    await browser.waitFor('document.querySelector(".NB-highlight-focus")', {
      describe: 'the located highlight in the article',
      timeout: 15000,
    });
    const located = await browser.evaluate(`(() => ({
      url: location.href,
      focus: Boolean(document.querySelector('.NB-highlight-focus')),
      text: document.querySelector('.NB-highlight-focus') && document.querySelector('.NB-highlight-focus').innerText,
    }))()`);
    assert(located.focus && /substations/i.test(located.text || ''), 'the saved highlight did not locate: ' + JSON.stringify(located));
    assert(/highlight=r18-smoke-highlight/.test(located.url), 'the article URL lost the highlight id: ' + located.url);

    await browser.navigate(`${BASE_URL}/search/?q=grid&scope=articles`);
    await browser.waitFor('document.querySelector(".NB-search-result")', {
      describe: 'an article search result',
    });
    const articles = await browser.evaluate(`document.querySelector('.NB-search-results').innerText`);
    assert(articles.includes('Grid stable after the storm'), 'article search missed the seeded story: ' + articles);

    await browser.navigate(`${BASE_URL}/search/?q=removed&scope=saved`);
    await browser.waitFor('document.querySelector(".NB-search-locate")', {
      describe: 'the orphaned saved quote result',
    });
    await browser.evaluate('document.querySelector(".NB-search-locate").click()');
    await browser.waitFor('document.querySelector(".NB-highlight-notice")', {
      describe: 'the saved-quote notice on the changed article',
      timeout: 15000,
    });
    const orphan = await browser.evaluate('document.querySelector(".NB-highlight-notice").innerText');
    assert(orphan.includes('This sentence was removed from the article.'), 'the orphaned quote is missing from the notice: ' + orphan);
  });

  flow('a story link keeps the requested story selected', async (browser) => {
    await browser.navigate(`${BASE_URL}/site/1/?story=1%3Acc1521`);
    await browser.waitFor('NEWSBLUR.reader && NEWSBLUR.reader.active_story && NEWSBLUR.reader.active_story.get("story_hash") === "1:cc1521"', {
      describe: 'the story named in the URL',
      timeout: 15000,
    });
    const selected = await browser.evaluate('NEWSBLUR.reader.active_story.get("story_hash")');
    assert(selected === '1:cc1521', 'the URL story was replaced by the default story: ' + selected);
  });

  flow('fast digest preview is bounded and generation collapses its settings', async (browser) => {
    await browser.navigate(`${BASE_URL}/digest`);
    await browser.waitFor('document.querySelector(".NB-digest-picker")', {
      describe: 'the digest picker',
    });
    await browser.waitFor('document.querySelector(".NB-digest-feed")', {
      describe: 'a digest feed row',
    });
    await browser.evaluate(`(() => {
      const row = document.querySelector('.NB-digest-feed');
      if (row && !row.classList.contains('NB-selected')) row.click();
      const depth = document.querySelector('.NB-digest-depth');
      depth.value = 'fast';
      depth.dispatchEvent(new Event('change', { bubbles: true }));
    })()`);
    await browser.waitFor('document.querySelector(".NB-digest-generate")', {
      describe: 'the preview button',
    });
    await browser.evaluate('document.querySelector(".NB-digest-generate").click()');
    await browser.waitFor('document.querySelector(".NB-digest-fast-note")', {
      describe: 'the fast coverage note',
    });
    const preview = await browser.evaluate(`(() => ({
      note: document.querySelector('.NB-digest-fast-note').innerText,
      stats: document.querySelector('.NB-digest-preview-stats').innerText,
    }))()`);
    assert(/Fast overview reads \d+ of \d+ readable stories|快速概览会从 \d+ 条可读文章中选取 \d+ 条/.test(preview.note), 'fast coverage is not explained: ' + preview.note);
    assert(/Mode|模式/.test(preview.stats), 'the preview does not show the selected mode: ' + preview.stats);
    await browser.evaluate('document.querySelector(".NB-digest-generate").click()');
    await browser.waitFor('document.querySelector(".NB-digest-running")', {
      describe: 'the collapsed running state',
    });
    const running = await browser.evaluate(`(() => ({
      toggle: Boolean(document.querySelector('.NB-digest-config-toggle')),
      picker: document.querySelector('.NB-digest-picker') && getComputedStyle(document.querySelector('.NB-digest-picker')).display,
      status: document.querySelector('.NB-digest-status') && document.querySelector('.NB-digest-status').innerText,
    }))()`);
    assert(running.toggle, 'the settings toggle is missing while generating');
    assert(running.picker === 'none', 'the picker is still expanded while generating');
    await browser.waitFor('document.querySelector(".NB-digest-state")', {
      describe: 'the fast digest result',
      timeout: 25000,
    });
    const result = await browser.evaluate(`(() => ({
      state: document.querySelector('.NB-digest-state').innerText,
      mode: document.querySelector('.NB-digest-mode-chip') && document.querySelector('.NB-digest-mode-chip').innerText,
      running: Boolean(document.querySelector('.NB-digest-running')),
    }))()`);
    assert(/Completed|已完成/.test(result.state), 'the fast digest did not complete: ' + result.state);
    assert(/Fast overview|快速概览/.test(result.mode || ''), 'the result does not show Fast overview: ' + result.mode);
    assert(!result.running, 'the running state was not cleared after completion');
  });
}

if (process.env.SMOKE_R21 === '1') {
  flow('selected documents research streams a cited answer and accepts a follow-up', async (browser) => {
    await browser.navigate(`${BASE_URL}/search/?q=substations&scope=saved`);
    await browser.waitFor('document.querySelector(".NB-search-result")', {
      describe: 'a saved document to select',
    });
    await browser.evaluate('document.querySelector(".NB-search-check").click()');
    await browser.evaluate('document.getElementById("NB-search-ask-open").click()');
    await browser.waitFor('!document.getElementById("NB-research-panel").hidden', {
      describe: 'the research panel',
    });
    await browser.evaluate(`(() => {
      const notes = document.getElementById('NB-research-notes');
      if (notes && !notes.checked) notes.click();
      document.getElementById('NB-research-question').value = 'What do these documents say about the substation?';
      document.getElementById('NB-research-submit').click();
    })()`);
    await browser.waitFor('(document.getElementById("NB-research-status").textContent || "").match(/Completed|Partial|failed|error|已完成|部分|失败|错误/i)', {
      describe: 'the first research answer',
      timeout: 60000,
    });
    const first = await browser.evaluate(`(() => ({
      answer: document.getElementById('NB-research-answer').innerText,
      citations: document.querySelectorAll('.NB-research-citation').length,
      sources: document.querySelectorAll('#NB-research-sources li').length,
      sourceText: document.getElementById('NB-research-sources').innerText,
      status: document.getElementById('NB-research-status').innerText,
      url: location.href,
    }))()`);
    assert(/Completed|已完成/.test(first.status), 'research did not complete: ' + first.status);
    assert(/\[1\]/.test(first.answer) && first.citations > 0, 'research answer has no linked citation: ' + first.answer);
    assert(first.sources > 0, 'research answer listed no validated sources');
    assert(/Personal note included|包含个人笔记|已包含个人笔记/.test(first.sourceText), 'opt-in personal note was not marked in the sources: ' + first.sourceText);
    assert(/research=\d+/.test(first.url), 'research id is missing from the URL: ' + first.url);
    const firstId = first.url.match(/research=(\d+)/)[1];

    await browser.evaluate(`(() => {
      document.getElementById('NB-research-question').value = 'What did the operator say specifically?';
      document.getElementById('NB-research-submit').click();
    })()`);
    await browser.waitFor(`location.search.includes('research=') && location.search.match(/research=(\\d+)/)[1] !== '${firstId}' && /Completed|Partial|已完成|部分/.test(document.getElementById('NB-research-status').textContent || '')`, {
      describe: 'the follow-up answer',
      timeout: 60000,
    });
    const follow = await browser.evaluate(`(() => ({
      label: document.getElementById('NB-research-question-label').innerText,
      sources: document.querySelectorAll('#NB-research-sources li').length,
      history: document.querySelectorAll('.NB-research-history-row').length,
    }))()`);
    assert(/Follow up|追问/.test(follow.label), 'follow-up mode did not keep the parent selection: ' + follow.label);
    assert(follow.sources > 0, 'follow-up answer listed no sources');
    assert(follow.history >= 2, 'research history did not record both answers: ' + follow.history);

    await browser.setViewport(390, 844, false);
    await sleep(300);
    const mobile = await browser.evaluate('document.documentElement.scrollWidth - window.innerWidth');
    assert(mobile <= 1, 'research panel overflows a 390px viewport: ' + mobile);
  });
}

if (process.env.SMOKE_R22 === '1') {
  flow('following a search topic opens new-topic controls and prefills its incremental brief', async (browser) => {
    await browser.navigate(`${BASE_URL}/search/?q=grid&scope=saved`);
    await browser.waitFor('document.querySelector(".NB-search-result")', {
      describe: 'a saved search result before following',
    });
    await browser.evaluate('document.getElementById("NB-search-follow").click()');
    await browser.waitFor('!document.getElementById("NB-search-follow-panel").hidden', {
      describe: 'the follow-topic panel',
    });
    await browser.evaluate(`(() => {
      const name = document.getElementById('NB-search-follow-name');
      name.value = 'Smoke R22 topic';
      const confirm = document.getElementById('NB-search-follow-confirm');
      const wrap = document.getElementById('NB-search-follow-confirm-wrap');
      if (confirm && wrap && !wrap.hidden && !confirm.checked) confirm.click();
      document.getElementById('NB-search-follow-save').click();
    })()`);
    await browser.waitFor('document.querySelector(".NB-topic-results-dialog") && document.querySelector(".NB-topic-research-check")', {
      describe: 'the saved topic dialog with a result',
    });
    const topic = await browser.evaluate(`(() => {
      const dialog = document.querySelector('.NB-topic-results-dialog');
      const brief = dialog.querySelector('.NB-topic-brief');
      const params = brief ? new URL(brief.getAttribute('href'), location.origin).searchParams : null;
      return {
        newBar: (dialog.querySelector('.NB-topic-new-bar') || {}).innerText || '',
        briefHref: brief ? brief.getAttribute('href') : '',
        topicId: params ? params.get('topic_id') : '',
        checks: dialog.querySelectorAll('.NB-topic-research-check').length,
        eventButtons: dialog.querySelectorAll('.NB-topic-event-open').length,
      };
    })()`);
    assert(/No new stories since you last looked|自上次查看以来没有新文章/.test(topic.newBar), 'a first topic view should have an explicit baseline: ' + topic.newBar);
    assert(topic.topicId && /new=1/.test(topic.briefHref), 'topic brief link did not carry new=1 and topic_id: ' + topic.briefHref);
    assert(topic.checks >= 1, 'topic results have no research selection controls');
    await clickTarget(browser, 'document.querySelector(".NB-topic-research-check")', 'the topic story checkbox');
    await browser.evaluate('document.querySelector(".NB-topic-research").click()');
    await browser.waitFor('location.pathname.indexOf("/search") === 0 && /[?&]hashes=/.test(location.search) && document.querySelector(".NB-search-result")', {
      describe: 'the search page preselected from a topic',
    });
    const selected = await browser.evaluate(`(() => ({
      url: location.href,
      selected: document.querySelectorAll('.NB-search-check:checked').length,
      hasPanel: Boolean(document.querySelector('.NB-search-follow-panel')),
    }))()`);
    assert(/[?&]selected=/.test(selected.url), 'topic research redirect lost the selected hash list: ' + selected.url);
    assert(selected.selected >= 1, 'topic research redirect did not preselect the visible document');

    await browser.navigate(`${BASE_URL}${topic.briefHref}`);
    await browser.waitFor('document.querySelector(".NB-brief-dialog") && !document.querySelector(".NB-brief-form").hidden && document.querySelector("select[name=topic_id]") && document.querySelector("select[name=topic_id]").value', {
      describe: 'the brief form opened from a topic with its topic loaded',
    });
    const brief = await browser.evaluate(`(() => {
      const form = document.querySelector('.NB-brief-form');
      const scope = form.querySelector('select[name=scope_kind]');
      const topicSelect = form.querySelector('select[name=topic_id]');
      const hint = form.querySelector('.NB-brief-form-hint');
      return {
        scope: scope ? scope.value : '',
        topicId: topicSelect ? topicSelect.value : '',
        name: form.querySelector('input[name=name]') ? form.querySelector('input[name=name]').value : '',
        hint: hint ? hint.innerText : '',
        active: form.querySelector('input[name=active]') ? form.querySelector('input[name=active]').checked : null,
      };
    })()`);
    assert(brief.scope === 'topic', 'brief prefill did not select topic scope: ' + JSON.stringify(brief));
    assert(brief.topicId === topic.topicId, 'brief prefill did not select the followed topic: ' + JSON.stringify(brief));
    assert(brief.name && /Smoke R22 topic/.test(brief.name), 'brief prefill did not carry the topic name: ' + brief.name);
    assert(/starts paused|暂停状态/i.test(brief.hint), 'brief prefill did not explain that it starts paused: ' + brief.hint);
    assert(brief.active !== true, 'topic brief prefill unexpectedly enabled a schedule');
  });
}

if (process.env.SMOKE_R23 === '1') {
  flow('R23 mobile topic new bar is visible and reachable at 390px and 320px', async (browser) => {
    await browser.setViewport(390, 844, false);
    await resetReaderSession(browser);
    await browser.waitFor(`Array.from(document.querySelectorAll('.NB-saved-searches-row')).some((row) => /Smoke R23 topic/.test(row.innerText))`, {
      describe: 'the seeded R23 topic on a narrow viewport',
    });
    await clickTarget(browser, 'document.querySelector(".NB-toolbar-sidebar-toggle")', 'the reader sidebar toggle at 390px');
    await browser.waitFor(`Array.from(document.querySelectorAll('.NB-saved-searches-row')).some((row) => {
      if (!/Smoke R23 topic/.test(row.innerText)) return false;
      const rect = row.getBoundingClientRect();
      return rect.width > 0 && rect.height > 0 && rect.right > 0 && rect.left < innerWidth;
    })`, {
      describe: 'the seeded R23 topic after opening the mobile sidebar',
    });
    await clickTarget(browser, `Array.from(document.querySelectorAll('.NB-saved-searches-row')).find((node) => /Smoke R23 topic/.test(node.innerText))`, 'the topic row at 390px');
    await browser.waitFor(`document.querySelector('.NB-topic-results-dialog') && document.querySelector('.NB-topic-new-bar') && !document.querySelector('.NB-topic-new-bar').hidden && document.querySelector('.NB-topic-mark-seen')`, {
      describe: 'a visible topic new bar at 390px',
    });
    const measure = async (width) => browser.evaluate(`(() => {
      const button = document.querySelector('.NB-topic-mark-seen');
      button.scrollIntoView({ block: 'center' });
      const rect = button.getBoundingClientRect();
      const bar = document.querySelector('.NB-topic-new-bar');
      const dialog = document.querySelector('.NB-topic-results-dialog');
      return {
        width: innerWidth,
        buttonHeight: rect.height,
        buttonTop: rect.top,
        buttonBottom: rect.bottom,
        barHeight: bar.getBoundingClientRect().height,
        dialogWidth: dialog.getBoundingClientRect().width,
        overflow: document.documentElement.scrollWidth - innerWidth,
      };
    })()`);
    let layout = await measure(390);
    assert(layout.buttonHeight > 0 && layout.barHeight > 0, '390px topic new bar or mark-seen is not visible: ' + JSON.stringify(layout));
    assert(layout.buttonBottom <= 844 + 1 && layout.buttonTop >= -1, '390px mark-seen is outside the viewport: ' + JSON.stringify(layout));
    assert(layout.overflow <= 1, '390px topic dialog overflows horizontally: ' + JSON.stringify(layout));
    await browser.screenshot('r23-mobile-topic');
    await browser.setViewport(320, 720, false);
    await sleep(300);
    layout = await measure(320);
    assert(layout.buttonHeight > 0 && layout.barHeight > 0, '320px topic new bar or mark-seen is not visible: ' + JSON.stringify(layout));
    assert(layout.buttonBottom <= 720 + 1 && layout.buttonTop >= -1, '320px mark-seen is outside the viewport: ' + JSON.stringify(layout));
    assert(layout.overflow <= 1, '320px topic dialog overflows horizontally: ' + JSON.stringify(layout));
    await browser.setViewport(1440, 900, false);
    await closeModal(browser);
  });

  flow('R23 shows the topic new bar, marks the snapshot seen, and opens the archive export', async (browser) => {
    await resetReaderSession(browser);
    await browser.navigate(`${BASE_URL}/search/?topics=1`);
    await browser.waitFor(`Array.from(document.querySelectorAll('.NB-topic-open')).some((row) => /Smoke R23 topic/.test(row.innerText))`, {
      describe: 'the seeded R23 topic in the topics workspace',
    });
    await clickTarget(browser, `Array.from(document.querySelectorAll('.NB-topic-open')).find((node) => /Smoke R23 topic/.test(node.innerText))`, 'the R23 topic row');
    await browser.waitFor(`document.querySelector('.NB-topic-results-dialog') && document.querySelector('.NB-topic-new-bar') && !document.querySelector('.NB-topic-new-bar').hidden && document.querySelector('.NB-topic-mark-seen')`, {
      describe: 'a visible topic new bar with a mark-seen control',
    });
    const before = await browser.evaluate(`(() => {
      const bar = document.querySelector('.NB-topic-new-bar');
      const button = document.querySelector('.NB-topic-mark-seen');
      const rect = bar.getBoundingClientRect();
      const buttonRect = button ? button.getBoundingClientRect() : { height: 0 };
      return {
        hidden: bar.hidden,
        height: rect.height,
        text: bar.innerText,
        markVisible: buttonRect.height > 0,
        checks: document.querySelectorAll('.NB-topic-research-check').length,
      };
    })()`);
    assert(before.hidden === false && before.height > 0, 'topic new bar is present but not visible: ' + JSON.stringify(before));
    assert(/(^|\D)1 new|新增 1 篇/.test(before.text), 'seeded topic should report one new story: ' + before.text);
    assert(before.markVisible, 'topic mark-seen button is not clickable: ' + JSON.stringify(before));
    assert(before.checks >= 2, 'topic results need at least two selectable documents');
    await browser.screenshot('r23-topic-new-bar');

    await clickTarget(browser, 'document.querySelector(".NB-topic-mark-seen")', 'the topic mark-seen button');
    await browser.waitFor(`/No new stories since you last looked|自上次查看以来没有新文章/.test(document.querySelector('.NB-topic-new-bar').innerText) && document.querySelector('.NB-topic-marked')`, {
      describe: 'the snapshot-bound mark-seen completion',
    });

    await clickTarget(browser, 'document.querySelectorAll(".NB-topic-research-check")[0]', 'the first topic story checkbox');
    await clickTarget(browser, 'document.querySelectorAll(".NB-topic-research-check")[1]', 'the second topic story checkbox');
    await browser.waitFor('!document.querySelector(".NB-topic-archive").disabled', {
      describe: 'an enabled archive button after selecting two topic stories',
    });
    await clickTarget(browser, 'document.querySelector(".NB-topic-archive")', 'the topic archive button');
    await browser.waitFor(`location.pathname.indexOf('/saved/knowledge') === 0 && /[?&]archive=1/.test(location.search) && document.querySelector('.NB-archive-dialog') && document.querySelector('.NB-archive-preview-button')`, {
      describe: 'the knowledge page archive dialog opened from a topic',
    });
    const archive = await browser.evaluate(`(() => ({
      url: location.href,
      hasPrivate: Boolean(document.querySelector('.NB-archive-include-private')),
      hasExcerpt: Boolean(document.querySelector('.NB-archive-include-excerpt')),
      selected: document.querySelectorAll('.NB-knowledge-select:checked').length,
      selectedText: document.querySelector('#NB-knowledge-selected-count').innerText,
    }))()`);
    assert(/2 selected|已选择 2/.test(archive.selectedText), 'topic archive jump did not preserve both selected stories: ' + JSON.stringify(archive));
    assert(archive.hasPrivate && archive.hasExcerpt, 'archive dialog is missing explicit privacy/excerpt options');

    await clickTarget(browser, 'document.querySelector(".NB-archive-preview-button")', 'the archive preview button');
    await browser.waitFor(`document.querySelector('.NB-archive-preview') && document.querySelector('.NB-archive-preview').innerText.trim().length > 0`, {
      describe: 'the archive preview result',
    });
    const preview = await browser.evaluate(`(() => ({
      text: document.querySelector('.NB-archive-preview').innerText,
      downloadDisabled: document.querySelector('.NB-archive-download').disabled,
    }))()`);
    assert(/2 stories|2 篇|将包含 2 项|2 items/.test(preview.text), 'archive preview did not report two selected stories: ' + preview.text);
    assert(preview.downloadDisabled === false, 'archive download stayed disabled after a successful preview');
    await browser.screenshot('r23-archive-preview');

    const downloadDir = join(process.env.SMOKE_DOWNLOAD_DIR || '/tmp/r23-downloads', 'run-' + Date.now());
    await browser.setDownloadDir(downloadDir);
    await clickTarget(browser, 'document.querySelector(".NB-archive-download")', 'the archive download button');
    let downloaded = null;
    for (let attempt = 0; attempt < 80 && !downloaded; attempt += 1) {
      const names = readdirSync(downloadDir).filter((name) => !name.endsWith('.crdownload'));
      if (names.length) downloaded = names[0];
      if (!downloaded) await sleep(250);
    }
    assert(downloaded && /\.zip$/i.test(downloaded), 'archive download did not produce a ZIP: ' + String(downloaded));
    const bytes = readFileSync(join(downloadDir, downloaded));
    assert(bytes.length > 100 && bytes[0] === 0x50 && bytes[1] === 0x4b, 'archive ZIP is empty or not a ZIP file');
    assert(await browser.evaluate('document.querySelector(".NB-archive-status").innerText.indexOf("Download started") !== -1 || document.querySelector(".NB-archive-status").innerText.indexOf("下载") !== -1'), 'archive download did not report completion');
    await browser.screenshot('r23-archive-downloaded');
    await closeModal(browser);
  });

  flow('R23 research history exports with explicit private opt-in', async (browser) => {
    await browser.navigate(`${BASE_URL}/search/?q=grid`);
    await browser.waitFor('document.querySelector(".NB-search-check")', {
      describe: 'a search result for the research flow',
    });
    await clickTarget(browser, 'document.querySelector(".NB-search-check")', 'the first search result checkbox');
    await browser.waitFor('!document.querySelector("#NB-search-ask-open").disabled', {
      describe: 'the Ask selected button after selecting a search result',
    });
    await clickTarget(browser, 'document.querySelector("#NB-search-ask-open")', 'the Ask selected button');
    await browser.waitFor('!document.querySelector("#NB-research-panel").hidden', {
      describe: 'the research panel',
    });
    await clickTarget(browser, 'document.querySelector("#NB-research-history summary")', 'the research history disclosure');
    await browser.waitFor('document.querySelector(".NB-research-history-open")', {
      describe: 'the synthetic research history row',
    });
    await clickTarget(browser, 'document.querySelector(".NB-research-history-open")', 'the research history row');
    await browser.waitFor('!document.querySelector("#NB-research-export").hidden && document.querySelector(".NB-research-export-button")', {
      describe: 'the research export button',
    });
    await clickTarget(browser, 'document.querySelector(".NB-research-export-button")', 'the research export button');
    await browser.waitFor('document.querySelector(".NB-archive-dialog") && document.querySelector(".NB-archive-include-private")', {
      describe: 'the research export dialog',
    });
    const before = await browser.evaluate(`(() => ({
      excerptHidden: document.querySelector('.NB-archive-excerpt').hidden,
      privateLabel: document.querySelector('.NB-archive-private').innerText,
    }))()`);
    assert(before.excerptHidden === true, 'research export should not offer an article excerpt option: ' + JSON.stringify(before));
    assert(/private|私有|笔记/i.test(before.privateLabel), 'research export private option is not explicit: ' + before.privateLabel);
    const archiveUrls = await browser.evaluate(`JSON.stringify({
      preview: NEWSBLUR.URLs['archive-preview'],
      exportUrl: NEWSBLUR.URLs['archive-export'],
    })`);
    assert(/"preview":"[^"]+"/.test(archiveUrls), 'archive preview URL missing: ' + archiveUrls);
    await browser.evaluate('document.querySelector(".NB-archive-preview-button").click()');
    try {
      await browser.waitFor(`document.querySelector(".NB-archive-preview") && document.querySelector(".NB-archive-preview").innerText.trim().length > 0 || document.querySelector(".NB-archive-status.NB-error") && document.querySelector(".NB-archive-status").innerText.trim().length > 0`, {
        describe: 'the research archive preview or an error',
      });
    } catch (error) {
      const seen = new Set();
      for (const entry of browser.networkLog) if (entry.kind === 'request') seen.add(entry.id);
      for (const entry of browser.networkLog) if (entry.kind === 'response' || entry.kind === 'failed') seen.delete(entry.id);
      const pending = browser.networkLog.filter((entry) => entry.kind === 'request' && seen.has(entry.id));
      const recent = pending.slice(-10);
      const resources = await browser.evaluate(`JSON.stringify(performance.getEntriesByType('resource').filter((entry) => /archive/.test(entry.name)).map((entry) => ({name: entry.name, duration: entry.duration, size: entry.transferSize})).slice(-8))`);
      throw new Failure(error.message + ' network=' + JSON.stringify(recent) + ' resources=' + resources + ' console=' + JSON.stringify(browser.consoleErrors.slice(-5)));
    }
    const preview = await browser.evaluate('document.querySelector(".NB-archive-preview").innerText');
    const previewStatus = await browser.evaluate('document.querySelector(".NB-archive-status").innerText');
    if (!preview.trim()) {
      const recent = browser.networkLog.filter((entry) => /archive/.test(entry.url || '')).slice(-8);
      const resources = await browser.evaluate(`JSON.stringify(performance.getEntriesByType('resource').filter((entry) => /archive/.test(entry.name)).map((entry) => ({name: entry.name, duration: entry.duration, size: entry.transferSize})).slice(-8))`);
      throw new Failure('research archive preview is empty: ' + previewStatus + ' network=' + JSON.stringify(recent) + ' resources=' + resources);
    }
    assert(/private material|private notes|私有|笔记/i.test(preview), 'research preview did not warn about private provenance: ' + preview);
    await browser.screenshot('r23-research-export-preview');
    await browser.evaluate('document.querySelector(".NB-archive-close").click()');
    await browser.waitFor('!document.querySelector(".NB-archive-dialog")', {
      describe: 'the research export dialog to close',
    });
    await closeModal(browser);
  });

  flow('R23 brief page exports an existing brief without generating a new one', async (browser) => {
    await browser.navigate(READER_URL);
    await browser.navigate(`${BASE_URL}/reader/briefs/?tab=history`);
    await browser.waitFor('document.querySelector(".NB-briefs-row")', {
      describe: 'the synthetic brief in the briefs workspace',
    });
    await clickTarget(browser, 'document.querySelector(".NB-briefs-row")', 'the brief row');
    await browser.waitFor('document.querySelector(".NB-brief-export") && window.NEWSBLUR && NEWSBLUR.ArchiveExport', {
      describe: 'the brief page export button and archive module',
    });
    await clickTarget(browser, 'document.querySelector(".NB-brief-export")', 'the brief export button');
    await browser.waitFor('document.querySelector(".NB-archive-dialog") && document.querySelector(".NB-archive-include-private")', {
      describe: 'the brief export dialog',
    });
    await browser.evaluate('document.querySelector(".NB-archive-preview-button").click()');
    await browser.waitFor('document.querySelector(".NB-archive-preview") && document.querySelector(".NB-archive-preview").innerText.trim().length > 0', {
      describe: 'the brief archive preview',
    });
    const preview = await browser.evaluate(`(() => ({
      text: document.querySelector('.NB-archive-preview').innerText,
      downloadDisabled: document.querySelector('.NB-archive-download').disabled,
    }))()`);
    assert(/1 item|1 项|将包含 1 项/.test(preview.text), 'brief preview did not report one item: ' + preview.text);
    assert(preview.downloadDisabled === false, 'brief download stayed disabled after preview');
    await browser.screenshot('r23-brief-export-preview');
    await browser.evaluate('document.querySelector(".NB-archive-close").click()');
    await closeModal(browser);
  });

  flow('R23 archive controls remain reachable at real 200% browser zoom', async (browser) => {
    await resetReaderSession(browser);
    await browser.navigate(`${BASE_URL}/search/?topics=1`);
    await browser.waitFor(`Array.from(document.querySelectorAll('.NB-topic-open')).some((row) => /Smoke R23 topic/.test(row.innerText))`, {
      describe: 'the seeded R23 topic before zooming',
    });
    await clickTarget(browser, `Array.from(document.querySelectorAll('.NB-topic-open')).find((node) => /Smoke R23 topic/.test(node.innerText))`, 'the topic row before zooming');
    await browser.waitFor(`document.querySelector('.NB-topic-results-dialog') && document.querySelector('.NB-topic-select-all')`, {
      describe: 'the topic dialog before zooming',
    });
    const before = await browser.evaluate('({ width: innerWidth, dpr: devicePixelRatio, scale: visualViewport ? visualViewport.scale : 0 })');
    await browser.setPageScale(2);
    await sleep(500);
    const zoomed = await browser.evaluate(`(() => {
      const button = document.querySelector('.NB-topic-select-all');
      button.focus();
      const box = button.getBoundingClientRect();
      return {
        width: innerWidth, dpr: devicePixelRatio,
        scale: visualViewport ? visualViewport.scale : 0,
        buttonWidth: box.width, buttonHeight: box.height,
        focused: document.activeElement === button,
        active: document.activeElement ? document.activeElement.tagName + '.' + document.activeElement.className : 'none',
        disabled: button.disabled, tabIndex: button.tabIndex,
        inert: Boolean(button.closest('[inert]')),
        html: button.outerHTML,
      };
    })()`);
    assert(zoomed.scale > before.scale, '200% page scale did not take effect: ' + JSON.stringify({ before, zoomed }));
    assert(zoomed.buttonWidth > 0 && zoomed.buttonHeight > 0, 'topic select-all control disappeared at 200% zoom: ' + JSON.stringify(zoomed));
    assert(zoomed.focused, 'topic select-all control could not take keyboard focus at 200% zoom: ' + JSON.stringify(zoomed));
    await browser.setPageScale(1);
  });
}

if (process.env.SMOKE_R24 === '1') {

  flow('R24 normal reader entry reaches home, search, topics, research history, knowledge and version', async (browser) => {
    await browser.setViewport(1440, 900, false);
    await resetReaderSession(browser, R24_READER_URL);
    // The flow creates a topic; remove earlier copies so the zero-topic home
    // assertion is about the real empty state, not leftover browser-test data.
    await browser.evaluate(`(async () => {
      const data = await fetch('/reader/saved_searches/').then((response) => response.json());
      const ids = (data.searches || [])
        .filter((search) => /^R24 smoke topic/.test(search.name || ''))
        .map((search) => search.id);
      for (const id of ids) {
        await new Promise((resolve) => $.post('/reader/delete_saved_search/', {id: id}, resolve));
      }
      return ids.length;
    })()`);
    await browser.evaluate(`new Promise((resolve) => $.post('/profile/set_preference', {language: 'zh-Hans'}, resolve))`);
    await resetReaderSession(browser, R24_READER_URL);
    await browser.waitFor('document.querySelector(".NB-home") && document.querySelector("#NB-rail .NB-rail-label")', {
      describe: 'the R24 home and visible rail labels',
    });
    const home = await browser.evaluate(`(() => {
      const labels = Array.from(document.querySelectorAll('#NB-rail .NB-rail-label')).map((node) => node.innerText.trim());
      const search = document.querySelector('#NB-home-search');
      const stats = document.querySelector('.NB-home-stats');
      return {
        labels: labels,
        searchVisible: Boolean(search && search.getBoundingClientRect().width > 0),
        stats: stats ? stats.innerText : '',
        topicsEmpty: /No topics yet|暂无主题/.test(document.body.innerText),
        version: (document.querySelector('meta[name="newsblur-version"]') || {}).content || '',
        staticVersion: (document.querySelector('meta[name="newsblur-static-version"]') || {}).content || '',
      };
    })()`);
    const requiredRail = [['Search', '搜索'], ['Topics', '关注主题'], ['AI briefs', 'AI 简报'], ['Research history', '研究历史'], ['Highlights & notes', '划线与笔记']];
    assert(requiredRail.every((pair) => pair.some((label) => home.labels.includes(label))), 'main rail is missing visible R24 destinations: ' + JSON.stringify(home.labels));
    assert(home.searchVisible, 'home search input is not visible');
    assert(home.topicsEmpty, 'zero-topic home did not show the honest topics empty state: ' + home.stats);
    assert(home.version && home.version !== 'unknown', 'home page has no real version metadata: ' + home.version);
    assert(home.staticVersion && home.staticVersion !== 'unknown', 'home page has no static build metadata: ' + home.staticVersion);
    await browser.screenshot('r24-home');

    await clickTarget(browser, 'document.querySelector("#NB-rail [data-rail-action=\\"search\\"]")', 'the Search rail destination');
    await browser.waitFor('location.pathname === "/search/" && document.querySelector("#NB-search-input")', {
      describe: 'the search workspace after clicking Search',
    });
    await browser.waitFor('document.querySelector(".NB-search-result")', {
      describe: 'the initial search results before entering the R24 query',
    });
    await browser.evaluate(`(() => {
      const input = document.getElementById('NB-search-input');
      input.focus();
      input.value = 'grid';
      input.dispatchEvent(new Event('input', { bubbles: true }));
    })()`);
    await clickTarget(browser, 'document.querySelector(".NB-search-submit")', 'the search submit button');
    await browser.waitFor('location.search.indexOf("q=grid") !== -1 && document.querySelector(".NB-search-result")', {
      describe: 'search results for the R24 flow',
    });
    await clickTarget(browser, 'document.querySelector("#NB-search-follow")', 'Follow this topic');
    await browser.waitFor('!document.querySelector("#NB-search-follow-panel").hidden', {
      describe: 'the follow-topic panel',
    });
    await browser.evaluate(`(() => {
      const name = document.getElementById('NB-search-follow-name');
      name.focus();
      name.value = 'R24 smoke topic';
      const confirm = document.getElementById('NB-search-follow-confirm');
      const wrap = document.getElementById('NB-search-follow-confirm-wrap');
      if (confirm && wrap && !wrap.hidden && !confirm.checked) confirm.click();
    })()`);
    await clickTarget(browser, 'document.querySelector("#NB-search-follow-save")', 'Save topic');
    await browser.waitFor('document.querySelector(".NB-topic-results-dialog")', {
      describe: 'the topic dialog after saving a topic',
    });
    await closeModal(browser);

    await clickTarget(browser, 'document.querySelector("#NB-rail [data-rail-action=\\"topics\\"]")', 'the Topics rail destination');
    await browser.waitFor('location.search.indexOf("topics=1") !== -1 && document.querySelector("#NB-topics-panel") && !document.querySelector("#NB-topics-panel").hidden && document.querySelector(".NB-topic-open")', {
      describe: 'the topics panel after following a topic',
    });
    const topics = await browser.evaluate(`(() => ({
      text: document.querySelector('#NB-topics-panel').innerText,
      open: document.querySelectorAll('.NB-topic-open').length,
    }))()`);
    assert(topics.open >= 1 && /R24 smoke topic/.test(topics.text), 'saved topic is not visible in the Topics panel: ' + JSON.stringify(topics));
    await browser.screenshot('r24-topics');

    await clickTarget(browser, 'document.querySelector("#NB-rail [data-rail-action=\\"research\\"]")', 'the Research history rail destination');
    await browser.waitFor('location.search.indexOf("research=history") !== -1 && document.querySelector("#NB-research-panel") && !document.querySelector("#NB-research-panel").hidden && document.querySelector("#NB-research-history") && document.querySelector("#NB-research-history").open', {
      describe: 'research history opened directly without a selection',
    });
    await browser.waitFor('document.querySelector(".NB-research-history-open")', {
      describe: 'the existing research history row',
    });
    await browser.screenshot('r24-research-history');

    await clickTarget(browser, 'document.querySelector("#NB-rail [data-rail-action=\\"knowledge\\"]")', 'the Highlights & notes rail destination');
    await browser.waitFor('location.pathname.replace(/\\/$/, "") === "/saved/knowledge" && document.querySelector("#NB-knowledge-search")', {
      describe: 'the knowledge page after clicking its rail destination',
    });
    await browser.waitFor('document.querySelector("#NB-knowledge-count") && document.querySelector("#NB-knowledge-count").innerText && !/加载中|Loading/.test(document.querySelector("#NB-knowledge-list").innerText)', {
      describe: 'the knowledge library to finish loading',
    });
    const knowledge = await browser.evaluate(`(() => ({
      text: document.body.innerText,
      items: document.querySelectorAll('.NB-knowledge-item').length,
      meta: document.querySelector('meta[name="newsblur-version"]') ? document.querySelector('meta[name="newsblur-version"]').content : '',
    }))()`);
    assert(!/Search your saved quotes and notes/.test(knowledge.text), 'knowledge page still shows the untranslated English description');
    assert(!/Title, quote or note/.test(knowledge.text), 'knowledge search placeholder is still English');
    assert(!/Search everything/.test(knowledge.text), 'knowledge search link is still English');
    assert(/搜索已保存的划线|已保存.*项|全库搜索/.test(knowledge.text), 'knowledge page has no translated Chinese controls');
    assert(knowledge.items === 0, 'the zero-save R24 user should see the empty knowledge state: ' + knowledge.items);
    assert(/没有收藏的新闻|No saved stories|No stories/.test(knowledge.text), 'knowledge empty state is missing: ' + knowledge.text.slice(0, 500));
    await browser.screenshot('r24-knowledge');

    await clickTarget(browser, 'document.querySelector("#NB-rail [data-rail-action=\\"dashboard\\"]")', 'the Home rail destination');
    await browser.waitFor('document.querySelector(".NB-home") && Boolean(window.NEWSBLUR && NEWSBLUR.app && NEWSBLUR.app.rail && NEWSBLUR.app.feed_list)', {
      describe: 'the reader home and initialized rail after returning from knowledge',
    });
    await sleep(300);
    await clickTarget(browser, 'document.querySelector("#NB-rail [data-rail-action=\\"preferences\\"]")', 'Preferences');
    await browser.waitFor('document.querySelector(".NB-preference-about")', {
      describe: 'the About/version block in Preferences',
    });
    const about = await browser.evaluate('document.querySelector(".NB-preference-about").innerText');
    assert(/Version|版本/.test(about) && /Runtime|运行版本/.test(about), 'Preferences About block has no version/runtime: ' + about);
    await browser.screenshot('r24-preferences');
    await closeModal(browser);

    await browser.setViewport(390, 844, false);
    await browser.navigate(R24_READER_URL);
    await browser.waitFor('document.querySelector(".NB-home") && document.querySelector("#NB-rail .NB-rail-label")', {
      describe: 'the mobile home after reload',
    });
    const mobile = await browser.evaluate(`(() => {
      const labels = Array.from(document.querySelectorAll('#NB-rail .NB-rail-label')).filter((node) => node.getBoundingClientRect().width > 0).map((node) => node.innerText.trim());
      return {
        labels: labels,
        overflow: document.documentElement.scrollWidth - innerWidth,
        railHeight: document.querySelector('#NB-rail').getBoundingClientRect().height,
      };
    })()`);
    assert(mobile.labels.includes('搜索') && mobile.labels.includes('已保存的文章'), 'mobile bottom rail has no visible Chinese destination labels: ' + JSON.stringify(mobile));
    assert(mobile.overflow <= 1, 'mobile home overflows horizontally: ' + JSON.stringify(mobile));
    await clickTarget(browser, 'document.querySelector("#NB-rail [data-rail-action=\\"search\\"]")', 'the mobile Search destination');
    await browser.waitFor('location.pathname === "/search/" && document.querySelector("#NB-search-input")', {
      describe: 'the mobile search workspace',
    });
    await browser.screenshot('r24-mobile-search');

    await browser.setViewport(320, 700, false);
    await browser.navigate(R24_READER_URL);
    await browser.waitFor('document.querySelector(".NB-home") && document.querySelector("#NB-rail .NB-rail-label")', {
      describe: 'the 320px home after reload',
    });
    const narrow = await browser.evaluate(`(() => ({
      overflow: document.documentElement.scrollWidth - innerWidth,
      labels: Array.from(document.querySelectorAll('#NB-rail .NB-rail-label')).filter((node) => node.getBoundingClientRect().width > 0).map((node) => node.innerText.trim()),
    }))()`);
    assert(narrow.overflow <= 1, '320px home overflows horizontally: ' + JSON.stringify(narrow));
    assert(narrow.labels.length >= 5, '320px rail has fewer than five visible destinations: ' + JSON.stringify(narrow));
    await browser.screenshot('r24-mobile-320');

    await browser.waitFor('document.querySelector(".NB-toolbar-more") && document.querySelector(".NB-toolbar-more").getBoundingClientRect().width > 0', {
      describe: 'the visible mobile More button',
    });
    await clickTarget(browser, 'document.querySelector(".NB-toolbar-more")', 'the mobile More button');
    await browser.waitFor('document.querySelector("#NB-mobile-sheet.NB-sheet-visible")', {
      describe: 'the mobile More sheet',
    });
    const sheet = await browser.evaluate('document.querySelector("#NB-mobile-sheet").innerText');
    assert(/主题|Topics/.test(sheet) && /研究历史|Research history/.test(sheet) && /划线与笔记|Highlights & notes/.test(sheet), 'mobile More sheet is missing R24 destinations: ' + sheet.slice(0, 500));
    await browser.screenshot('r24-mobile-sheet');
    await browser.pressKey('Escape', 'Escape', 0, 27);
    await browser.waitFor('!document.querySelector("#NB-mobile-sheet").classList.contains("NB-sheet-visible")', {
      describe: 'the mobile More sheet to close with Escape',
    });

    await browser.setViewport(1024, 768, false);
    await browser.navigate(R24_READER_URL);
    await browser.waitFor('document.querySelector(".NB-home") && document.querySelector("#NB-rail .NB-rail-label")', {
      describe: 'the 1024px home after reload',
    });
    const narrowDesktop = await browser.evaluate(`(() => ({
      overflow: document.documentElement.scrollWidth - innerWidth,
      labels: Array.from(document.querySelectorAll('#NB-rail .NB-rail-label')).filter((node) => node.getBoundingClientRect().width > 0).map((node) => node.innerText.trim()),
    }))()`);
    assert(narrowDesktop.overflow <= 1, '1024px home overflows horizontally: ' + JSON.stringify(narrowDesktop));
    assert(narrowDesktop.labels.length >= 5, '1024px rail has fewer than five visible destinations: ' + JSON.stringify(narrowDesktop));
    await browser.screenshot('r24-1024');

    await browser.setViewport(1440, 900, false);
    await browser.navigate(R24_READER_URL);
    await browser.waitFor('document.querySelector(".NB-home") && document.querySelector("#NB-home-search")', {
      describe: 'the 1440px home before zoom',
    });
    await browser.setPageScale(2);
    const zoomed = await browser.evaluate('({ scale: visualViewport.scale, search: document.querySelector("#NB-home-search").getBoundingClientRect().width, overflow: document.documentElement.scrollWidth - innerWidth })');
    assert(zoomed.scale > 1.9, '200% page scale did not take effect: ' + JSON.stringify(zoomed));
    assert(zoomed.search > 0, 'home search disappeared at 200% zoom: ' + JSON.stringify(zoomed));
    await browser.screenshot('r24-zoom-200');
    await browser.setPageScale(1);

    await browser.setViewport(720, 450, false);
    await browser.navigate(R24_READER_URL);
    await browser.waitFor('document.querySelector(".NB-home") && document.querySelector("#NB-home-search")', {
      describe: 'the 720px reflow home at an equivalent 200% desktop zoom',
    });
    const reflow = await browser.evaluate('({ overflow: document.documentElement.scrollWidth - innerWidth, search: document.querySelector("#NB-home-search").getBoundingClientRect().width, rail: document.querySelector("#NB-rail").getBoundingClientRect().height })');
    assert(reflow.overflow <= 1, '720px 200%-equivalent reflow overflows: ' + JSON.stringify(reflow));
    assert(reflow.search > 0 && reflow.rail > 0, '720px 200%-equivalent reflow lost home controls: ' + JSON.stringify(reflow));
    await browser.screenshot('r24-zoom-720-reflow');
    await browser.setViewport(1440, 900, false);
  });

  flow('R24 language and theme switches keep the rail readable', async (browser) => {
    await browser.setViewport(1440, 900, false);
    await resetReaderSession(browser, R24_READER_URL);
    await browser.waitFor('document.querySelector(".NB-home") && Boolean(window.NEWSBLUR && NEWSBLUR.app && NEWSBLUR.app.rail && NEWSBLUR.app.feed_list)', {
      describe: 'the reader before switching language',
      timeout: 30000,
    });
    await clickTarget(browser, 'document.querySelector("#NB-rail [data-rail-action=\\"preferences\\"]")', 'Preferences');
    await browser.waitFor('document.querySelector("#NB-preference-language")', {
      describe: 'the language selector in Preferences',
    });
    const languages = await browser.evaluate('Array.from(document.querySelector("#NB-preference-language").options).map((option) => option.value)');
    const english = languages.find((value) => value === 'en' || value.indexOf('en') === 0);
    const chinese = languages.find((value) => value === 'zh-hans' || value.indexOf('zh') === 0);
    assert(english && chinese, 'language selector is missing English or Chinese: ' + JSON.stringify(languages));
    await browser.evaluate(`(() => { const select = document.querySelector('#NB-preference-language'); select.value = ${JSON.stringify(english)}; select.dispatchEvent(new Event('change', {bubbles: true})); })()`);
    await browser.waitFor('!document.querySelector(".NB-modal-preferences .NB-modal-submit-button").classList.contains("NB-disabled")', {
      describe: 'the Preferences save button to enable after changing language',
    });
    await clickTarget(browser, 'document.querySelector(".NB-modal-preferences .NB-modal-submit-button")', 'the Preferences save button');
    await browser.waitFor('document.documentElement.lang.indexOf("en") === 0 && document.querySelector(".NB-home") && Boolean(NEWSBLUR.app && NEWSBLUR.app.rail && NEWSBLUR.app.feed_list)', {
      describe: 'the English reader after saving language',
    });
    const englishLabels = await browser.evaluate('Array.from(document.querySelectorAll("#NB-rail .NB-rail-label")).map((node) => node.innerText.trim())');
    assert(['Home', 'Search', 'Topics', 'AI briefs', 'Research history', 'Highlights & notes'].every((label) => englishLabels.includes(label)), 'English rail is missing destinations: ' + JSON.stringify(englishLabels));
    await browser.screenshot('r24-english');

    // A failed earlier run may have left the account dark; normalize first so
    // the toggle below proves both directions.
    if (await browser.evaluate('document.body.classList.contains("NB-dark")')) {
      await clickTarget(browser, 'document.querySelector("#NB-rail [data-rail-action=\\"theme\\"]")', 'the theme toggle to normalize light');
      await browser.waitFor('!document.body.classList.contains("NB-dark")', {
        describe: 'the light theme before the toggle check',
      });
    }
    await clickTarget(browser, 'document.querySelector("#NB-rail [data-rail-action=\\"theme\\"]")', 'the theme toggle');
    await browser.waitFor('document.body.classList.contains("NB-dark")', {
      describe: 'the dark theme after toggling',
    });
    await browser.screenshot('r24-english-dark');

    await clickTarget(browser, 'document.querySelector("#NB-rail [data-rail-action=\\"preferences\\"]")', 'Preferences');
    await browser.waitFor('document.querySelector("#NB-preference-language")', {
      describe: 'the language selector before restoring Chinese',
    });
    await browser.evaluate(`(() => { const select = document.querySelector('#NB-preference-language'); select.value = ${JSON.stringify(chinese)}; select.dispatchEvent(new Event('change', {bubbles: true})); })()`);
    await browser.waitFor('!document.querySelector(".NB-modal-preferences .NB-modal-submit-button").classList.contains("NB-disabled")', {
      describe: 'the Preferences save button to enable after restoring language',
    });
    await clickTarget(browser, 'document.querySelector(".NB-modal-preferences .NB-modal-submit-button")', 'the Preferences save button');
    await browser.waitFor('document.documentElement.lang.indexOf("zh") === 0 && document.querySelector(".NB-home") && Boolean(NEWSBLUR.app && NEWSBLUR.app.rail && NEWSBLUR.app.feed_list)', {
      describe: 'the Chinese reader after restoring language',
    });
    await clickTarget(browser, 'document.querySelector("#NB-rail [data-rail-action=\\"theme\\"]")', 'the theme toggle to restore light');
    await browser.waitFor('!document.body.classList.contains("NB-dark")', {
      describe: 'the light theme after restoring',
    });
  });
}


async function main() {
  const browser = await openBrowser();
  const failures = [];
  let passed = 0;
  try {
    const orderedFlows = process.env.SMOKE_R24
      ? [...flows].sort((a, b) => Number(b.name.startsWith('R24')) - Number(a.name.startsWith('R24')))
      : process.env.SMOKE_R23
        ? [...flows].sort((a, b) => Number(b.name.startsWith('R23')) - Number(a.name.startsWith('R23')))
        : flows;
    for (const { name, run } of orderedFlows) {
      const only = (process.env.SMOKE_ONLY || '').split(',').map((part) => part.trim()).filter(Boolean);
      if (only.length && !only.some((part) => name.includes(part))) continue;
      const before = browser.consoleErrors.length;
      try {
        await run(browser);
        const noise = browser.consoleErrors.slice(before);
        assert(noise.length === 0, `console errors: ${noise.slice(0, 3).join(' | ')}`);
        passed += 1;
        console.log(`ok   ${name}`);
      } catch (error) {
        const message = error instanceof Failure ? error.message : (error && error.stack) || String(error);
        failures.push({ name, message });
        console.log(`FAIL ${name}: ${message.split('\n')[0]}`);
        await browser.screenshot(`fail-${name.replace(/[^a-z0-9]+/gi, '-')}`).catch(() => {});
      }
    }
  } finally {
    browser.close();
  }

  console.log(`\n${passed}/${flows.length} browser flows passed against ${BASE_URL}`);
  if (failures.length) {
    for (const failure of failures) console.error(`\n${failure.name}\n${failure.message}`);
    process.exit(1);
  }
}

main().catch((error) => {
  console.error(error && error.stack ? error.stack : error);
  process.exit(1);
});
