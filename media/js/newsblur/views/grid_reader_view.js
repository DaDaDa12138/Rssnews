// grid_reader_view.js: the in-page article overlay used by the Grid layout.
//
// A grid card opens its story here instead of swapping the whole reader into a
// single story view, so the grid stays behind the overlay and every quick
// action (save, train, manage) keeps working without leaving the card grid.
// The body is a regular StoryDetailView with overlay_reader + full_story, which
// renders the whole article and keeps the intelligence filter from hiding it.

NEWSBLUR.Views.GridReaderView = Backbone.View.extend({

    className: 'NB-grid-reader',

    events: {
        'click .NB-grid-reader-overlay': 'close',
        'click .NB-grid-reader-close': 'close',
        'click .NB-grid-reader-save': 'toggle_save',
        'click .NB-grid-reader-train': 'train_story',
        'click .NB-grid-reader-prev': 'open_previous',
        'click .NB-grid-reader-next': 'open_next',
        'click .NB-grid-reader-content-mode': 'switch_content_mode',
        'click .NB-grid-reader-saved-fulltext': 'read_saved_fulltext',
        'click .NB-grid-reader-content-refresh': 'refresh_fulltext',
        'click .NB-grid-reader-focus': 'toggle_focus_reading',
        'click .NB-grid-reader-details-toggle': 'toggle_details',
        'click .NB-grid-reader-back-top': 'scroll_to_top'
    },

    template: _.template('\
        <div class="NB-grid-reader-overlay"></div>\
        <div class="NB-grid-reader-panel" role="dialog" aria-modal="true" aria-label="<%= dialog_label %>" tabindex="-1">\
            <div class="NB-grid-reader-header">\
                <div class="NB-grid-reader-source">\
                    <span class="NB-grid-reader-favicon"><%= favicon %></span>\
                    <span class="NB-grid-reader-feed-title"><%= feed_title %></span>\
                    <span class="NB-grid-reader-date"><%= date %></span>\
                </div>\
                <div class="NB-grid-reader-actions">\
                    <button type="button" class="NB-grid-reader-action NB-grid-reader-save" title="<%= save_label %>" aria-label="<%= save_label %>"><span class="NB-grid-reader-icon NB-grid-reader-icon-save"></span></button>\
                    <button type="button" class="NB-grid-reader-action NB-grid-reader-train" title="<%= train_label %>" aria-label="<%= train_label %>"><span class="NB-grid-reader-icon NB-grid-reader-icon-train"></span></button>\
                    <a class="NB-grid-reader-action NB-grid-reader-original" href="<%= permalink %>" target="_blank" rel="noopener noreferrer" title="<%= open_original_label %>" aria-label="<%= open_original_label %>"><span class="NB-grid-reader-icon NB-grid-reader-icon-original"></span></a>\
                    <button type="button" class="NB-grid-reader-action NB-grid-reader-close" title="<%= close_label %>" aria-label="<%= close_label %>"><span class="NB-grid-reader-icon NB-grid-reader-icon-close"></span></button>\
                </div>\
            </div>\
            <div class="NB-grid-reader-body"></div>\
            <button type="button" class="NB-grid-reader-back-top" hidden aria-label="<%= back_to_top_label %>" title="<%= back_to_top_label %>">&#8593;</button>\
        </div>\
    '),

    initialize: function () {
        _.bindAll(this, 'on_keydown', 'on_body_scroll');
        this.story = null;
        this.origin_view = null;
        this.opener_view = null;
        this.detail_view = null;
        this.content_mode = 'rss';
        this.content_source = 'rss';
        this.content_sha256 = '';
        this.content_request_id = 0;
        this.render_generation = 0;
        this.selection_generation = 0;
        this.content_generation = 0;
        this._last_closed_state = null;
        this._state_history = [];
        this._continue_scrolled = false;
        this._continue_restore = null;
        this._continue_restore_fallback = false;
        this._continue_restore_cached = false;
        this._origin_scroll_top = null;
        this._origin_window_scroll = null;
        this._native_keydown = _.bind(this.on_keydown, this);
        this._grid_card_keydown = _.bind(this.on_grid_card_keydown, this);
        document.addEventListener('keydown', this._grid_card_keydown, true);
        this._syncing_focus = false;
        this._table_resize_handler = _.debounce(_.bind(this.normalize_tables, this), 120);
        this.$el.on('load.NB-grid-reader', 'img', this._table_resize_handler);
        this.$el.attr({ 'aria-hidden': 'true' });
        this.install_layout_bridge();
        if (NEWSBLUR.reader_workbench) NEWSBLUR.reader_workbench.ensure();
    },

    // R55-A: the overlay is the grid layout's reading surface. When the reader
    // switches to split/full, the overlay must not stay on top of the reading
    // pane. reader.js is out of scope, so wrap switch_story_layout once and
    // resolve the live grid instance at call time.
    install_layout_bridge: function () {
        var reader = NEWSBLUR.reader;
        if (!reader || !reader.switch_story_layout || reader._r55_layout_wrapped) return;
        var original_switch_layout = reader.switch_story_layout;
        reader.switch_story_layout = function () {
            var result = original_switch_layout.apply(this, arguments);
            var grid = NEWSBLUR.app && NEWSBLUR.app.grid_reader;
            if (this.story_layout !== 'grid' && grid && grid.is_open && grid.is_open()) {
                grid.close();
            }
            return result;
        };
        reader._r55_layout_wrapped = true;
    },

    // ==========
    // = Public =
    // ==========

    remove: function () {
        document.removeEventListener('keydown', this._grid_card_keydown, true);
        if (this._native_keydown) {
            document.removeEventListener('keydown', this._native_keydown, true);
        }
        return Backbone.View.prototype.remove.apply(this, arguments);
    },

    is_open: function () {
        return this.$el.hasClass('NB-grid-reader-open');
    },

    // R57-A: explicit overlay-aware accessor for the continue-reading controller.
    // reader.story_scroller() deliberately keeps its list/grid semantics, so the
    // overlay's own scroll element and detail content are published here. Returns
    // null unless the overlay is open for the current story/selection.
    reading_context: function () {
        var story = this.story;
        var detail = this.detail_view;
        if (!this.is_open() || !story || !detail) return null;
        if (detail.model !== story) return null;
        var hash = story.get('story_hash') || '';
        if (!hash) return null;
        var content = detail.$el ? detail.$el.find('.NB-feed-story-content').first().get(0) : null;
        var scroller = this.$body && this.$body[0] ? this.$body[0] : null;
        var root = this.$('.NB-grid-reader-story')[0] || null;
        if (!content || !scroller || !root) return null;
        if (!scroller.contains(content) || !root.contains(content)) return null;
        if (!document.documentElement.contains(scroller)) return null;
        if (scroller.getBoundingClientRect().height <= 0) return null;
        var feed = null;
        try {
            feed = typeof story.feed === 'function' ? story.feed() : null;
        } catch (e) {
            feed = null;
        }
        var rendered = detail.$('.NB-feed-story-content').html() || '';
        return {
            layout: 'grid',
            owner: this,
            user_id: (NEWSBLUR.Globals && NEWSBLUR.Globals.user_id !== undefined && NEWSBLUR.Globals.user_id !== null)
                ? String(NEWSBLUR.Globals.user_id) : '',
            story_hash: hash,
            feed_id: story.get('story_feed_id'),
            title: story.get('story_title') || '',
            source: feed && feed.get ? (feed.get('feed_title') || '') : '',
            content_mode: this.content_mode === 'fulltext' ? 'fulltext' : 'rss',
            content_root: content,
            scroll_element: scroller,
            content_fingerprint: this.content_fingerprint(rendered),
            selection_generation: this.selection_generation,
            content_generation: this.content_generation,
            visible: document.visibilityState !== 'hidden' && scroller.getClientRects().length > 0,
            ready: !this.content_loading,
            stable: !this.content_loading && !this.content_refresh_failed,
            scrolled: !!this._continue_scrolled
        };
    },

    is_focus_mode: function () {
        return $('body').hasClass('NB-focus-mode');
    },

    focus_state: function () {
        var panel = this.$('.NB-grid-reader-panel')[0];
        var rect = panel ? panel.getBoundingClientRect() : null;
        var on = this.is_focus_mode();
        var flag = !!(NEWSBLUR.reader && NEWSBLUR.reader.flags && NEWSBLUR.reader.flags.focus_mode);
        var vw = window.innerWidth;
        var expected = 0;
        if (panel) {
            if (vw <= 620) expected = vw;
            else if (on) expected = Math.min(1320, vw - 48);
            else expected = Math.min(780, vw - 32);
        }
        var width = rect ? rect.width : 0;
        return {
            focus: on,
            flag: flag,
            panel_width: width,
            panel_height: rect ? rect.height : 0,
            expected_width: expected,
            geometry_matches: !!panel && Math.abs(width - expected) <= 1,
            aria_pressed: this.$('.NB-grid-reader-focus').attr('aria-pressed') === 'true'
        };
    },

    content_fingerprint: function (html) {
        var text = html || '';
        var hash = 5381;
        for (var i = 0; i < text.length; i++) {
            hash = ((hash << 5) + hash + text.charCodeAt(i)) >>> 0;
        }
        return { length: text.length, hash: hash.toString(16) };
    },

    state: function () {
        var story = this.story;
        var detail = this.detail_view;
        var open = this.is_open() && !!story;
        var $story = this.$('.NB-grid-reader-story');
        var pressed = {};
        this.$('.NB-grid-reader-content-mode').each(function () {
            pressed[$(this).data('content-mode')] = $(this).attr('aria-pressed') === 'true';
        });
        var focus = this.focus_state();
        var cached = (story && story.get('cached_fulltext')) || {};
        var rendered_html = detail ? (detail.$('.NB-feed-story-content').html() || '') : '';
        var source_html = '';
        if (story) {
            source_html = (this.content_source && this.content_source.indexOf('fulltext') === 0) ?
                (story.get('original_text') || '') : (story.story_content() || '');
        }
        var active = NEWSBLUR.assets && NEWSBLUR.assets.stories && NEWSBLUR.assets.stories.active_story;
        var dom = {
            story_hash: $story.attr('data-story-hash') || '',
            story_feed_id: $story.attr('data-story-feed-id') || '',
            story_title: $story.attr('data-story-title') || '',
            content_mode: $story.attr('data-content-mode') || '',
            content_source: $story.attr('data-content-source') || '',
            content_sha256: $story.attr('data-content-sha256') || '',
            render_generation: $story.attr('data-render-generation') || '',
            selection_generation: $story.attr('data-selection-generation') || '',
            content_generation: $story.attr('data-content-generation') || '',
            render_root: $story.attr('data-render-root') || '',
            model_cid: $story.attr('data-model-cid') || '',
            detail_cid: $story.attr('data-detail-cid') || '',
            focus_active: this.$('.NB-grid-reader-panel').attr('data-focus-active') || ''
        };
        var result = {
            is_open: open,
            closed: !open && !story,
            story_hash: story ? (story.get('story_hash') || '') : '',
            story_feed_id: story ? (story.get('story_feed_id') || '') : '',
            story_title: story ? (story.get('story_title') || '') : '',
            story_permalink: story ? (story.get('story_permalink') || '') : '',
            content_mode: this.content_mode,
            content_source: this.content_source,
            content_loading: !!this.content_loading,
            content_refresh_failed: !!this.content_refresh_failed,
            render_generation: this.render_generation,
            selection_generation: this.selection_generation,
            content_generation: this.content_generation,
            pressed: pressed,
            focus: focus.focus,
            focusState: focus,
            render_root: {
                selector: '.NB-grid-reader-story',
                key: $story.attr('data-render-root') || '',
                story_hash: $story.attr('data-story-hash') || '',
                render_generation: parseInt($story.attr('data-render-generation'), 10) || 0
            },
            model: story ? {
                cid: story.cid || '',
                story_hash: story.get('story_hash') || '',
                story_feed_id: story.get('story_feed_id') || '',
                story_title: story.get('story_title') || '',
                selected: !!story.get('selected'),
                active_story: active === story
            } : null,
            detail: detail ? {
                cid: detail.cid || '',
                story_hash: (detail.model && detail.model.get('story_hash')) || '',
                content_generation: detail._content_generation,
                content_mode: detail._content_mode,
                model_matches: detail.model === story
            } : null,
            selection: {
                generation: this.selection_generation,
                active_story_hash: active ? (active.get('story_hash') || '') : '',
                active_story_cid: active ? (active.cid || '') : '',
                active_matches_current: !!story && active === story
            },
            content: {
                source: this.content_source,
                content_sha256: this.content_sha256 || '',
                cached_content_sha256: cached.content_sha256 || '',
                cache_revision: cached.cache_revision || '',
                cached_available: !!cached.available,
                cached_status: cached.status || '',
                has_rss: !!(story && story.get('story_content')),
                has_full: !!(story && story.get('original_text')),
                rendered: this.content_fingerprint(rendered_html),
                model_source: this.content_fingerprint(source_html),
                response_sha256_matches: !!(this.content_sha256 && cached.content_sha256 === this.content_sha256)
            },
            dom: dom,
            viewport: {
                innerWidth: window.innerWidth,
                innerHeight: window.innerHeight,
                dpr: window.devicePixelRatio || 1
            },
            captured_at: new Date().toISOString()
        };
        if (!story && this._last_closed_state) result.last_closed = this._last_closed_state;
        return result;
    },

    get_state: function () {
        return this.state();
    },

    reader_state: function () {
        return this.state();
    },

    capture_state: function (label) {
        var state = this.state();
        state.label = label || '';
        this._state_history.push(state);
        if (this._state_history.length > 80) this._state_history.shift();
        return state;
    },

    state_history: function () {
        return (this._state_history || []).slice();
    },

    sync_state_attributes: function () {
        if (!this.story) return;
        var $story = this.$('.NB-grid-reader-story');
        if (!$story.length) return;
        var detail = this.detail_view;
        var cached = this.story.get('cached_fulltext') || {};
        $story.attr({
            'data-story-hash': this.story.get('story_hash') || '',
            'data-story-feed-id': this.story.get('story_feed_id') || '',
            'data-story-title': this.story.get('story_title') || '',
            'data-content-mode': this.content_mode || 'rss',
            'data-content-source': this.content_source || '',
            'data-content-sha256': this.content_sha256 || '',
            'data-cache-revision': cached.cache_revision || '',
            'data-render-generation': String(this.render_generation),
            'data-selection-generation': String(this.selection_generation),
            'data-content-generation': String(this.content_generation),
            'data-render-root': 'grid-reader-story',
            'data-model-cid': this.story.cid || '',
            'data-detail-cid': detail ? (detail.cid || '') : '',
            'data-detail-content-generation': detail ? String(detail._content_generation) : '',
            'data-detail-content-mode': detail ? (detail._content_mode || '') : ''
        });
        this.$('.NB-grid-reader-panel').attr({
            'data-focus-active': this.is_focus_mode() ? 'true' : 'false',
            'data-story-hash': this.story.get('story_hash') || ''
        });
    },

    sync_focus_state: function () {
        if (this._syncing_focus) return;
        this._syncing_focus = true;
        try {
            var on = this.is_focus_mode();
            if (NEWSBLUR.reader && NEWSBLUR.reader.flags && NEWSBLUR.reader.flags.focus_mode !== on) {
                NEWSBLUR.reader.flags.focus_mode = on;
            }
            this.$('.NB-grid-reader-focus').attr('aria-pressed', on ? 'true' : 'false');
            this.$('.NB-grid-reader-panel').attr('data-focus-active', on ? 'true' : 'false');
            if (this.detail_view && this.detail_view.update_content_toolbar) {
                this.detail_view.update_content_toolbar();
            }
        } finally {
            this._syncing_focus = false;
        }
    },

    focus_panel: function () {
        var panel = this.$('.NB-grid-reader-panel')[0];
        if (!panel) return;
        try {
            panel.focus({ preventScroll: true });
        } catch (e) {
            panel.focus();
        }
    },

    focus_origin_view: function (view) {
        var $target = view && view.$el ? view.$el.find('.story_title').first() : $();
        // R57-B: a title-list re-render (for example after mark-read) leaves
        // the stored view detached; focusing it would silently drop focus to
        // body. Discard detached targets and resolve the live row by hash.
        if ($target.length && !$.contains(document.documentElement, $target[0])) $target = $();
        if (!$target.length && this._last_closed_state && this._last_closed_state.story_hash) {
            var hash = this._last_closed_state.story_hash;
            $target = $('.NB-story-title-container, .NB-story-title').filter(function () {
                return $(this).attr('data-nb-story-hash') === hash || $(this).attr('data-story-hash') === hash;
            }).find('.story_title').first();
            if ($target.length && !$.contains(document.documentElement, $target[0])) $target = $();
        }
        if ($target.length) {
            var el = $target[0];
            try {
                el.focus({ preventScroll: true });
            } catch (e) {
                el.focus();
            }
        }
    },

    restore_origin_scroll: function () {
        var list = document.getElementById('story_titles');
        if (list && this._origin_scroll_top !== null) list.scrollTop = this._origin_scroll_top;
        if (this._origin_window_scroll !== null) {
            try {
                window.scrollTo(window.scrollX, this._origin_window_scroll);
            } catch (e) {}
        }
    },

    on_body_scroll: function (e) {
        var body = e.currentTarget;
        var top = body ? body.scrollTop : 0;
        // R57-A: only real reader scrolling earns a continue-reading capture.
        if (top > 0) this._continue_scrolled = true;
        this.$('.NB-grid-reader-back-top').prop('hidden', top < 240);
        this.$el.toggleClass('NB-grid-reader-scrolled', top > 80);
    },

    scroll_to_top: function (e) {
        if (e) e.preventDefault();
        var body = this.$('.NB-grid-reader-body')[0];
        if (!body) return;
        body.scrollTop = 0;
        this.$('.NB-grid-reader-back-top').prop('hidden', true);
        this.$el.removeClass('NB-grid-reader-scrolled');
    },

    is_current_content_request: function (request_id, story_hash, mode) {
        return request_id === this.content_request_id &&
            this.is_open() &&
            this.story &&
            this.story.get('story_hash') === story_hash &&
            (!mode || this.content_mode === mode) &&
            !!this.detail_view &&
            document.documentElement.contains(this.el);
    },

    open: function (story, story_title_view, options) {
        if (!story) return false;
        if (NEWSBLUR.ReaderContinue && typeof NEWSBLUR.ReaderContinue.flush === 'function') {
            NEWSBLUR.ReaderContinue.flush();
        }
        this._continue_restore = (options && options.continue_restore) || null;
        this._continue_restore_fallback = false;
        this._continue_restore_cached = false;
        this._continue_scrolled = false;
        var was_open = this.is_open();
        if (!was_open) {
            this.opener_view = story_title_view || null;
            // R54: a resize or selection scroll animation may still be moving
            // the list. Freeze it before capturing the origin so the overlay
            // and its close restore use a stable position.
            if (NEWSBLUR.app && NEWSBLUR.app.story_titles && NEWSBLUR.app.story_titles.stop_scroll_animation) {
                NEWSBLUR.app.story_titles.stop_scroll_animation();
            } else {
                $('#story_titles').stop(true, false);
            }
            this._origin_scroll_top = $('#story_titles').scrollTop();
            this._origin_window_scroll = window.pageYOffset || document.documentElement.scrollTop || 0;
        }
        this.selection_generation += 1;
        this.teardown_detail();
        this.story = story;
        this.origin_view = story_title_view || null;
        // R55-A: opening the overlay is an explicit reading target. Automatic
        // scroll/hover selection must not move the reader off this story.
        if (NEWSBLUR.reader_workbench) {
            NEWSBLUR.reader_workbench.note_explicit_intent(story.get('story_hash'), 'grid-open');
        }
        this.$el.addClass('NB-grid-reader-open').attr('aria-hidden', 'false');
        $('body').addClass('NB-grid-reader-locked');
        this.render_chrome(story);
        this.render_story(story);
        this.listenTo(story, 'change:starred', this.update_save_state);
        this.update_save_state();
        this.mark_read(story);
        this.update_nav_state();
        document.addEventListener('keydown', this._native_keydown, true);
        $(window).off('resize.NB-grid-reader').on('resize.NB-grid-reader', this._table_resize_handler);
        if (document.fonts && document.fonts.ready) {
            var self = this;
            document.fonts.ready.then(function () {
                if (self.is_open() && self.detail_view) self._table_resize_handler();
            });
        }
        this.sync_focus_state();
        this.focus_panel();
        this.capture_state('open');
        return true;
    },

    close: function (e) {
        if (e) e.preventDefault();
        if (!this.is_open() && !this.story) return;
        if (NEWSBLUR.ReaderContinue && typeof NEWSBLUR.ReaderContinue.flush === 'function') {
            NEWSBLUR.ReaderContinue.flush();
        }
        var closed_state = this.capture_state('close');
        this._last_closed_state = {
            story_hash: closed_state.story_hash,
            story_feed_id: closed_state.story_feed_id,
            story_title: closed_state.story_title,
            content_mode: closed_state.content_mode,
            content_source: closed_state.content_source,
            render_generation: closed_state.render_generation,
            selection_generation: closed_state.selection_generation,
            content_generation: closed_state.content_generation,
            focus: closed_state.focus
        };
        var opener = this.opener_view || this.origin_view;
        var origin = this.origin_view;
        this.teardown_detail();
        this.$el.removeClass('NB-grid-reader-open').attr('aria-hidden', 'true').empty();
        $('body').removeClass('NB-grid-reader-locked');
        $(window).off('resize.NB-grid-reader');
        this.story = null;
        this.origin_view = null;
        this.opener_view = null;
        this._continue_restore = null;
        this._continue_restore_fallback = false;
        this._continue_restore_cached = false;
        this._continue_scrolled = false;
        // Return focus to the card that opened the overlay, then restore the
        // list position that was visible before the overlay took over.
        // After keyboard next/previous the current story is the selection, so
        // return focus to that card rather than the card that first opened the
        // overlay. A direct open without a view falls back to the last hash.
        // R54: stop any in-flight list scroll animation first; otherwise it
        // lands after the restore and overrides the saved position.
        if (NEWSBLUR.app && NEWSBLUR.app.story_titles && NEWSBLUR.app.story_titles.stop_scroll_animation) {
            NEWSBLUR.app.story_titles.stop_scroll_animation();
        } else {
            $('#story_titles').stop(true, false);
        }
        this.focus_origin_view(origin || opener);
        this.restore_origin_scroll();
        var self = this;
        window.requestAnimationFrame(function () {
            self.restore_origin_scroll();
        });
    },

    // ============
    // = Rendering =
    // ============

    // R57-B: one toolbar, grouped by responsibility. The reading content modes
    // lead, the shared workbench owns translation / AI summary / navigation, and
    // focus plus the low-frequency "More" disclosure close the row. Refresh,
    // saved-fulltext state, details and the content status live in that
    // disclosure so the reading row stays short at every width.
    content_mode_template: function () {
        var more_menu_id = 'NB-grid-reader-more-menu';
        return $('<div class="NB-grid-reader-content-toolbar" role="toolbar" aria-label="' +
            _.escape(gettext('Reading content')) + '">' +
            '<div class="NB-wb-group NB-wb-content" role="group" aria-label="' +
            _.escape(gettext('Reading content')) + '">' +
            '<button type="button" class="NB-grid-reader-content-mode" data-content-mode="rss" aria-pressed="true">' +
            _.escape(gettext('RSS summary')) + '</button>' +
            '<button type="button" class="NB-grid-reader-content-mode" data-content-mode="fulltext" aria-pressed="false">' +
            _.escape(gettext('Full text')) + '</button>' +
            '</div>' +
            (NEWSBLUR.reader_workbench ? NEWSBLUR.reader_workbench.workbench_html({ nav: true }) : '') +
            '<div class="NB-wb-group NB-wb-reading-options" role="group" aria-label="' +
            _.escape(gettext('Reading options')) + '">' +
            '<button type="button" class="NB-grid-reader-focus" aria-pressed="false" title="' +
            _.escape(gettext('Focus reading (f)')) + '">' + _.escape(gettext('Focus reading')) + '</button>' +
            '<button type="button" class="NB-wb-more-toggle NB-grid-reader-more-toggle" aria-expanded="false"' +
            ' aria-controls="' + more_menu_id + '" aria-label="' + _.escape(gettext('More reading options')) + '"' +
            ' title="' + _.escape(gettext('More reading options')) + '">' + _.escape(gettext('More')) + '</button>' +
            '</div>' +
            '<div class="NB-wb-more-menu NB-grid-reader-more-menu" id="' + more_menu_id + '" role="group"' +
            ' aria-label="' + _.escape(gettext('More reading options')) + '" hidden>' +
            '<button type="button" class="NB-grid-reader-saved-fulltext" hidden>' +
            _.escape(gettext('Saved full text · Read')) + '</button>' +
            '<button type="button" class="NB-grid-reader-content-refresh" hidden>' +
            _.escape(gettext('Refresh full text')) + '</button>' +
            '<button type="button" class="NB-grid-reader-details-toggle" aria-expanded="false">' +
            _.escape(gettext('Details')) + '</button>' +
            '<div class="NB-grid-reader-more-tools"></div>' +
            '<span class="NB-grid-reader-content-status" role="status" aria-live="polite"></span>' +
            '</div>' +
            '</div>');
    },

    // R57-B: read-aloud and export stay available, but they move out of the
    // article body into the toolbar's More disclosure. The duplicate "More
    // actions" toggle from story_tools is not rendered for the overlay.
    relocate_overlay_tools: function () {
        if (!this.detail_view) return;
        var $story = this.detail_view.$el;
        var $slot = this.$('.NB-grid-reader-more-tools');
        if (!$slot.length) return;
        $story.find('.NB-story-more-toggle').remove();
        var $tts = $story.find('.NB-tts').removeClass('NB-story-tools-hidden');
        var $export = $story.find('.NB-export').removeClass('NB-story-tools-hidden');
        // attach_handlers() recreates these widgets inside the story view on
        // every content swap, but the previously relocated copies live in the
        // toolbar (outside the view), where the widgets' own cleanup cannot
        // find them. Drop those stale copies before appending the fresh ones.
        $slot.find('.NB-tts, .NB-export').remove();
        if ($tts.length) $slot.append($tts);
        if ($export.length) $slot.append($export);
    },

    update_focus_controls: function () {
        this.sync_focus_state();
    },

    toggle_details: function (e) {
        e.preventDefault();
        var $story = this.$('.NB-grid-reader-story');
        var open = !$story.hasClass('NB-grid-reader-show-details');
        $story.toggleClass('NB-grid-reader-show-details', open);
        $(e.currentTarget).attr('aria-expanded', open ? 'true' : 'false');
    },

    set_content_status: function (message) {
        this.$('.NB-grid-reader-content-status').text(message || '');
    },

    fulltext_reason_label: function (reason) {
        var labels = {
            'route_unavailable': gettext('the saved network route is unavailable'),
            'blocked': gettext('the publisher refused access'),
            'banned_url': gettext('the publisher disallows automated readers'),
            'consent_wall': gettext('the publisher requires passing a consent or login wall'),
            'http_error': gettext('the publisher returned an error'),
            'network_error': gettext('the network request failed'),
            'unsafe_url': gettext('the article address is not a public, safe URL'),
            'quality_not_better': gettext('the fetched text was not better than what is already shown'),
            'rss_better': gettext('the RSS content is already better than the fetched article'),
            'existing_better': gettext('the saved full text is already better than the fetched article'),
            'no_candidates': gettext('no readable article text was found')
            ,'embedded_shell': gettext('the page is an embedded widget shell, not article text')
            ,'cache_missing': gettext('the saved full-text copy is unavailable')
        };
        return labels[reason] || gettext('the page could not be fetched as readable full text');
    },

    update_content_mode_ui: function () {
        var mode = this.content_mode || 'rss';
        this.$('.NB-grid-reader-content-mode').each(function () {
            $(this).attr('aria-pressed', $(this).data('content-mode') === mode ? 'true' : 'false');
        });
        this.$('.NB-grid-reader-story').attr('data-content-mode', mode);
        var $refresh = this.$('.NB-grid-reader-content-refresh');
        $refresh.prop('hidden', mode !== 'fulltext' && !this.content_refresh_failed);
        $refresh.prop('disabled', !!this.content_loading);
        $refresh.text(this.content_refresh_failed ? gettext('Retry full text') : gettext('Refresh full text'));
        var cached = (this.story && this.story.get('cached_fulltext')) || {};
        var $saved = this.$('.NB-grid-reader-saved-fulltext');
        $saved.prop('hidden', !(this.story && (this.story.get('original_text') || cached.available)) || mode === 'fulltext');
        $saved.prop('disabled', !!this.content_loading);
        if (this.detail_view) {
            this.detail_view._content_mode = mode;
            this.detail_view._content_loading = !!this.content_loading;
            this.detail_view._content_refresh_failed = !!this.content_refresh_failed;
        }
        this.sync_state_attributes();
        this.sync_focus_state();
    },

    toggle_focus_reading: function (e) {
        if (e) e.preventDefault();
        if (!NEWSBLUR.reader) return;
        NEWSBLUR.reader.toggle_focus_mode();
        this.update_content_mode_ui();
    },

    rss_content_html: function (story) {
        var content = story.story_content();
        if (content) return content;
        return '<div class="NB-grid-reader-content-note">' +
            _.escape(gettext('No RSS summary for this story. Use Full text to fetch the article.')) +
            '</div>';
    },

    sanitize_content_layout: function () {
        if (!this.detail_view) return;
        var $content = this.detail_view.$('.NB-feed-story-content');
        $content.find('*').addBack().each(function () {
            if (!this.style) return;
            var props = ['width', 'min-width', 'max-width', 'white-space',
                'margin', 'margin-left', 'margin-right'];
            for (var i = 0; i < props.length; i++) {
                this.style.removeProperty(props[i]);
            }
        });
    },

    table_grid_model: function (table) {
        var MAX_ROWS = 200;
        var MAX_COLS = 24;
        var MAX_SLOTS = 4096;
        var row_count = table.rows ? table.rows.length : 0;
        var rows = Array.prototype.slice.call(table.rows || [], 0, MAX_ROWS);
        var grid = [];
        var origins = [];
        var max_cols = 0;
        var slots = 0;
        var overflow = row_count > MAX_ROWS;
        var read_span = function (cell, name, limit, allow_zero) {
            var raw = cell.getAttribute(name);
            if (raw === null || raw === '') return 1;
            // Malformed/negative spans are treated as one, the conservative
            // bounded fallback. Huge spans still trigger the local scroll path
            // rather than allocating an unbounded grid.
            if (!/^\s*\d+\s*$/.test(raw)) return 1;
            var value = parseInt(raw, 10);
            if (!isFinite(value) || value < 0 || (!allow_zero && value === 0)) return 1;
            if (value === 0) return allow_zero ? 0 : 1;
            return value > limit ? -1 : value;
        };
        var row_group_end = function (row_index) {
            var parent = rows[row_index].parentNode;
            var end = row_index;
            for (var i = row_index + 1; i < rows.length; i++) {
                if (rows[i].parentNode !== parent) break;
                end = i;
            }
            return end;
        };
        for (var r = 0; r < rows.length && !overflow; r++) {
            grid[r] = grid[r] || [];
            var col = 0;
            var cells = rows[r].cells || [];
            for (var i = 0; i < cells.length; i++) {
                while (grid[r][col]) col++;
                if (col >= MAX_COLS) { overflow = true; break; }
                var colspan = read_span(cells[i], 'colspan', 50, false);
                var rowspan = read_span(cells[i], 'rowspan', MAX_ROWS, true);
                if (colspan < 0 || rowspan < 0) { overflow = true; break; }
                if (rowspan === 0) {
                    // HTML rowspan="0" means the cell extends to the end of its
                    // row group (tbody/thead/tfoot), not just one row.
                    rowspan = row_group_end(r) - r + 1;
                }
                if (col + colspan > MAX_COLS || slots + rowspan * colspan > MAX_SLOTS) {
                    overflow = true;
                    break;
                }
                for (var dr = 0; dr < rowspan && r + dr < rows.length; dr++) {
                    grid[r + dr] = grid[r + dr] || [];
                    for (var dc = 0; dc < colspan; dc++) {
                        grid[r + dr][col + dc] = {
                            cell: cells[i],
                            row: r,
                            col: col,
                            row_span: rowspan,
                            col_span: colspan,
                            origin: dr === 0 && dc === 0
                        };
                        slots++;
                    }
                }
                if (colspan > 0) {
                    origins.push({ cell: cells[i], row: r, col: col, row_span: rowspan, col_span: colspan });
                }
                col += colspan;
            }
            if (!overflow) max_cols = Math.max(max_cols, grid[r].length);
        }
        return { rows: rows, grid: grid, origins: origins, max_cols: max_cols, overflow: overflow };
    },

    table_header_ids: function (table) {
        // Null-prototype map: ids such as "__proto__" or "constructor" are
        // ordinary header references, never prototype mutations.
        var ids = Object.create(null);
        var cells = table.querySelectorAll('th[id], td[id]');
        var limit = 512;
        for (var i = 0; i < cells.length && i < limit; i++) {
            var cell = cells[i];
            if (cell.closest('table') !== table) continue;
            var id = cell.id;
            if (!id) continue;
            // Duplicate IDs make headers= ambiguous; never borrow a nested or
            // unrelated table's header just because document.getElementById
            // happens to return it first.
            if (Object.prototype.hasOwnProperty.call(ids, id)) {
                ids[id] = null;
            } else {
                ids[id] = cell;
            }
        }
        return ids;
    },

    wrap_table_scroll: function ($table) {
        if ($table.parent().hasClass('NB-grid-table-scroll-wrap')) {
            $table.parent().toggleClass('NB-grid-table-tall', $table[0] && $table[0].offsetHeight > 360);
            return;
        }
        $table.wrap('<div class="NB-grid-table-scroll-wrap" tabindex="0" role="region" aria-label="' +
            _.escape(gettext('Scrollable table')) + '"></div>');
        if ($table[0] && $table[0].offsetHeight > 360) {
            $table.parent().addClass('NB-grid-table-tall');
        }
        $table.parent().on('keydown.NB-grid-table-scroll', function (e) {
            var wrap = this;
            var step = Math.max(40, Math.round(wrap.clientWidth * 0.8));
            var target = null;
            if (e.key === 'ArrowRight') target = wrap.scrollLeft + step;
            else if (e.key === 'ArrowLeft') target = wrap.scrollLeft - step;
            else if (e.key === 'Home') target = 0;
            else if (e.key === 'End') target = wrap.scrollWidth;
            if (e.key === 'ArrowDown' || e.key === 'ArrowUp' || e.key === 'PageDown' || e.key === 'PageUp') {
                // Vertical reading keys stay inside the focused table region and
                // must not reach the reader's global next/previous-story keys.
                e.stopPropagation();
                return;
            }
            if (target === null) return;
            e.preventDefault();
            e.stopPropagation();
            wrap.scrollLeft = Math.max(0, Math.min(target, wrap.scrollWidth - wrap.clientWidth));
        });
    },

    restore_table_scroll: function ($table, scroll_left, scroll_top) {
        var $wrapper = $table.parent('.NB-grid-table-scroll-wrap');
        if (!$wrapper.length) return;
        // Re-normalizing after an image load or resize must not jump a reader
        // back to the first column/row of a table they were scrolling.
        if (scroll_left) $wrapper[0].scrollLeft = scroll_left;
        if (scroll_top) $wrapper[0].scrollTop = scroll_top;
    },

    table_header_labels: function (table, model) {
        var rows = model.rows;
        var header_rows = [];
        var header_map = Object.create(null);
        var caption_map = Object.create(null);
        var read_text = function (cell) {
            return $(cell).text().replace(/\s+/g, ' ').trim();
        };
        // A caption-like leading row: either one cell spanning the whole table
        // or a first cell with text and every other cell empty. Production
        // tables such as the HelloGithub star table put "Star history" in such
        // a row ahead of the real <th> header row.
        var is_caption_row = function (row) {
            var cells = row.cells || [];
            if (!cells.length) return false;
            if (cells.length === 1) {
                var raw = cells[0].getAttribute('colspan');
                var span = raw && /^\s*\d+\s*$/.test(raw) ? parseInt(raw, 10) : 1;
                return span >= model.max_cols;
            }
            if (!read_text(cells[0])) return false;
            for (var c = 1; c < cells.length; c++) {
                if (read_text(cells[c])) return false;
            }
            return true;
        };
        var is_column_header_cell = function (cell) {
            var scope = (cell.getAttribute('scope') || '').toLowerCase();
            if (scope === 'col' || scope === 'colgroup') return true;
            if (cell.tagName !== 'TH') return false;
            // th scope="row" names its row, so an all-row-header data row is
            // never mistaken for a column header row.
            return scope !== 'row' && scope !== 'rowgroup';
        };
        if (table.tHead && table.tHead.rows) {
            for (var i = 0; i < table.tHead.rows.length; i++) {
                header_rows.push(table.tHead.rows[i]);
            }
        } else {
            // Skip leading caption rows, then accept exactly one consecutive
            // block of column-header rows that is followed by data rows. A data
            // row with one stray <th> never becomes a header.
            var index = 0;
            while (index < rows.length && is_caption_row(rows[index])) {
                caption_map[index] = true;
                index += 1;
            }
            var candidates = [];
            while (index < rows.length) {
                var cells = rows[index].cells || [];
                if (!cells.length) break;
                var all_header = true;
                for (var c = 0; c < cells.length; c++) {
                    if (!is_column_header_cell(cells[c])) {
                        all_header = false;
                        break;
                    }
                }
                if (!all_header) break;
                candidates.push(index);
                index += 1;
            }
            var has_data_after = false;
            for (var after = index; after < rows.length; after++) {
                if (caption_map[after]) continue;
                has_data_after = true;
                break;
            }
            if (candidates.length && has_data_after) {
                var labeled_columns = 0;
                var seen_columns = Object.create(null);
                for (var ci = 0; ci < candidates.length; ci++) {
                    var header_grid = model.grid[candidates[ci]] || [];
                    for (var cc = 0; cc < header_grid.length; cc++) {
                        var entry = header_grid[cc];
                        if (entry && read_text(entry.cell) && !seen_columns[cc]) {
                            seen_columns[cc] = true;
                            labeled_columns += 1;
                        }
                    }
                }
                if (labeled_columns >= 2) {
                    for (var hi = 0; hi < candidates.length; hi++) {
                        header_rows.push(rows[candidates[hi]]);
                    }
                }
            }
        }
        for (var hr = 0; hr < header_rows.length; hr++) {
            var index2 = rows.indexOf(header_rows[hr]);
            if (index2 !== -1) header_map[index2] = true;
        }
        var column_labels = [];
        for (var col = 0; col < model.max_cols; col++) {
            var labels = [];
            var seen = Object.create(null);
            for (var row = 0; row < rows.length; row++) {
                if (!header_map[row]) continue;
                var entry = model.grid[row] && model.grid[row][col];
                if (!entry) continue;
                var label = read_text(entry.cell);
                if (label && !seen[label]) {
                    seen[label] = true;
                    labels.push(label);
                }
            }
            column_labels[col] = labels.join(' / ');
        }
        // A scope="col" cell in a mixed first row still names its column, but
        // rows without an explicit header block do not invent a fake header.
        if (!header_rows.length) {
            for (var oi = 0; oi < model.origins.length; oi++) {
                var origin = model.origins[oi];
                var scope = (origin.cell.getAttribute('scope') || '').toLowerCase();
                if (origin.cell.tagName === 'TH' && (scope === 'col' || scope === 'colgroup')) {
                    var value = read_text(origin.cell);
                    if (value) column_labels[origin.col] = value;
                }
            }
        }
        return {
            header_map: header_map,
            caption_map: caption_map,
            column_labels: column_labels,
            header_row_count: header_rows.length,
            has_headers: _.some(column_labels, function (label) { return !!label; })
        };
    },

    unique_table_header_id: function () {
        this._table_header_seq = (this._table_header_seq || 0) + 1;
        var id = 'NB-grid-th-' + this._table_header_seq;
        while (document.getElementById(id)) {
            this._table_header_seq += 1;
            id = 'NB-grid-th-' + this._table_header_seq;
        }
        return id;
    },

    stack_table: function ($table, model, header_info) {
        var self = this;
        var local_headers = this.table_header_ids($table[0]);
        var caption_map = header_info.caption_map || Object.create(null);
        $table.addClass('NB-grid-table-stacked');
        // display:block drops the native table roles, so the same structure is
        // restored with explicit ARIA roles. The header row stays in the
        // accessibility tree (visually hidden by CSS) and each value keeps a
        // generated "Column: value" name.
        if (!$table.attr('role')) {
            $table.attr('role', 'table').attr('data-nb-grid-aria', '1');
        }
        var read_text = function (cell) {
            return $(cell).text().replace(/\s+/g, ' ').trim();
        };
        // Every row is its own card; the first value in the row is its identity.
        var first_origin = Object.create(null);
        for (var fi = 0; fi < model.origins.length; fi++) {
            var fo = model.origins[fi];
            if (!first_origin[fo.row] || fo.col < first_origin[fo.row].col) {
                first_origin[fo.row] = fo;
            }
        }
        for (var r = 0; r < model.rows.length; r++) {
            var row = model.rows[r];
            if (header_info.header_map[r]) $(row).addClass('NB-grid-row-header-row');
            if (caption_map[r]) $(row).addClass('NB-grid-row-caption');
            if (!row.getAttribute('role')) {
                $(row).attr('role', 'row').attr('data-nb-grid-aria', '1');
            }
        }
        // Header cells get a stable id so each value can point at the header
        // that names its column. Existing ids and scopes are left untouched.
        var header_ids_by_col = [];
        for (var hc = 0; hc < model.max_cols; hc++) header_ids_by_col[hc] = [];
        for (var hi = 0; hi < model.origins.length; hi++) {
            var header_origin = model.origins[hi];
            if (!header_info.header_map[header_origin.row]) continue;
            var header_cell = header_origin.cell;
            if (!header_cell.id) {
                header_cell.id = self.unique_table_header_id();
                $(header_cell).attr('data-nb-grid-id', '1');
            }
            for (var hcol = header_origin.col; hcol < header_origin.col + header_origin.col_span && hcol < model.max_cols; hcol++) {
                if (header_ids_by_col[hcol].indexOf(header_cell.id) === -1) {
                    header_ids_by_col[hcol].push(header_cell.id);
                }
            }
            if (header_cell.tagName === 'TH' && !header_cell.getAttribute('scope')) {
                $(header_cell).attr('scope', 'col').attr('data-nb-grid-scope', '1');
            }
            if (!header_cell.getAttribute('role')) {
                $(header_cell).attr('role', 'columnheader').attr('data-nb-grid-aria', '1');
            }
        }
        for (var oi = 0; oi < model.origins.length; oi++) {
            var origin = model.origins[oi];
            var cell = origin.cell;
            if (header_info.header_map[origin.row]) continue;
            if (caption_map[origin.row]) {
                if (first_origin[origin.row] === origin) {
                    if (!cell.getAttribute('role')) {
                        $(cell).attr('role', 'rowheader').attr('data-nb-grid-aria', '1');
                    }
                    if (!cell.getAttribute('aria-colspan')) {
                        $(cell).attr('aria-colspan', String(model.max_cols)).attr('data-nb-grid-colspan', '1');
                    }
                } else if (!read_text(cell)) {
                    $(cell).addClass('NB-grid-cell-empty');
                }
                continue;
            }
            var scope = (cell.getAttribute('scope') || '').toLowerCase();
            if (cell.tagName === 'TH' && scope === 'row') {
                $(cell).addClass('NB-grid-row-header');
            }
            if (first_origin[origin.row] === origin) {
                $(cell).addClass('NB-grid-row-first-cell');
            }
            if (!cell.getAttribute('role')) {
                var role = 'cell';
                if (cell.tagName === 'TH') {
                    role = (scope === 'col' || scope === 'colgroup') ? 'columnheader' : 'rowheader';
                }
                $(cell).attr('role', role).attr('data-nb-grid-aria', '1');
            }
            if (!cell.hasAttribute('headers')) {
                var refs = [];
                for (var c = origin.col; c < origin.col + origin.col_span && c < model.max_cols; c++) {
                    var column_ids = header_ids_by_col[c];
                    for (var id_i = 0; id_i < column_ids.length; id_i++) {
                        if (refs.indexOf(column_ids[id_i]) === -1) refs.push(column_ids[id_i]);
                    }
                }
                if (refs.length) {
                    $(cell).attr('headers', refs.join(' ')).attr('data-nb-grid-headers', '1');
                }
            }
            var label = '';
            var explicit = (cell.getAttribute('headers') || '').split(/\s+/);
            var explicit_labels = [];
            for (var hi = 0; hi < explicit.length; hi++) {
                if (!explicit[hi]) continue;
                var referenced = local_headers[explicit[hi]];
                if (referenced) {
                    var value = $(referenced).text().replace(/\s+/g, ' ').trim();
                    if (value && explicit_labels.indexOf(value) === -1) explicit_labels.push(value);
                }
            }
            if (explicit_labels.length) {
                label = explicit_labels.join(' / ');
            } else if (header_info.has_headers) {
                var labels = [];
                for (var c = origin.col; c < origin.col + origin.col_span && c < model.max_cols; c++) {
                    var column_label = header_info.column_labels[c];
                    if (column_label && labels.indexOf(column_label) === -1) labels.push(column_label);
                }
                label = labels.join(' / ');
            }
            if (label) $(cell).attr('data-label', label);
        }
    },

    normalize_tables: function () {
        if (!this.detail_view) return;
        var self = this;
        var $content = this.detail_view.$('.NB-feed-story-content');
        var content_width = $content.width() || ($content[0] && $content[0].clientWidth) || 0;
        $content.find('table').each(function () {
            var table = this;
            var $table = $(table);
            // story_media.enhance() wraps tables in .NB-table-scroll after our
            // normalization. The grid reader owns the single local scroll
            // region, so fold that generic wrapper away before measuring.
            if ($table.parent().hasClass('NB-table-scroll')) {
                $table.unwrap('.NB-table-scroll');
            }
            if ($table.parent().hasClass('NB-grid-table-scroll-wrap') &&
                    $table.parent().parent().hasClass('NB-table-scroll')) {
                $table.parent().unwrap('.NB-table-scroll');
            }
            var prior_wrapper = $table.parent('.NB-grid-table-scroll-wrap');
            var prior_scroll_left = prior_wrapper.length ? prior_wrapper[0].scrollLeft : 0;
            var prior_scroll_top = prior_wrapper.length ? prior_wrapper[0].scrollTop : 0;
            // Nested tables belong to their containing cell. Only the top-level
            // table is restructured, so a data cell's own table is not mangled.
            if ($table.parents('table').length) return;
            $table.removeClass('NB-grid-table-stacked NB-grid-table-fallback NB-grid-table-local-scroll');
            $table.find('[data-label]').removeAttr('data-label');
            $table.find('.NB-grid-row-header').removeClass('NB-grid-row-header');
            $table.find('.NB-grid-row-caption').removeClass('NB-grid-row-caption');
            $table.find('.NB-grid-row-header-row').removeClass('NB-grid-row-header-row');
            $table.find('.NB-grid-row-first-cell').removeClass('NB-grid-row-first-cell');
            $table.find('.NB-grid-cell-empty').removeClass('NB-grid-cell-empty');
            // Only undo roles/scopes/headers this reader added; author-supplied
            // semantics stay intact.
            if ($table.attr('data-nb-grid-aria')) {
                $table.removeAttr('role').removeAttr('data-nb-grid-aria');
            }
            $table.find('[data-nb-grid-aria], [data-nb-grid-scope], [data-nb-grid-headers], [data-nb-grid-colspan], [data-nb-grid-id]').each(function () {
                if ($(this).closest('table')[0] !== table) return;
                if (this.hasAttribute('data-nb-grid-aria')) this.removeAttribute('role');
                if (this.hasAttribute('data-nb-grid-scope')) this.removeAttribute('scope');
                if (this.hasAttribute('data-nb-grid-headers')) this.removeAttribute('headers');
                if (this.hasAttribute('data-nb-grid-colspan')) this.removeAttribute('aria-colspan');
                if (this.hasAttribute('data-nb-grid-id')) this.removeAttribute('id');
                this.removeAttribute('data-nb-grid-aria');
                this.removeAttribute('data-nb-grid-scope');
                this.removeAttribute('data-nb-grid-headers');
                this.removeAttribute('data-nb-grid-colspan');
                this.removeAttribute('data-nb-grid-id');
            });
            // Keep an existing scroll wrapper in place: replacing it on every
            // resize/image-load normalization drops keyboard focus and scroll
            // position even when the table layout did not change.
            if (table.style) table.style.removeProperty('--nb-table-cols');
            var model = self.table_grid_model(table);
            if (!model.rows.length) return;
            if (model.overflow) {
                // Bounded fallback: an extreme table keeps its content and gets
                // one local scroll region, never a body/page horizontal scroll.
                $table.addClass('NB-grid-table-fallback');
                self.wrap_table_scroll($table);
                self.restore_table_scroll($table, prior_scroll_left, prior_scroll_top);
                return;
            }
            var parent_width = $table.parent().width() || content_width;
            // Two stacking rules share one semantic contract:
            //  - phone widths: any header table with at least two columns stacks
            //    so every value keeps its real column label (R39/R41 contract);
            //  - any width: a merged-cell header table wider than four columns
            //    stacks with real labels instead of hiding columns (R39 contract);
            //  - headerless tables never stack (no invented labels).
            var narrow = window.innerWidth <= 620;
            var header_info = self.table_header_labels(table, model);
            var has_spans = _.some(model.origins, function (origin) {
                return origin.col_span > 1 || origin.row_span > 1;
            });
            // On phone widths every header table with at least two columns
            // stacks, spans included (R39/R41 contract): a horizontal scroll
            // region inside a phone reading column hides columns.
            var narrow_simple_stack = narrow && header_info.has_headers &&
                model.max_cols >= 2;
            // A merged-cell header table with more than four columns is a
            // grid nobody can read inside the reading measure: stack it with
            // the real column labels (R39 contract). A plain wide table keeps
            // its columns and scrolls locally (R54 contract).
            var merged_wide_stack = header_info.has_headers && has_spans &&
                model.max_cols > 4;
            var can_stack = narrow_simple_stack || merged_wide_stack;
            if (can_stack) {
                self.stack_table($table, model, header_info);
                if (table.scrollWidth > parent_width + 1) self.wrap_table_scroll($table);
                self.restore_table_scroll($table, prior_scroll_left, prior_scroll_top);
                return;
            }
            var headerless = !header_info.has_headers;
            var complex = has_spans || header_info.header_row_count > 1 || model.max_cols > 4;
            var needs_scroll = headerless || complex || narrow ||
                model.max_cols * 96 > parent_width ||
                table.scrollWidth > parent_width + 1 ||
                table.offsetHeight > 360;
            if (needs_scroll) {
                $table.addClass('NB-grid-table-local-scroll');
                if (table.style) table.style.setProperty('--nb-table-cols', String(Math.max(2, model.max_cols)));
                self.wrap_table_scroll($table);
            }
            self.restore_table_scroll($table, prior_scroll_left, prior_scroll_top);
        });
    },

    apply_content: function (html) {
        if (!this.detail_view) return;
        this.content_generation += 1;
        this.detail_view.$('.NB-feed-story-content').html(html);
        if (this.detail_view.apply_story_image_context) this.detail_view.apply_story_image_context();
        if (NEWSBLUR.FulltextJobs && NEWSBLUR.FulltextJobs.normalize_article) {
            NEWSBLUR.FulltextJobs.normalize_article(this.detail_view.$('.NB-feed-story-content'));
        }
        this.sanitize_content_layout();
        this.normalize_tables();
        this.detail_view.attach_handlers();
        this.sync_state_attributes();
    },

    // Fetch full text for the current story. force=true is the explicit Refresh
    // action; the server may answer with saved text plus refresh_failed, which is
    // shown as saved text rather than discarded.
    fetch_fulltext: function (force) {
        var self = this;
        var story = this.story;
        var story_hash = story && story.get('story_hash');
        if (!story) return;
        var had_cached = !!story.get('original_text');
        var request_id = ++this.content_request_id;
        this.content_mode = 'fulltext';
        this.content_source = force ? 'fulltext-refreshing' : 'fulltext-fetching';
        this.content_sha256 = '';
        this.content_loading = true;
        this.update_content_mode_ui();
        this.set_content_status(force ? gettext('Refreshing full text…') : gettext('Fetching full text…'));
        NEWSBLUR.assets.fetch_original_text(story.get('story_hash'), function (data, outcome) {
            if (!self.is_current_content_request(request_id, story_hash, 'fulltext')) return;
            self.content_loading = false;
            if (!outcome || !outcome.current_story || outcome.current_story !== self.story) {
                self.content_mode = 'rss';
                self.content_source = 'rss';
                self.content_sha256 = '';
                self.content_refresh_failed = true;
                self.set_content_status(gettext('This story is no longer available.'));
                self.update_content_mode_ui();
                return;
            }
            var current_story = outcome.current_story;
            var meta = current_story.get('original_text_meta') || {};
            if (!outcome.accepted) {
                self.content_mode = 'rss';
                self.content_source = 'rss';
                self.content_sha256 = '';
                self.content_refresh_failed = true;
                self.set_content_status(gettext('The full text request was superseded. Use Retry full text.'));
                self.update_content_mode_ui();
                return;
            }
            if (!data || data.failed || !current_story.get('original_text')) {
                self.content_refresh_failed = true;
                if (current_story.get('original_text')) {
                    self.show_fulltext('fulltext-saved');
                    self.content_refresh_failed = true;
                    self.update_content_mode_ui();
                    return;
                }
                self.content_mode = 'rss';
                self.set_content_status(meta.reason ?
                    gettext('Full text unavailable: %(reason)s. Showing the RSS content.').replace('%(reason)s', self.fulltext_reason_label(meta.reason)) :
                    gettext('Full text unavailable. Showing the RSS content.'));
                self.update_content_mode_ui();
                return;
            }
            self.content_refresh_failed = false;
            self.show_fulltext('fulltext-fetched');
        }, function (xhr, status, error, outcome) {
            if (!self.is_current_content_request(request_id, story_hash, 'fulltext')) return;
            self.content_loading = false;
            if (outcome && outcome.model_missing) {
                self.content_mode = 'rss';
                self.content_source = 'rss';
                self.content_sha256 = '';
                self.content_refresh_failed = true;
                self.set_content_status(gettext('This story is no longer available.'));
                self.update_content_mode_ui();
                return;
            }
            var current_story = (outcome && outcome.current_story) || self.story;
            if (current_story.get('original_text') || had_cached) {
                self.content_refresh_failed = true;
                self.show_fulltext('fulltext-saved');
                self.content_refresh_failed = true;
                self.set_content_status(gettext('Showing saved full text. Refresh failed.'));
                self.update_content_mode_ui();
                return;
            }
            self.content_refresh_failed = true;
            self.content_mode = 'rss';
            self.content_source = 'rss';
            self.content_sha256 = '';
            self.set_content_status(gettext('Full text unavailable. Showing the RSS content.'));
            self.update_content_mode_ui();
        }, { force: !!force });
    },

    refresh_fulltext: function (e) {
        if (e) e.preventDefault();
        if (!this.story || !this.detail_view) return;
        this.fetch_fulltext(true);
    },

    show_rss_after_cache_loss: function () {
        if (!this.story || !this.detail_view) return;
        this.content_mode = 'rss';
        this.content_source = 'rss';
        this.content_sha256 = '';
        this.content_request_id += 1;
        this.content_loading = false;
        this.content_refresh_failed = false;
        this.apply_content(this.rss_content_html(this.story));
        this.set_content_status(this.rss_content_status_label());
        this.update_content_mode_ui();
    },

    switch_content_mode: function (e) {
        e.preventDefault();
        var mode = $(e.currentTarget).data('content-mode');
        if (!this.story || !this.detail_view || (mode !== 'rss' && mode !== 'fulltext')) return;
        if (mode === this.content_mode) return;
        if (NEWSBLUR.ReaderContinue && typeof NEWSBLUR.ReaderContinue.flush === 'function') {
            NEWSBLUR.ReaderContinue.flush();
        }
        if (mode === 'rss') {
            this.content_mode = 'rss';
            this.content_source = 'rss';
            this.content_sha256 = '';
            this.content_request_id += 1;
            this.content_loading = false;
            this.apply_content(this.rss_content_html(this.story));
            this.set_content_status('');
            this.update_content_mode_ui();
            return;
        }
        this.content_mode = 'fulltext';
        this.update_content_mode_ui();
        if (this.story.get('original_text')) {
            this.show_fulltext('fulltext-saved');
            return;
        }
        var cached = this.story.get('cached_fulltext') || {};
        if (cached.available) {
            // A saved copy is already local. Reading it is one explicit click and
            // must not contact the publisher; only Refresh starts a fetch.
            this.show_cached_fulltext();
            return;
        }
        this.fetch_fulltext(false);
    },

    read_saved_fulltext: function (e) {
        if (e) e.preventDefault();
        if (NEWSBLUR.ReaderContinue && typeof NEWSBLUR.ReaderContinue.flush === 'function') {
            NEWSBLUR.ReaderContinue.flush();
        }
        this.show_cached_fulltext();
    },

    rss_content_status_label: function () {
        var cached = (this.story && (this.story.get('cached_fulltext') || {})) || {};
        if (cached.available) return '';
        var reason = cached.reason;
        if (['quality_not_better', 'rss_better', 'existing_better'].indexOf(reason) !== -1) {
            return gettext('RSS content · no better full text found');
        }
        if (reason || cached.status === 'failed') {
            return interpolate(gettext('RSS content · full text unavailable: %(reason)s'), {
                reason: this.fulltext_reason_label(reason || 'http_error')
            }, true);
        }
        return '';
    },

    saved_fulltext_label: function () {
        var cached = this.story.get('cached_fulltext') || {};
        var parts = [gettext('Saved full text')];
        var quality = cached.quality || {};
        if (quality.paragraphs) {
            parts.push(interpolate(gettext('%(count)s paragraphs'), { count: quality.paragraphs }, true));
        } else if (quality.chars) {
            parts.push(interpolate(gettext('%(count)s characters'), { count: quality.chars }, true));
        }
        if (cached.fetched_at) {
            var when = new Date(cached.fetched_at);
            if (!isNaN(when.getTime())) {
                parts.push(when.toLocaleDateString(document.documentElement.lang || undefined, {
                    year: 'numeric', month: 'short', day: 'numeric'
                }));
            }
        }
        if (cached.refresh_failed) {
            parts.push(interpolate(gettext('Last refresh failed: %(reason)s'), {
                reason: this.fulltext_reason_label(cached.refresh_failed)
            }, true));
        }
        return parts.join(' · ');
    },

    fetched_fulltext_label: function () {
        var cached = (this.story && (this.story.get('cached_fulltext') || {})) || {};
        var parts = [gettext('Saved full text')];
        var quality = cached.quality || {};
        if (quality.paragraphs) {
            parts.push(interpolate(gettext('%(count)s paragraphs'), { count: quality.paragraphs }, true));
        } else if (quality.chars) {
            parts.push(interpolate(gettext('%(count)s characters'), { count: quality.chars }, true));
        }
        return parts.join(' · ');
    },

    show_cached_fulltext: function () {
        var self = this;
        var story = this.story;
        var story_hash = story && story.get('story_hash');
        if (!story) return;
        if (story.get('original_text')) {
            this.content_mode = 'fulltext';
            this.show_fulltext('fulltext-saved');
            return;
        }
        var request_id = ++this.content_request_id;
        this.content_mode = 'fulltext';
        this.content_source = 'fulltext-cached-loading';
        this.content_sha256 = '';
        this.content_loading = true;
        this.update_content_mode_ui();
        this.set_content_status(gettext('Loading saved full text…'));
        NEWSBLUR.assets.fetch_original_text(story.get('story_hash'), function (data, outcome) {
            if (!self.is_current_content_request(request_id, story_hash, 'fulltext')) return;
            self.content_loading = false;
            if (!outcome || !outcome.current_story || outcome.current_story !== self.story) {
                self.content_mode = 'rss';
                self.content_source = 'rss';
                self.content_sha256 = '';
                self.content_refresh_failed = true;
                self.set_content_status(gettext('This story is no longer available.'));
                self.update_content_mode_ui();
                return;
            }
            var current_story = outcome.current_story;
            if (outcome.accepted && data && data.original_text && current_story.get('original_text')) {
                self._continue_restore_cached = false;
                self.show_fulltext('fulltext-cached');
                return;
            }
            self.content_mode = 'rss';
            self.content_source = 'rss';
            self.content_sha256 = '';
            self.content_refresh_failed = false;
            self.apply_content(self.rss_content_html(current_story));
            if (self._continue_restore_cached) {
                self._continue_restore_fallback = true;
                self.set_content_status(gettext('Saved full text is not available on this device. Showing the RSS content.'));
            } else {
                self.set_content_status(gettext('No saved full text yet. Use Refresh to fetch the article.'));
            }
            self.update_content_mode_ui();
        }, function (xhr, status, error, outcome) {
            if (!self.is_current_content_request(request_id, story_hash, 'fulltext')) return;
            self.content_loading = false;
            if (outcome && outcome.model_missing) {
                self.content_mode = 'rss';
                self.content_source = 'rss';
                self.content_sha256 = '';
                self.set_content_status(gettext('This story is no longer available.'));
                self.update_content_mode_ui();
                return;
            }
            var current_story = (outcome && outcome.current_story) || self.story;
            self.content_mode = 'rss';
            self.content_source = 'rss';
            self.content_sha256 = '';
            self.apply_content(self.rss_content_html(current_story));
            if (self._continue_restore_cached) {
                self._continue_restore_fallback = true;
                self.set_content_status(gettext('Saved full text is not available on this device. Showing the RSS content.'));
            } else {
                self.set_content_status(gettext('Could not read the saved full text. Showing the RSS content.'));
            }
            self.update_content_mode_ui();
        }, { cached_only: true });
    },

    show_fulltext: function (source) {
        this.content_loading = false;
        this.content_source = source || 'fulltext-saved';
        var meta = this.story.get('original_text_meta') || {};
        var cached = this.story.get('cached_fulltext') || {};
        this.content_sha256 = cached.content_sha256 || meta.content_sha256 || '';
        this.apply_content(this.story.original_text());
        if (meta.status === 'refresh_failed') {
            this.content_source = 'fulltext-saved';
            this.content_refresh_failed = true;
            // The saved full text is still the real article; say the refresh failed
            // instead of presenting stale text as freshly fetched.
            this.set_content_status(meta.reason ?
                gettext('Showing saved full text. Refresh failed: %(reason)s.').replace('%(reason)s', this.fulltext_reason_label(meta.reason)) :
                gettext('Showing saved full text. Refresh failed.'));
        } else {
            this.content_refresh_failed = false;
            this.set_content_status(this.content_source === 'fulltext-fetched' ?
                this.fetched_fulltext_label() : this.saved_fulltext_label());
        }
        this.update_content_mode_ui();
    },

    render_chrome: function (story) {
        var feed = NEWSBLUR.assets.get_feed(story.get('story_feed_id'));
        this.$el.html(this.template({
            favicon: feed ? $.favicon_html(feed) : '',
            feed_title: _.escape(feed ? feed.get('feed_title') : ''),
            date: _.escape(story.formatted_short_date()),
            permalink: _.escape(story.get('story_permalink') || ''),
            open_original_label: _.escape(gettext('Open original')),
            save_label: _.escape(gettext('Save story')),
            train_label: _.escape(gettext('Train this story')),
            close_label: _.escape(gettext('Close')),
            prev_label: _.escape(gettext('Previous story')),
            next_label: _.escape(gettext('Next story')),
            back_to_top_label: _.escape(gettext('Back to top')),
            dialog_label: _.escape(gettext('Story reader')) + ': ' + _.escape(story.get('story_title') || '')
        }));
        this.$body = this.$('.NB-grid-reader-body');
        this.$body.on('scroll.NB-grid-reader', this.on_body_scroll);
    },

    render_story: function (story) {
        var $body = this.$('.NB-grid-reader-body');
        var has_rss = !!story.get('story_content');
        var has_full = !!story.get('original_text');
        var has_url = /^https?:\/\//i.test(story.get('story_permalink') || '');
        this.render_generation += 1;
        this.content_generation += 1;
        this.content_source = 'rss';
        this.content_sha256 = '';
        if (!has_rss && !has_full && !has_url) {
            $body.html('<div class="NB-grid-reader-empty">' +
                _.escape(gettext('No article content')) + '</div>');
            return;
        }
        this.detail_view = new NEWSBLUR.Views.StoryDetailView({
            model: story,
            collection: story.collection,
            tagName: 'div',
            overlay_reader: true,
            full_story: true,
            inline_story_title: true,
            // The overlay header already shows the feed and carries save/train,
            // so keep the body clean.
            show_feed_title: false,
            hide_sideoptions: true
        });
        // R57-B: StoryDetailView.attach_handlers re-creates read-aloud/export
        // on every content swap (overlay render, fulltext switch). Re-home
        // them into the toolbar More slot after each attach so the article
        // body starts with its text, not with tool rows.
        this.detail_view.overlay_tools_relocate = _.bind(this.relocate_overlay_tools, this);
        if (!this._image_load_capture) {
            this._image_load_capture = _.bind(function (e) {
                if (e.target && e.target.tagName === 'IMG') this._table_resize_handler();
            }, this);
        }
        // Image load does not bubble; capture it before normalizing the table.
        this.detail_view.el.addEventListener('load', this._image_load_capture, true);
        // Append before render so the view measures the real overlay width.
        // The grid class must be present before StoryDetailView.render so
        // image sizing and content styles see the overlay layout on first paint.
        $body.append(this.detail_view.el);
        this.detail_view.$el.addClass('NB-grid-reader-story');
        this.detail_view.render();
        this.sanitize_content_layout();
        this.normalize_tables();
        this.content_mode = 'rss';
        this.content_loading = false;
        this.content_refresh_failed = false;
        this.content_source = 'rss';
        this.content_sha256 = '';
        this.content_request_id += 1;
        this.sync_state_attributes();
        $body.prepend(this.content_mode_template());
        this.relocate_overlay_tools();
        this.update_content_mode_ui();
        if (NEWSBLUR.reader_workbench) {
            NEWSBLUR.reader_workbench.bind_toolbar(this.$('.NB-grid-reader-content-toolbar'), {
                root: this.detail_view.$el
            });
        }
        if (!has_rss || !this.detail_view.$('.NB-feed-story-content').text().trim()) {
            this.apply_content(this.rss_content_html(story));
        }
        // Cached full text is real content: open it directly instead of showing an
        // empty RSS pane. Only an explicit click starts a network fetch.
        var restore = this._continue_restore;
        var cached = story.get('cached_fulltext') || {};
        var prefers_cached = NEWSBLUR.Preferences &&
            NEWSBLUR.Preferences.story_fulltext_preference === 'cached';
        if (restore) {
            // R57-A: a continue-reading restore uses local text, or the server's
            // saved full text through the cached_only read (never a publisher
            // fetch, never an AI call). Anything else falls back to RSS with a
            // hint instead of restoring a position inside different text.
            if (restore.content_mode === 'fulltext' && has_full) {
                this.content_mode = 'fulltext';
                this.show_fulltext('fulltext-saved');
            } else if (restore.content_mode === 'fulltext' && cached.available) {
                this._continue_restore_cached = true;
                this.show_cached_fulltext();
            } else if (restore.content_mode === 'fulltext') {
                this._continue_restore_fallback = true;
                this.set_content_status(gettext('Saved full text is not available on this device. Showing the RSS content.'));
            }
        } else if (!has_rss && (has_full || cached.available)) {
            this.content_mode = 'fulltext';
            if (has_full) this.show_fulltext('fulltext-saved');
            else this.show_cached_fulltext();
        } else if (has_rss && prefers_cached && (has_full || cached.available)) {
            // Respect the explicit cached-fulltext preference, but never override
            // an explicit RSS preference. In RSS mode the toolbar shows a clear
            // one-click saved-fulltext button instead.
            this.show_cached_fulltext();
        }
        if (this.content_mode === 'rss' && !this._continue_restore_fallback) {
            var rss_status = this.rss_content_status_label();
            if (rss_status) this.set_content_status(rss_status);
        }
        // The overlay opens whatever card was clicked, which is not necessarily the
        // selected story, so translate it here instead of relying on the selection.
        if (NEWSBLUR.app.translation && !restore) {
            NEWSBLUR.app.translation.translate_story(this.detail_view.$el);
        }
        $body.scrollTop(0);
        this.$('.NB-grid-reader-back-top').prop('hidden', true);
        this.$el.removeClass('NB-grid-reader-scrolled');
        this.capture_state('render');
    },

    teardown_detail: function () {
        this.content_request_id += 1;
        $(document).off('keydown.NB-grid-reader');
        document.removeEventListener('keydown', this._native_keydown, true);
        if (this.$body) this.$body.off('scroll.NB-grid-reader');
        if (this.story) this.stopListening(this.story);
        if (this.detail_view) {
            this.detail_view.destroy();
            this.detail_view = null;
        }
    },

    // ===========
    // = Actions =
    // ===========

    toggle_save: function (e) {
        e.preventDefault();
        if (!this.story) return;
        this.story.toggle_starred();
    },

    update_save_state: function () {
        var starred = !!(this.story && this.story.get('starred'));
        this.$('.NB-grid-reader-save').toggleClass('NB-grid-reader-save-on', starred);
    },

    train_story: function (e) {
        e.preventDefault();
        if (!this.story) return;
        var story = this.story;
        this.close();
        NEWSBLUR.reader.open_story_trainer(story.id, story.get('story_feed_id'));
    },

    mark_read: function (story) {
        var delay = NEWSBLUR.assets.preference('read_story_delay');
        if (delay == -1) return;
        // stories.mark_read only fires while the collection's active story is
        // this story, and a grid card is never selected, so point it here first.
        if (NEWSBLUR.assets.stories) NEWSBLUR.assets.stories.active_story = story;
        story.mark_read(delay == -2 ? { skip_delay: true } : undefined);
    },

    visible_story_views: function () {
        var views = (NEWSBLUR.app.story_titles && NEWSBLUR.app.story_titles.stories) || [];
        return _.filter(views, function (view) {
            return view && view.el && view.model && !$(view.el).hasClass('NB-hidden');
        });
    },

    // R57-B: marking a story read can re-render the title list, which makes
    // origin_view a detached instance even though the same story is still on
    // screen. Resolve by hash so one-view previous/next keeps working.
    origin_view_index: function (views) {
        var index = _.indexOf(views, this.origin_view);
        if (index !== -1) return index;
        var hash = (this.story && this.story.get) ? this.story.get('story_hash') : null;
        if (!hash) return -1;
        for (var i = 0; i < views.length; i++) {
            var model = views[i] && views[i].model;
            if (model && model.get && model.get('story_hash') === hash) {
                this.origin_view = views[i];
                return i;
            }
        }
        return -1;
    },

    update_nav_state: function () {
        var views = this.visible_story_views();
        var index = this.origin_view_index(views);
        var prev_disabled = index <= 0;
        var next_disabled = index === -1 || index >= views.length - 1;
        // R57-B: the toolbar workbench is the only visible previous/next pair;
        // the old side buttons are no longer rendered. Keep their classes in
        // sync for any caller that still inspects them.
        this.$('.NB-wb-prev, .NB-grid-reader-prev').prop('disabled', prev_disabled);
        this.$('.NB-wb-next, .NB-grid-reader-next').prop('disabled', next_disabled);
    },

    open_previous: function (e) {
        if (e) e.preventDefault();
        this.step(-1);
    },

    open_next: function (e) {
        if (e) e.preventDefault();
        this.step(1);
    },

    step: function (offset) {
        var views = this.visible_story_views();
        var index = this.origin_view_index(views);
        if (index === -1) return;
        var target = views[index + offset];
        if (!target) return;
        this.open(target.model, target);
    },

    // The reader's global Enter handler opens the story-tab view. When a grid
    // card owns keyboard focus, Enter should reopen this overlay instead so the
    // close -> Tab/Enter -> reopen loop stays in the grid. Capture before that
    // global handler and reuse the card's real click path.
    on_grid_card_keydown: function (e) {
        if (this.is_open()) return;
        if (e.key !== 'Enter' || e.ctrlKey || e.metaKey || e.altKey || e.shiftKey) return;
        var $target = $(e.target);
        if (!$target.closest('.NB-story-title.NB-grid-card').length) return;
        if (!$target.closest('.story_title').length) return;
        if ($target.closest('button, input, select, textarea, [contenteditable="true"]').length) return;
        e.preventDefault();
        e.stopImmediatePropagation();
        $target.closest('.story_title').trigger('click');
    },

    on_keydown: function (e) {
        if (!this.is_open()) return;
        if (e.ctrlKey || e.metaKey || e.altKey) return;
        var $target = $(e.target || []);
        var typing = $target.is('input, textarea, select, [contenteditable="true"]') ||
            $target.closest('[contenteditable="true"]').length > 0;
        var has_selection = false;
        try {
            var selection = window.getSelection ? window.getSelection() : null;
            has_selection = !!(selection && !selection.isCollapsed && String(selection).length > 0);
        } catch (err) {
            has_selection = false;
        }
        if (e.key === 'Escape' || e.key === 'Esc') {
            // R57-B: an open More disclosure consumes Escape and returns focus
            // to its toggle before the reader leaves focus mode or the overlay.
            if (NEWSBLUR.reader_workbench && NEWSBLUR.reader_workbench.close_more_menus &&
                    NEWSBLUR.reader_workbench.close_more_menus(this.$el, true)) {
                e.preventDefault();
                e.stopPropagation();
                return;
            }
            // Typing and selected text keep Escape for their own meaning.
            if (typing || has_selection) return;
            e.preventDefault();
            e.stopPropagation();
            // Escape leaves focus reading first, then a second Escape closes
            // the overlay. Never let the reader's global handler also act.
            if (this.is_focus_mode() && NEWSBLUR.reader && NEWSBLUR.reader.set_focus_mode) {
                NEWSBLUR.reader.set_focus_mode(false);
                this.update_content_mode_ui();
                return;
            }
            this.close();
            return;
        }
        if (typing || has_selection) return;
        // R57-B: the reader's global 'f' hotkey stands down while the overlay
        // is open (jquery.hotkeys.js), so the overlay owns the shortcut.
        if (e.key === 'f' || e.key === 'F') {
            if (!NEWSBLUR.reader || !NEWSBLUR.reader.toggle_focus_mode) return;
            e.preventDefault();
            e.stopPropagation();
            NEWSBLUR.reader.toggle_focus_mode();
            this.update_content_mode_ui();
            return;
        }
        // A focused table scroll region owns its arrow keys. Without this the
        // global next/previous shortcut would replace the story instead of
        // reaching the last column or row of a wide table.
        if ($target.closest('.NB-grid-table-scroll-wrap').length &&
                _.contains(['ArrowLeft', 'ArrowRight', 'Home', 'End'], e.key)) {
            return;
        }
        if (e.key === 'ArrowLeft' || e.key === 'k') {
            e.preventDefault();
            e.stopPropagation();
            this.step(-1);
        } else if (e.key === 'ArrowRight' || e.key === 'j') {
            e.preventDefault();
            e.stopPropagation();
            this.step(1);
        }
    }

});
