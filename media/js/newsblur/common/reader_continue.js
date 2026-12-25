/* R55-B: "Continue reading" — remember the last story read on this device and
 * return to it (and its scroll position) in one click.
 *
 * Storage is deliberately device-local and bounded: localStorage keyed by the
 * signed-in user id, no server calls, no DB schema.  The record holds the story
 * hash, feed id, title, source, content mode, a paragraph anchor with a
 * relative offset inside that paragraph, and the read timestamp.  Nothing else.
 *
 * The anchor is measured against a fixed reading line 25% down the story
 * scroller, so capture and restore use the same formula and round-trip
 * exactly.  No percentage is ever shown: the UI only says which paragraph the
 * reader stopped at.
 *
 * Restoring only happens after the reader explicitly clicks the entry point,
 * which opens the existing deep link (/site/<feed_id>/?story=<hash>).  The
 * controller waits for the selected story, its rendered content, images and
 * fonts to settle, then restores the position once.  A missing story, a
 * revoked subscription or another account never opens a different story; the
 * record is cleared and the entry point becomes an explicit empty state.
 */
(function (window, document) {
    'use strict';

    var NS = window.NEWSBLUR = window.NEWSBLUR || {};
    if (NS.ReaderContinue) {
        return;
    }

    var STORAGE_PREFIX = 'nb-continue-reading:v1:user:';
    var NOTICE_PREFIX = 'nb-continue-reading:notice:v1:user:';
    var PENDING_KEY = 'nb-continue-reading:pending:v1';
    var RAIL_ID = 'NB-continue-reading';
    var CARD_ID = 'NB-continue-reading-card';
    var BLOCK_SELECTOR = 'p, h1, h2, h3, h4, h5, h6, li, blockquote, pre, td, th, figcaption';
    var MAX_HASH = 200;
    var MAX_TITLE = 300;
    var MAX_SOURCE = 120;
    var CAPTURE_DEBOUNCE = 700;
    var SELECTION_CAPTURE_DELAY = 600;
    var RESTORE_TIMEOUT = 10000;
    var MODE_TIMEOUT = 4000;
    var LAYOUT_GRACE = 2500;
    var SELECTION_SETTLE = 2600;
    var PENDING_MAX_AGE = 10 * 60 * 1000;
    var LINE_RATIO = 0.25;

    var state = {
        booted: false,
        reader: null,
        boundReader: null,
        captureTimer: null,
        restoreTimer: null,
        pending: null,
        restoring: false,
        suppressUntil: 0,
        restoreStartedAt: 0,
        restoreFoundAt: 0,
        initialToasts: [],
        modeClickedFor: null,
        modeClickedAt: 0,
        gridOpenedFor: null,
        applyScheduled: false,
        suppressCapture: false,
        lifecycleBound: false,
        userIntent: false,
        intentBound: false,
        ready: false
    };

    function nb() {
        return window.NEWSBLUR || {};
    }

    function gt(text) {
        return typeof window.gettext === 'function' ? window.gettext(text) : text;
    }

    function now() {
        return Date.now();
    }

    function storage() {
        try {
            return window.localStorage;
        } catch (e) {
            return null;
        }
    }

    function sessionStore() {
        try {
            return window.sessionStorage;
        } catch (e) {
            return null;
        }
    }

    function readJSON(store, key) {
        if (!store) return null;
        try {
            var raw = store.getItem(key);
            if (!raw) return null;
            return JSON.parse(raw);
        } catch (e) {
            return null;
        }
    }

    function writeJSON(store, key, value) {
        if (!store) return false;
        try {
            store.setItem(key, JSON.stringify(value));
            return true;
        } catch (e) {
            return false;
        }
    }

    function removeKey(store, key) {
        if (!store) return;
        try {
            store.removeItem(key);
        } catch (e) {}
    }

    function user_id() {
        var globals = nb().Globals || {};
        if (globals.is_anonymous) return null;
        var uid = globals.user_id;
        if (uid === undefined || uid === null || uid === '') return null;
        return String(uid);
    }

    function storageKey(uid) {
        return STORAGE_PREFIX + uid;
    }

    function noticeKey(uid) {
        return NOTICE_PREFIX + uid;
    }

    function cleanText(value, maxLength) {
        if (value === undefined || value === null) return '';
        return String(value)
            .replace(/[\u0000-\u001f\u007f]+/g, ' ')
            .replace(/\s+/g, ' ')
            .trim()
            .slice(0, maxLength);
    }

    function clamp(value, low, high) {
        return Math.max(low, Math.min(high, value));
    }

    function roundOffset(value) {
        return Math.round(clamp(value, 0, 1) * 10000) / 10000;
    }

    function sanitizeRecord(record, uid) {
        if (!record || typeof record !== 'object') return null;
        if (Number(record.v) !== 1) return null;
        if (String(record.user_id) !== String(uid)) return null;

        var hash = cleanText(record.story_hash, MAX_HASH);
        if (!hash || /\s/.test(hash)) return null;

        var feedId = record.feed_id === undefined || record.feed_id === null ? '' : String(record.feed_id);
        if (!/^[0-9]+$/.test(feedId)) return null;

        var savedAt = Number(record.saved_at);
        if (!isFinite(savedAt) || savedAt <= 0) return null;
        if (savedAt > now() + 5 * 60 * 1000) savedAt = now();

        var anchor = null;
        if (record.anchor && typeof record.anchor === 'object') {
            var paragraph = Number(record.anchor.paragraph);
            var offset = Number(record.anchor.offset);
            if (isFinite(paragraph) && Math.floor(paragraph) === paragraph &&
                paragraph >= 0 && paragraph <= 100000 &&
                isFinite(offset) && offset >= 0 && offset <= 1) {
                anchor = { paragraph: paragraph, offset: roundOffset(offset) };
            }
        }
        if (!anchor) return null;

        var clean = {
            v: 1,
            user_id: String(uid),
            story_hash: hash,
            feed_id: feedId,
            title: cleanText(record.title, MAX_TITLE),
            source: cleanText(record.source, MAX_SOURCE),
            content_mode: record.content_mode === 'fulltext' ? 'fulltext' : 'rss',
            anchor: anchor,
            saved_at: savedAt
        };
        // R57-A: grid records carry an explicit layout marker. Classic records
        // stay exactly in the v1 shape so older readers/tests keep matching.
        if (record.layout === 'grid') clean.layout = 'grid';
        return clean;
    }

    function loadRecord() {
        var uid = user_id();
        if (!uid) return null;
        var store = storage();
        if (!store) return null;
        var key = storageKey(uid);
        var raw = null;
        try {
            raw = store.getItem(key);
        } catch (e) {
            return null;
        }
        if (!raw) return null;
        var parsed = null;
        try {
            parsed = JSON.parse(raw);
        } catch (e) {
            parsed = null;
        }
        var record = sanitizeRecord(parsed, uid);
        if (!record) {
            removeKey(store, key);
            return null;
        }
        return record;
    }

    function saveRecord(record) {
        var uid = user_id();
        if (!uid) return false;
        var clean = sanitizeRecord(record, uid);
        if (!clean) return false;
        return writeJSON(storage(), storageKey(uid), clean);
    }

    function clearRecord() {
        var uid = user_id();
        if (!uid) return;
        removeKey(storage(), storageKey(uid));
    }

    function getNotice() {
        var uid = user_id();
        if (!uid) return '';
        var store = storage();
        if (!store) return '';
        try {
            return store.getItem(noticeKey(uid)) || '';
        } catch (e) {
            return '';
        }
    }

    function setNotice(text) {
        var uid = user_id();
        if (!uid) return;
        try {
            storage().setItem(noticeKey(uid), text);
        } catch (e) {}
    }

    function clearNotice() {
        var uid = user_id();
        if (!uid) return;
        removeKey(storage(), noticeKey(uid));
    }

    function readPending() {
        var pending = readJSON(sessionStore(), PENDING_KEY);
        if (!pending || typeof pending !== 'object' || Number(pending.v) !== 1) return null;
        var uid = user_id();
        if (!uid || String(pending.user_id) !== String(uid)) return null;
        var armedAt = Number(pending.armed_at);
        if (!isFinite(armedAt) || now() - armedAt > PENDING_MAX_AGE) {
            clearPending();
            return null;
        }
        var record = sanitizeRecord(pending.record, uid);
        if (!record) {
            clearPending();
            return null;
        }
        return { v: 1, user_id: String(uid), armed_at: armedAt, record: record };
    }

    function writePending(record) {
        var uid = user_id();
        if (!uid) return false;
        return writeJSON(sessionStore(), PENDING_KEY, {
            v: 1,
            user_id: String(uid),
            armed_at: now(),
            record: record
        });
    }

    function clearPending() {
        removeKey(sessionStore(), PENDING_KEY);
    }

    function storyParam() {
        try {
            var params = new URLSearchParams(window.location.search);
            return params.get('story') || '';
        } catch (e) {
            return '';
        }
    }

    function deepLink(record) {
        return '/site/' + encodeURIComponent(record.feed_id) + '/?story=' + encodeURIComponent(record.story_hash);
    }

    function timeLabel(timestamp) {
        try {
            return new Date(timestamp).toLocaleString();
        } catch (e) {
            return '';
        }
    }

    function positionLabel(record) {
        if (!record.anchor) return '';
        var template = gt('Paragraph %(number)s');
        if (typeof window.interpolate === 'function') {
            return window.interpolate(template, { number: record.anchor.paragraph + 1 }, true);
        }
        return template.replace('%(number)s', String(record.anchor.paragraph + 1));
    }

    function describe(record) {
        var parts = [gt('Continue reading') + ': ' + (record.title || record.story_hash)];
        if (record.source) parts.push(record.source);
        if (record.anchor) parts.push(positionLabel(record));
        if (record.saved_at) parts.push(gt('Last read') + ': ' + timeLabel(record.saved_at));
        parts.push(gt('Saved on this device only'));
        return parts.join(' · ');
    }

    function makeElement(tag, className, text) {
        var node = document.createElement(tag);
        if (className) node.className = className;
        if (text !== undefined && text !== null) node.textContent = text;
        return node;
    }

    function renderRail(record) {
        var rail = document.getElementById(RAIL_ID);
        if (!rail) return;
        var railLabel = rail.querySelector('.NB-rail-label');
        if (railLabel) railLabel.textContent = gt('Continue reading');
        if (!record) {
            rail.hidden = true;
            rail.setAttribute('hidden', 'hidden');
            rail.setAttribute('aria-hidden', 'true');
            rail.removeAttribute('href');
            rail.removeAttribute('title');
            rail.removeAttribute('aria-label');
            rail.removeAttribute('data-continue-hash');
            rail.removeAttribute('data-continue-feed');
            return;
        }
        var label = describe(record);
        rail.hidden = false;
        rail.removeAttribute('hidden');
        rail.removeAttribute('aria-hidden');
        rail.setAttribute('href', deepLink(record));
        rail.setAttribute('title', label);
        rail.setAttribute('aria-label', label);
        rail.setAttribute('data-continue-hash', record.story_hash);
        rail.setAttribute('data-continue-feed', record.feed_id);
    }

    function focusKey(el) {
        if (!el || !el.getAttribute) return null;
        var action = el.getAttribute('data-continue-action');
        if (!action) return null;
        return action + '|' + (el.className || '');
    }

    function restoreFocus(card, key) {
        if (!key) return;
        var nodes = card.querySelectorAll('[data-continue-action]');
        for (var i = 0; i < nodes.length; i++) {
            if (focusKey(nodes[i]) === key) {
                try {
                    nodes[i].focus();
                } catch (e) {}
                return;
            }
        }
    }

    function renderCard(record, notice) {
        var card = document.getElementById(CARD_ID);
        if (!card) return;
        var active = document.activeElement;
        var keepFocus = active && card.contains(active) ? focusKey(active) : null;
        while (card.firstChild) card.removeChild(card.firstChild);

        if (!record && !notice) {
            card.hidden = true;
            card.setAttribute('hidden', 'hidden');
            card.removeAttribute('data-continue-hash');
            card.removeAttribute('data-continue-feed');
            return;
        }

        card.hidden = false;
        card.removeAttribute('hidden');
        card.setAttribute('aria-live', 'polite');
        card.setAttribute('aria-label', gt('Continue reading'));

        if (record) {
            var link = deepLink(record);
            card.setAttribute('data-continue-hash', record.story_hash);
            card.setAttribute('data-continue-feed', record.feed_id);

            var inner = makeElement('div', 'NB-continue-card-inner');
            var copy = makeElement('div', 'NB-continue-card-copy');
            copy.appendChild(makeElement('div', 'NB-continue-card-kicker',
                gt('Continue reading') + ' · ' + gt('Saved on this device only')));

            var title = makeElement('a', 'NB-continue-card-title', record.title || record.story_hash);
            title.setAttribute('href', link);
            title.setAttribute('data-continue-action', 'open');
            copy.appendChild(title);

            var meta = makeElement('div', 'NB-continue-card-meta');
            if (record.source) {
                meta.appendChild(makeElement('span', 'NB-continue-card-source', record.source));
            }
            if (record.anchor) {
                meta.appendChild(makeElement('span', 'NB-continue-card-position', positionLabel(record)));
            }
            if (record.saved_at) {
                meta.appendChild(makeElement('span', 'NB-continue-card-time',
                    gt('Last read') + ': ' + timeLabel(record.saved_at)));
            }
            copy.appendChild(meta);

            var actions = makeElement('div', 'NB-continue-card-actions');
            var open = makeElement('a', 'NB-continue-card-open', gt('Continue reading'));
            open.setAttribute('href', link);
            open.setAttribute('data-continue-action', 'open');
            actions.appendChild(open);

            var clear = makeElement('button', 'NB-continue-card-clear', gt('Clear'));
            clear.setAttribute('type', 'button');
            clear.setAttribute('data-continue-action', 'clear');
            clear.setAttribute('aria-label', gt('Clear continue reading record'));
            actions.appendChild(clear);

            inner.appendChild(copy);
            inner.appendChild(actions);
            card.appendChild(inner);
            restoreFocus(card, keepFocus);
            return;
        }

        card.removeAttribute('data-continue-hash');
        card.removeAttribute('data-continue-feed');
        var empty = makeElement('div', 'NB-continue-card-empty');
        empty.appendChild(makeElement('p', 'NB-continue-card-empty-text', notice));
        var emptyClear = makeElement('button', 'NB-continue-card-clear', gt('Clear'));
        emptyClear.setAttribute('type', 'button');
        emptyClear.setAttribute('data-continue-action', 'clear');
        emptyClear.setAttribute('aria-label', gt('Clear continue reading record'));
        empty.appendChild(emptyClear);
        card.appendChild(empty);
        restoreFocus(card, keepFocus);
    }

    function render() {
        var record = loadRecord();
        renderRail(record);
        renderCard(record, getNotice());
    }

    function currentMode(view) {
        var mode = view && (view._content_mode || (view.$el && view.$el.attr('data-nb-content-mode')));
        return mode === 'fulltext' ? 'fulltext' : 'rss';
    }

    function findScroller(reader) {
        var scroller = null;
        if (reader && typeof reader.story_scroller === 'function') {
            try {
                var found = reader.story_scroller();
                scroller = found && found.jquery ? found.get(0) : found;
            } catch (e) {
                scroller = null;
            }
        }
        if (!scroller || scroller.nodeType !== 1 || !scroller.isConnected) {
            scroller = document.querySelector('.NB-feed-stories-container');
        }
        return scroller;
    }

    function contentElement(view) {
        if (!view || !view.$el) return null;
        var $content = view.$el.find('.NB-feed-story-content');
        return $content.length ? $content.first().get(0) : null;
    }

    function anchorAtReadingLine(scroller, scrollerRect, blocks) {
        var lineY = scrollerRect.top + scrollerRect.height * LINE_RATIO;
        var firstIndex = -1;
        var lastIndex = -1;
        var lineBlock = null;
        var lineOffset = 0;

        for (var i = 0; i < blocks.length; i++) {
            var rect = blocks[i].getBoundingClientRect();
            if (rect.height <= 0 || rect.width <= 0) continue;
            if (firstIndex === -1) firstIndex = i;
            lastIndex = i;
            if (lineY >= rect.top && lineY <= rect.bottom) {
                lineBlock = i;
                lineOffset = roundOffset((lineY - rect.top) / rect.height);
                break;
            }
            if (rect.top > lineY) {
                // The reading line sits in the gap before this block.
                lineBlock = i;
                lineOffset = 0;
                break;
            }
        }

        if (lineBlock !== null) {
            return { paragraph: lineBlock, offset: lineOffset };
        }
        if (lastIndex === -1) return null;
        if (lineY < blocks[firstIndex].getBoundingClientRect().top) {
            return { paragraph: firstIndex, offset: 0 };
        }
        return { paragraph: lastIndex, offset: 1 };
    }

    function gridReader() {
        var app = nb().app;
        return app && app.grid_reader ? app.grid_reader : null;
    }

    // R57-A: the grid overlay owns its own scroller and detail view. Ask it for
    // an explicit context instead of guessing through reader.story_scroller().
    function gridContext() {
        var grid = gridReader();
        if (!grid || typeof grid.reading_context !== 'function') return null;
        try {
            var context = grid.reading_context();
            if (!context || context.layout !== 'grid' || context.owner !== grid) return null;
            return context;
        } catch (e) {
            return null;
        }
    }

    function captureGrid() {
        var context = gridContext();
        if (!context || !context.ready || !context.stable) return false;
        if (!context.visible || !context.scrolled) return false;
        var scroller = context.scroll_element;
        var content = context.content_root;
        if (!scroller || !content || !scroller.contains(content)) return false;
        var scrollerRect = scroller.getBoundingClientRect();
        if (scrollerRect.height <= 0) return false;
        var blocks = content.querySelectorAll(BLOCK_SELECTOR);
        if (!blocks.length) return false;
        var anchor = anchorAtReadingLine(scroller, scrollerRect, blocks);
        if (!anchor) return false;
        var record = {
            v: 1,
            user_id: user_id(),
            story_hash: context.story_hash,
            feed_id: String(context.feed_id),
            title: context.title || '',
            source: context.source || '',
            content_mode: context.content_mode === 'fulltext' ? 'fulltext' : 'rss',
            anchor: anchor,
            saved_at: now(),
            layout: 'grid'
        };
        if (saveRecord(record)) {
            render();
            return true;
        }
        return false;
    }

    function capture() {
        if (!state.userIntent) return;
        if (state.suppressCapture) return;
        if (state.restoring || now() < state.suppressUntil) return;
        var reader = state.reader;
        var assets = nb().assets;
        if (!reader || !assets || !assets.stories) return;
        var grid = gridReader();
        if (grid && typeof grid.is_open === 'function' && grid.is_open()) {
            captureGrid();
            return;
        }
        var story = reader.active_story;
        if (!story || !story.get || !story.get('selected')) return;
        var view = story.story_view;
        var content = contentElement(view);
        if (!content) return;
        var scroller = findScroller(reader);
        if (!scroller || !scroller.contains(content)) return;
        var scrollerRect = scroller.getBoundingClientRect();
        if (scrollerRect.height <= 0) return;
        var blocks = content.querySelectorAll(BLOCK_SELECTOR);
        if (!blocks.length) return;
        var anchor = anchorAtReadingLine(scroller, scrollerRect, blocks);
        if (!anchor) return;

        var hash = story.get('story_hash') || story.id || '';
        var feedId = story.get('story_feed_id');
        if (!hash || feedId === undefined || feedId === null) return;

        var feed = typeof story.feed === 'function' ? story.feed() : null;
        var source = feed && feed.get ? (feed.get('feed_title') || '') : '';
        var record = {
            v: 1,
            user_id: user_id(),
            story_hash: hash,
            feed_id: String(feedId),
            title: story.get('story_title') || '',
            source: source,
            content_mode: currentMode(view),
            anchor: anchor,
            saved_at: now()
        };
        if (saveRecord(record)) {
            render();
        }
    }

    function scheduleCapture(delay) {
        if (state.restoring) return;
        if (state.captureTimer) {
            window.clearTimeout(state.captureTimer);
        }
        state.captureTimer = window.setTimeout(function () {
            state.captureTimer = null;
            capture();
        }, typeof delay === 'number' ? delay : CAPTURE_DEBOUNCE);
    }

    // R57-A: close / explicit story switch / content-mode switch / page hide must
    // not lose the last reading position to a pending debounce.
    function flush() {
        if (state.captureTimer) {
            window.clearTimeout(state.captureTimer);
            state.captureTimer = null;
        }
        capture();
    }

    function targetInContext(context, record) {
        if (!context || !record || !record.anchor) return null;
        var content = context.content_root;
        var scroller = context.scroll_element;
        if (!content || !scroller || !scroller.contains(content)) return null;
        var blocks = content.querySelectorAll(BLOCK_SELECTOR);
        if (!blocks.length) return null;

        var index = clamp(record.anchor.paragraph, 0, blocks.length - 1);
        var block = blocks[index];
        var rect = block.getBoundingClientRect();
        var scrollerRect = scroller.getBoundingClientRect();
        if (rect.height <= 0) {
            var fallback = -1;
            for (var distance = 1; distance < blocks.length; distance++) {
                var after = index + distance;
                var before = index - distance;
                if (after < blocks.length && blocks[after].getBoundingClientRect().height > 0) {
                    fallback = after;
                    break;
                }
                if (before >= 0 && blocks[before].getBoundingClientRect().height > 0) {
                    fallback = before;
                    break;
                }
            }
            if (fallback === -1) return null;
            block = blocks[fallback];
            rect = block.getBoundingClientRect();
        }

        var blockTop = rect.top - scrollerRect.top + scroller.scrollTop;
        var target = blockTop + record.anchor.offset * rect.height - scrollerRect.height * LINE_RATIO;
        var maxScroll = scroller.scrollHeight - scroller.clientHeight;
        if (maxScroll > 0) target = Math.min(target, maxScroll);
        target = Math.max(0, target);

        return { scroller: scroller, target: target };
    }

    function restoreTarget(record) {
        if (!record || !record.anchor) return null;
        if (record.layout === 'grid') {
            var context = gridContext();
            if (!context || !context.ready || context.story_hash !== record.story_hash) return null;
            return targetInContext(context, record);
        }
        var reader = state.reader;
        var story = reader && reader.active_story;
        var view = story && story.story_view;
        var content = contentElement(view);
        if (!content) return null;
        var scroller = findScroller(reader);
        if (!scroller || !scroller.contains(content)) return null;
        return targetInContext({ content_root: content, scroll_element: scroller }, record);
    }

    function restoreAnchor(record) {
        var found = restoreTarget(record);
        if (!found) return false;
        state.restoring = true;
        found.scroller.scrollTop = found.target;
        state.suppressUntil = now() + 1200;
        return true;
    }

    // Images and fonts can still arrive after the first jump.  Keep the saved
    // reading line for a short window, but stop the moment the reader takes
    // over the scroll itself.
    function watchRestore(record) {
        var until = now() + 2500;
        var recheck = function () {
            if (now() > until) return;
            if (state.userIntent) return;
            if (state.pending) return;
            var reader = state.reader;
            var story = reader && reader.active_story;
            var hash = story && story.get ? (story.get('story_hash') || story.id) : '';
            if (!story || String(hash) !== record.story_hash) return;
            var found = restoreTarget(record);
            if (found && Math.abs(found.scroller.scrollTop - found.target) > 6) {
                found.scroller.scrollTop = found.target;
                state.suppressUntil = now() + 1200;
            }
            window.setTimeout(recheck, 250);
        };
        window.setTimeout(recheck, 250);
    }

    function stopRestoreTimer() {
        if (state.restoreTimer) {
            window.clearInterval(state.restoreTimer);
            state.restoreTimer = null;
        }
    }

    function failRestore() {
        stopRestoreTimer();
        state.pending = null;
        state.restoring = false;
        state.applyScheduled = false;
        state.gridOpenedFor = null;
        clearGridContinueRestore();
        clearRecord();
        clearPending();
        var message = gt('Continue reading was cleared: that story is no longer available in this feed.');
        setNotice(message);
        render();
        var utils = nb().utils;
        if (utils && typeof utils.show_message === 'function') {
            utils.show_message(message);
        }
    }

    function giveUpRestore() {
        stopRestoreTimer();
        state.pending = null;
        state.restoring = false;
        state.applyScheduled = false;
        state.gridOpenedFor = null;
        clearGridContinueRestore();
        state.suppressUntil = now() + 800;
        clearPending();
        render();
    }

    function toastFailureVisible() {
        var toasts = document.querySelectorAll('.NB-message-text');
        for (var i = 0; i < toasts.length; i++) {
            if (state.initialToasts.indexOf(toasts[i]) !== -1) continue;
            var text = toasts[i].textContent || '';
            if (/no longer available in this feed|Could not load that story/i.test(text)) {
                return true;
            }
        }
        return false;
    }

    function alignContentMode(view, record) {
        if (currentMode(view) === record.content_mode && !view._content_loading) return true;
        var selector = '.NB-story-content-mode[data-content-mode="' + record.content_mode + '"]';
        var button = view.$el.find(selector);
        if (!button.length) return false;
        if (state.modeClickedFor !== record.story_hash + ':' + record.content_mode) {
            state.modeClickedFor = record.story_hash + ':' + record.content_mode;
            state.modeClickedAt = now();
            try {
                button.first().trigger('click');
            } catch (e) {
                return false;
            }
        }
        return currentMode(view) === record.content_mode && !view._content_loading;
    }

    function contentSettled(view, content) {
        var images = content.querySelectorAll('img');
        for (var i = 0; i < images.length; i++) {
            if (!images[i].complete) return false;
        }
        if (document.fonts && document.fonts.status === 'loading') return false;
        return true;
    }

    function readerPinningStory(reader) {
        if (!reader) return false;
        if (reader.flags && reader.flags.scrolling_by_selecting_story_title) return true;
        var titles = nb().app && nb().app.story_titles;
        if (titles && titles.flags && titles.flags.maintaining_scroll) return true;
        return false;
    }

    function bindUserIntent() {
        if (state.intentBound) return;
        state.intentBound = true;
        var mark = function () { state.userIntent = true; };
        var events = ['wheel', 'touchstart', 'pointerdown', 'mousedown', 'keydown'];
        for (var i = 0; i < events.length; i++) {
            document.addEventListener(events[i], mark, { capture: true, passive: true });
        }
    }

    function gridStoryTitleView(story) {
        if (story && story.story_title_view) return story.story_title_view;
        var titles = nb().app && nb().app.story_titles;
        var views = titles && titles.stories;
        if (!views || !views.length) return null;
        for (var i = 0; i < views.length; i++) {
            if (views[i] && views[i].model === story) return views[i];
        }
        return null;
    }

    function clearGridContinueRestore() {
        var grid = gridReader();
        if (!grid) return;
        grid._continue_restore = null;
        grid._continue_restore_fallback = false;
    }

    // R57-A: restore a grid record by opening the overlay itself. The reader's
    // saved layout preference is never touched; only this overlay is shown.
    function pollGridRestore(pending, story, elapsed) {
        var grid = gridReader();
        if (!grid || typeof grid.open !== 'function') {
            if (elapsed > RESTORE_TIMEOUT) giveUpRestore();
            return;
        }
        var context = gridContext();
        if (!context || context.story_hash !== pending.story_hash) {
            if (elapsed > RESTORE_TIMEOUT) {
                giveUpRestore();
                return;
            }
            if (state.gridOpenedFor === pending.story_hash) return;
            var titleView = gridStoryTitleView(story);
            if (!titleView) return;
            state.gridOpenedFor = pending.story_hash;
            state.restoreFoundAt = 0;
            state.modeClickedAt = 0;
            grid.open(story, titleView, {
                continue_restore: {
                    story_hash: pending.story_hash,
                    content_mode: pending.content_mode
                }
            });
            return;
        }
        if (!state.restoreFoundAt) state.restoreFoundAt = now();
        var wantsFulltext = pending.content_mode === 'fulltext';
        var hasFulltext = !!(story.get && story.get('original_text'));
        var hasRss = !!(story.get && story.get('story_content'));
        var modeOk = false;
        if (wantsFulltext) {
            modeOk = context.content_mode === 'fulltext' ||
                (!hasFulltext && context.content_mode === 'rss' && !!grid._continue_restore_fallback);
        } else {
            if (!hasRss) {
                // The saved mode cannot be reproduced: do not guess a position in
                // different text, and do not silently switch to another story.
                clearGridContinueRestore();
                giveUpRestore();
                return;
            }
            modeOk = context.content_mode === 'rss';
        }
        if (!modeOk || !context.ready) {
            if (elapsed > RESTORE_TIMEOUT) {
                clearGridContinueRestore();
                giveUpRestore();
            }
            return;
        }
        if (!contentSettled(null, context.content_root) && now() - state.restoreFoundAt < LAYOUT_GRACE) return;
        if (readerPinningStory(state.reader)) return;
        if (state.applyScheduled) return;
        state.applyScheduled = true;
        window.requestAnimationFrame(function () {
            window.requestAnimationFrame(function () {
                if (!state.pending) {
                    state.applyScheduled = false;
                    return;
                }
                var live = gridContext();
                if (!live || live.story_hash !== pending.story_hash) {
                    state.applyScheduled = false;
                    return;
                }
                if (readerPinningStory(state.reader)) {
                    state.applyScheduled = false;
                    return;
                }
                var record = state.pending;
                if (!restoreAnchor(record)) {
                    clearGridContinueRestore();
                    giveUpRestore();
                    return;
                }
                clearGridContinueRestore();
                stopRestoreTimer();
                state.pending = null;
                state.applyScheduled = false;
                clearPending();
                state.suppressUntil = now() + 1200;
                window.setTimeout(function () {
                    state.restoring = false;
                }, 500);
                render();
                watchRestore(record);
            });
        });
    }

    function pollRestore() {
        var pending = state.pending;
        if (!pending) {
            stopRestoreTimer();
            return;
        }
        if (toastFailureVisible()) {
            failRestore();
            return;
        }
        var elapsed = now() - state.restoreStartedAt;
        var reader = state.reader;
        var story = reader && reader.active_story;
        var hash = story && story.get ? (story.get('story_hash') || story.id) : '';
        if (!story || String(hash) !== pending.story_hash) {
            if (elapsed > RESTORE_TIMEOUT) {
                failRestore();
            }
            return;
        }
        if (pending.layout === 'grid') {
            pollGridRestore(pending, story, elapsed);
            return;
        }
        var view = story.story_view;
        var content = contentElement(view);
        if (!content || content.getBoundingClientRect().height <= 0) {
            if (elapsed > RESTORE_TIMEOUT) {
                giveUpRestore();
            }
            return;
        }
        if (!state.restoreFoundAt) {
            state.restoreFoundAt = now();
        }
        var modeOk = alignContentMode(view, pending);
        if (!modeOk) {
            if (state.modeClickedAt && now() - state.modeClickedAt > MODE_TIMEOUT) {
                // The saved content mode could not be reproduced.  Do not guess a
                // position in different text; keep the story open at its start.
                giveUpRestore();
            } else if (elapsed > RESTORE_TIMEOUT) {
                giveUpRestore();
            }
            return;
        }
        var settledAt = state.modeClickedAt || state.restoreFoundAt;
        if (!contentSettled(view, content) && now() - settledAt < LAYOUT_GRACE) {
            return;
        }
        // The reader keeps the selected story pinned for two seconds after a
        // selection (story_list_view.maintain_scroll_position).  Applying the
        // saved position before that window ends would be undone by its own
        // correction, so wait until the selection has fully settled.
        if (now() - state.restoreFoundAt < SELECTION_SETTLE) {
            return;
        }
        if (state.modeClickedAt && now() - state.modeClickedAt < 600) {
            return;
        }
        if (readerPinningStory(reader)) return;
        if (state.applyScheduled) return;
        state.applyScheduled = true;
        window.requestAnimationFrame(function () {
            window.requestAnimationFrame(function () {
                if (!state.pending) return;
                if (readerPinningStory(state.reader)) {
                    state.applyScheduled = false;
                    return;
                }
                var record = state.pending;
                if (!restoreAnchor(record)) {
                    giveUpRestore();
                    return;
                }
                stopRestoreTimer();
                state.pending = null;
                state.applyScheduled = false;
                clearPending();
                state.suppressUntil = now() + 1200;
                window.setTimeout(function () {
                    state.restoring = false;
                }, 500);
                render();
                watchRestore(record);
            });
        });
    }

    function armRestore() {
        if (state.restoreTimer || state.pending) return;
        var pending = readPending();
        if (!pending) return;
        var record = loadRecord();
        if (!record || record.story_hash !== pending.record.story_hash ||
            record.feed_id !== pending.record.feed_id) {
            clearPending();
            return;
        }
        var param = storyParam();
        if (!param || param !== record.story_hash) {
            clearPending();
            return;
        }
        state.pending = record;
        state.restoring = true;
        state.restoreStartedAt = now();
        state.restoreFoundAt = 0;
        state.applyScheduled = false;
        state.modeClickedFor = null;
        state.modeClickedAt = 0;
        state.gridOpenedFor = null;
        state.initialToasts = Array.prototype.slice.call(document.querySelectorAll('.NB-message-text'));
        state.restoreTimer = window.setInterval(pollRestore, 150);
    }

    function open() {
        var record = loadRecord();
        if (!record) {
            render();
            return false;
        }
        if (!writePending(record)) {
            return false;
        }
        var url = deepLink(record);
        var absolute = '';
        try {
            absolute = new URL(url, window.location.href).href;
        } catch (e) {}
        if (absolute && absolute === window.location.href) {
            window.location.reload();
        } else {
            window.location.href = url;
        }
        return true;
    }

    function clear() {
        clearRecord();
        clearNotice();
        clearPending();
        state.pending = null;
        state.restoring = false;
        state.suppressCapture = true;
        state.gridOpenedFor = null;
        clearGridContinueRestore();
        stopRestoreTimer();
        render();
    }

    function clearCurrentUser() {
        clearRecord();
        clearNotice();
        clearPending();
        state.pending = null;
        state.restoring = false;
        state.suppressCapture = true;
        state.gridOpenedFor = null;
        clearGridContinueRestore();
        stopRestoreTimer();
    }

    function onStoryUnavailable(hash) {
        if (!hash) return;
        var record = loadRecord();
        if (!record || record.story_hash !== hash) return;
        if (state.pending && state.pending.story_hash === hash) {
            failRestore();
            return;
        }
        clearRecord();
        setNotice(gt('Continue reading was cleared: that story is no longer available in this feed.'));
        render();
    }

    function bindReader(reader) {
        if (!reader || state.boundReader === reader) return;
        state.boundReader = reader;
        state.reader = reader;

        var $ = window.jQuery;
        if ($) {
            var onScroll = function () {
                state.suppressCapture = false;
                if (state.restoring || now() < state.suppressUntil) return;
                scheduleCapture(CAPTURE_DEBOUNCE);
            };
            try {
                var scroller = reader.story_scroller();
                if (scroller && scroller.on) scroller.on('scroll.reader_continue', onScroll);
            } catch (e) {}
            $('.NB-feed-stories-container, .NB-story-titles, .NB-text-view').each(function () {
                $(this).off('scroll.reader_continue').on('scroll.reader_continue', onScroll);
            });
            $(document).off('click.reader_continue').on('click.reader_continue', '.NB-story-content-mode, .NB-grid-reader-content-mode, .NB-grid-reader-saved-fulltext', function () {
                state.suppressCapture = false;
                scheduleCapture(900);
            });
        }

        var stories = nb().assets && nb().assets.stories;
        if (stories && stories.on) {
            stories.off('change:selected.reader_continue');
            stories.on('change:selected.reader_continue', function (story, selected) {
                if (!selected) return;
                state.suppressCapture = false;
                if (state.restoring) return;
                scheduleCapture(SELECTION_CAPTURE_DELAY);
                window.setTimeout(function () {
                    if (!state.restoring) scheduleCapture(0);
                }, 1500);
            });
        }

        if (!reader._nbContinueWrapped && typeof reader.logout === 'function') {
            var originalLogout = reader.logout;
            reader.logout = function () {
                clearCurrentUser();
                return originalLogout.apply(this, arguments);
            };
            reader._nbContinueWrapped = true;
        }

    }

    function bindUI() {
        document.addEventListener('keydown', function (event) {
            if (event.defaultPrevented || event.altKey || event.ctrlKey || event.metaKey) return;
            var key = event.key;
            if (key !== 'Enter' && key !== ' ' && key !== 'Spacebar') return;
            var target = event.target;
            if (!target || target.nodeType !== 1) return;

            var actionEl = target.closest('[data-continue-action]');
            var rail = target.closest('#' + RAIL_ID);
            if (!actionEl && !rail) return;

            var action = actionEl ? actionEl.getAttribute('data-continue-action') : 'open';
            event.preventDefault();
            event.stopPropagation();
            if (action === 'clear') {
                clear();
            } else if (action === 'open') {
                open();
            }
        }, true);

        document.addEventListener('click', function (event) {
            var target = event.target;
            if (!target || target.nodeType !== 1) return;

            var logout = target.closest('a[href*="logout"], .NB-task-logout, .NB-menu-manage-logout');
            if (logout) {
                clearCurrentUser();
                return;
            }

            var actionEl = target.closest('[data-continue-action]');
            var rail = target.closest('#' + RAIL_ID);
            if (!actionEl && !rail) return;
            var action = actionEl ? actionEl.getAttribute('data-continue-action') : 'open';
            if (action === 'clear') {
                event.preventDefault();
                event.stopPropagation();
                clear();
                return;
            }
            if (action === 'open') {
                event.preventDefault();
                event.stopPropagation();
                open();
            }
        }, true);

        // R57-A: the grid overlay scrolls inside .NB-grid-reader-body, which is
        // not reader.story_scroller(). Capture phase catches its scroll events.
        document.addEventListener('scroll', function (event) {
            var target = event.target;
            if (!target || target.nodeType !== 1) return;
            if (!target.classList || !target.classList.contains('NB-grid-reader-body')) return;
            state.suppressCapture = false;
            if (state.restoring || now() < state.suppressUntil) return;
            if (target.scrollTop <= 0) return;
            scheduleCapture(CAPTURE_DEBOUNCE);
        }, true);

        window.addEventListener('storage', function (event) {
            if (!event.key || event.key.indexOf('nb-continue-reading:') !== 0) return;
            render();
        });

        if (!state.lifecycleBound) {
            state.lifecycleBound = true;
            window.addEventListener('pagehide', function () {
                if (state.captureTimer) {
                    window.clearTimeout(state.captureTimer);
                    state.captureTimer = null;
                }
                capture();
            });
            document.addEventListener('visibilitychange', function () {
                if (document.visibilityState === 'hidden') {
                    if (state.captureTimer) {
                        window.clearTimeout(state.captureTimer);
                        state.captureTimer = null;
                    }
                    capture();
                }
            });
        }
    }

    function ready(reader) {
        state.reader = reader;
        try {
            bindReader(reader);
        } finally {
            // Render before publishing ready: an observer that sees ready must
            // also see the rail/card already painted from the stored record.
            render();
            armRestore();
            state.ready = true;
        }
    }

    function boot() {
        // base.html resets window.NEWSBLUR after the head inline script, so a
        // controller injected before it must re-attach once the page is parsed.
        var current = nb();
        current.ReaderContinue = api;
        if (state.booted) return;
        state.booted = true;
        bindUserIntent();
        bindUI();
        render();

        if (document.readyState === 'loading') {
            document.addEventListener('DOMContentLoaded', render);
        }
        window.addEventListener('load', render);
        window.addEventListener('pageshow', render);

        var started = now();
        var timer = window.setInterval(function () {
            var reader = nb().reader;
            if (reader && nb().assets && nb().assets.stories) {
                window.clearInterval(timer);
                ready(reader);
                return;
            }
            if (now() - started > 60000) {
                window.clearInterval(timer);
                render();
            }
        }, 100);
        if (nb().reader && nb().assets && nb().assets.stories) {
            window.clearInterval(timer);
            ready(nb().reader);
        }
    }

    var api = {
        version: 1,
        STORAGE_PREFIX: STORAGE_PREFIX,
        init: boot,
        open: open,
        clear: clear,
        render: render,
        capture: capture,
        scheduleCapture: scheduleCapture,
        flush: flush,
        on_story_unavailable: onStoryUnavailable,
        clear_current_user: clearCurrentUser,
        _state: state,
        _sanitizeRecord: sanitizeRecord
    };
    nb().ReaderContinue = api;

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', boot);
    } else {
        boot();
    }
})(window, document);
