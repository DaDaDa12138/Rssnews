(function () {
    'use strict';

    var root = document.getElementById('NB-search-app');
    if (!root || !window.fetch) {
        return;
    }

    var api = root.getAttribute('data-search-url') || (window.NEWSBLUR && NEWSBLUR.URLs && NEWSBLUR.URLs['unified-search']) || '';
    var form = document.getElementById('NB-search-form');
    var input = document.getElementById('NB-search-input');
    var resultsEl = document.getElementById('NB-search-results');
    var countEl = document.getElementById('NB-search-count');
    var moreBtn = document.getElementById('NB-search-more');
    var sourceEl = document.getElementById('NB-search-source');
    var tagEl = document.getElementById('NB-search-tag');
    var fromEl = document.getElementById('NB-search-from');
    var toEl = document.getElementById('NB-search-to');
    var sortEl = document.getElementById('NB-search-sort');
    var clearBtn = document.getElementById('NB-search-clear');
    var scopeButtons = Array.prototype.slice.call(root.querySelectorAll('.NB-search-scope'));
    var selectedCountEl = document.getElementById('NB-search-selected-count');
    var selectPageBtn = document.getElementById('NB-search-select-page');
    var clearSelectionBtn = document.getElementById('NB-search-select-clear');
    var askOpenBtn = document.getElementById('NB-search-ask-open');
    var archiveBtn = document.getElementById('NB-search-archive');
    var followConfirmWrap = document.getElementById('NB-search-follow-confirm-wrap');
    var followConfirm = document.getElementById('NB-search-follow-confirm');
    var followBtn = document.getElementById('NB-search-follow');
    var followPanel = document.getElementById('NB-search-follow-panel');
    var followNameEl = document.getElementById('NB-search-follow-name');
    var followQueryEl = document.getElementById('NB-search-follow-query');
    var followScopeEl = document.getElementById('NB-search-follow-scope');
    var followSaveBtn = document.getElementById('NB-search-follow-save');
    var followCancelBtn = document.getElementById('NB-search-follow-cancel');
    var followStatusEl = document.getElementById('NB-search-follow-status');
    var panel = document.getElementById('NB-research-panel');
    var researchCloseBtn = document.getElementById('NB-research-close');
    var researchScopeEl = document.getElementById('NB-research-scope');
    var researchSelectedEl = document.getElementById('NB-research-selected');
    var researchNotesEl = document.getElementById('NB-research-notes');
    var researchBudgetEl = document.getElementById('NB-research-budget');
    var researchContextNoticeEl = document.getElementById('NB-research-context-notice');
    var allSavedBtn = document.getElementById('NB-search-all-saved');
    var researchForm = document.getElementById('NB-research-form');
    var researchQuestionEl = document.getElementById('NB-research-question');
    var researchQuestionLabel = document.getElementById('NB-research-question-label');
    var researchSubmitBtn = document.getElementById('NB-research-submit');
    var researchStopBtn = document.getElementById('NB-research-stop');
    var researchNewBtn = document.getElementById('NB-research-new');
    var researchStatusEl = document.getElementById('NB-research-status');
    var researchAnswerEl = document.getElementById('NB-research-answer');
    var researchSourcesEl = document.getElementById('NB-research-sources');
    var researchExportEl = document.getElementById('NB-research-export');
    var researchErrorEl = document.getElementById('NB-research-error');
    var researchHistoryEl = document.getElementById('NB-research-history');
    var researchHistoryListEl = document.getElementById('NB-research-history-list');
    var MAX_SELECTED = 20;
    var state = {
        q: '', scope: 'all', source: '', tag: '', date_from: '', date_to: '',
        sort: 'relevance', page: 1, pageSize: 20, hasMore: false,
        loading: false, controller: null, requestId: 0,
        items: {}, selected: new Map(), includeNotes: false, researchId: '',
        historyMode: false, hashes: [], pendingSelected: [], ask: false,
        research: {
            digestId: null, parentId: null, active: false, terminal: false,
            raw: '', sources: [], question: '', controller: null, clientJobId: '',
            lastSeq: 0, retries: 0, selectionHashes: null, storyCount: 0,
            selectionInfo: null, includeNotes: false, frozen: false
        }
    };
    var debounceTimer = null;
    var RETURN_KEY = 'nb-search-return';

    function t(text) {
        return (window.gettext ? window.gettext(text) : text);
    }

    function fmt(text, values) {
        var out = t(text);
        Object.keys(values || {}).forEach(function (key) {
            out = out.replace(new RegExp('%\\(' + key + '\\)s', 'g'), String(values[key]));
        });
        return out;
    }

    function readUrl() {
        var params = new URLSearchParams(window.location.search);
        state.q = params.get('q') || '';
        state.scope = params.get('scope') || 'all';
        state.source = params.get('source') || '';
        state.tag = params.get('tag') || '';
        state.date_from = params.get('date_from') || '';
        state.date_to = params.get('date_to') || '';
        state.sort = params.get('sort') || 'relevance';
        state.page = Math.max(1, parseInt(params.get('page') || '1', 10) || 1);
        var researchParam = params.get('research') || '';
        state.historyMode = researchParam === 'history';
        state.researchId = state.historyMode ? '' : researchParam;
        var hashParam = params.get('hashes') || '';
        state.hashes = hashParam.split(',').map(function (value) { return value.trim(); })
            .filter(Boolean).slice(0, 20);
        state.pendingSelected = (params.get('selected') || '').split(',')
            .map(function (value) { return value.trim(); }).filter(Boolean).slice(0, 20);
        if (!state.hashes.length && state.pendingSelected.length) {
            state.hashes = state.pendingSelected.slice();
        }
        state.ask = params.get('ask') === '1';
        if (['all', 'articles', 'saved', 'notes'].indexOf(state.scope) < 0) {
            state.scope = 'all';
        }
        if (['relevance', 'recent'].indexOf(state.sort) < 0) {
            state.sort = 'relevance';
        }
    }

    function writeUrl(push) {
        var params = new URLSearchParams();
        if (state.q) { params.set('q', state.q); }
        if (state.scope !== 'all') { params.set('scope', state.scope); }
        if (state.source) { params.set('source', state.source); }
        if (state.tag) { params.set('tag', state.tag); }
        if (state.date_from) { params.set('date_from', state.date_from); }
        if (state.date_to) { params.set('date_to', state.date_to); }
        if (state.sort !== 'relevance') { params.set('sort', state.sort); }
        if (state.page > 1) { params.set('page', String(state.page)); }
        if (state.researchId) { params.set('research', state.researchId); }
        else if (state.historyMode) { params.set('research', 'history'); }
        if (state.hashes.length) { params.set('hashes', state.hashes.join(',')); }
        if (state.pendingSelected.length) { params.set('selected', state.pendingSelected.join(',')); }
        if (state.ask) { params.set('ask', '1'); }
        var query = params.toString();
        var url = window.location.pathname + (query ? '?' + query : '');
        if (push) {
            window.history.pushState({ search: true }, '', url);
        } else {
            window.history.replaceState({ search: true }, '', url);
        }
    }

    function syncControls() {
        input.value = state.q;
        sourceEl.value = state.source;
        tagEl.value = state.tag;
        fromEl.value = state.date_from;
        toEl.value = state.date_to;
        sortEl.value = state.sort;
        scopeButtons.forEach(function (button) {
            var active = button.getAttribute('data-scope') === state.scope;
            button.classList.toggle('NB-active', active);
            button.setAttribute('aria-pressed', active ? 'true' : 'false');
        });
    }

    function option(value, label, selected) {
        var node = document.createElement('option');
        node.value = value;
        node.textContent = label;
        if (value === selected) {
            node.selected = true;
        }
        return node;
    }

    function updateFilterOptions(data) {
        if (sourceEl && Array.isArray(data.sources)) {
            var selectedSource = state.source;
            sourceEl.innerHTML = '';
            sourceEl.appendChild(option('', t('All sources'), selectedSource));
            data.sources.forEach(function (source) {
                sourceEl.appendChild(option(String(source.id), source.title || String(source.id), selectedSource));
            });
            sourceEl.value = selectedSource;
        }
        if (tagEl && Array.isArray(data.tags)) {
            var selectedTag = state.tag;
            tagEl.innerHTML = '';
            tagEl.appendChild(option('', t('All tags'), selectedTag));
            data.tags.forEach(function (tag) {
                tagEl.appendChild(option(tag.tag, tag.tag + (tag.count ? ' (' + tag.count + ')' : ''), selectedTag));
            });
            tagEl.value = selectedTag;
        }
    }

    function formatDate(value) {
        if (!value) { return ''; }
        var date = new Date(value);
        if (isNaN(date.getTime())) { return value; }
        try {
            return date.toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' });
        } catch (e) {
            return value.slice(0, 10);
        }
    }

    function labelFor(field) {
        var labels = {
            title: t('Title'), body: t('Article text'), note: t('My note'),
            highlight: t('Highlight'), highlight_note: t('Highlight note'), tag: t('Tag')
        };
        return labels[field] || field || t('Match');
    }

    function articleUrl(item, highlightId) {
        var url;
        if (item.saved && item.in_library === false) {
            url = '/saved?story=' + encodeURIComponent(item.story_hash || '');
        } else if (item.feed_id) {
            url = '/site/' + encodeURIComponent(String(item.feed_id)) + '/?story=' + encodeURIComponent(item.story_hash || '');
        } else {
            return item.permalink || '#';
        }
        if (highlightId) {
            url += '&highlight=' + encodeURIComponent(highlightId);
        }
        return url;
    }

    function badge(text, className) {
        var node = document.createElement('span');
        node.className = 'NB-search-badge ' + (className || '');
        node.textContent = text;
        return node;
    }

    function csrfToken() {
        return (window.NEWSBLUR && NEWSBLUR.csrf_token) ? NEWSBLUR.csrf_token() : '';
    }

    function hasNotes(item) {
        return !!(item && (item.notes || (item.highlights && item.highlights.length)));
    }

    function selectedHashes() {
        return Array.from(state.selected.keys());
    }

    function arraysEqual(a, b) {
        if (!a || !b || a.length !== b.length) { return false; }
        for (var i = 0; i < a.length; i += 1) {
            if (a[i] !== b[i]) { return false; }
        }
        return true;
    }

    function selectionLabel(item) {
        var title = (item && item.title) || t('Untitled');
        return title;
    }

    function updateSelectionUi() {
        var count = state.selected.size;
        if (selectedCountEl) {
            selectedCountEl.textContent = count
                ? fmt('%(count)s selected · %(limit)s max', { count: count, limit: MAX_SELECTED })
                : t('No documents selected');
        }
        if (askOpenBtn) { askOpenBtn.disabled = count === 0 || state.research.active; }
        if (archiveBtn) { archiveBtn.disabled = count === 0 || state.research.active; }
        if (clearSelectionBtn) { clearSelectionBtn.disabled = count === 0; }
        var pageItems = Array.prototype.slice.call(resultsEl.querySelectorAll('.NB-search-result'));
        var pageHashes = pageItems.map(function (node) { return node.getAttribute('data-story-hash') || ''; }).filter(Boolean);
        var allPage = pageHashes.length > 0 && pageHashes.every(function (hash) { return state.selected.has(hash); });
        if (selectPageBtn) {
            selectPageBtn.textContent = allPage ? t('Clear page') : t('Select page');
            selectPageBtn.disabled = pageHashes.length === 0 || state.research.active;
        }
        pageItems.forEach(function (node) {
            var hash = node.getAttribute('data-story-hash') || '';
            node.classList.toggle('NB-search-result-selected', state.selected.has(hash));
            var check = node.querySelector('.NB-search-check');
            if (check) { check.checked = state.selected.has(hash); }
        });
        renderSelectedList();
        renderResearchScope();
    }

    function renderSelectedList() {
        if (!researchSelectedEl) { return; }
        researchSelectedEl.innerHTML = '';
        if (state.research.frozen) {
            researchSelectedEl.hidden = true;
            return;
        }
        researchSelectedEl.hidden = state.selected.size === 0;
        state.selected.forEach(function (item, hash) {
            var row = document.createElement('li');
            row.className = 'NB-research-selected-item';
            var title = document.createElement('span');
            title.className = 'NB-research-selected-title';
            title.textContent = selectionLabel(item);
            row.appendChild(title);
            if (item.saved) {
                row.appendChild(badge(t('Saved'), 'NB-search-badge-saved'));
            }
            if (hasNotes(item)) {
                row.appendChild(badge(
                    state.includeNotes ? t('Notes included') : t('Notes private'),
                    state.includeNotes ? 'NB-research-badge-notes' : ''
                ));
            }
            var remove = document.createElement('button');
            remove.type = 'button';
            remove.className = 'NB-research-remove';
            remove.setAttribute('data-hash', hash);
            remove.setAttribute('aria-label', fmt('Remove %(title)s', { title: selectionLabel(item) }));
            remove.textContent = '×';
            row.appendChild(remove);
            researchSelectedEl.appendChild(row);
        });
    }

    function renderResearchScope() {
        if (!researchScopeEl) { return; }
        if (state.research.frozen) {
            return;
        } else if (state.research.active) {
            return;
        } else if (state.selected.size) {
            researchScopeEl.textContent = fmt(
                '%(count)s selected · at most %(limit)s documents per question',
                { count: state.selected.size, limit: MAX_SELECTED }
            );
        } else {
            researchScopeEl.textContent = t('Select documents in the results below.');
        }
    }

    function toggleSelection(hash, checked) {
        if (!hash) { return; }
        if (checked) {
            if (state.selected.has(hash)) { return; }
            if (state.selected.size >= MAX_SELECTED) {
                showResearchError(fmt('Select at most %(count)s documents.', { count: MAX_SELECTED }));
                updateSelectionUi();
                return;
            }
            var item = state.items[hash] || { story_hash: hash, title: hash };
            state.selected.set(hash, item);
        } else {
            state.selected.delete(hash);
        }
        if (!state.research.active && !state.research.frozen) {
            state.research.selectionHashes = selectedHashes();
            state.research.includeNotes = !!(researchNotesEl && researchNotesEl.checked);
        }
        updateSelectionUi();
    }

    function renderEvidence(item, evidence) {
        var wrap = document.createElement('div');
        wrap.className = 'NB-search-evidence-list';
        (evidence || []).forEach(function (entry) {
            var row = document.createElement('div');
            row.className = 'NB-search-evidence';
            var label = document.createElement('span');
            label.className = 'NB-search-evidence-label';
            label.textContent = labelFor(entry.field);
            var text = document.createElement('span');
            text.className = 'NB-search-evidence-text';
            text.textContent = entry.text || '';
            row.appendChild(label);
            row.appendChild(text);
            if (entry.highlight_id && item.feed_id) {
                var locate = document.createElement('a');
                locate.className = 'NB-search-locate';
                locate.href = articleUrl(item, entry.highlight_id);
                locate.textContent = entry.anchor_status === 'anchored' ? t('Locate highlight') : t('Open saved quote');
                row.appendChild(locate);
                if (entry.anchor_status && entry.anchor_status !== 'anchored') {
                    var warning = document.createElement('span');
                    warning.className = 'NB-search-anchor-warning';
                    warning.textContent = entry.anchor_status === 'orphaned'
                        ? t('Original passage changed; the saved quote is preserved.')
                        : (entry.anchor_status === 'translated'
                            ? t('Saved from a translation; the original passage is not marked.')
                            : t('Several matching passages; open to check the saved quote.'));
                    row.appendChild(warning);
                }
            }
            wrap.appendChild(row);
        });
        return wrap;
    }

    function renderItem(item) {
        var article = document.createElement('article');
        article.className = 'NB-search-result';
        var storyHash = item.story_hash || '';
        if (storyHash) {
            state.items[storyHash] = item;
            article.setAttribute('data-story-hash', storyHash);
            article.classList.toggle('NB-search-result-selected', state.selected.has(storyHash));
        }

        var selectLabel = document.createElement('label');
        selectLabel.className = 'NB-search-select';
        var selectInput = document.createElement('input');
        selectInput.type = 'checkbox';
        selectInput.className = 'NB-search-check';
        selectInput.value = storyHash;
        selectInput.checked = state.selected.has(storyHash);
        selectInput.setAttribute('aria-label', fmt('Select %(title)s', { title: item.title || t('Untitled') }));
        selectLabel.appendChild(selectInput);
        var selectText = document.createElement('span');
        selectText.textContent = t('Select');
        selectLabel.appendChild(selectText);
        article.appendChild(selectLabel);

        var head = document.createElement('div');
        head.className = 'NB-search-result-head';
        var title = document.createElement('a');
        title.className = 'NB-search-result-title';
        var highlightId = (item.evidence || []).map(function (e) { return e.highlight_id; }).filter(Boolean)[0] ||
            ((item.highlights || [])[0] && item.highlights[0].id) || '';
        title.href = articleUrl(item, highlightId);
        title.textContent = item.title || t('Untitled');
        head.appendChild(title);

        var badges = document.createElement('div');
        badges.className = 'NB-search-badges';
        if (item.saved) { badges.appendChild(badge(t('Saved'), 'NB-search-badge-saved')); }
        if (item.read_state === 'unread') { badges.appendChild(badge(t('Unread'), 'NB-search-badge-unread')); }
        else if (item.read_state === 'read') { badges.appendChild(badge(t('Read'), 'NB-search-badge-read')); }
        if (item.language) { badges.appendChild(badge(String(item.language).toUpperCase(), 'NB-search-badge-lang')); }
        head.appendChild(badges);
        article.appendChild(head);

        var meta = document.createElement('p');
        meta.className = 'NB-search-result-meta';
        var metaBits = [];
        if (item.source) { metaBits.push(item.source); }
        if (item.date) { metaBits.push(formatDate(item.date)); }
        if (item.highlight_count) { metaBits.push(fmt(item.highlight_count === 1 ? '%(count)s highlight' : '%(count)s highlights', { count: item.highlight_count })); }
        meta.textContent = metaBits.join(' · ');
        article.appendChild(meta);

        if (item.evidence && item.evidence.length) {
            article.appendChild(renderEvidence(item, item.evidence));
        } else if (item.notes) {
            var note = document.createElement('p');
            note.className = 'NB-search-note-preview';
            note.textContent = item.notes.slice(0, 280);
            article.appendChild(note);
        }

        if (item.tags && item.tags.length) {
            var tags = document.createElement('div');
            tags.className = 'NB-search-tags';
            item.tags.forEach(function (tag) {
                var chip = document.createElement('span');
                chip.className = 'NB-search-tag';
                chip.textContent = '#' + tag;
                tags.appendChild(chip);
            });
            article.appendChild(tags);
        }

        var footer = document.createElement('div');
        footer.className = 'NB-search-result-footer';
        var open = document.createElement('a');
        open.className = 'NB-search-open';
        open.href = title.href;
        open.textContent = t('Open article');
        footer.appendChild(open);
        if (item.saved) {
            var savedLink = document.createElement('a');
            savedLink.className = 'NB-search-open';
            savedLink.href = '/saved/knowledge';
            savedLink.textContent = t('Knowledge workspace');
            footer.appendChild(savedLink);
        }
        article.appendChild(footer);
        return article;
    }

    function saveSearchReturn() {
        try {
            window.sessionStorage.setItem(RETURN_KEY, JSON.stringify({
                url: window.location.pathname + window.location.search,
                scrollY: window.scrollY || window.pageYOffset || 0
            }));
        } catch (e) { /* storage may be disabled */ }
    }

    function restoreSearchReturn() {
        try {
            var saved = JSON.parse(window.sessionStorage.getItem(RETURN_KEY) || 'null');
            if (!saved || saved.url !== window.location.pathname + window.location.search) { return; }
            window.sessionStorage.removeItem(RETURN_KEY);
            window.requestAnimationFrame(function () {
                window.scrollTo(0, saved.scrollY || 0);
            });
        } catch (e) { /* storage may be disabled */ }
    }

    function renderResults(data, append) {
        if (!append) {
            resultsEl.innerHTML = '';
        }
        (data.results || []).forEach(function (item) {
            resultsEl.appendChild(renderItem(item));
        });
        if (!append && (!data.results || !data.results.length)) {
            var empty = document.createElement('p');
            empty.className = 'NB-search-empty';
            empty.textContent = state.q
                ? t('No matches in your library. Try a shorter term or a different scope.')
                : t('Your library has no items for these filters.');
            resultsEl.appendChild(empty);
        }
        state.hasMore = !!data.has_more;
        moreBtn.hidden = !state.hasMore;
        var total = data.candidate_count;
        var bounded = data.bounded || data.total_is_bounded;
        var shown = resultsEl.querySelectorAll('.NB-search-result').length;
        if (state.q) {
            var countKey = bounded
                ? '%(shown)s shown · %(total)s+ candidates (bounded window)'
                : '%(shown)s shown · %(total)s candidates';
            countEl.textContent = fmt(countKey, { shown: shown, total: total });
        } else {
            countEl.textContent = fmt('%(shown)s shown · bounded recent window', { shown: shown });
        }
        if (allSavedBtn) {
            allSavedBtn.hidden = !(bounded && state.scope === 'all' && state.q);
        }
        countEl.setAttribute('data-ai-calls', String(data.ai_calls || 0));
        if (!append && state.pendingSelected.length) {
            state.pendingSelected.forEach(function (hash) {
                if (state.items[hash] && !state.selected.has(hash) && state.selected.size < MAX_SELECTED) {
                    state.selected.set(hash, state.items[hash]);
                }
            });
            state.pendingSelected = [];
            if (state.ask) {
                state.ask = false;
                writeUrl(false);
                openForSelection();
            }
        }
        if (!append) { restoreSearchReturn(); }
        updateSelectionUi();
    }

    function showResearchError(message) {
        if (!researchErrorEl) { return; }
        researchErrorEl.textContent = message || t('The research request failed.');
        researchErrorEl.hidden = false;
    }

    function clearResearchError() {
        if (!researchErrorEl) { return; }
        researchErrorEl.textContent = '';
        researchErrorEl.hidden = true;
    }

    function setResearchStatus(message) {
        if (researchStatusEl) { researchStatusEl.textContent = message || ''; }
    }

    function showPanel() {
        if (!panel) { return; }
        panel.hidden = false;
        root.classList.add('NB-research-open');
    }

    function hidePanel() {
        if (!panel) { return; }
        panel.hidden = true;
        root.classList.remove('NB-research-open');
    }

    function researchUrl(name, id) {
        var urls = (window.NEWSBLUR && NEWSBLUR.URLs) || {};
        var value = urls[name] || '';
        return id === undefined ? value : value.replace('{digest_id}', String(id));
    }

    function setResearchBusy(active) {
        state.research.active = active;
        root.classList.toggle('NB-research-generating', active);
        if (researchSubmitBtn) { researchSubmitBtn.disabled = active; }
        if (researchStopBtn) {
            researchStopBtn.hidden = !active;
            if (active) { researchStopBtn.disabled = false; }
        }
        if (researchQuestionEl) { researchQuestionEl.disabled = active; }
        if (researchNotesEl) { researchNotesEl.disabled = active; }
        if (researchNewBtn && active) { researchNewBtn.hidden = true; }
        updateSelectionUi();
    }

    function resetResearch() {
        state.historyMode = false;
        renderResearchBudget(0, '');
        if (state.research.controller) {
            try { state.research.controller.abort(); } catch (e) { /* already closed */ }
        }
        state.research = {
            digestId: null, parentId: null, active: false, terminal: false,
            raw: '', sources: [], question: '', controller: null, clientJobId: '',
            lastSeq: 0, retries: 0, selectionHashes: selectedHashes(),
            storyCount: 0, selectionInfo: null, includeNotes: false, frozen: false
        };
        state.includeNotes = !!(researchNotesEl && researchNotesEl.checked);
        state.research.includeNotes = state.includeNotes;
        state.researchId = '';
        writeUrl(false);
        clearResearchError();
        setResearchStatus('');
        if (researchAnswerEl) { researchAnswerEl.hidden = true; researchAnswerEl.innerHTML = ''; }
        if (researchSourcesEl) { researchSourcesEl.hidden = true; researchSourcesEl.innerHTML = ''; }
        if (researchExportEl) { researchExportEl.hidden = true; researchExportEl.innerHTML = ''; }
        if (researchQuestionEl) { researchQuestionEl.value = ''; researchQuestionEl.disabled = false; }
        if (researchQuestionLabel) { researchQuestionLabel.textContent = t('Question'); }
        if (researchSubmitBtn) { researchSubmitBtn.textContent = t('Ask'); }
        if (researchNewBtn) { researchNewBtn.hidden = true; }
        setResearchBusy(false);
        renderSelectedList();
        renderResearchScope();
    }

    function openForSelection() {
        if (!panel) { return; }
        if (state.research.active) { showPanel(); return; }
        var current = state.research;
        var same = current.digestId && current.selectionHashes &&
            arraysEqual(current.selectionHashes, selectedHashes()) &&
            current.includeNotes === !!(researchNotesEl && researchNotesEl.checked);
        if (!same) { resetResearch(); }
        showPanel();
        updateSelectionUi();
        if (researchQuestionEl) { researchQuestionEl.focus(); }
    }

    function appendCitationText(element, text, sources) {
        var pattern = /\[(\d+(?:,\d+)*)\]/g;
        var last = 0;
        var match;
        while ((match = pattern.exec(text)) !== null) {
            if (match.index > last) {
                element.appendChild(document.createTextNode(text.slice(last, match.index)));
            }
            var numbers = match[1].split(',');
            var valid = numbers.filter(function (number) {
                var index = parseInt(number, 10);
                return index >= 1 && index <= (sources || []).length;
            });
            if (valid.length) {
                var link = document.createElement('a');
                link.className = 'NB-research-citation';
                link.href = '#NB-research-source-' + valid[0];
                link.textContent = '[' + valid.join(',') + ']';
                element.appendChild(link);
            } else {
                element.appendChild(document.createTextNode(match[0]));
            }
            last = pattern.lastIndex;
        }
        if (last < text.length) {
            element.appendChild(document.createTextNode(text.slice(last)));
        }
    }

    function renderResearchAnswer(text, sources) {
        if (!researchAnswerEl) { return; }
        researchAnswerEl.innerHTML = '';
        researchAnswerEl.hidden = false;
        researchAnswerEl.className = 'NB-research-answer';
        var answer = String(text || '').trim();
        if (!answer) {
            var empty = document.createElement('p');
            empty.className = 'NB-research-answer-empty';
            empty.textContent = t('No answer text was returned. Check the selected documents and try again.');
            researchAnswerEl.appendChild(empty);
            return;
        }
        answer.split(/\n+/).forEach(function (line) {
            line = line.replace(/^\s{0,3}#{1,6}\s*/, '').replace(/\*\*/g, '').trim();
            if (!line) { return; }
            var paragraph = document.createElement('p');
            appendCitationText(paragraph, line, sources);
            researchAnswerEl.appendChild(paragraph);
        });
    }

    function sourceUrl(source) {
        if (!source) { return '#'; }
        var candidate = '#';
        if (source.saved && source.in_library === false) {
            candidate = '/saved?story=' + encodeURIComponent(source.hash || '');
        } else if (source.feed_id) {
            candidate = '/site/' + encodeURIComponent(String(source.feed_id)) + '/?story=' +
                encodeURIComponent(source.hash || '');
        } else if (source.permalink) {
            candidate = String(source.permalink);
        }
        try {
            var parsed = new URL(candidate, window.location.origin);
            if (parsed.protocol === 'http:' || parsed.protocol === 'https:') {
                return parsed.href;
            }
        } catch (e) { /* malformed or unsafe URL */ }
        return '#';
    }

    function renderResearchSources(sources) {
        if (!researchSourcesEl) { return; }
        researchSourcesEl.innerHTML = '';
        researchSourcesEl.hidden = false;
        var heading = document.createElement('h3');
        heading.textContent = t('Sources used');
        researchSourcesEl.appendChild(heading);
        if (!sources || !sources.length) {
            var none = document.createElement('p');
            none.className = 'NB-research-no-sources';
            none.textContent = t('No citation passed validation. Treat this answer as unverified.');
            researchSourcesEl.appendChild(none);
            return;
        }
        var list = document.createElement('ol');
        list.className = 'NB-research-source-list';
        sources.forEach(function (source, index) {
            var item = document.createElement('li');
            item.id = 'NB-research-source-' + (index + 1);
            var link = document.createElement('a');
            link.href = sourceUrl(source);
            link.target = '_blank';
            link.rel = 'noopener';
            link.textContent = source.title || t('Untitled');
            item.appendChild(link);
            if (source.saved) {
                item.appendChild(badge(t('Saved'), 'NB-search-badge-saved'));
            }
            if (source.notes) {
                item.appendChild(badge(t('Personal note included'), 'NB-research-badge-notes'));
            }
            list.appendChild(item);
        });
        researchSourcesEl.appendChild(list);
        var note = document.createElement('p');
        note.className = 'NB-research-source-note';
        note.textContent = t('Personal notes are your own records, not independent reporting.');
        researchSourcesEl.appendChild(note);
    }

    function renderResearchExport(digest) {
        if (!researchExportEl) { return; }
        researchExportEl.innerHTML = '';
        if (!digest || !digest.id || !window.NEWSBLUR || !NEWSBLUR.ArchiveExport) {
            researchExportEl.hidden = true;
            return;
        }
        var button = document.createElement('button');
        button.type = 'button';
        button.className = 'NB-button NB-button-quiet NB-research-export-button';
        button.textContent = t('Export research answer');
        button.addEventListener('click', function () {
            NEWSBLUR.ArchiveExport.open({
                kind: 'digest',
                digest_id: digest.id,
                title: t('Export research answer')
            });
        });
        researchExportEl.appendChild(button);
        researchExportEl.hidden = false;
    }

    function renderResearchBudget(limit, hint) {
        if (!researchBudgetEl) { return; }
        var text = hint || (limit ? fmt('Output limit: %(limit)s tokens', { limit: limit }) : '');
        researchBudgetEl.textContent = text || '';
        researchBudgetEl.hidden = !text;
    }

    function renderResearchContextNotice(options) {
        if (!researchContextNoticeEl) { return; }
        var reset = !!(options && options.context_reset && options.context_reset_reason === 'notes_disabled');
        researchContextNoticeEl.textContent = reset
            ? t('Notes are off for this follow-up. Previous model context was discarded and this answer starts from public articles only; data already sent in earlier requests cannot be recalled.')
            : '';
        researchContextNoticeEl.hidden = !reset;
    }

    function updateScopeFromDigest(digest) {
        if (!digest || !researchScopeEl) { return; }
        var selection = (digest.options && digest.options.selection) || {};
        var sent = (digest.options && digest.options.sent) || {};
        var count = sent.sent_count || selection.authorized || digest.input_count || digest.story_count || 0;
        var notes = (digest.options && digest.options.include_notes)
            ? t('notes and highlights included')
            : t('notes kept private');
        state.research.storyCount = count;
        state.research.includeNotes = !!(digest.options && digest.options.include_notes);
        state.research.selectionInfo = selection;
        renderResearchBudget(digest.options && digest.options.output_limit, digest.options && digest.options.budget_hint);
        renderResearchContextNotice(digest.options || {});
        var scopeKey = (digest.options && digest.options.parent_id)
            ? 'Follow-up uses the same %(count)s documents from the earlier answer · %(notes)s'
            : 'This answer used %(count)s documents · %(notes)s';
        var scopeText = fmt(scopeKey, { count: count, notes: notes });
        var skipped = (selection.missing || 0) + (selection.unauthorized || 0);
        if (skipped) {
            scopeText += ' · ' + fmt('%(count)s skipped (unavailable or outside your library).', { count: skipped });
        }
        if (selection.truncated) {
            scopeText += ' · ' + t('Only the first 20 selected documents are sent.');
        }
        if (sent.omitted_count) {
            scopeText += ' · ' + fmt('%(count)s omitted from the prompt (character budget).', { count: sent.omitted_count });
        }
        researchScopeEl.textContent = scopeText;
    }

    function renderResearchDigest(digest, partial) {
        if (!digest) { return; }
        var sources = (digest.sections && digest.sections[0] && digest.sections[0].stories) || [];
        state.research.digestId = digest.id;
        state.research.parentId = digest.id;
        state.research.answer = digest.overview || '';
        state.research.sources = sources;
        state.research.question = (digest.options && digest.options.question) || state.research.question;
        state.research.frozen = true;
        state.research.terminal = true;
        state.research.raw = '';
        state.research.lastSeq = 0;
        state.research.retries = 0;
        state.researchId = String(digest.id);
        writeUrl(false);
        renderResearchAnswer(state.research.answer, sources);
        renderResearchSources(sources);
        renderResearchExport(digest);
        updateScopeFromDigest(digest);
        setResearchBusy(false);
        if (researchQuestionLabel) { researchQuestionLabel.textContent = t('Follow up'); }
        if (researchSubmitBtn) { researchSubmitBtn.textContent = t('Ask follow-up'); }
        if (researchNewBtn) { researchNewBtn.hidden = false; }
        if (researchQuestionEl) { researchQuestionEl.value = ''; }
        var isPartial = partial || (digest.options && digest.options.partial);
        setResearchStatus(isPartial
            ? t('Partial answer — the model reached its length limit.')
            : t('Completed. Citations point to the documents that were sent.'));
    }

    function streamDisplay(text) {
        var value = String(text || '');
        value = value.replace(/\[\[#[^\]]*\]\]/g, '');
        value = value.replace(/\[\[[^\]]*\]\]/g, '');
        var incomplete = value.lastIndexOf('[[');
        if (incomplete >= 0 && value.indexOf(']]', incomplete) < 0) {
            value = value.slice(0, incomplete);
        }
        value = value.replace(/^\s{0,3}#{1,6}\s*/gm, '');
        value = value.replace(/\*\*/g, '');
        return value;
    }

    function renderResearchStream() {
        if (!researchAnswerEl) { return; }
        researchAnswerEl.hidden = false;
        researchAnswerEl.className = 'NB-research-answer NB-research-answer-streaming';
        researchAnswerEl.textContent = streamDisplay(state.research.raw);
    }

    function handleResearchEvent(event) {
        if (!event || !event.type) { return; }
        if (event.seq) { state.research.lastSeq = event.seq; }
        if (event.type === 'accepted') {
            state.research.digestId = event.digest_id;
            state.research.storyCount = event.story_count || 0;
            state.research.selectionInfo = event.selection || {};
            state.researchId = String(event.digest_id);
            writeUrl(false);
            setResearchBusy(true);
            var selection = event.selection || {};
            var selected = selection.selected || selectedHashes().length;
            var authorized = selection.authorized || event.story_count || 0;
            var skipped = (selection.missing || 0) + (selection.unauthorized || 0);
            var notes = selection.include_notes
                ? t('notes and highlights included')
                : t('notes kept private');
            renderResearchBudget(event.output_limit, event.budget_hint);
            renderResearchContextNotice(event);
            if (researchScopeEl) {
                var scopeText = fmt(
                    'Sending %(authorized)s of %(selected)s selected documents (%(skipped)s skipped) · %(notes)s',
                    { authorized: authorized, selected: selected, skipped: skipped, notes: notes }
                );
                if (skipped) {
                    scopeText += ' · ' + t('Skipped documents are unavailable or outside your library.');
                }
                if (selection.truncated) {
                    scopeText += ' · ' + t('Only the first 20 selected documents are sent.');
                }
                researchScopeEl.textContent = scopeText;
            }
            setResearchStatus(t('Preparing your documents…'));
        } else if (event.type === 'preparing') {
            setResearchStatus(t('Preparing your documents…'));
        } else if (event.type === 'progress') {
            var total = event.total || 1;
            var done = event.done || 0;
            setResearchStatus(done
                ? fmt('Reading selected documents… %(done)s of %(total)s', { done: done, total: total })
                : t('Reading selected documents…'));
        } else if (event.type === 'content_delta') {
            state.research.raw += event.text || '';
            renderResearchStream();
            setResearchStatus(t('Writing answer…'));
        } else if (event.type === 'finalizing') {
            setResearchStatus(t('Checking citations…'));
        } else if (event.type === 'completed') {
            renderResearchDigest(event.digest, event.partial);
            loadResearchHistory();
        } else if (event.type === 'failed') {
            state.research.terminal = true;
            setResearchBusy(false);
            setResearchStatus('');
            showResearchError(event.message || t('The research request failed.'));
            if (researchNewBtn) { researchNewBtn.hidden = false; }
            loadResearchHistory();
        } else if (event.type === 'canceled' || event.type === 'cancelled') {
            state.research.terminal = true;
            setResearchBusy(false);
            setResearchStatus(t('Stopped.'));
            if (researchNewBtn) { researchNewBtn.hidden = false; }
            loadResearchHistory();
        } else if (event.type === 'reset' && event.digest) {
            renderResearchDigest(event.digest, event.partial);
        }
    }

    function consumeResearchStream(response) {
        if (!response.ok) {
            throw new Error('HTTP ' + response.status);
        }
        if (!response.body || !response.body.getReader) {
            return response.text().then(function (body) {
                body.split('\n\n').forEach(function (block) {
                    var payload = '';
                    block.split('\n').forEach(function (line) {
                        if (line.indexOf('data:') === 0) { payload += line.slice(5).trim(); }
                    });
                    if (payload) {
                        try { handleResearchEvent(JSON.parse(payload)); } catch (e) { /* ignore malformed */ }
                    }
                });
            });
        }
        var reader = response.body.getReader();
        var decoder = new TextDecoder();
        var buffer = '';
        function consume() {
            return reader.read().then(function (result) {
                if (result.done) {
                    if (buffer.trim()) {
                        buffer.split('\n\n').forEach(function (block) {
                            var payload = '';
                            block.split('\n').forEach(function (line) {
                                if (line.indexOf('data:') === 0) { payload += line.slice(5).trim(); }
                            });
                            if (payload) {
                                try { handleResearchEvent(JSON.parse(payload)); } catch (e) { /* ignore malformed */ }
                            }
                        });
                    }
                    return null;
                }
                buffer += decoder.decode(result.value, { stream: true });
                var parts = buffer.split('\n\n');
                buffer = parts.pop();
                parts.forEach(function (block) {
                    var payload = '';
                    block.split('\n').forEach(function (line) {
                        if (line.indexOf('data:') === 0) { payload += line.slice(5).trim(); }
                        if (line.indexOf('id:') === 0) {
                            var seq = parseInt(line.slice(3).trim(), 10);
                            if (!isNaN(seq)) { state.research.lastSeq = Math.max(state.research.lastSeq, seq); }
                        }
                    });
                    if (payload) {
                        try { handleResearchEvent(JSON.parse(payload)); } catch (e) { /* ignore malformed */ }
                    }
                });
                return consume();
            });
        }
        return consume();
    }

    function followResearchEvents(digestId, after) {
        if (state.research.retries >= 2) {
            state.research.terminal = true;
            setResearchBusy(false);
            showResearchError(t('The connection was interrupted. Open this answer from history to resume.'));
            return Promise.resolve();
        }
        state.research.retries += 1;
        setResearchStatus(t('Reconnecting…'));
        var controller = window.AbortController ? new AbortController() : null;
        state.research.controller = controller;
        var options = { credentials: 'same-origin', headers: { 'Accept': 'text/event-stream' } };
        if (controller) { options.signal = controller.signal; }
        var url = researchUrl('ai-digest-events', digestId) + '?after=' + (after || 0);
        return fetch(url, options)
            .then(consumeResearchStream)
            .then(function () {
                if (!state.research.terminal && state.research.digestId) {
                    return followResearchEvents(state.research.digestId, state.research.lastSeq);
                }
                return null;
            })
            .catch(function (error) {
                if (error && error.name === 'AbortError') { return null; }
                if (!state.research.terminal && state.research.digestId) {
                    return followResearchEvents(state.research.digestId, state.research.lastSeq);
                }
                setResearchBusy(false);
                showResearchError(t('The research stream could not reconnect. Open the answer from history to try again.'));
                return null;
            });
    }

    function submitResearch() {
        if (state.research.active) { return; }
        clearResearchError();
        var question = researchQuestionEl ? researchQuestionEl.value.trim() : '';
        if (question.length < 3 || question.length > 500) {
            showResearchError(t('Ask a question between 3 and 500 characters.'));
            return;
        }
        var payload = {
            question: question,
            client_job_id: 'research-' + Date.now() + '-' + Math.random().toString(36).slice(2, 10)
        };
        payload.include_notes = !!(researchNotesEl && researchNotesEl.checked);
        if (state.research.frozen && state.research.parentId) {
            payload.parent_id = state.research.parentId;
        } else {
            if (!state.selected.size) {
                showResearchError(t('Select at least one document.'));
                return;
            }
            payload.selected_hashes = selectedHashes();
        }
        state.historyMode = false;
        state.research.question = question;
        state.research.clientJobId = payload.client_job_id;
        state.research.terminal = false;
        state.research.raw = '';
        state.research.lastSeq = 0;
        state.research.retries = 0;
        state.research.selectionInfo = null;
        if (researchAnswerEl) { researchAnswerEl.hidden = true; researchAnswerEl.innerHTML = ''; }
        if (researchSourcesEl) { researchSourcesEl.hidden = true; researchSourcesEl.innerHTML = ''; }
        if (researchExportEl) { researchExportEl.hidden = true; researchExportEl.innerHTML = ''; }
        setResearchBusy(true);
        setResearchStatus(t('Sending your question…'));
        var controller = window.AbortController ? new AbortController() : null;
        state.research.controller = controller;
        var options = {
            method: 'POST',
            credentials: 'same-origin',
            headers: {
                'Content-Type': 'application/json',
                'Accept': 'text/event-stream',
                'X-CSRFToken': csrfToken()
            },
            body: JSON.stringify(payload)
        };
        if (controller) { options.signal = controller.signal; }
        fetch(researchUrl('ai-research-stream'), options)
            .then(consumeResearchStream)
            .then(function () {
                if (!state.research.terminal && state.research.digestId) {
                    return followResearchEvents(state.research.digestId, state.research.lastSeq);
                }
                return null;
            })
            .catch(function (error) {
                if (error && error.name === 'AbortError') { return; }
                if (state.research.digestId && !state.research.terminal) {
                    return followResearchEvents(state.research.digestId, state.research.lastSeq);
                }
                setResearchBusy(false);
                showResearchError(t('The research request failed. Check your connection and try again.'));
            });
    }

    function stopResearch() {
        if (!state.research.digestId) { return; }
        if (researchStopBtn) { researchStopBtn.disabled = true; }
        setResearchStatus(t('Stopping…'));
        fetch(researchUrl('ai-digest-cancel', state.research.digestId), {
            method: 'POST',
            credentials: 'same-origin',
            headers: { 'X-CSRFToken': csrfToken() }
        }).catch(function () { /* the stream will report the terminal state */ });
    }

    function renderResearchHistory(rows) {
        if (!researchHistoryListEl) { return; }
        researchHistoryListEl.innerHTML = '';
        if (!rows || !rows.length) {
            var empty = document.createElement('p');
            empty.className = 'NB-research-history-empty';
            empty.textContent = t('No saved research answers yet.');
            researchHistoryListEl.appendChild(empty);
            return;
        }
        rows.forEach(function (row) {
            var item = document.createElement('div');
            item.className = 'NB-research-history-row';
            var open = document.createElement('button');
            open.type = 'button';
            open.className = 'NB-research-history-open';
            open.setAttribute('data-digest-id', String(row.id));
            open.textContent = row.question || t('Untitled question');
            item.appendChild(open);
            var meta = document.createElement('span');
            meta.className = 'NB-research-history-meta';
            meta.textContent = (row.created_at_local || '') + ' · ' + (row.status || '');
            item.appendChild(meta);
            var remove = document.createElement('button');
            remove.type = 'button';
            remove.className = 'NB-research-history-delete';
            remove.setAttribute('data-digest-id', String(row.id));
            remove.setAttribute('aria-label', t('Delete this answer'));
            remove.textContent = t('Delete');
            item.appendChild(remove);
            researchHistoryListEl.appendChild(item);
        });
    }

    function loadResearchHistory() {
        if (!researchHistoryListEl) { return; }
        var url = researchUrl('ai-digest-history') + '?kind=research';
        fetch(url, { credentials: 'same-origin', headers: { 'Accept': 'application/json' } })
            .then(function (response) {
                if (!response.ok) { throw new Error('HTTP ' + response.status); }
                return response.json();
            })
            .then(function (data) {
                if (data && data.code === 0) { throw new Error('history failed'); }
                renderResearchHistory((data && data.digests) || []);
            })
            .catch(function () {
                renderResearchHistory([]);
            });
    }

    function showResearchHistory() {
        state.historyMode = true;
        showPanel();
        if (researchHistoryEl) {
            researchHistoryEl.open = true;
            if (researchHistoryEl.scrollIntoView) {
                researchHistoryEl.scrollIntoView({ block: 'nearest' });
            }
        }
        loadResearchHistory();
        writeUrl(false);
    }

    function openResearchDigest(id) {
        state.historyMode = false;
        showPanel();
        clearResearchError();
        setResearchStatus(t('Loading answer…'));
        fetch(researchUrl('ai-digest-detail', id), {
            credentials: 'same-origin',
            headers: { 'Accept': 'application/json' }
        })
            .then(function (response) {
                if (!response.ok) { throw new Error('HTTP ' + response.status); }
                return response.json();
            })
            .then(function (data) {
                if (!data || data.code === 0 || !data.digest) { throw new Error('unavailable'); }
                var digest = data.digest;
                if (digest.input_kind !== 'research') { throw new Error('unavailable'); }
                state.research = {
                    digestId: digest.id, parentId: digest.id, active: false, terminal: false,
                    raw: '', sources: [], question: (digest.options && digest.options.question) || '',
                    controller: null, clientJobId: '', lastSeq: 0, retries: 0,
                    selectionHashes: null, storyCount: digest.story_count || 0,
                    selectionInfo: (digest.options && digest.options.selection) || {},
                    includeNotes: !!(digest.options && digest.options.include_notes),
                    frozen: true
                };
                state.researchId = String(digest.id);
                writeUrl(false);
                if (researchNotesEl) { researchNotesEl.checked = state.research.includeNotes; }
                if (digest.status === 'done') {
                    renderResearchDigest(digest, digest.options && digest.options.partial);
                    setResearchStatus((digest.options && digest.options.partial)
                        ? t('Partial answer — the model reached its length limit.')
                        : t('Completed. Citations point to the documents that were sent.'));
                } else if (digest.status === 'pending' || digest.status === 'running') {
                    setResearchBusy(true);
                    setResearchStatus(t('Resuming your answer…'));
                    state.research.terminal = false;
                    followResearchEvents(digest.id, 0);
                } else {
                    setResearchBusy(false);
                    updateScopeFromDigest(digest);
                    renderResearchSources((digest.sections && digest.sections[0] && digest.sections[0].stories) || []);
                    showResearchError(digest.error || t('This research answer did not finish.'));
                    if (researchNewBtn) { researchNewBtn.hidden = false; }
                }
                loadResearchHistory();
            })
            .catch(function () {
                setResearchBusy(false);
                setResearchStatus('');
                showResearchError(t('That research answer is not available.'));
            });
    }

    function setLoading(loading) {
        state.loading = loading;
        root.classList.toggle('NB-search-loading', loading);
        if (loading) {
            countEl.textContent = t('Searching…');
        }
    }

    function showError() {
        resultsEl.innerHTML = '';
        var error = document.createElement('p');
        error.className = 'NB-search-error';
        error.textContent = t('Search could not load. Check your connection and try again.');
        resultsEl.appendChild(error);
        countEl.textContent = '';
        moreBtn.hidden = true;
    }

    function clearHashScope() {
        state.hashes = [];
        state.pendingSelected = [];
        state.ask = false;
    }

    function quoteTerm(value) {
        return '"' + String(value || '').replace(/\\/g, '\\\\').replace(/"/g, '\\"') + '"';
    }

    function topicQuery() {
        var parts = [];
        if (state.q.trim()) { parts.push(state.q.trim()); }
        if (state.source) { parts.push('feed:' + state.source); }
        if (state.tag) { parts.push('tag:' + quoteTerm(state.tag)); }
        if (state.date_from) { parts.push('date:' + state.date_from); }
        return parts.join(' ').trim();
    }

    function topicScope() {
        if (state.source) {
            return { scope: 'feeds', feed_ids: [parseInt(state.source, 10)] };
        }
        return { scope: 'all', feed_ids: [] };
    }

    function followScopeText() {
        var parts = [];
        parts.push(topicScope().scope === 'feeds' ? t('Selected source') : t('All subscriptions'));
        if (state.tag) { parts.push(fmt('Personal tag: %(tag)s', { tag: state.tag })); }
        if (state.date_from) { parts.push(fmt('From: %(date)s', { date: state.date_from })); }
        if (state.date_to) { parts.push(t('The To date is not supported by topics; later stories may match.')); }
        if (state.scope === 'saved' || state.scope === 'notes') {
            parts.push(t('Saved/notes-only search scope is not applied to a topic; it will search all subscriptions.'));
        }
        return parts.join(' · ');
    }

    function followNeedsConfirmation() {
        return state.scope === 'saved' || state.scope === 'notes' || !!state.date_to;
    }

    function openFollowPanel() {
        if (!followPanel) { return; }
        var query = topicQuery();
        if (!query) {
            if (followStatusEl) { followStatusEl.textContent = t('Enter a search term or choose a source first.'); }
            followPanel.hidden = false;
            return;
        }
        var defaultName = state.q.trim() || (state.tag ? fmt('Tag: %(tag)s', { tag: state.tag }) : t('Topic'));
        followNameEl.value = defaultName.slice(0, 128);
        followQueryEl.textContent = fmt('Query: %(query)s', { query: query });
        followScopeEl.textContent = fmt('Scope: %(scope)s', { scope: followScopeText() });
        var needsConfirm = followNeedsConfirmation();
        if (followConfirmWrap) { followConfirmWrap.hidden = !needsConfirm; }
        if (followConfirm) { followConfirm.checked = false; }
        followStatusEl.textContent = needsConfirm ? t('Confirm the scope conversion before saving.') : '';
        followPanel.hidden = false;
        followNameEl.focus();
    }

    function saveFollow() {
        var query = topicQuery();
        var name = (followNameEl.value || '').trim();
        if (!name || !query) {
            followStatusEl.textContent = t('A topic needs a name and a query.');
            return;
        }
        if (followNeedsConfirmation() && !(followConfirm && followConfirm.checked)) {
            followStatusEl.textContent = t('Confirm the scope conversion before saving.');
            return;
        }
        var scope = topicScope();
        var body = new URLSearchParams();
        body.set('name', name.slice(0, 128));
        body.set('query', query.slice(0, 512));
        body.set('kind', 'topic');
        body.set('scope', scope.scope);
        scope.feed_ids.forEach(function (feedId) { body.append('feed_ids', String(feedId)); });
        body.set('active', '1');
        followSaveBtn.disabled = true;
        followStatusEl.textContent = t('Saving…');
        fetch(NEWSBLUR.URLs['save-saved-search'], {
            method: 'POST', credentials: 'same-origin',
            headers: {
                'Accept': 'application/json',
                'Content-Type': 'application/x-www-form-urlencoded;charset=UTF-8',
                'X-CSRFToken': csrfToken()
            },
            body: body.toString()
        }).then(function (response) {
            if (!response.ok) { throw new Error('HTTP ' + response.status); }
            return response.json();
        }).then(function (data) {
            followSaveBtn.disabled = false;
            if (!data || data.code !== 0) {
                followStatusEl.textContent = (data && data.message) || t('Could not save the topic.');
                return;
            }
            followStatusEl.textContent = t('Following.');
            if (window.NEWSBLUR && NEWSBLUR.app && NEWSBLUR.app.saved_searches) {
                NEWSBLUR.app.saved_searches.load();
            }
            followPanel.hidden = true;
            if (NEWSBLUR.Views.TopicDialog && NEWSBLUR.Views.TopicDialog.open_results) {
                NEWSBLUR.Views.TopicDialog.open_results(data.search.id);
            }
        }).catch(function () {
            followSaveBtn.disabled = false;
            followStatusEl.textContent = t('Could not save the topic.');
        });
    }

    function load(append) {
        if (state.loading && state.controller) {
            state.controller.abort();
        }
        var controller = window.AbortController ? new AbortController() : null;
        state.controller = controller;
        var requestId = ++state.requestId;
        setLoading(true);
        var params = new URLSearchParams();
        params.set('q', state.q);
        params.set('scope', state.scope);
        if (state.hashes.length) { params.set('hashes', state.hashes.join(',')); }
        if (state.source) { params.set('source', state.source); }
        if (state.tag) { params.set('tag', state.tag); }
        if (state.date_from) { params.set('date_from', state.date_from); }
        if (state.date_to) { params.set('date_to', state.date_to); }
        params.set('sort', state.sort);
        params.set('page', String(state.page));
        params.set('page_size', String(state.pageSize));
        var options = { credentials: 'same-origin', headers: { 'Accept': 'application/json' } };
        if (controller) { options.signal = controller.signal; }
        fetch(api + '?' + params.toString(), options)
            .then(function (response) {
                if (!response.ok) { throw new Error('HTTP ' + response.status); }
                return response.json();
            })
            .then(function (data) {
                if (requestId !== state.requestId) { return; }
                if (data && data.code === 0) { throw new Error('search failed'); }
                updateFilterOptions(data || {});
                renderResults(data || {}, append);
                setLoading(false);
                state.controller = null;
            })
            .catch(function (error) {
                if (error && error.name === 'AbortError') { return; }
                if (requestId !== state.requestId) { return; }
                setLoading(false);
                state.controller = null;
                showError();
            });
    }

    function resetAndLoad(push) {
        state.page = 1;
        writeUrl(push);
        load(false);
    }

    if (followBtn) {
        followBtn.addEventListener('click', function () {
            if (followPanel && !followPanel.hidden) { followPanel.hidden = true; return; }
            openFollowPanel();
        });
    }
    if (followCancelBtn) {
        followCancelBtn.addEventListener('click', function () { followPanel.hidden = true; });
    }
    if (followSaveBtn) {
        followSaveBtn.addEventListener('click', saveFollow);
    }

    form.addEventListener('submit', function (event) {
        event.preventDefault();
        state.q = input.value.trim();
        clearHashScope();
        resetAndLoad(true);
    });

    input.addEventListener('input', function () {
        window.clearTimeout(debounceTimer);
        debounceTimer = window.setTimeout(function () {
            state.q = input.value.trim();
            clearHashScope();
            resetAndLoad(false);
        }, 320);
    });

    scopeButtons.forEach(function (button) {
        button.addEventListener('click', function () {
            state.scope = button.getAttribute('data-scope') || 'all';
            clearHashScope();
            syncControls();
            resetAndLoad(true);
        });
    });

    [sourceEl, tagEl, fromEl, toEl, sortEl].forEach(function (element) {
        element.addEventListener('change', function () {
            state.source = sourceEl.value;
            state.tag = tagEl.value;
            state.date_from = fromEl.value;
            state.date_to = toEl.value;
            state.sort = sortEl.value || 'relevance';
            clearHashScope();
            resetAndLoad(true);
        });
    });

    if (allSavedBtn) {
        allSavedBtn.addEventListener('click', function () {
            state.scope = 'saved';
            clearHashScope();
            syncControls();
            resetAndLoad(true);
        });
    }

    clearBtn.addEventListener('click', function () {
        state.source = '';
        state.tag = '';
        state.date_from = '';
        state.date_to = '';
        state.sort = 'relevance';
        clearHashScope();
        syncControls();
        resetAndLoad(true);
    });

    moreBtn.addEventListener('click', function () {
        if (!state.hasMore || state.loading) { return; }
        state.page += 1;
        writeUrl(false);
        load(true);
    });

    window.addEventListener('popstate', function () {
        readUrl();
        syncControls();
        load(false);
        if (state.researchId) { openResearchDigest(state.researchId); }
        else if (state.historyMode) { showResearchHistory(); }
        else { hidePanel(); }
    });

    resultsEl.addEventListener('click', function (event) {
        var link = event.target && event.target.closest ? event.target.closest('a') : null;
        if (link && resultsEl.contains(link)) { saveSearchReturn(); }
    });

    resultsEl.addEventListener('change', function (event) {
        var check = event.target && event.target.closest ? event.target.closest('.NB-search-check') : null;
        if (check) { toggleSelection(check.value, check.checked); }
    });

    if (selectPageBtn) {
        selectPageBtn.addEventListener('click', function () {
            var nodes = Array.prototype.slice.call(resultsEl.querySelectorAll('.NB-search-result'));
            var hashes = nodes.map(function (node) { return node.getAttribute('data-story-hash') || ''; }).filter(Boolean);
            var allPage = hashes.length > 0 && hashes.every(function (hash) { return state.selected.has(hash); });
            if (allPage) {
                hashes.forEach(function (hash) { state.selected.delete(hash); });
            } else {
                hashes.forEach(function (hash) {
                    if (state.selected.size >= MAX_SELECTED) { return; }
                    state.selected.set(hash, state.items[hash] || { story_hash: hash, title: hash });
                });
            }
            if (!state.research.active && !state.research.frozen) {
                state.research.selectionHashes = selectedHashes();
                state.research.includeNotes = !!(researchNotesEl && researchNotesEl.checked);
            }
            clearResearchError();
            updateSelectionUi();
        });
    }

    if (clearSelectionBtn) {
        clearSelectionBtn.addEventListener('click', function () {
            state.selected.clear();
            if (!state.research.active && !state.research.frozen) {
                state.research.selectionHashes = [];
            }
            clearResearchError();
            updateSelectionUi();
        });
    }

    if (askOpenBtn) {
        askOpenBtn.addEventListener('click', openForSelection);
    }
    if (archiveBtn) {
        archiveBtn.addEventListener('click', function () {
            var hashes = selectedHashes();
            if (!hashes.length) { return; }
            var base = NEWSBLUR.URLs['knowledge-page'] || '/saved/knowledge';
            window.location.href = base + '?archive=1&hashes=' + encodeURIComponent(hashes.join(','));
        });
    }
    if (researchCloseBtn) {
        researchCloseBtn.addEventListener('click', function () {
            state.historyMode = false;
            hidePanel();
            writeUrl(false);
        });
    }
    var searchHistoryBtn = document.getElementById('NB-search-history');
    if (searchHistoryBtn) {
        searchHistoryBtn.addEventListener('click', showResearchHistory);
    }
    var topicsPanel = document.getElementById('NB-topics-panel');
    if (topicsPanel) {
        topicsPanel.addEventListener('click', function (event) {
            var open = event.target && event.target.closest ? event.target.closest('.NB-topic-open') : null;
            if (open) {
                var topicId = open.getAttribute('data-topic-id');
                if (NEWSBLUR.Views.TopicDialog && NEWSBLUR.Views.TopicDialog.open_results) {
                    NEWSBLUR.Views.TopicDialog.open_results(topicId);
                } else {
                    window.location.href = '/search/?q=' + encodeURIComponent(open.getAttribute('data-topic-query') || '');
                }
            }
        });
    }
    var topicsFollowBtn = document.getElementById('NB-topics-follow');
    if (topicsFollowBtn) {
        topicsFollowBtn.addEventListener('click', function () {
            if (input) {
                input.focus();
                input.scrollIntoView({ block: 'center', behavior: 'smooth' });
            }
        });
    }
    if (researchNotesEl) {
        researchNotesEl.addEventListener('change', function () {
            state.includeNotes = !!researchNotesEl.checked;
            state.research.includeNotes = state.includeNotes;
            if (!state.research.active && !state.research.frozen) {
                state.research.selectionHashes = selectedHashes();
            }
            updateSelectionUi();
        });
    }
    if (researchForm) {
        researchForm.addEventListener('submit', function (event) {
            event.preventDefault();
            submitResearch();
        });
    }
    if (researchStopBtn) {
        researchStopBtn.addEventListener('click', function () {
            researchStopBtn.disabled = true;
            stopResearch();
        });
    }
    if (researchNewBtn) {
        researchNewBtn.addEventListener('click', function () {
            resetResearch();
            if (researchQuestionEl) { researchQuestionEl.focus(); }
        });
    }
    if (researchSelectedEl) {
        researchSelectedEl.addEventListener('click', function (event) {
            var remove = event.target && event.target.closest ? event.target.closest('.NB-research-remove') : null;
            if (!remove) { return; }
            toggleSelection(remove.getAttribute('data-hash') || '', false);
        });
    }
    if (researchHistoryListEl) {
        researchHistoryListEl.addEventListener('click', function (event) {
            var open = event.target && event.target.closest ? event.target.closest('.NB-research-history-open') : null;
            if (open) { openResearchDigest(open.getAttribute('data-digest-id')); return; }
            var remove = event.target && event.target.closest ? event.target.closest('.NB-research-history-delete') : null;
            if (!remove) { return; }
            var id = remove.getAttribute('data-digest-id');
            fetch(researchUrl('ai-digest-detail', id), {
                method: 'DELETE',
                credentials: 'same-origin',
                headers: { 'X-CSRFToken': csrfToken(), 'Accept': 'application/json' }
            }).then(function (response) {
                if (!response.ok) { throw new Error('HTTP ' + response.status); }
                if (String(state.researchId) === String(id)) { resetResearch(); hidePanel(); }
                loadResearchHistory();
            }).catch(function () {
                showResearchError(t('That research answer could not be deleted.'));
            });
        });
    }

    readUrl();
    syncControls();
    load(false);
    loadResearchHistory();
    if (state.researchId) { openResearchDigest(state.researchId); }
    else if (state.historyMode) { showResearchHistory(); }
}());
