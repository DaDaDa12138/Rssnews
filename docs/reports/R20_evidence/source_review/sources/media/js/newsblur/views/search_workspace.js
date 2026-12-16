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
    var state = {
        q: '', scope: 'all', source: '', tag: '', date_from: '', date_to: '',
        sort: 'relevance', page: 1, pageSize: 20, hasMore: false,
        loading: false, controller: null, requestId: 0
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
            countEl.textContent = fmt('%(shown)s shown · %(total)s candidates in this window', { shown: shown, total: total });
        } else {
            countEl.textContent = fmt('%(shown)s shown · bounded recent window', { shown: shown });
        }
        countEl.setAttribute('data-ai-calls', String(data.ai_calls || 0));
        if (!append) { restoreSearchReturn(); }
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

    form.addEventListener('submit', function (event) {
        event.preventDefault();
        state.q = input.value.trim();
        resetAndLoad(true);
    });

    input.addEventListener('input', function () {
        window.clearTimeout(debounceTimer);
        debounceTimer = window.setTimeout(function () {
            state.q = input.value.trim();
            resetAndLoad(false);
        }, 320);
    });

    scopeButtons.forEach(function (button) {
        button.addEventListener('click', function () {
            state.scope = button.getAttribute('data-scope') || 'all';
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
            resetAndLoad(true);
        });
    });

    clearBtn.addEventListener('click', function () {
        state.source = '';
        state.tag = '';
        state.date_from = '';
        state.date_to = '';
        state.sort = 'relevance';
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
    });

    resultsEl.addEventListener('click', function (event) {
        var link = event.target && event.target.closest ? event.target.closest('a') : null;
        if (link && resultsEl.contains(link)) { saveSearchReturn(); }
    });

    readUrl();
    syncControls();
    load(false);
}());
