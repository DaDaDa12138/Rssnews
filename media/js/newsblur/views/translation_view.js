// translation_view.js: article-level AI translation with structured blocks.
//
// R14 replaced the flat paragraph request with a job.  R54 makes the context
// explicit: every action captures the selected story, its real detail
// container, the story hash and a content revision before it talks to the
// server.  All callbacks validate that captured context (epoch, request id,
// job id, story hash) before touching the DOM, so a delayed response for A can
// never paint into B, clear B's loading state or stop B's poll.  Per-story
// state replaces the old global job/translated_hash/original_html fields.

NEWSBLUR.Views.Translation = Backbone.View.extend({

    el: 'body',

    events: {
        'click .NB-story-translate': 'toggle',
        'click .NB-ai-translation-mode': 'set_mode',
        'click .NB-ai-translation-retry': 'retry',
        'click .NB-ai-translation-cancel': 'cancel'
    },

    initialize: function () {
        _.bindAll(this, 'render_button_state', 'poll');
        this.states = {};
        this.active_hash = null;
        this.request_seq = 0;
        this.listenTo(NEWSBLUR.reader, 'change:active_feed', this.render_button_state);
        this.listenTo(NEWSBLUR.assets.stories, 'change:selected', this.render_button_state);
        this.render_button_state();
        _.defer(this.render_button_state);
    },

    // =================
    // = Context capture =
    // =================

    _grid_reader: function () {
        return NEWSBLUR.app && NEWSBLUR.app.grid_reader;
    },

    _owner_root: function ($el) {
        if (!$el || !$el.length) return $();
        return $el.closest('.NB-feed-story, .NB-grid-reader-story').first();
    },

    _is_grid_root: function ($root) {
        return !!($root && $root.hasClass && $root.hasClass('NB-grid-reader-story'));
    },

    _hash_for_root: function ($root) {
        if (!$root || !$root.length) return '';
        return $root.attr('data-nb-story-hash') || $root.attr('data-story-hash') || '';
    },

    _story_for_root: function ($root) {
        var hash = this._hash_for_root($root);
        if (!hash) return null;
        var stories = NEWSBLUR.assets && NEWSBLUR.assets.stories;
        if (!stories || !stories.get_by_story_hash) return null;
        var story = stories.get_by_story_hash(hash);
        if (!story || story.get('story_hash') !== hash) return null;
        return story;
    },

    _view_for_root: function (story, $root) {
        var grid = this._grid_reader();
        if (this._is_grid_root($root)) {
            if (grid && grid.detail_view && grid.detail_view.el === $root[0]) return grid.detail_view;
            return null;
        }
        var candidates = [story.story_view, story.latest_story_detail_view, story.inline_story_detail_view];
        for (var i = 0; i < candidates.length; i++) {
            if (candidates[i] && candidates[i].el === $root[0]) return candidates[i];
        }
        return null;
    },

    _content_for_root: function ($root) {
        if (!$root || !$root.length) return $();
        var $contents = $root.find('.NB-feed-story-content');
        if ($contents.length !== 1) return $();
        return $contents.first();
    },

    _hash_string: function (text) {
        var hash = 5381;
        var value = String(text || '');
        for (var i = 0; i < value.length; i++) {
            hash = ((hash << 5) + hash + value.charCodeAt(i)) | 0;
        }
        return (hash >>> 0).toString(16);
    },

    _revision_for: function (story, view, $root) {
        var content = '';
        try {
            content = story.story_content ? (story.story_content() || '') : (story.get('story_content') || '');
        } catch (e) {
            content = '';
        }
        var generation = view && view._content_generation !== undefined ? view._content_generation : 0;
        var mode = '';
        if (this._is_grid_root($root) && this._grid_reader()) {
            var grid = this._grid_reader();
            mode = (grid.content_mode || '') + ':' + (grid.content_request_id || 0);
        } else if (view && view._content_mode) {
            mode = view._content_mode;
        }
        return generation + ':' + mode + ':' + content.length + ':' + this._hash_string(content);
    },

    _target_language: function () {
        return document.documentElement.getAttribute('lang') || '';
    },

    _new_state: function (hash) {
        return {
            story_hash: hash,
            revision: null,
            epoch: 0,
            request_id: 0,
            job: null,
            mode: 'translated',
            showing_original: false,
            original_html: null,
            container: null,
            translated_hash: null,
            loading: false,
            message: '',
            poll_timer: null,
            poll_job_id: null
        };
    },

    _stop_poll: function (state) {
        if (!state) return;
        if (state.poll_timer) clearTimeout(state.poll_timer);
        state.poll_timer = null;
        state.poll_job_id = null;
    },

    _invalidate_state: function (state) {
        if (!state) return;
        state.epoch += 1;
        state.job = null;
        state.original_html = null;
        state.container = null;
        state.translated_hash = null;
        state.showing_original = false;
        state.loading = false;
        state.message = '';
        this._stop_poll(state);
    },

    _current_owner_hash: function () {
        var grid = this._grid_reader();
        if (grid && grid.is_open && grid.is_open() && grid.story) {
            return grid.story.get('story_hash') || '';
        }
        var $selected = $('.NB-feed-story.NB-selected');
        if ($selected.length === 1) {
            var story = this._story_for_root($selected);
            if (story) return story.get('story_hash') || '';
        }
        return '';
    },

    _activate: function (hash) {
        if (!hash) return;
        if (this.active_hash === hash) return;
        if (this.active_hash) {
            var previous = this.states[this.active_hash];
            if (previous) {
                previous.epoch += 1;
                previous.loading = false;
                this._stop_poll(previous);
            }
        }
        this.active_hash = hash;
        var state = this.states[hash] || (this.states[hash] = this._new_state(hash));
        state.epoch += 1;
    },

    _sync_active: function () {
        var hash = this._current_owner_hash();
        if (hash) {
            this._activate(hash);
            return hash;
        }
        if (this.active_hash) {
            var previous = this.states[this.active_hash];
            if (previous) {
                previous.epoch += 1;
                previous.loading = false;
                this._stop_poll(previous);
            }
            this.active_hash = null;
        }
        return '';
    },

    _context: function ($root, $button) {
        $root = $root && $root.length ? $root : $();
        if (!$root.length) return {error: 'transition'};
        var story = this._story_for_root($root);
        if (!story) return {error: 'transition'};
        var hash = story.get('story_hash');
        if (!hash) return {error: 'transition'};
        var grid = this._grid_reader();
        if (this._is_grid_root($root)) {
            if (!grid || !grid.is_open || !grid.is_open()) return {error: 'transition'};
            if (grid.story !== story) return {error: 'transition'};
            if (!grid.detail_view || grid.detail_view.el !== $root[0]) return {error: 'transition'};
            if (grid.content_loading) return {error: 'transition'};
            var $grid_summary = $root.find('.NB-ai-summary[data-story-hash]');
            if ($grid_summary.length && $grid_summary.attr('data-story-hash') !== hash) {
                return {error: 'transition'};
            }
        } else {
            // R53: the selected article owns the translation.  In split view
            // several bodies are visible; the first one in DOM order is not
            // necessarily the one the reader is looking at.
            var $selected = $('.NB-feed-story.NB-selected').first();
            var $all_selected = $('.NB-feed-story.NB-selected');
            if ($all_selected.length !== 1) return {error: 'transition'};
            if ($all_selected[0] !== $root[0]) return {error: 'transition'};
            if (!story.get('selected')) return {error: 'transition'};
            var $summary = $selected.find('.NB-ai-summary[data-story-hash]');
            if ($summary.length && $summary.attr('data-story-hash') !== hash) {
                return {error: 'transition'};
            }
        }
        var view = this._view_for_root(story, $root);
        if (!view) return {error: 'transition'};
        if (view._is_destroyed) return {error: 'transition'};
        if (view._content_loading) return {error: 'transition'};
        var $content = this._content_for_root($root);
        if (!$content.length || !$content.is(':visible')) return {error: 'transition'};
        var revision = this._revision_for(story, view, $root);
        var state = this.states[hash] || (this.states[hash] = this._new_state(hash));
        if (state.revision && state.revision !== revision) {
            this._invalidate_state(state);
        }
        state.revision = revision;
        return {
            story_hash: hash,
            feed_id: story.get('story_feed_id') || '',
            revision: revision,
            target_language: this._target_language(),
            root: $root[0],
            content: $content[0],
            view: view,
            button: $button && $button.length ? $button[0] : null,
            state: state,
            epoch: state.epoch,
            request_id: state.request_id
        };
    },

    _capture_action: function ($root, $button) {
        var ctx = this._context($root, $button);
        if (ctx.error) return ctx;
        this._activate(ctx.story_hash);
        var state = ctx.state;
        state.epoch += 1;
        state.request_id = ++this.request_seq;
        ctx.epoch = state.epoch;
        ctx.request_id = state.request_id;
        return ctx;
    },

    _ctx_current: function (ctx, require_connected) {
        if (!ctx || !ctx.story_hash) return false;
        var state = this.states[ctx.story_hash];
        if (!state || state.epoch !== ctx.epoch) return false;
        if (state.request_id !== ctx.request_id) return false;
        if (require_connected) {
            if (!ctx.content || !document.documentElement.contains(ctx.content)) return false;
            if (ctx.root && !document.documentElement.contains(ctx.root)) return false;
            var $content = $(ctx.root).find('.NB-feed-story-content');
            if (!$content.length || $content[0] !== ctx.content) return false;
        }
        return true;
    },

    // R55-A: the root always comes from the button's own owner. There is no
    // fallback to the "currently selected" story: a button that is not inside
    // a story root has no context and must not act on some other article.
    _context_for_event: function (e) {
        var $button = e && e.currentTarget ? $(e.currentTarget) : $();
        var $root = this._owner_root($button);
        return {$root: $root, $button: $button};
    },

    // =================
    // = Button state =
    // =================

    _label_for_state: function (state) {
        if (state && state.loading) return gettext('Translating…');
        if (state && state.translated_hash === state.story_hash) {
            return state.showing_original ? gettext('Show translation') : gettext('Show original');
        }
        return gettext('Translate');
    },

    render_button_state: function () {
        this._sync_active();
        var self = this;
        this.$('.NB-story-translate').each(function () {
            var $button = $(this);
            var $root = self._owner_root($button);
            var story = self._story_for_root($root);
            if (!story) {
                $button.addClass('NB-hidden')
                    .removeClass('NB-active NB-loading')
                    .attr('aria-pressed', 'false')
                    .attr('aria-label', gettext('Translate'));
                $button.find('.NB-story-translate-label').text(gettext('Translate'));
                return;
            }
            var hash = story.get('story_hash');
            var state = self.states[hash] || null;
            var active = !!(state && state.translated_hash === hash);
            var label = self._label_for_state(state);
            $button.removeClass('NB-hidden')
                .toggleClass('NB-active', active)
                .toggleClass('NB-loading', !!(state && state.loading))
                .attr('aria-pressed', active ? 'true' : 'false')
                .attr('aria-label', label);
            $button.find('.NB-story-translate-label').text(label);
        });
        this.$('.NB-story-mobile-translate').each(function () {
            var $button = $(this);
            var $root = self._owner_root($button);
            var story = self._story_for_root($root);
            if (!story) return;
            var state = self.states[story.get('story_hash')] || null;
            var active = !!(state && state.translated_hash === story.get('story_hash'));
            var label = self._label_for_state(state);
            $button.attr('aria-pressed', active ? 'true' : 'false')
                .attr('aria-label', label)
                .attr('title', label);
        });
        if (NEWSBLUR.reader_workbench && NEWSBLUR.reader_workbench.sync_all) {
            NEWSBLUR.reader_workbench.sync_all();
        }
    },

    // =================
    // = Lifecycle =
    // =================

    translate_story: function ($el) {
        var $root = $el && $el.jquery ? $el : $($el || []);
        if (!$root.length) return;
        if (!$root.hasClass('NB-feed-story') && !$root.hasClass('NB-grid-reader-story')) {
            $root = $root.closest('.NB-feed-story, .NB-grid-reader-story').first();
        }
        if (!$root.length) return;
        var story = this._story_for_root($root);
        if (!story) return;
        this._sync_active();
        var ctx = this._context($root, null);
        if (ctx.error) return;
        if (ctx.story_hash !== this.active_hash) return;
        var state = ctx.state;
        if (!state.job || state.revision !== ctx.revision) {
            this.render_button_state();
            return;
        }
        if (state.showing_original) {
            this.render_button_state();
            return;
        }
        if (state.job.status === 'pending' || state.job.status === 'running') {
            if (state.poll_timer) return;
            state.epoch += 1;
            state.request_id = ++this.request_seq;
            ctx.epoch = state.epoch;
            ctx.request_id = state.request_id;
            this.show_progress(ctx, state.job);
            this._start_poll(ctx, state.job.id);
            return;
        }
        var $content = $(ctx.content);
        if ($content.find('.NB-ai-translation').length) {
            this.render_button_state();
            return;
        }
        this.render_job(ctx, state.job);
    },

    toggle: function (e) {
        if (e) e.preventDefault();
        var target = this._context_for_event(e);
        return this.toggle_root(target.$root, target.$button);
    },

    // R55-A: explicit-root entry point used by the workbench toolbar. The
    // caller hands in the story root it belongs to; no implicit selection is
    // consulted anywhere in the path.
    toggle_root: function ($root, $button) {
        $root = $root && $root.jquery ? $root : $($root || []);
        $button = $button && $button.jquery ? $button : $($button || []);
        var ctx = this._capture_action($root, $button);
        if (ctx.error) {
            this.show_transition_message($root);
            return null;
        }
        var state = ctx.state;
        if (state.loading) return ctx;
        if (state.translated_hash === ctx.story_hash && state.revision === ctx.revision) {
            if (state.showing_original && state.job) {
                this.render_job(ctx, state.job);
            } else {
                this.restore(ctx);
            }
            return ctx;
        }
        this.translate(ctx);
        return ctx;
    },

    restore: function (ctx) {
        if (!this._ctx_current(ctx, true)) return;
        var state = ctx.state;
        if (state.original_html === null) return;
        if (state.container !== ctx.content) return;
        if (state.revision !== ctx.revision) return;
        var $content = $(ctx.content);
        $content.html(state.original_html);
        this._clear_progress(ctx);
        this._set_busy(ctx, false);
        this._stop_poll(state);
        state.showing_original = true;
        state.message = '';
        this.render_button_state();
    },

    set_mode: function (e) {
        if (e) e.preventDefault();
        var target = this._context_for_event(e);
        return this.set_mode_root(target.$root, target.$button.data('mode'), target.$button);
    },

    // R55-A: mode switching for the workbench toolbar. "original" restores the
    // captured source HTML; "translated" / "bilingual" re-render the job.
    set_mode_root: function ($root, mode, $button) {
        $root = $root && $root.jquery ? $root : $($root || []);
        $button = $button && $button.jquery ? $button : $($button || []);
        if (mode !== 'original' && mode !== 'translated' && mode !== 'bilingual') return null;
        var ctx = this._context($root, $button);
        if (ctx.error) return null;
        var state = ctx.state;
        if (state.revision !== ctx.revision) return null;
        if (mode === 'original') {
            this.restore(ctx);
            return ctx;
        }
        if (!state.job || state.showing_original) return ctx;
        var had_focus = $button.length ? $button.is(':focus') : false;
        state.mode = mode;
        this.render_job(ctx, state.job);
        if (had_focus) {
            $(ctx.content).find('.NB-ai-translation-mode[data-mode="' + mode + '"]').trigger('focus');
        }
        return ctx;
    },

    // R55-A: read-only snapshot used by the workbench toolbar to paint the
    // translate group for one explicit story root.
    button_state_for_root: function ($root) {
        $root = $root && $root.jquery ? $root : $($root || []);
        var hash = this._hash_for_root($root);
        var story = this._story_for_root($root);
        var state = hash ? (this.states[hash] || null) : null;
        var job = state ? state.job : null;
        var translated = !!(state && job && state.translated_hash === hash);
        var loading = !!(state && state.loading) ||
            !!(job && (job.status === 'pending' || job.status === 'running'));
        var status = '';
        if (loading) {
            status = gettext('Translating…');
        } else if (state && state.message) {
            status = state.message;
        } else if (job && job.status === 'partial') {
            status = gettext('Some blocks could not be translated.');
        } else if (job && job.status === 'error') {
            status = job.error || gettext('Translation failed. Try again.');
        }
        var mode = state ? (state.showing_original ? 'original' : (state.mode || 'translated')) : '';
        return {
            has_story: !!story,
            story_hash: hash,
            label: this._label_for_state(state || { story_hash: hash }),
            translated: translated,
            loading: loading,
            showing_original: !!(state && state.showing_original),
            mode: mode,
            has_job: !!job,
            status: status
        };
    },

    // =================
    // = Translate / poll =
    // =================

    _set_loading: function (ctx, loading) {
        var $button = ctx.button ? $(ctx.button) : $(ctx.root).find('.NB-story-translate').first();
        if (!$button.length || !document.documentElement.contains($button[0])) return;
        $button.toggleClass('NB-loading', !!loading);
        if (loading) $button.find('.NB-story-translate-label').text(gettext('Translating…'));
    },

    _set_busy: function (ctx, busy) {
        if (!ctx.root) return;
        var $root = $(ctx.root);
        $root.find('.NB-story-mobile-translate, .NB-story-translate').each(function () {
            if (busy) $(this).attr('aria-busy', 'true');
            else $(this).removeAttr('aria-busy');
        });
    },

    _clear_progress: function (ctx) {
        if (!ctx.content) return;
        $(ctx.content).find('.NB-ai-translation-progress').remove();
    },

    translate: function (ctx) {
        var self = this;
        var state = ctx.state;
        if (state.loading) return;
        if (!ctx.content || !document.documentElement.contains(ctx.content)) return;
        state.loading = true;
        this._set_loading(ctx, true);
        var payload = {story_hash: ctx.story_hash};
        if (ctx.target_language) payload.target_language = ctx.target_language;
        $.ajax({
            url: NEWSBLUR.URLs['translate-article'],
            type: 'POST',
            contentType: 'application/json',
            dataType: 'json',
            headers: {'X-CSRFToken': NEWSBLUR.csrf_token()},
            data: JSON.stringify(payload),
            success: function (response) {
                if (!self._ctx_current(ctx, true)) return;
                if (!response || response.code !== 1) {
                    state.loading = false;
                    self._set_loading(ctx, false);
                    self.show_context_error(ctx, response && response.message);
                    return;
                }
                var job = response.job;
                if (!self._job_matches(job, ctx, null)) return;
                if (response.job_id !== undefined && response.job_id !== null &&
                    String(response.job_id) !== String(job.id)) return;
                if (!self._job_well_formed(job)) {
                    state.loading = false;
                    self._set_loading(ctx, false);
                    self.show_context_error(ctx, gettext('Translation failed. Try again.'));
                    return;
                }
                state.loading = false;
                self._set_loading(ctx, false);
                state.message = '';
                state.translated_hash = ctx.story_hash;
                state.showing_original = false;
                state.job = job;
                if (job.status === 'pending' || job.status === 'running') {
                    self.show_progress(ctx, job);
                    self._start_poll(ctx, job.id);
                } else {
                    self.render_job(ctx, job);
                }
            },
            error: function () {
                if (!self._ctx_current(ctx, true)) return;
                state.loading = false;
                self._set_loading(ctx, false);
                self.show_context_error(ctx, gettext('Translation failed. Try again.'));
            },
            complete: function () {
                if (state.request_id !== ctx.request_id) return;
                state.loading = false;
                if (!self._ctx_current(ctx, false)) return;
                self._set_loading(ctx, false);
                self.render_button_state();
            }
        });
    },

    _start_poll: function (ctx, job_id) {
        var state = ctx.state;
        this._stop_poll(state);
        state.poll_job_id = job_id;
        this.poll(ctx);
    },

    _schedule_poll: function (ctx) {
        var self = this;
        var state = ctx.state;
        if (!this._ctx_current(ctx, true)) return;
        if (!state.poll_job_id) return;
        if (state.poll_timer) clearTimeout(state.poll_timer);
        state.poll_timer = setTimeout(function () { self.poll(ctx); }, 1400);
    },

    poll: function (ctx) {
        var self = this;
        var state = ctx.state;
        if (!this._ctx_current(ctx, true)) return;
        if (!state.poll_job_id) return;
        var job_id = state.poll_job_id;
        var url = NEWSBLUR.URLs['translation-job'].replace('{job_id}', job_id);
        $.getJSON(url, function (response) {
            if (!self._ctx_current(ctx, true)) return;
            if (!response || response.code !== 1) {
                self.show_context_error(ctx, response && response.message);
                self._stop_poll(state);
                self._set_busy(ctx, false);
                return;
            }
            var job = response.job;
            if (!self._job_matches(job, ctx, job_id)) {
                // A response for another job/story is dropped silently.  It
                // must not change DOM/aria/loading or stop another poll.
                self._schedule_poll(ctx);
                return;
            }
            if (!self._job_well_formed(job)) {
                self.show_context_error(ctx, gettext('Translation failed. Try again.'));
                self._stop_poll(state);
                self._set_busy(ctx, false);
                return;
            }
            if (state.job && state.job.id === job.id && state.job.status === 'done' && job.status !== 'done') {
                self._schedule_poll(ctx);
                return;
            }
            state.job = job;
            if (job.status === 'done' || job.status === 'partial' || job.status === 'error') {
                self._stop_poll(state);
                self.render_job(ctx, job);
            } else if (job.status === 'cancelled') {
                self._stop_poll(state);
                self._set_busy(ctx, false);
                self._clear_progress(ctx);
                self.show_context_error(ctx, gettext('Translation cancelled.'), 'NB-ai-translation-notice');
                self.render_button_state();
            } else {
                self.show_progress(ctx, job);
                self._schedule_poll(ctx);
            }
        }).fail(function () {
            if (!self._ctx_current(ctx, true)) return;
            self.show_context_error(ctx, gettext('Translation failed. Try again.'));
            self._stop_poll(state);
            self._set_busy(ctx, false);
        });
    },

    retry: function (e) {
        if (e) e.preventDefault();
        var self = this;
        var target = this._context_for_event(e);
        var ctx = this._capture_action(target.$root, target.$button);
        if (ctx.error) {
            this.show_transition_message(target.$root);
            return;
        }
        var state = ctx.state;
        if (!state.job || !state.job.id) return;
        var job_id = state.job.id;
        if (state.job.status !== 'partial' && state.job.status !== 'error') return;
        this._stop_poll(state);
        $.ajax({
            url: NEWSBLUR.URLs['translation-retry'].replace('{job_id}', job_id),
            type: 'POST',
            contentType: 'application/json',
            dataType: 'json',
            headers: {'X-CSRFToken': NEWSBLUR.csrf_token()},
            data: '{}',
            success: function (response) {
                if (!self._ctx_current(ctx, true)) return;
                if (!response || response.code !== 1) {
                    self.show_context_error(ctx, response && response.message);
                    return;
                }
                var job = response.job;
                if (!self._job_matches(job, ctx, job_id)) return;
                if (!self._job_well_formed(job)) {
                    self.show_context_error(ctx, gettext('Translation failed. Try again.'));
                    return;
                }
                state.job = job;
                state.showing_original = false;
                state.translated_hash = ctx.story_hash;
                self.show_progress(ctx, job);
                self._start_poll(ctx, job.id);
            },
            error: function () {
                if (!self._ctx_current(ctx, true)) return;
                self.show_context_error(ctx, gettext('Translation failed. Try again.'));
            }
        });
    },

    cancel: function (e) {
        if (e) e.preventDefault();
        var self = this;
        var target = this._context_for_event(e);
        var ctx = this._context(target.$root, target.$button);
        if (ctx.error) return;
        var state = ctx.state;
        if (!state.job || !state.job.id) return;
        var job_id = state.job.id;
        $.ajax({
            url: NEWSBLUR.URLs['translation-cancel'].replace('{job_id}', job_id),
            type: 'POST',
            contentType: 'application/json',
            dataType: 'json',
            headers: {'X-CSRFToken': NEWSBLUR.csrf_token()},
            data: '{}',
            success: function (response) {
                if (!self._ctx_current(ctx, true)) return;
                if (!response || response.code !== 1) {
                    self.show_context_error(ctx, response && response.message);
                    return;
                }
                var job = response.job;
                if (!self._job_matches(job, ctx, job_id)) return;
                self._stop_poll(state);
                state.loading = false;
                self._set_loading(ctx, false);
                self._set_busy(ctx, false);
                self._clear_progress(ctx);
                self.show_context_error(ctx, gettext('Translation cancelled.'), 'NB-ai-translation-notice');
            },
            error: function () {
                if (!self._ctx_current(ctx, true)) return;
                self.show_context_error(ctx, gettext('Translation failed. Try again.'));
            }
        });
    },

    // =================
    // = Validation =
    // =================

    _norm_lang: function (value) {
        var lang = String(value || '').toLowerCase().replace(/_/g, '-');
        if (!lang) return '';
        if (lang.indexOf('zh') === 0) {
            return /hant|-tw|-hk|-mo/.test(lang) ? 'zh-hant' : 'zh-hans';
        }
        return lang.split('-')[0];
    },

    _job_matches: function (job, ctx, expected_job_id) {
        if (!job || typeof job !== 'object') return false;
        if (job.story_hash !== ctx.story_hash) return false;
        if (expected_job_id !== null && expected_job_id !== undefined &&
            String(job.id) !== String(expected_job_id)) return false;
        if (job.target_language && ctx.target_language &&
            this._norm_lang(job.target_language) !== this._norm_lang(ctx.target_language)) {
            return false;
        }
        return true;
    },

    _job_well_formed: function (job) {
        if (!job || typeof job !== 'object') return false;
        if (job.id === undefined || job.id === null) return false;
        if (['pending', 'running', 'done', 'partial', 'error', 'cancelled'].indexOf(job.status) < 0) return false;
        if (job.result !== undefined && job.result !== null && typeof job.result !== 'object') return false;
        if (job.status === 'done' || job.status === 'partial') {
            if (!job.result || !_.isArray(job.result.blocks) || !job.result.blocks.length) return false;
        }
        return true;
    },

    // =================
    // = Rendering =
    // =================

    _snapshot_original: function ($content) {
        var $clone = $content.clone();
        $clone.find('.NB-ai-translation-progress, .NB-ai-translation-error, .NB-ai-translation-toast, .NB-ai-translation').remove();
        return $clone.html();
    },

    _progress_text: function (job) {
        var done = (job && job.translated_blocks) || 0;
        var total = (job && job.total_blocks) || 0;
        return total ? gettext('Translating…') + ' ' + done + '/' + total : gettext('Translating…');
    },

    show_progress: function (ctx, job) {
        if (!this._ctx_current(ctx, true)) return;
        var state = ctx.state;
        if (!this._job_matches(job, ctx, state.poll_job_id)) return;
        var $content = $(ctx.content);
        var text = this._progress_text(job);
        var $progress = $content.find('.NB-ai-translation-progress');
        if (!$progress.length) {
            $progress = $('<div class="NB-ai-translation-progress" role="status"></div>').prependTo($content);
        }
        var $progress_label = $progress.find('.NB-ai-translation-progress-label');
        if (!$progress_label.length) {
            $progress.empty().append($('<span class="NB-ai-translation-progress-label"></span>'));
            $progress.append($('<button type="button" class="NB-ai-translation-cancel"></button>').text(gettext('Cancel')));
            $progress_label = $progress.find('.NB-ai-translation-progress-label');
        }
        $progress_label.text(text);
        var $root = $(ctx.root);
        $root.find('.NB-story-mobile-translate').attr('aria-busy', 'true');
        var $button = ctx.button ? $(ctx.button) : $root.find('.NB-story-translate').first();
        if ($button.length) {
            $button.attr('aria-busy', 'true');
            if ($button.find('.NB-story-translate-label').length) {
                $button.find('.NB-story-translate-label').text(text);
            }
        }
    },

    render_job: function (ctx, job) {
        if (!this._ctx_current(ctx, true)) return;
        if (!this._job_matches(job, ctx, null)) return;
        if (!this._job_well_formed(job)) {
            this.show_context_error(ctx, gettext('Translation failed. Try again.'));
            return;
        }
        var state = ctx.state;
        if (state.job && state.job.id === job.id && state.job.status === 'done' && job.status !== 'done') return;
        var result = job.result || {};
        var blocks = result.blocks || [];
        if (!blocks.length) {
            state.loading = false;
            this._set_loading(ctx, false);
            this.show_context_error(ctx, job.error || gettext('Translation failed. Try again.'));
            return;
        }
        var $content = $(ctx.content);
        if (state.original_html === null) {
            state.original_html = this._snapshot_original($content);
        }
        state.container = ctx.content;
        state.job = job;
        state.translated_hash = ctx.story_hash;
        state.showing_original = false;
        state.loading = false;
        state.message = '';
        this._set_loading(ctx, false);
        this._clear_progress(ctx);
        this._set_busy(ctx, false);
        var $translated = $('<div class="NB-ai-translation" dir="auto"></div>');
        $translated.append(this.render_head(ctx, job, result));
        $translated.append(this.render_blocks(ctx, blocks, result));
        $content.empty().append($translated);
        this.render_button_state();
    },

    render_head: function (ctx, job, result) {
        var state = ctx.state;
        var $head = $('<div class="NB-ai-translation-head"></div>');
        var title = result.title || result.source_title || '';
        if (title) $head.append($('<h2 class="NB-ai-translation-title"></h2>').text(title));
        var $meta = $('<div class="NB-ai-translation-meta"></div>');
        var $modes = $('<div class="NB-ai-translation-modes" role="group"></div>');
        var self = this;
        _.each([['translated', gettext('Translation')], ['bilingual', gettext('Bilingual')]], function (pair) {
            var $button = $('<button type="button" class="NB-ai-translation-mode"></button>')
                .attr('data-mode', pair[0])
                .attr('aria-pressed', state.mode === pair[0] ? 'true' : 'false')
                .toggleClass('NB-active', state.mode === pair[0])
                .text(pair[1]);
            $modes.append($button);
        });
        $meta.append($modes);
        if (job.status === 'partial') {
            $meta.append($('<span class="NB-ai-translation-warning"></span>').text(gettext('Some blocks could not be translated.')));
            $meta.append($('<button type="button" class="NB-ai-translation-retry"></button>').text(gettext('Retry missing blocks')));
        }
        if (job.status === 'error' && job.error) {
            $meta.append($('<span class="NB-ai-translation-warning"></span>').text(job.error));
        }
        if (job.status === 'running' || job.status === 'pending') {
            $meta.append($('<button type="button" class="NB-ai-translation-cancel"></button>').text(gettext('Cancel')));
        }
        $head.append($meta);
        return $head;
    },

    _table_cells: function (block, cells, missing) {
        var translated = block.translated_text || '';
        var parts = null;
        if (translated) {
            parts = translated.split('|');
            if (parts.length !== cells.length) parts = null;
        }
        return _.map(cells, function (cell, index) {
            if (parts) {
                return {text: parts[index].replace(/^\s+|\s+$/g, ''), missing: false};
            }
            if (translated && cells.length === 1) return {text: translated, missing: false};
            if (!translated) return {text: cell, missing: missing};
            return {text: cell, missing: true};
        });
    },

    _render_links: function (links) {
        var $links = $('<div class="NB-ai-translation-links"></div>');
        _.each(links || [], function (link) {
            if (!link) return;
            var href = link.href || '';
            if (!/^https?:\/\//i.test(href) && !/^\//.test(href)) return;
            $links.append($('<a rel="noopener noreferrer" target="_blank"></a>')
                .attr('href', href).text(link.text || href));
        });
        return $links.children().length ? $links : $();
    },

    _render_images: function (images) {
        var out = [];
        _.each(images || [], function (image) {
            if (!image) return;
            var src = image.src || '';
            if (!/^https?:\/\//i.test(src) && !/^\//.test(src)) return;
            var $figure = $('<figure class="NB-ai-translation-figure"></figure>');
            $figure.append($('<img loading="lazy">').attr('src', src).attr('alt', image.alt || ''));
            if (image.alt) $figure.append($('<figcaption></figcaption>').text(image.alt));
            out.push($figure);
        });
        return out;
    },

    render_blocks: function (ctx, blocks, result) {
        var $wrap = $('<div class="NB-ai-translation-body"></div>');
        var self = this;
        var mode = ctx.state.mode;
        var $list = null;
        var tableState = null;

        var close_table = function () {
            if (!tableState) return;
            if (tableState.links.length) {
                var $links = self._render_links(tableState.links);
                if ($links.length) tableState.$wrap.append($links);
            }
            _.each(self._render_images(tableState.images), function ($figure) {
                tableState.$wrap.append($figure);
            });
            $wrap.append(tableState.$wrap);
            tableState = null;
        };
        var close_list = function () { $list = null; };

        _.each(blocks, function (block) {
            if (!block || typeof block !== 'object') return;
            var type = block.type || 'paragraph';
            var translated = block.translated_text || '';
            var missing = !translated && type !== 'code';
            var text = translated || block.text || '';
            if (type === 'table_row') {
                close_list();
                if (!tableState) {
                    tableState = {
                        $wrap: $('<div class="NB-ai-translation-table-wrap" role="region" tabindex="0"></div>'),
                        $table: $('<table class="NB-ai-translation-table"></table>'),
                        $head: null,
                        $body: $('<tbody></tbody>'),
                        links: [],
                        images: []
                    };
                    tableState.$table.append(tableState.$body);
                    tableState.$wrap.append(tableState.$table);
                }
                var cells = block.cells && block.cells.length ? block.cells : [text];
                var cellInfo = self._table_cells(block, cells, missing);
                var headerCells = block.header_cells || [];
                var colspans = block.colspans || [];
                var rowspans = block.rowspans || [];
                var isHeaderRow = !tableState.$head && cells.length > 0 && _.every(cells, function (cell, index) {
                    return !!headerCells[index];
                });
                var $row = $('<tr></tr>');
                _.each(cells, function (cell, index) {
                    var info = cellInfo[index] || {text: cell, missing: missing};
                    var isHeader = !!headerCells[index];
                    var tag = isHeader ? 'th' : 'td';
                    var $cell = $('<' + tag + '></' + tag + '>');
                    if (isHeader) $cell.attr('scope', isHeaderRow ? 'col' : 'row');
                    var colspan = parseInt(colspans[index], 10) || 1;
                    var rowspan = parseInt(rowspans[index], 10) || 1;
                    if (colspan > 1) $cell.attr('colspan', colspan);
                    if (rowspan > 1) $cell.attr('rowspan', rowspan);
                    $cell.text(info.text);
                    if (info.missing) $cell.addClass('NB-ai-translation-missing').attr('title', gettext('Not translated'));
                    if (mode === 'bilingual') {
                        $cell.append($('<div class="NB-ai-translation-original"></div>').text(cell));
                    }
                    $row.append($cell);
                });
                if (isHeaderRow) {
                    tableState.$head = $('<thead></thead>').append($row);
                    tableState.$table.prepend(tableState.$head);
                } else {
                    tableState.$body.append($row);
                }
                if (block.links) tableState.links = tableState.links.concat(block.links);
                if (block.images) tableState.images = tableState.images.concat(block.images);
                return;
            }
            close_table();
            var $block;
            var $host;
            if (type === 'heading') {
                close_list();
                var level = Math.min(6, Math.max(1, parseInt(block.level, 10) || 2));
                $block = $('<h' + level + '></h' + level + '>').text(text);
            } else if (type === 'list_item') {
                if (!$list) {
                    $list = $('<ul class="NB-ai-translation-list"></ul>');
                    $wrap.append($list);
                }
                $block = $('<li></li>').text(text);
            } else if (type === 'quote') {
                close_list();
                $block = $('<blockquote></blockquote>').text(text);
            } else if (type === 'code') {
                close_list();
                $block = $('<pre class="NB-ai-translation-code"></pre>')
                    .append($('<code></code>').text(text));
            } else {
                close_list();
                $block = $('<p></p>').text(text);
            }
            if (missing) $block.addClass('NB-ai-translation-missing').attr('title', gettext('Not translated'));
            if (type === 'list_item') {
                $host = $block;
            } else {
                $host = $('<div class="NB-ai-translation-block"></div>').append($block);
            }
            if (mode === 'bilingual' && type !== 'code') {
                $host.append($('<div class="NB-ai-translation-original"></div>').text(block.text || ''));
            }
            if (block.links && block.links.length) {
                var $links = self._render_links(block.links);
                if ($links.length) $host.append($links);
            }
            if (block.images && block.images.length) {
                _.each(self._render_images(block.images), function ($figure) {
                    $host.append($figure);
                });
            }
            if (type === 'list_item') $list.append($block);
            else $wrap.append($host);
        });
        close_table();
        return $wrap;
    },

    // =================
    // = Messages =
    // =================

    show_context_error: function (ctx, message, extraClass) {
        if (!this._ctx_current(ctx, true)) return;
        var $content = $(ctx.content);
        var text = message || gettext('Translation failed. Try again.');
        $content.find('.NB-ai-translation-error').remove();
        var $error = $('<div class="NB-ai-translation-error" role="status"></div>')
            .addClass(extraClass || '')
            .text(text);
        $content.prepend($error);
        var state = ctx.state;
        if (state) {
            state.message = text;
            if (NEWSBLUR.reader_workbench && NEWSBLUR.reader_workbench.sync_all) {
                NEWSBLUR.reader_workbench.sync_all();
            }
        }
        setTimeout(function () {
            $error.remove();
            if (state && state.message === text) {
                state.message = '';
                if (NEWSBLUR.reader_workbench && NEWSBLUR.reader_workbench.sync_all) {
                    NEWSBLUR.reader_workbench.sync_all();
                }
            }
        }, 6000);
    },

    show_transition_message: function ($root) {
        var $target = $root && $root.length ? $root.find('.NB-feed-story-content').first() : $();
        if (!$target.length) {
            $target = $('.NB-feed-story.NB-selected .NB-feed-story-content:visible').first();
        }
        var $error = $('<div class="NB-ai-translation-error NB-ai-translation-transition" role="status"></div>')
            .text(gettext('正在切换文章，请稍后重试'));
        if ($target.length) {
            $target.find('.NB-ai-translation-error').remove();
            $target.prepend($error);
        } else {
            $error.addClass('NB-ai-translation-toast').appendTo('body');
        }
        setTimeout(function () { $error.remove(); }, 6000);
    },

    // Backwards-compatible entry point for callers that only have a message.
    show_error: function (message) {
        this.show_transition_message($());
    }
});
