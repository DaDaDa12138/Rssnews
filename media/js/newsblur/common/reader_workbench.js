/* R55-A — Continuous reading workbench.
 *
 * Two responsibilities shared by the grid, split and focus layouts:
 *
 *  1. Explicit reading intent. Opening a story in the grid, clicking a story
 *     title, keyboard selection, prev/next and deeplinks pin a story hash.
 *     Automatic selection driven by mousemove / scroll in StoryListView is
 *     refused while the pinned intent names a different story, unless the
 *     reader physically scrolled the list (wheel / touch / scroll keys).
 *     Programmatic scrolls never satisfy that gesture window.
 *
 *  2. Toolbar controls: translation group, AI summary toggle, prev/next and
 *     focus toggle. Every control resolves its own context from the DOM
 *     (story root + toolbar + story hash + detail view generation) and refuses
 *     to act when the button belongs to a stale story or toolbar generation.
 */
(function () {
    'use strict';

    var VERSION = 'r57-workbench-1';
    var GESTURE_WINDOW_MS = 700;
    var SCROLL_KEYS = {
        PageUp: 1,
        PageDown: 1,
        ArrowUp: 1,
        ArrowDown: 1,
        Home: 1,
        End: 1,
        ' ': 1,
        Spacebar: 1
    };

    var intent = null;          // { story_hash, source, at }
    var last_gesture_at = 0;
    var gestures_bound = false;
    var listeners_bound = false;
    var syncing = false;

    // =========
    // Helpers
    // =========

    function grid_reader() {
        return (window.NEWSBLUR && NEWSBLUR.app && NEWSBLUR.app.grid_reader) || null;
    }

    function grid_is_open() {
        var grid = grid_reader();
        return !!(grid && typeof grid.is_open === 'function' && grid.is_open());
    }

    function story_hash_of(story) {
        if (!story) return '';
        if (typeof story.get === 'function') return story.get('story_hash') || '';
        return story.story_hash || '';
    }

    function root_hash($root) {
        $root = $($root || []).first();
        if (!$root.length) return '';
        return $root.attr('data-nb-story-hash') || $root.attr('data-story-hash') || '';
    }

    function stories_collection() {
        return (NEWSBLUR.assets && NEWSBLUR.assets.stories) || null;
    }

    function story_for_hash(hash) {
        var stories = stories_collection();
        if (!hash || !stories || !stories.get_by_story_hash) return null;
        return stories.get_by_story_hash(hash) || null;
    }

    function is_typing_target(target) {
        var $target = $(target || []);
        if (!$target.length) return false;
        if ($target.closest('input, textarea, select, [contenteditable="true"]').length) return true;
        if ($target.closest('.NB-modal, dialog[open], .NB-grid-reader').length) return true;
        return false;
    }

    // =========
    // Gestures
    // =========

    function on_scroll_gesture(e) {
        var target = e && e.target;
        if (!target || !$(target).closest('.NB-feed-stories-container, .NB-feed-stories').length) return;
        if (grid_is_open()) return;
        last_gesture_at = Date.now();
    }

    function on_scroll_key(e) {
        if (!e || !SCROLL_KEYS[e.key]) return;
        if (e.ctrlKey || e.metaKey || e.altKey) return;
        if (is_typing_target(e.target)) return;
        if (grid_is_open()) return;
        var $active = $(document.activeElement || []);
        if ($active.length && $active.closest('.NB-modal, dialog[open]').length) return;
        last_gesture_at = Date.now();
    }

    function bind_gestures() {
        if (gestures_bound) return;
        gestures_bound = true;
        $(document).on('wheel.nb_workbench', on_scroll_gesture);
        $(document).on('touchmove.nb_workbench', on_scroll_gesture);
        $(document).on('keydown.nb_workbench', on_scroll_key);
    }

    // ================
    // Intent ledger
    // ================

    function note_explicit_intent(story_hash, source) {
        if (!story_hash) return;
        intent = {
            story_hash: story_hash,
            source: source || 'explicit',
            at: Date.now()
        };
        // A gesture that happened before this explicit action does not count.
        last_gesture_at = 0;
        ensure();
    }

    function clear_explicit_intent() {
        intent = null;
    }

    function get_intent() {
        return intent ? { story_hash: intent.story_hash, source: intent.source, at: intent.at } : null;
    }

    function pending_intent_story(collection) {
        if (!intent) return null;
        var story = null;
        if (collection && collection.get_by_story_hash) {
            story = collection.get_by_story_hash(intent.story_hash);
        } else {
            story = story_for_hash(intent.story_hash);
        }
        return story || null;
    }

    /* Called by StoryListView right before it would set a story selected from
     * a mouse position. Returns false while an explicit target is pinned. */
    function auto_selection_allowed(source, story) {
        if (!intent) return true;
        var hash = story_hash_of(story);
        if (hash && hash === intent.story_hash) return true;
        var flags = (NEWSBLUR.reader && NEWSBLUR.reader.flags) || {};
        if (flags['scrolling_by_selecting_story_title']) return false;
        if (source === 'mousemove' || source === 'scroll') {
            var now = Date.now();
            if (last_gesture_at && last_gesture_at >= intent.at &&
                (now - last_gesture_at) <= GESTURE_WINDOW_MS) {
                // The reader physically scrolled the list: release the pin so
                // the usual scroll/hover follow behaviour takes over.
                intent = null;
                return true;
            }
        }
        return false;
    }

    // ==============
    // View lookup
    // ==============

    function view_for_root($root) {
        $root = $($root || []).first();
        if (!$root.length) return null;
        var hash = root_hash($root);
        var story = story_for_hash(hash);
        if (!story) return null;
        var grid = grid_reader();
        if ($root.hasClass('NB-grid-reader-story')) {
            if (!grid || !grid.detail_view || grid.detail_view.el !== $root[0]) return null;
            return grid.detail_view;
        }
        var candidates = [story.story_view, story.latest_story_detail_view, story.inline_story_detail_view];
        for (var i = 0; i < candidates.length; i++) {
            var view = candidates[i];
            if (view && view.el === $root[0]) return view;
        }
        return null;
    }

    // ===============
    // Toolbar HTML
    // ===============

    function workbench_html(options) {
        options = options || {};
        var html = '';
        html += '<div class="NB-reader-workbench" role="group" aria-label="' +
            _.escape(gettext('Reading actions')) + '">';
        html += '<div class="NB-wb-group NB-wb-translation" role="group" aria-label="' +
            _.escape(gettext('Translation')) + '">';
        html += '<button type="button" class="NB-wb-btn NB-wb-translate-toggle" data-nb-action="translate"' +
            ' aria-pressed="false" aria-busy="false">' + _.escape(gettext('Translate')) + '</button>';
        html += '<button type="button" class="NB-wb-btn NB-wb-translation-mode" data-nb-action="translation-original"' +
            ' data-mode="original" aria-pressed="false" disabled>' + _.escape(gettext('Original')) + '</button>';
        html += '<button type="button" class="NB-wb-btn NB-wb-translation-mode" data-nb-action="translation-translated"' +
            ' data-mode="translated" aria-pressed="false" disabled>' + _.escape(gettext('Translation')) + '</button>';
        html += '<button type="button" class="NB-wb-btn NB-wb-translation-mode" data-nb-action="translation-bilingual"' +
            ' data-mode="bilingual" aria-pressed="false" disabled>' + _.escape(gettext('Bilingual')) + '</button>';
        html += '<span class="NB-wb-translation-status" role="status" aria-live="polite"></span>';
        html += '</div>';
        // R57-B: one AI summary entry for the whole story. The summary panel in
        // the article body is driven through the same API but its own button is
        // hidden in the overlay (r57_workbench.css); this group owns the state.
        html += '<div class="NB-wb-group NB-wb-ai" role="group" aria-label="' +
            _.escape(gettext('AI summary')) + '">';
        html += '<button type="button" class="NB-wb-btn NB-wb-summary-toggle" data-nb-action="summary"' +
            ' aria-expanded="false">' + _.escape(gettext('AI summary')) + '</button>';
        html += '<span class="NB-wb-summary-status" role="status" aria-live="polite"></span>';
        html += '</div>';
        if (options.nav !== false) {
            html += '<div class="NB-wb-group NB-wb-nav" role="group" aria-label="' +
                _.escape(gettext('Story navigation')) + '">';
            html += '<button type="button" class="NB-wb-btn NB-wb-prev" data-nb-action="prev"' +
                ' aria-label="' + _.escape(gettext('Previous story')) + '" title="' +
                _.escape(gettext('Previous story')) + '">&#8249;</button>';
            html += '<button type="button" class="NB-wb-btn NB-wb-next" data-nb-action="next"' +
                ' aria-label="' + _.escape(gettext('Next story')) + '" title="' +
                _.escape(gettext('Next story')) + '">&#8250;</button>';
            html += '</div>';
        }
        if (options.focus) {
            html += '<button type="button" class="NB-wb-btn NB-wb-focus-toggle" data-nb-action="focus"' +
                ' aria-pressed="false" title="' + _.escape(gettext('Focus reading (f)')) + '">' +
                _.escape(gettext('Focus reading')) + '</button>';
        }
        html += '</div>';
        return html;
    }

    // ==============
    // Context
    // ==============

    function resolve_context($button) {
        $button = $($button || []).first();
        if (!$button.length) return { error: 'no_button' };
        if ($button.prop('disabled')) return { error: 'disabled' };
        var $toolbar = $button.closest('.NB-grid-reader-content-toolbar, .NB-story-content-toolbar');
        if (!$toolbar.length) return { error: 'no_toolbar' };
        var is_grid = $toolbar.hasClass('NB-grid-reader-content-toolbar');
        var $root = $button.closest('.NB-grid-reader-story, .NB-feed-story');
        if (!$root.length) {
            if (!is_grid) return { error: 'no_root' };
            var grid = grid_reader();
            if (!grid || !grid.detail_view || !grid_is_open()) return { error: 'no_grid_root' };
            $root = $(grid.detail_view.el);
            if (!$root.length || !$root.closest('.NB-grid-reader-body').length) return { error: 'no_grid_root' };
        }
        var hash = root_hash($root);
        if (!hash) return { error: 'no_hash' };
        var story = story_for_hash(hash);
        if (!story) return { error: 'no_story' };
        var view = view_for_root($root);
        if (!view || view.model !== story) return { error: 'no_view' };
        if (view._is_destroyed) return { error: 'destroyed' };
        if (view._content_loading) return { error: 'loading' };
        var toolbar_hash = $toolbar.attr('data-nb-toolbar-story-hash') || '';
        if (toolbar_hash !== hash) return { error: 'stale_toolbar' };
        var toolbar_generation = $toolbar.attr('data-nb-toolbar-generation') || '';
        if (toolbar_generation !== String(view._content_generation)) return { error: 'stale_generation' };
        if (is_grid) {
            var grid_reader_now = grid_reader();
            if (!grid_reader_now || grid_reader_now.detail_view !== view || grid_reader_now.story !== story) {
                return { error: 'stale_grid' };
            }
        }
        var root_mode = $root.attr('data-nb-content-mode') || $root.attr('data-content-mode') || '';
        if (root_mode && view._content_mode && root_mode !== view._content_mode) {
            return { error: 'stale_mode' };
        }
        return {
            root: $root,
            toolbar: $toolbar,
            story: story,
            view: view,
            story_hash: hash,
            is_grid: is_grid
        };
    }

    // ==============
    // Nav state
    // ==============

    function nav_state($root) {
        var grid = grid_reader();
        $root = $($root || []).first();
        if (grid && grid.detail_view && $root.length && grid.detail_view.el === $root[0] &&
            typeof grid.is_open === 'function' && grid.is_open()) {
            var views = grid.visible_story_views ? grid.visible_story_views() : [];
            var index = _.indexOf(views, grid.origin_view);
            if (index === -1 && grid.story && grid.story.get) {
                var origin_hash = grid.story.get('story_hash');
                for (var i = 0; i < views.length; i++) {
                    var model = views[i] && views[i].model;
                    if (model && model.get && model.get('story_hash') === origin_hash) {
                        index = i;
                        break;
                    }
                }
            }
            return {
                prev: index > 0,
                next: index !== -1 && index < views.length - 1
            };
        }
        var stories = stories_collection();
        var reader = NEWSBLUR.reader;
        if (!stories || !stories.get_next_story || !reader) return { prev: false, next: false };
        var score = reader.get_unread_view_score ? reader.get_unread_view_score() : undefined;
        var next_story = null;
        var prev_story = null;
        try {
            next_story = stories.get_next_story(1, { score: score });
            prev_story = stories.get_next_story(-1, { score: score });
        } catch (err) {
            next_story = null;
            prev_story = null;
        }
        return { prev: !!prev_story, next: !!next_story };
    }

    // ==============
    // Sync
    // ==============

    function toolbar_for_root($root) {
        $root = $($root || []).first();
        if (!$root.length) return $();
        if ($root.hasClass('NB-grid-reader-story')) {
            return $root.closest('.NB-grid-reader-body').children('.NB-grid-reader-content-toolbar').first();
        }
        return $root.find('.NB-story-content-toolbar').first();
    }

    // ==============
    // More disclosure
    // ==============

    function more_menu_for($toggle) {
        var id = $toggle.attr('aria-controls') || '';
        if (!id) return $();
        var el = document.getElementById(id);
        return el ? $(el) : $();
    }

    function more_menu_toggle_for($menu) {
        var id = $menu.attr('id') || '';
        if (!id) return $();
        return $('.NB-wb-more-toggle[aria-controls="' + id + '"]').first();
    }

    function more_menu_items($menu) {
        return $menu.find('button, a[href], [tabindex]').filter(function () {
            if (this.disabled) return false;
            if (this.getAttribute('tabindex') === '-1') return false;
            return $(this).is(':visible');
        });
    }

    function open_more_menu($toggle, focus_first) {
        var $menu = more_menu_for($toggle);
        if (!$menu.length) return;
        $menu.prop('hidden', false);
        $toggle.attr('aria-expanded', 'true');
        if (focus_first) {
            var $items = more_menu_items($menu);
            if ($items.length) $items.first().trigger('focus');
        }
    }

    function close_more_menu($toggle, focus_toggle) {
        var $menu = more_menu_for($toggle);
        if (!$menu.length) return false;
        var was_open = $toggle.attr('aria-expanded') === 'true' || !$menu.prop('hidden');
        $menu.prop('hidden', true);
        $toggle.attr('aria-expanded', 'false');
        if (focus_toggle) $toggle.trigger('focus');
        return was_open;
    }

    /* Close every open disclosure, optionally returning focus to its button.
     * Returns true when something was closed so the caller (the grid overlay
     * Escape handler) knows the key was consumed by the menu, not the reader. */
    function close_more_menus($scope, focus_toggle) {
        var $toggles = $($scope || document).find('.NB-wb-more-toggle[aria-expanded="true"]');
        if (!$toggles.length) return false;
        $toggles.each(function () {
            close_more_menu($(this), !!focus_toggle);
        });
        return true;
    }

    function bind_more_menu($toolbar) {
        $toolbar.off('.nb_workbench_more');
        $toolbar.on('click.nb_workbench_more', '.NB-wb-more-toggle', function (e) {
            e.preventDefault();
            e.stopPropagation();
            var $toggle = $(this);
            if ($toggle.attr('aria-expanded') === 'true') close_more_menu($toggle, false);
            else open_more_menu($toggle, true);
        });
        $toolbar.on('keydown.nb_workbench_more', '.NB-wb-more-menu', function (e) {
            var $menu = $(this);
            var $toggle = more_menu_toggle_for($menu);
            if (e.key === 'Escape' || e.key === 'Esc') {
                e.preventDefault();
                e.stopPropagation();
                close_more_menu($toggle, true);
                return;
            }
            if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp' && e.key !== 'Home' && e.key !== 'End') return;
            var $items = more_menu_items($menu);
            if (!$items.length) return;
            e.preventDefault();
            e.stopPropagation();
            var index = $items.index(document.activeElement);
            var next = 0;
            if (e.key === 'ArrowDown') next = index === -1 ? 0 : (index + 1) % $items.length;
            else if (e.key === 'ArrowUp') next = index === -1 ? $items.length - 1 : (index - 1 + $items.length) % $items.length;
            else if (e.key === 'End') next = $items.length - 1;
            $items.eq(next).trigger('focus');
        });
    }

    function sync_buttons($toolbar, $root, view) {
        var translation = NEWSBLUR.app && NEWSBLUR.app.translation;
        var tstate = (translation && translation.button_state_for_root)
            ? translation.button_state_for_root($root)
            : null;
        var is_grid_toolbar = $toolbar.hasClass('NB-grid-reader-content-toolbar');
        var $toggle = $toolbar.find('.NB-wb-translate-toggle');
        var $modes = $toolbar.find('.NB-wb-translation-mode');
        var $status = $toolbar.find('.NB-wb-translation-status');

        if (tstate && tstate.has_story) {
            var active = !!(tstate.translated && !tstate.showing_original);
            $toggle.prop('disabled', false)
                .attr('aria-pressed', active ? 'true' : 'false')
                .attr('aria-busy', tstate.loading ? 'true' : 'false')
                .toggleClass('NB-loading', !!tstate.loading)
                .toggleClass('NB-active', active)
                .text(tstate.label);
            var has_job = !!tstate.has_job;
            $modes.prop('disabled', !has_job);
            var original_on = !!tstate.showing_original;
            var translated_on = has_job && !original_on && tstate.mode === 'translated';
            var bilingual_on = has_job && !original_on && tstate.mode === 'bilingual';
            $modes.filter('[data-mode="original"]')
                .attr('aria-pressed', original_on ? 'true' : 'false')
                .toggleClass('NB-active', original_on);
            $modes.filter('[data-mode="translated"]')
                .attr('aria-pressed', translated_on ? 'true' : 'false')
                .toggleClass('NB-active', translated_on);
            $modes.filter('[data-mode="bilingual"]')
                .attr('aria-pressed', bilingual_on ? 'true' : 'false')
                .toggleClass('NB-active', bilingual_on);
            if ($status.length) {
                var translation_status = tstate.status || '';
                // R57-B: with no job yet the language group still says why the
                // Original / Translation / Bilingual modes are disabled.
                if (!translation_status && is_grid_toolbar && !has_job && !tstate.loading) {
                    translation_status = gettext('No translation yet');
                }
                $status.text(translation_status)
                    .toggleClass('NB-wb-status-error', !!tstate.status && !tstate.loading);
            }
        } else {
            $toggle.prop('disabled', true).attr('aria-pressed', 'false').attr('aria-busy', 'false');
            $modes.prop('disabled', true).attr('aria-pressed', 'false');
            if ($status.length) $status.text('');
        }

        var ai = NEWSBLUR.ai_summary;
        var api = (ai && ai.api_for_root) ? ai.api_for_root($root) : null;
        var $summary = $toolbar.find('.NB-wb-summary-toggle');
        var $summary_status = $toolbar.find('.NB-wb-summary-status');
        if ($summary.length) {
            var open = !!(api && api.is_open());
            var summary_loading = !!(api && api.is_loading());
            $summary
                .attr('aria-expanded', open ? 'true' : 'false')
                .attr('aria-busy', summary_loading ? 'true' : 'false')
                .toggleClass('NB-active', open)
                .prop('disabled', !api);
            // R57-B: the toolbar is the only visible AI summary entry in the
            // overlay, so it also carries the state that the panel shows.
            if (!open || summary_loading) $summary.removeClass('NB-wb-cache-hit');
            if ($summary_status.length) {
                var summary_status = '';
                var summary_error = false;
                if (api && summary_loading) {
                    summary_status = gettext('Summarizing…');
                } else if (api && open) {
                    var $body = $root.find('.NB-ai-summary-body').first();
                    var body_text = $.trim($body.text() || '');
                    var has_result = $body.children('.NB-ai-summary-p, .NB-ai-summary-points').length > 0;
                    if (body_text && !has_result) {
                        summary_status = body_text;
                        summary_error = true;
                    } else if ($summary.hasClass('NB-wb-cache-hit')) {
                        summary_status = gettext('Cached summary');
                    }
                }
                $summary_status.text(summary_status)
                    .toggleClass('NB-wb-status-error', summary_error);
            }
        }

        // R57-B: the "More" disclosure carries low-frequency state. Its label
        // says why it needs attention while the menu itself stays compact.
        var $more = $toolbar.find('.NB-wb-more-toggle');
        if ($more.length) {
            var content_loading = !!(view && view._content_loading);
            var refresh_failed = !!(view && view._content_refresh_failed);
            var story = view && view.model;
            var cached = (story && story.get('cached_fulltext')) || {};
            var has_saved = !!(story && (story.get('original_text') || cached.available));
            var content_mode = view && view._content_mode;
            var more_label = gettext('More reading options');
            if (refresh_failed) {
                more_label += ' · ' + gettext('Full text refresh failed');
            } else if (content_loading) {
                more_label += ' · ' + gettext('Fetching full text…');
            } else if (has_saved && content_mode === 'rss') {
                more_label += ' · ' + gettext('Saved full text available');
            }
            $more.attr('aria-label', more_label)
                .attr('title', more_label)
                .attr('aria-busy', content_loading ? 'true' : 'false')
                .toggleClass('NB-wb-more-alert', refresh_failed)
                .toggleClass('NB-wb-more-busy', content_loading)
                .toggleClass('NB-wb-more-has-cache', !!(has_saved && content_mode === 'rss' && !refresh_failed && !content_loading));
        }

        var nav = nav_state($root);
        $toolbar.find('.NB-wb-prev').prop('disabled', !nav.prev);
        $toolbar.find('.NB-wb-next').prop('disabled', !nav.next);

        $toolbar.find('.NB-wb-focus-toggle')
            .attr('aria-pressed', $('body').hasClass('NB-focus-mode') ? 'true' : 'false');
    }

    function sync_toolbar($root) {
        if (syncing) return;
        $root = $($root || []).first();
        if (!$root.length) return;
        var $toolbar = toolbar_for_root($root);
        if (!$toolbar.length) return;
        var view = view_for_root($root);
        if (!view) return;
        if ($toolbar.attr('data-nb-toolbar-story-hash') !== root_hash($root)) return;
        if ($toolbar.attr('data-nb-toolbar-generation') !== String(view._content_generation)) return;
        syncing = true;
        try {
            sync_buttons($toolbar, $root, view);
        } finally {
            syncing = false;
        }
    }

    function sync_all() {
        $('.NB-reader-workbench').each(function () {
            var $toolbar = $(this).closest('.NB-grid-reader-content-toolbar, .NB-story-content-toolbar');
            if (!$toolbar.length) return;
            var $root;
            if ($toolbar.hasClass('NB-grid-reader-content-toolbar')) {
                var grid = grid_reader();
                if (!grid || !grid.detail_view || !grid_is_open()) return;
                $root = $(grid.detail_view.el);
            } else {
                $root = $toolbar.closest('.NB-feed-story');
            }
            if ($root.length) sync_toolbar($root);
        });
    }

    // R57-B: the summary panel owns its own request lifecycle and does not emit
    // an event when the answer lands, so the toolbar would keep aria-busy="true"
    // and the loading label until the next unrelated sync. Poll while the
    // panel reports loading; stop as soon as it settles (or after 60s).
    var summary_watch = null;
    function watch_summary($root) {
        if (summary_watch) return;
        var started = Date.now();
        summary_watch = setInterval(function () {
            var grid = grid_reader();
            var root = ($root && $root.length) ? $root : (grid && grid.detail_view && grid.detail_view.el ? $(grid.detail_view.el) : $());
            var api = (NEWSBLUR.ai_summary && NEWSBLUR.ai_summary.api_for_root) ? NEWSBLUR.ai_summary.api_for_root(root) : null;
            sync_all();
            if (!api || !api.is_loading() || (Date.now() - started) > 60000) {
                clearInterval(summary_watch);
                summary_watch = null;
            }
        }, 120);
    }

    function bind_toolbar($toolbar, options) {
        $toolbar = $($toolbar || []).first();
        if (!$toolbar.length) return;
        options = options || {};
        ensure();
        var $root = $(options.root || []).first();
        if (!$root.length) {
            if ($toolbar.hasClass('NB-grid-reader-content-toolbar')) {
                var grid = grid_reader();
                if (grid && grid.detail_view) $root = $(grid.detail_view.el);
            } else {
                $root = $toolbar.closest('.NB-feed-story');
            }
        }
        if (!$root.length) return;
        var view = view_for_root($root);
        if (!view) return;
        $toolbar.attr('data-nb-toolbar-story-hash', root_hash($root));
        $toolbar.attr('data-nb-toolbar-generation', String(view._content_generation));
        $toolbar.off('.nb_workbench');
        $toolbar.on('click.nb_workbench', '[data-nb-action]', function (e) {
            e.preventDefault();
            e.stopPropagation();
            dispatch($(e.currentTarget));
        });
        // The reader binds Enter/Space on document with preventDefault(), so a
        // focused toolbar button never receives its native click. Handle the
        // key on the button itself and stop it before it reaches document.
        $toolbar.on('keydown.nb_workbench', '[data-nb-action]', function (e) {
            var key = e.key;
            if (key !== 'Enter' && key !== ' ' && key !== 'Spacebar') return;
            if (e.ctrlKey || e.metaKey || e.altKey) return;
            e.preventDefault();
            e.stopPropagation();
            var $btn = $(this);
            if ($btn.prop('disabled')) return;
            dispatch($btn);
        });
        bind_more_menu($toolbar);
        sync_toolbar($root);
    }

    // ==============
    // Dispatch
    // ==============

    function dispatch($button) {
        $button = $($button || []).first();
        var action = $button.attr('data-nb-action') || '';
        var ctx = resolve_context($button);
        if (ctx.error) return ctx;
        var reader = NEWSBLUR.reader;
        var translation = NEWSBLUR.app && NEWSBLUR.app.translation;

        if (action === 'translate') {
            if (translation && translation.toggle_root) translation.toggle_root(ctx.root, $button);
        } else if (action === 'translation-original' || action === 'translation-translated' ||
                   action === 'translation-bilingual') {
            var mode = action.replace('translation-', '');
            if (translation && translation.set_mode_root) translation.set_mode_root(ctx.root, mode, $button);
        } else if (action === 'summary') {
            var ai = NEWSBLUR.ai_summary;
            var api = (ai && ai.api_for_root) ? ai.api_for_root(ctx.root) : null;
            if (api) {
                var was_open = api.is_open();
                api.toggle();
                if (api.is_open() && !was_open) {
                    // A panel that already has a body right after opening was
                    // answered from the local cache: no request was sent.
                    var $body = ctx.root.find('.NB-ai-summary-body').first();
                    var has_body = $.trim($body.text() || '') !== '';
                    $button.toggleClass('NB-wb-cache-hit', !api.is_loading() && has_body);
                } else {
                    $button.removeClass('NB-wb-cache-hit');
                }
                if (api.is_loading()) watch_summary(ctx.root);
            }
        } else if (action === 'prev' || action === 'next') {
            var direction = action === 'prev' ? -1 : 1;
            if (ctx.is_grid) {
                var grid = grid_reader();
                if (grid && grid.step) grid.step(direction);
            } else if (reader && reader.show_next_story) {
                reader.show_next_story(direction);
            }
        } else if (action === 'focus') {
            if (reader && reader.toggle_focus_mode) reader.toggle_focus_mode();
        }
        close_more_menus(document, false);
        sync_all();
        return ctx;
    }

    // ==============
    // Wiring
    // ==============

    function ensure() {
        bind_gestures();
        if (listeners_bound) return;
        listeners_bound = true;
        var reader = NEWSBLUR.reader;
        if (reader && reader.on) {
            reader.on('change:active_feed', function () {
                intent = null;
                sync_all();
            });
        }
        var stories = stories_collection();
        if (stories && stories.on) {
            stories.on('change:selected', function () { sync_all(); });
            stories.on('reset', function () { sync_all(); });
        }
        $(document).on('keyup.nb_workbench', function (e) {
            if (e && (e.key === 'Escape' || e.key === 'f')) _.defer(sync_all);
        });
        $(document).on('click.nb_workbench_more', function (e) {
            var $target = $(e.target || []);
            if ($target.closest('.NB-wb-more-menu, .NB-wb-more-toggle').length) return;
            close_more_menus(document, false);
        });
    }

    NEWSBLUR.reader_workbench = {
        VERSION: VERSION,
        ensure: ensure,
        note_explicit_intent: note_explicit_intent,
        clear_explicit_intent: clear_explicit_intent,
        get_intent: get_intent,
        pending_intent_story: pending_intent_story,
        auto_selection_allowed: auto_selection_allowed,
        workbench_html: workbench_html,
        bind_toolbar: bind_toolbar,
        sync_toolbar: sync_toolbar,
        sync_all: sync_all,
        view_for_root: view_for_root,
        resolve_context: resolve_context,
        nav_state: nav_state,
        dispatch: dispatch,
        open_more_menu: open_more_menu,
        close_more_menu: close_more_menu,
        close_more_menus: close_more_menus,
        _grid_is_open: grid_is_open
    };
})();
