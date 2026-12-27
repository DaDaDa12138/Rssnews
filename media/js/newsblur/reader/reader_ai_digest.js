// reader_ai_digest.js: the AI digest page.
//
// A full-page workspace in the rail: pick subscriptions on the left, pick a window
// on top, and read one overview plus one line per source on the right. Expanding a
// source asks the server for that source alone, so the first answer stays cheap.

NEWSBLUR.ReaderAIDigest = function (options) {
    this.options = $.extend({}, options);
    this.selected = {};
    this.hours = 168;
    this.folders = [];
    this.top = [];
    this.loose = [];
    this.counts = {};
    this.totals = {};
    this.by_id = {};
    this.result = null;
    this.digest_id = null;
    this.language = '';
    this.depth = 'standard';
    this.source_languages = [];
    this.$el = null;
    this.loading = false;
    this.mode = 'new';
    this.history_loaded = false;
    this.preview_token = null;
    this.preview_expires_at = null;
    this.preview_manifest_key = null;
    this.preview_ready = false;
    this.regenerate_action = false;
    this.last_generate_at = 0;
    this.preview_epoch = 0;
    this.previewing = false;
    this.cancel_requested = false;
    this.viewed_digest_id = null;
    this.history_detail = false;
    this.active_result = null;
    this.active_result_id = null;
    this.history_result = null;
    this.history_digest_id = null;
    this.repair_parent_id = null;
    this.repair_parent = null;
    this.repair_child_id = null;
    this.repair_poll_timer = null;
    this.repair_polling = null;
    this.theme_parent_id = null;
    this.theme_preview_token = null;
    this.theme_preview = null;
    this.theme_child_id = null;
    this.theme_poll_timer = null;
    this.theme_polling = null;
    this.theme_panel = null;
    this.preview_payload = null;
    this.preview_items = [];
    this.preview_items_page = 1;
    this.preview_items_page_count = 1;
    this.preview_items_total = 0;
    this.preview_items_filter = 'all';
    this.preview_items_query = '';
    this.preview_items_feed_id = '';
    this.preview_items_loading = false;
    this.preview_items_request = null;
    this.preview_items_epoch = 0;
    this.preview_items_search_timer = null;
    this.preview_selected = {};
    this.preview_scope_selected = {};
    this.preview_scope = 'all';
    this.preview_until = '';
    this.preview_ids_override = null;
    this.preview_scope_all_count = 0;
    this.$preview_scope_buttons = null;
    this.$preview_sources_toggle = null;
    this.$preview_controls = null;
    this.preview_sources_open = false;
    this.preview_prepare_job = null;
    this.preview_prepare_epoch = 0;
    this.preview_prepare_timer = null;
    this.$preview_prepare = null;
    this.$preview_prepare_status = null;
    this.$preview_items = null;
    this.$preview_items_list = null;
    this.$preview_items_status = null;
    this.$preview_items_page_label = null;
    this.$preview_items_prev = null;
    this.$preview_items_next = null;
    this.$preview_items_search = null;
    this.$preview_items_filter = null;
    this.$preview_items_feed = null;
    this.run_feed_count = 0;
    this.run_story_count = 0;
    this.run_window_hours = 0;
    this.history_request_id = 0;
    this.stream_epoch = 0;
    this.last_seq = 0;
    this.client_job_id = null;
    this.stream_controller = null;
    this.reconnect_timer = null;
    this.reconnect_attempts = 0;
    this.finished = false;
    this.run = null;
    this.stream_buffer = '';

    this.restore_selection();
    this.render();
    this.$depth.val(this.depth);
    this.fetch_feeds();
};

_.extend(NEWSBLUR.ReaderAIDigest.prototype, {

    WINDOWS: [
        { hours: 24, label: gettext('24h') },
        { hours: 72, label: gettext('3d') },
        { hours: 168, label: gettext('7d') },
        { hours: 336, label: gettext('14d') },
        { hours: 720, label: gettext('30d') }
    ],

    STORAGE_KEY: 'nb-digest-selection',

    storage_key: function (base) {
        var uid = (NEWSBLUR.Globals && NEWSBLUR.Globals.user_id) || 'anonymous';
        return base + ':' + uid;
    },

    config_key: function (ids_override) {
        return JSON.stringify({
            feeds: (ids_override || this.selected_ids()).slice().sort(),
            hours: this.hours,
            depth: this.depth,
            language: this.language || '',
            source_languages: (this.source_languages || []).slice().sort()
        });
    },

    // ==========
    // = Layout =
    // ==========

    render: function () {
        var self = this;

        this.$windows = $.make('div', { className: 'NB-digest-windows' });
        _.each(this.WINDOWS, function (window) {
            var $button = $.make('button', {
                type: 'button',
                className: 'NB-digest-window' + (window.hours === self.hours ? ' NB-active' : ''),
                'data-hours': window.hours
            }, window.label);
            self.$windows.append($button);
        });

        this.$generate = $.make('button', {
            type: 'button', className: 'NB-digest-generate NB-modal-submit-button'
        }, gettext('Preview selection'));

        this.$language = $('<select class="NB-digest-language" aria-label="' + gettext('Output language') + '"></select>');
        _.each([
            ['', gettext('Follow UI')], ['en', gettext('English')], ['zh-Hans', gettext('Simplified Chinese')],
            ['zh-Hant', '繁體中文'], ['ja', '日本語'], ['ko', '한국어'], ['fr', 'Français'],
            ['de', 'Deutsch'], ['es', 'Español']
        ], function (item) {
            self.$language.append($('<option></option>').attr('value', item[0]).text(item[1]));
        });
        this.$depth = $('<select class="NB-digest-depth" aria-label="' + gettext('Summary mode') + '"></select>');
        _.each([
            ['fast', pgettext('summary mode', 'Fast overview')],
            ['standard', pgettext('summary mode', 'Standard')],
            ['detailed', pgettext('summary mode', 'Detailed')]
        ], function (item) {
            self.$depth.append($('<option></option>').attr('value', item[0]).text(item[1]));
        });
        this.$source_languages = $('<details class="NB-digest-lang-menu"></details>');
        this.$source_languages_summary = $('<summary class="NB-digest-lang-summary"></summary>')
            .text(gettext('Any source language'));
        this.$source_languages.append(this.$source_languages_summary);
        var $lang_menu = $('<div class="NB-digest-lang-options" role="group"></div>')
            .attr('aria-label', gettext('Source languages'));
        _.each([
            ['zh', gettext('Chinese sources')], ['en', gettext('English sources')],
            ['ja', gettext('Japanese sources')], ['ko', gettext('Korean sources')],
            ['ru', gettext('Russian sources')], ['ar', gettext('Arabic sources')]
        ], function (item) {
            var $label = $('<label class="NB-digest-lang-option"></label>');
            $label.append($('<input type="checkbox" class="NB-digest-source-language">')
                .attr('value', item[0]));
            $label.append($('<span></span>').text(item[1]));
            $lang_menu.append($label);
        });
        this.$source_languages.append($lang_menu);
        this.$tabs = $.make('div', { className: 'NB-digest-tabs', role: 'tablist', 'aria-label': gettext('AI summary') }, [
            $.make('button', {
                type: 'button', className: 'NB-digest-tab NB-active',
                role: 'tab', 'aria-selected': 'true', 'aria-controls': 'NB-digest-main',
                id: 'NB-digest-tab-new', tabindex: '0', 'data-digest-tab': 'new'
            }, gettext('New summary')),
            $.make('button', {
                type: 'button', className: 'NB-digest-tab',
                role: 'tab', 'aria-selected': 'false', 'aria-controls': 'NB-digest-main',
                id: 'NB-digest-tab-history', tabindex: '-1', 'data-digest-tab': 'history'
            }, gettext('Generation history'))
        ]);
        this.$meta = $.make('span', { className: 'NB-digest-meta' });
        this.$run_meta = $.make('span', { className: 'NB-digest-run-meta NB-hidden' });
        this.$config_toggle = $.make('button', {
            type: 'button', className: 'NB-digest-config-toggle',
            'aria-expanded': 'false'
        }, gettext('View settings'));

        this.$setup_selected = $.make('p', { className: 'NB-digest-setup-selected' });
        this.$setup_range = $.make('p', { className: 'NB-digest-setup-range' });
        this.$disabled_reason = $.make('p', {
            className: 'NB-digest-disabled-reason',
            id: 'NB-digest-disabled-reason',
            role: 'status',
            hidden: 'hidden'
        });
        this.$setup = $.make('section', {
            className: 'NB-digest-setup',
            'aria-label': gettext('Brief settings')
        }, [
            this.$setup_selected,
            this.$setup_range,
            this.$disabled_reason,
            $.make('div', { className: 'NB-digest-setup-row' }, [this.$windows]),
            $.make('div', { className: 'NB-digest-setup-row' }, [
                this.$language, this.$depth, this.$source_languages
            ])
        ]);
        this.$main = $.make('main', { className: 'NB-digest-main' });
        this.$picker = $.make('aside', { className: 'NB-digest-picker', id: 'NB-digest-picker', 'aria-label': gettext('Sources') });
        this.$picker_toggle = $.make('button', {
            type: 'button', className: 'NB-digest-picker-toggle',
            'aria-expanded': 'false', 'aria-controls': 'NB-digest-picker'
        });
        this.$body = $.make('div', { className: 'NB-digest-body' }, [
            this.$picker_toggle, this.$picker, this.$main
        ]);
        this.$el = $.make('div', { className: 'NB-digest-page' }, [
            $.make('header', { className: 'NB-digest-header' }, [
                $.make('div', { className: 'NB-digest-heading' }, [
                    $.make('h1', { className: 'NB-digest-title' }, gettext('AI digest')),
                    this.$meta,
                    this.$run_meta
                ]),
                $.make('div', { className: 'NB-digest-controls' }, [
                    this.$config_toggle,
                    this.$generate
                ])
            ]),
            this.$tabs,
            this.$body
        ]);
        this.$picker_toggle.on('click', function () {
            var open = $(this).attr('aria-expanded') !== 'true';
            $(this).attr('aria-expanded', open ? 'true' : 'false');
            self.$body.toggleClass('NB-digest-picker-open', open);
        });

        this.$search = $.make('input', {
            type: 'search',
            className: 'NB-digest-search',
            placeholder: gettext('Search subscriptions')
        });
        this.$tree = $.make('div', { className: 'NB-digest-tree' });
        this.$picker_foot = $.make('div', { className: 'NB-digest-picker-foot' });
        // The count line and the budget hint are separate nodes: setting .text() on
        // the footer would wipe the hint along with it.
        this.$picker_foot_text = $.make('div', { className: 'NB-digest-picker-foot-text' });
        this.$picker_hint = $.make('div', { className: 'NB-digest-picker-hint' });
        this.$picker.append(
            $.make('div', { className: 'NB-digest-picker-head' }, [
                this.$search,
                $.make('div', { className: 'NB-digest-picker-actions' }, [
                    $.make('button', { type: 'button', className: 'NB-digest-select-all' }, gettext('Select visible')),
                    $.make('button', { type: 'button', className: 'NB-digest-select-none' }, gettext('Clear visible'))
                ])
            ]),
            this.$tree,
            this.$picker_foot
        );
        this.$picker_foot.append(this.$picker_foot_text, this.$picker_hint);

        this.$status = $.make('div', { className: 'NB-digest-status' });
        this.$intro = this.render_intro();
        this.$result = $.make('div', { className: 'NB-digest-result' });
        this.$preview_status = $.make('div', { className: 'NB-digest-status NB-digest-preview-status' });
        this.$preview_content = $.make('div', { className: 'NB-digest-preview-content' });
        this.$preview = $.make('div', { className: 'NB-digest-preview-view NB-hidden' }, [
            this.$preview_status, this.$preview_content
        ]);
        this.$active_view = $.make('div', { className: 'NB-digest-active-view NB-hidden' }, [
            this.$status, this.$result
        ]);
        this.$new_view = $.make('div', { className: 'NB-digest-new-view' }, [
            this.$intro, this.$preview, this.$active_view
        ]);
        this.$history = $.make('div', { className: 'NB-digest-history NB-hidden' });
        this.$history_detail = $.make('div', { className: 'NB-digest-history-detail-view NB-hidden' });
        this.$main.attr({ id: 'NB-digest-main', 'aria-labelledby': 'NB-digest-tab-new' });
        this.$main.append(this.$setup, this.$new_view, this.$history, this.$history_detail);

        this.$el.on('click', '.NB-digest-window', function () { self.change_window($(this)); });
        this.$el.on('click', '.NB-digest-intro-generate', function () { self.preview(); });
        this.$el.on('click', '.NB-digest-generate', function () { self.primary_action(); });
        this.$el.on('change', '.NB-digest-language', function () { self.language = $(this).val(); self.clear_preview_selections(); self.invalidate_preview(); });
        this.$el.on('change', '.NB-digest-depth', function () { self.depth = $(this).val(); self.clear_preview_selections(); self.invalidate_preview(); });
        this.$el.on('change', '.NB-digest-source-language', function () { self.read_source_languages(); });
        this.$el.on('click', '.NB-digest-tab', function () { self.set_mode($(this).data('digest-tab')); });
        // Some embedded browsers do not synthesize a click for Enter/Space on
        // buttons. Make every digest button keyboard-operable explicitly.
        this.$el.on('keydown', 'button', function (e) {
            if (e.key !== 'Enter' && e.key !== ' ') return;
            if (this.classList.contains('NB-digest-tab')) return;
            e.preventDefault();
            $(this).trigger('click');
        });
        this.$el.on('keydown', '.NB-digest-tab', function (e) {
            if (e.key === 'Enter' || e.key === ' ') {
                e.preventDefault();
                self.set_mode($(this).data('digest-tab'));
                return;
            }
            if (e.key !== 'ArrowRight' && e.key !== 'ArrowLeft' &&
                e.key !== 'Home' && e.key !== 'End') return;
            e.preventDefault();
            var $tabs = self.$el.find('.NB-digest-tab');
            var index = $tabs.index(this);
            var next = e.key === 'Home' ? 0
                : e.key === 'End' ? $tabs.length - 1
                : ((index + (e.key === 'ArrowRight' ? 1 : -1)) + $tabs.length) % $tabs.length;
            $tabs.eq(next).trigger('click').focus();
        });
        this.$el.on('click', '.NB-digest-config-toggle', function () { self.toggle_running_settings(); });
        this.$el.on('click', '.NB-digest-select-all', function () { self.select_all(true); });
        this.$el.on('click', '.NB-digest-select-none', function () { self.select_all(false); });
        this.$el.on('click', '.NB-digest-feed', function (e) { self.toggle_feed_click(e); });
        this.$el.on('click', '.NB-digest-folder-label', function (e) { self.toggle_folder_click(e); });
        this.$el.on('click', '.NB-digest-folder-caret', function (e) {
            e.preventDefault();
            e.stopPropagation();
            $(this).closest('.NB-digest-folder').toggleClass('NB-open');
        });
        this.$el.on('input', '.NB-digest-search', function () { self.filter_tree($(this).val()); });
        this.$el.on('click', '.NB-digest-source-head', function () { self.expand_source($(this)); });
        this.$el.on('click', '.NB-digest-source-analyze', function (e) {
            e.stopPropagation();
            self.analyze_source($(this).closest('.NB-digest-source'));
        });
        this.$el.on('click', '.NB-digest-history-back', function () {
            var return_id = self.history_digest_id;
            self.history_detail = false;
            self.history_focus_id = return_id;
            self.$el.removeClass('NB-digest-history-detail');
            self.$history_detail.addClass('NB-hidden');
            self.$history.removeClass('NB-hidden');
            self.load_history(true);
        });
        this.$el.on('click', '.NB-digest-copy', function () { self.copy_markdown($(this).attr('data-doc-scope')); });
        this.$el.on('click', '.NB-digest-download', function () { self.download_markdown($(this).attr('data-doc-scope')); });
        this.$el.on('click', '.NB-digest-result-tab', function () { self.switch_result_tab($(this)); });
        this.$el.on('click', '.NB-digest-view-gaps', function () { self.show_result_gaps(); });
        this.$el.on('click', '.NB-digest-gap-preview', function () { self.preview_gap_retry(); });
        this.$el.on('click', '.NB-digest-theme-preview', function () {
            self.preview_theme_update($(this).attr('data-parent-id'), $(this).closest('[data-result-panel="themes"]'));
        });
        this.$el.on('click', '.NB-digest-theme-confirm', function () { self.generate_theme_update(); });
        this.$el.on('click', '.NB-digest-items-page', function () {
            var $doc = $(this).closest('.NB-digest-doc');
            $doc.data('item-page', parseInt($(this).attr('data-item-page'), 10) || 1);
            self.draw_items($doc);
        });
        this.$el.on('change', '.NB-digest-items-status', function () {
            var $doc = $(this).closest('.NB-digest-doc');
            $doc.data('item-status', $(this).val() || 'all').data('item-page', 1);
            self.draw_items($doc);
        });
        this.$el.on('input', '.NB-digest-items-search', function () {
            var $doc = $(this).closest('.NB-digest-doc');
            $doc.data('item-query', $(this).val() || '').data('item-page', 1);
            self.draw_items($doc);
        });
        this.$el.on('change', '.NB-digest-items-source', function () {
            var $doc = $(this).closest('.NB-digest-doc');
            $doc.data('item-source', $(this).val() || 'all').data('item-page', 1);
            self.draw_items($doc);
        });
        this.$el.on('click', '.NB-digest-item-group-head', function () {
            var $doc = $(this).closest('.NB-digest-doc');
            var key = String($(this).attr('data-feed-id') || '');
            var $body = $(this).closest('.NB-digest-item-group').find('.NB-digest-item-group-body').first();
            var collapsed = !$body.hasClass('NB-hidden');
            $body.toggleClass('NB-hidden', collapsed);
            $(this).attr('aria-expanded', collapsed ? 'false' : 'true');
            var state = $doc.data('item-collapsed') || {};
            state[key] = collapsed;
            $doc.data('item-collapsed', state);
        });
        this.$el.on('click', '.NB-digest-regenerate', function () {
            self.clear_repair();
            self.regenerate_action = true;
            self.preview();
        });
        this.$el.on('click', '.NB-digest-latest', function () {
            self.$main.stop(true).animate({ scrollTop: self.$main[0].scrollHeight }, 120);
            self.$latest.addClass('NB-hidden');
        });
        this.$main.on('scroll', function () {
            if (!self.loading || !self.$latest) return;
            var distance = self.$main[0].scrollHeight - self.$main.scrollTop() - self.$main.height();
            self.$latest.toggleClass('NB-hidden', distance < 160);
        });
        this.restore_active_job();
        this.apply_source_languages();
        this.$el.on('click', '.NB-digest-history-open', function (e) {
            e.stopPropagation();
            self.open_history_item($(this).closest('.NB-digest-history-row').data('id'));
        });
        this.$el.on('click', '.NB-digest-history-cancel', function (e) {
            e.stopPropagation();
            self.cancel_history_item($(this).closest('.NB-digest-history-row'));
        });
        this.$el.on('click', '.NB-digest-history-retry', function (e) {
            e.stopPropagation();
            self.retry_history_item($(this).closest('.NB-digest-history-row'));
        });
        this.$el.on('click', '.NB-digest-history-delete', function (e) {
            e.stopPropagation();
            self.delete_history_item($(this).closest('.NB-digest-history-row'));
        });
        this.$el.on('click', '.NB-digest-history-refresh', function (e) {
            e.stopPropagation();
            self.open_history_item(self.history_digest_id);
        });

        this.$el.on('keydown', '.NB-digest-feed', function (e) {
            if (e.key === ' ' || e.key === 'Enter') {
                e.preventDefault();
                self.toggle_feed_click(e);
            }
        });

        this.update_foot();
        this.update_setup_range();
    },

    close: function () {
        this.stop_polling();
        this.stop_stream();
        this.stop_history_refresh();
        this.$el.remove();
    },

    // ===============
    // = Feed picker =
    // ===============

    fetch_feeds: function () {
        var self = this;
        this.$tree.empty().append($.make('div', { className: 'NB-loading' }));

        $.ajax({
            url: NEWSBLUR.URLs['ai-digest-feeds'],
            data: { hours: this.hours },
            dataType: 'json',
            success: function (payload) {
                if (!payload || payload.code !== 1) {
                    self.$tree.empty().append($.make('div', { className: 'NB-digest-empty' },
                        gettext('No subscriptions yet.')));
                    return;
                }
                self.folders = payload.folders || [];
                self.top = payload.feeds || [];
                self.loose = payload.loose || [];
                self.counts = {};
                self.totals = {};
                self.by_id = {};
                self.collect_counts(self.folders, self.top.concat(self.loose));
                self.render_tree();
                self.update_foot();
            },
            error: function () {
                self.$tree.empty().append($.make('div', { className: 'NB-digest-empty' },
                    gettext('Could not load your subscriptions.')));
            }
        });
    },

    render_tree: function () {
        var self = this;
        this.$tree.empty();

        if (!this.folders.length && !this.top.length && !this.loose.length) {
            this.$tree.append($.make('div', { className: 'NB-digest-empty' },
                gettext('No subscriptions yet.')));
            return;
        }

        _.each(this.folders, function (folder) {
            self.$tree.append(self.render_folder(folder, 0));
        });
        // Subscriptions that live at the top level of the reader, not in a folder.
        _.each(this.top, function (feed) {
            self.$tree.append(self.render_feed(feed, 0));
        });
        _.each(this.loose, function (feed) {
            self.$tree.append(self.render_feed(feed, 0));
        });
    },

    render_folder: function (folder, depth) {
        var self = this;
        var $children = $.make('div', { className: 'NB-digest-children' });
        var count = 0;

        _.each(folder.folders || [], function (child) {
            $children.append(self.render_folder(child, depth + 1));
        });
        _.each(folder.feeds || [], function (feed) {
            count += self.count_for(feed);
            $children.append(self.render_feed(feed, depth + 1));
        });

        var $folder = $.make('div', {
            className: 'NB-digest-folder' + (depth === 0 ? ' NB-open' : ''),
            'data-folder': folder.title
        }, [
            $.make('div', { className: 'NB-digest-folder-label' }, [
                $.make('span', { className: 'NB-digest-folder-caret' }, '▸'),
                $.make('input', { type: 'checkbox', className: 'NB-digest-folder-check', 'aria-label': interpolate(gettext('Include folder %(folder)s'), { folder: folder.title }, true) }),
                $.make('span', { className: 'NB-digest-folder-title' }, folder.title),
                $.make('span', { className: 'NB-digest-count' }, count || '')
            ]),
            $children
        ]);
        $folder.data('feeds', this.feed_ids_in(folder));
        return $folder;
    },

    render_feed: function (feed, depth) {
        var checked = !!this.selected[feed.id];
        var $row = $.make('div', {
            className: 'NB-digest-feed' + (checked ? ' NB-selected' : ''),
            'data-feed': feed.id,
            tabindex: 0
        }, [
            $.make('input', { type: 'checkbox', className: 'NB-digest-feed-check', checked: checked, 'aria-label': interpolate(gettext('Include %(feed)s'), { feed: feed.title || '' }, true) }),
            $.make('span', { className: 'NB-digest-feed-title' }, feed.title),
            $.make('span', { className: 'NB-digest-count' }, this.count_label(feed))
        ]);
        $row.attr('data-title', (feed.title || '').toLowerCase());
        this.describe_feed($row, feed);
        return $row;
    },

    describe_feed: function ($row, feed) {
        var count = this.count_for(feed);
        $row.attr('title', interpolate(gettext('all %(total)s stories in this window will be summarised'), {
            total: count
        }, true));
    },

    collect_counts: function (folders, loose) {
        var self = this;
        _.each(loose || [], function (feed) { self.remember(feed); });
        _.each(folders || [], function (folder) {
            _.each(folder.feeds || [], function (feed) { self.remember(feed); });
            self.collect_counts(folder.folders, []);
        });
    },

    remember: function (feed) {
        if (!feed || !feed.id) return;
        this.counts[feed.id] = feed.count || 0;
        this.totals[feed.id] = feed.total || feed.count || 0;
        this.by_id[feed.id] = feed;
    },

    feed_by_id: function (feed_id) {
        return this.by_id[feed_id] || { id: feed_id, count: this.counts[feed_id] || 0, total: this.totals[feed_id] || 0 };
    },

    selected_count: function () {
        return _.keys(this.selected).length;
    },

    feed_ids_in: function (folder) {
        var ids = [];
        var self = this;
        _.each(folder.feeds || [], function (feed) { ids.push(feed.id); });
        _.each(folder.folders || [], function (child) {
            ids = ids.concat(self.feed_ids_in(child));
        });
        return ids;
    },

    // The window is the only limit: every story a feed published in it is read, so
    // the number in the picker is the number that reaches the model.
    count_for: function (feed) {
        if (!feed) return 0;
        return feed.count || feed.total || 0;
    },

    count_label: function (feed) {
        var count = this.count_for(feed);
        return count ? String(count) : '';
    },

    refresh_counts: function () {
        var self = this;
        this.$tree.find('.NB-digest-feed').each(function () {
            var $row = $(this);
            var feed = self.feed_by_id($row.data('feed'));
            $row.find('.NB-digest-count').text(self.count_label(feed));
            self.describe_feed($row, feed);
        });
        this.$tree.find('.NB-digest-folder').each(function () {
            var $folder = $(this);
            var sum = 0;
            _.each($folder.data('feeds') || [], function (id) {
                sum += self.count_for(self.feed_by_id(id));
            });
            $folder.find('.NB-digest-folder-label > .NB-digest-count').first().text(sum || '');
        });
    },

    toggle_feed_click: function (e) {
        // The checkbox toggles itself: calling preventDefault() here makes Chrome
        // restore the old checked state after the handler, which is why clicking a
        // checkbox used to do nothing. Read the native state instead of fighting it.
        var $row = $(e.currentTarget);
        var feed_id = $row.data('feed');
        if (!feed_id) return;
        var $check = $row.find('.NB-digest-feed-check');
        var on;
        if ($(e.target).is('.NB-digest-feed-check')) {
            on = e.target.checked;
        } else {
            on = !this.selected[feed_id];
            $check.prop('checked', on);
        }
        if (on) this.selected[feed_id] = true;
        else delete this.selected[feed_id];
        $row.toggleClass('NB-selected', on);
        this.sync_folders();
        this.update_foot();
        this.save_selection();
    },

    toggle_folder_click: function (e) {
        e.preventDefault();
        var $folder = $(e.currentTarget).closest('.NB-digest-folder');
        var ids = $folder.data('feeds') || [];
        var on = !_.every(ids, function (id) { return NEWSBLUR.app.ai_digest.selected[id]; });
        var self = this;
        _.each(ids, function (id) {
            if (on) self.selected[id] = true;
            else delete self.selected[id];
        });
        this.apply_selection_to_dom();
        this.update_foot();
        this.save_selection();
    },

    apply_source_languages: function () {
        var self = this;
        this.$el.find('.NB-digest-source-language').each(function () {
            $(this).prop('checked', self.source_languages.indexOf($(this).val()) !== -1);
        });
        this.$source_languages_summary.text(this.source_languages.length
            ? this.source_languages.length + ' ' + gettext('Source languages')
            : gettext('Any source language'));
    },

    apply_selection_to_dom: function () {
        var self = this;
        this.$el.find('.NB-digest-feed').each(function () {
            var $row = $(this);
            var on = !!self.selected[$row.data('feed')];
            $row.toggleClass('NB-selected', on);
            $row.find('.NB-digest-feed-check').prop('checked', on);
        });
        this.sync_folders();
    },

    sync_folders: function () {
        var self = this;
        this.$el.find('.NB-digest-folder').each(function () {
            var $folder = $(this);
            var ids = $folder.data('feeds') || [];
            var picked = _.filter(ids, function (id) { return self.selected[id]; }).length;
            var $check = $folder.children('.NB-digest-folder-label').find('.NB-digest-folder-check');
            $check.prop('checked', ids.length > 0 && picked === ids.length);
            $check.prop('indeterminate', picked > 0 && picked < ids.length);
        });
    },

    select_all: function (on) {
        var self = this;
        this.$el.find('.NB-digest-feed:visible').each(function () {
            var id = $(this).data('feed');
            if (on) self.selected[id] = true;
            else delete self.selected[id];
        });
        this.apply_selection_to_dom();
        this.update_foot();
        this.save_selection();
    },

    filter_tree: function (needle) {
        needle = (needle || '').trim().toLowerCase();
        this.$el.find('.NB-digest-feed').each(function () {
            var $row = $(this);
            var hit = !needle || ($row.attr('data-title') || '').indexOf(needle) !== -1;
            $row.toggleClass('NB-hidden', !hit);
        });
        this.$el.find('.NB-digest-folder').each(function () {
            var $folder = $(this);
            var visible = $folder.find('.NB-digest-feed:not(.NB-hidden)').length;
            $folder.toggleClass('NB-hidden', !visible);
            if (needle) $folder.addClass('NB-open');
        });
    },

    selected_ids: function () {
        return _.map(_.keys(this.selected), function (id) { return parseInt(id, 10); });
    },

    update_setup_range: function () {
        if (!this.$setup_range) return;
        var end = new Date();
        var start = new Date(end.getTime() - (this.hours || 168) * 3600 * 1000);
        var tz = '';
        try { tz = Intl.DateTimeFormat().resolvedOptions().timeZone || ''; } catch (e) { tz = ''; }
        var pad = function (n) { return n < 10 ? '0' + n : '' + n; };
        var fmt = function (d) {
            return d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate()) +
                ' ' + pad(d.getHours()) + ':' + pad(d.getMinutes());
        };
        this.$setup_range.text(interpolate(
            gettext('Window: %(start)s – %(end)s (%(tz)s). Generation reads the feeds at that moment and does not mark stories read.'),
            { start: fmt(start), end: fmt(end), tz: tz || gettext('local time') }, true));
    },

    update_foot: function () {
        var ids = this.selected_ids();
        var total = 0;
        var self = this;
        _.each(ids, function (id) { total += self.count_for(self.feed_by_id(id)); });
        this.refresh_counts();
        this.$picker_foot_text.text(interpolate(
            gettext('%(feeds)s selected · %(stories)s stories'), { feeds: ids.length, stories: total }, true));
        this.$picker_hint.text(ids.length ? gettext('stories are checked for readable text before generation') : '');
        this.$meta.text(ids.length ? interpolate(
            gettext('%(feeds)s sources · %(stories)s stories'), { feeds: ids.length, stories: total }, true) : '');
        if (this.$setup_selected) {
            this.$setup_selected.text(ids.length
                ? this.$meta.text()
                : gettext('No sources selected yet'));
        }
        if (this.$picker_toggle) {
            var picker_label = ids.length
                ? interpolate(gettext('%(feeds)s sources · %(stories)s stories'), { feeds: ids.length, stories: total }, true)
                : gettext('Choose sources');
            this.$picker_toggle.text(picker_label);
            this.$picker_toggle.attr('aria-label', ids.length
                ? interpolate(gettext('Choose sources: %(summary)s'), { summary: picker_label }, true)
                : gettext('Choose sources'));
        }
        this.update_primary();
    },

    mode_label_for: function (depth) {
        return {
            fast: pgettext('summary mode', 'Fast overview'),
            standard: pgettext('summary mode', 'Standard'),
            detailed: pgettext('summary mode', 'Detailed')
        }[depth] || pgettext('summary mode', 'Standard');
    },

    depth_label: function () {
        return this.mode_label_for(this.depth);
    },

    update_run_meta: function () {
        if (!this.$run_meta) return;
        var ids = this.selected_ids();
        var run = this.run;
        this.$run_meta.text(interpolate(
            gettext('%(hours)s h · %(mode)s · %(feeds)s sources'),
            {
                hours: run ? run.window_hours : this.hours,
                mode: run ? run.mode_label : this.depth_label(),
                feeds: run ? run.feed_count : ids.length
            }, true));
        this.$run_meta.toggleClass('NB-hidden', !(this.loading || this.active_result));
    },

    toggle_running_settings: function () {
        if (!this.loading && !this.active_result) return;
        var open = this.$el.toggleClass('NB-digest-config-open').hasClass('NB-digest-config-open');
        this.$config_toggle.attr('aria-expanded', open ? 'true' : 'false')
            .text(open ? gettext('Hide settings') : gettext('View settings'));
        if (!open) this.$generate.focus();
    },

    set_disabled_reason: function (reason) {
        if (!this.$generate) return;
        if (this.$disabled_reason) {
            this.$disabled_reason.prop('hidden', !reason).text(reason || '');
        }
        if (reason) {
            this.$generate.attr('title', reason).attr('aria-describedby', 'NB-digest-disabled-reason');
        } else {
            this.$generate.removeAttr('title').removeAttr('aria-describedby');
        }
    },

    update_primary: function () {
        if (!this.$generate) return;
        var ids = this.selected_ids();
        var repairing = !!this.repair_parent_id;
        var theming = !!this.theme_parent_id;
        var repair_count = 0;
        var disabled_reason = '';
        if (repairing) {
            var content = (this.preview_payload && this.preview_payload.content) || {};
            repair_count = content.readable || (this.preview_payload && this.preview_payload.total) || 0;
        }
        if (!ids.length && !repairing && !this.loading && !this.theme_polling && !this.previewing) {
            disabled_reason = gettext('Select at least one subscription to preview and generate a summary.');
        }
        if (this.loading) {
            this.$generate.prop('disabled', false).text(this.cancelling ? gettext('Cancelling…') : gettext('Stop generating'));
        } else if (this.theme_polling) {
            this.$generate.prop('disabled', true).text(gettext('Generating themes…'));
        } else if (this.previewing) {
            this.$generate.prop('disabled', true).text(gettext('Previewing…'));
        } else if (this.theme_preview_token) {
            this.$generate.prop('disabled', false).text(gettext('Generate themes from saved summaries'));
        } else if (this.preview_token && this.preview_ready) {
            if (!repairing && this.preview_expired()) {
                this.$generate.prop('disabled', !ids.length).text(gettext('Preview selection'));
            } else if (!repairing && this.preview_budget_issue(this.preview_payload)) {
                disabled_reason = gettext('The current AI budget is not enough for this selection. Lower the window or select fewer sources.');
                this.$generate.prop('disabled', true).text(gettext('Budget insufficient'));
            } else if (!repairing && !this.preview_plan_valid()) {
                this.$generate.prop('disabled', !ids.length).text(gettext('Preview selection'));
            } else {
                var ready_content = (this.preview_payload && this.preview_payload.content) || {};
                var ready_stories = ready_content.sent || ready_content.readable ||
                    (this.preview_payload && this.preview_payload.total) || 0;
                var ready_sources = (this.preview_payload && this.preview_payload.feed_count) || ids.length || 0;
                this.$generate.prop('disabled', repairing ? false : !ids.length).text(repairing
                    ? interpolate(gettext('Repair %(count)s missing summaries'), { count: repair_count }, true)
                    : interpolate(ngettext(
                        'Generate %(stories)s article · %(sources)s source',
                        'Generate %(stories)s articles · %(sources)s sources', ready_stories),
                        { stories: ready_stories, sources: ready_sources }, true));
            }
        } else if (theming) {
            disabled_reason = gettext('Preview the theme update before generating it.');
            this.$generate.prop('disabled', true).text(gettext('Preview theme update'));
        } else {
            this.$generate.prop('disabled', repairing ? false : !ids.length).text(repairing
                ? gettext('Preview missing articles')
                : gettext('Preview selection'));
        }
        this.set_disabled_reason(disabled_reason);
    },

    clear_repair: function () {
        this.repair_parent_id = null;
        this.repair_parent = null;
        this.repair_child_id = null;
        if (this.repair_poll_timer) {
            clearTimeout(this.repair_poll_timer);
            this.repair_poll_timer = null;
        }
        this.repair_polling = null;
    },

    parse_server_time: function (value) {
        if (!value) return null;
        if (typeof value === 'string' && !/([zZ]|[+-]\d\d:?\d\d)$/.test(value)) {
            // Django's preview payload is UTC without an offset; Date.parse
            // would otherwise read it as local time and expire it instantly
            // for readers east of UTC.
            value += 'Z';
        }
        var parsed = new Date(value);
        return isNaN(parsed.getTime()) ? null : parsed;
    },

    preview_expired: function () {
        if (!this.preview_expires_at) return false;
        var expires = this.parse_server_time(this.preview_expires_at);
        return expires && expires.getTime() <= Date.now();
    },

    primary_action: function () {
        if (this.loading) {
            // A rapid second click on the primary button is the same action, not a cancel.
            // Once the stream has produced text, a click is a deliberate stop request:
            // the smoke flow (and a reader) can cancel right after the first token.
            if (!this.stream_buffer && this.last_generate_at && Date.now() - this.last_generate_at < 800) return;
            this.cancel_generate();
            return;
        }
        if (this.preview_token && this.preview_ready) {
            if (this.preview_expired()) {
                this.invalidate_preview();
                this.show_preview_error(gettext('Preview expired. Preview the selection again.'));
                return;
            }
            if (!this.repair_parent_id && this.preview_budget_issue(this.preview_payload)) {
                this.$preview_status.addClass('NB-error').text(this.preview_budget_issue(this.preview_payload));
                return;
            }
            if (!this.repair_parent_id && !this.preview_plan_valid()) {
                this.invalidate_preview();
                this.show_preview_error(gettext('The plan estimate is missing. Preview the selection again.'));
                return;
            }
            this.generate(false);
        } else {
            this.preview();
        }
    },

    invalidate_preview: function () {
        this.preview_epoch += 1;
        this.previewing = false;
        this.preview_token = null;
        this.preview_expires_at = null;
        this.preview_manifest_key = null;
        this.preview_ready = false;
        this.regenerate_action = false;
        this.preview_payload = null;
        this.preview_items_epoch += 1;
        if (this.preview_items_request) {
            try { this.preview_items_request.abort(); } catch (e) { /* already done */ }
            this.preview_items_request = null;
        }
        if (this.preview_items_search_timer) {
            clearTimeout(this.preview_items_search_timer);
            this.preview_items_search_timer = null;
        }
        this.preview_items = [];
        this.preview_items_page = 1;
        this.preview_items_page_count = 1;
        this.preview_items_total = 0;
        this.preview_items_loading = false;
        this.preview_prepare_job = null;
        this.preview_prepare_epoch += 1;
        if (this.preview_prepare_timer) {
            clearTimeout(this.preview_prepare_timer);
            this.preview_prepare_timer = null;
        }
        this.$preview_prepare = null;
        this.$preview_prepare_status = null;
        this.$preview_items = null;
        this.$preview_items_list = null;
        this.$preview_items_status = null;
        if (this.$preview) {
            this.$preview_content.empty();
            this.$preview.addClass('NB-hidden');
        }
        if (this.$intro && this.$active_view) this.show_new_workspace();
        this.update_primary();
    },

    sync_digest_tabs: function (mode) {
        this.$el.find('.NB-digest-tab').each(function () {
            var active = $(this).data('digest-tab') === (mode === 'history' ? 'history' : 'new');
            $(this).toggleClass('NB-active', active)
                .attr('aria-selected', active ? 'true' : 'false')
                .attr('tabindex', active ? '0' : '-1');
        });
        $('#NB-digest-main').attr('aria-labelledby', 'NB-digest-tab-' + (mode === 'history' ? 'history' : 'new'));
    },

    change_window: function ($button) {
        this.hours = parseInt($button.data('hours'), 10);
        this.$el.find('.NB-digest-window').removeClass('NB-active');
        $button.addClass('NB-active');
        this.save_selection();
        this.fetch_feeds();
        this.update_setup_range();
        if (this.preview_token || this.previewing) {
            this.invalidate_preview();
            this.$preview_content.empty();
        }
        this.show_new_workspace();
        if (this.result) this.$status.text(gettext('Window changed — generate again.'));
    },

    read_source_languages: function () {
        this.source_languages = this.$el.find('.NB-digest-source-language:checked').map(function () {
            return $(this).val();
        }).get();
        this.$source_languages_summary.text(this.source_languages.length
            ? this.source_languages.length + ' ' + gettext('Source languages')
            : gettext('Any source language'));
        this.save_selection();
    },

    clear_preview_selections: function () {
        this.preview_selected = {};
        this.preview_scope_selected = {};
    },

    save_selection: function () {
        this.clear_preview_selections();
        this.preview_until = '';
        this.invalidate_preview();
        try {
            localStorage.setItem(this.storage_key(this.STORAGE_KEY), JSON.stringify({
                feeds: this.selected_ids(),
                hours: this.hours,
                source_languages: this.source_languages
            }));
        } catch (e) { /* private mode */ }
    },

    restore_selection: function () {
        var raw;
        try { raw = localStorage.getItem(this.storage_key(this.STORAGE_KEY)); } catch (e) { raw = null; }
        if (!raw) return;
        try {
            var saved = JSON.parse(raw);
            if (saved && _.isArray(saved.feeds)) {
                var self = this;
                _.each(saved.feeds, function (id) { self.selected[id] = true; });
            }
            if (saved && saved.hours) this.hours = saved.hours;
            if (saved && _.isArray(saved.source_languages)) this.source_languages = saved.source_languages;
            else if (saved && saved.source_language && saved.source_language !== 'all') this.source_languages = [saved.source_language];
        } catch (e) { /* ignore a corrupt entry */ }
    },

    // ============
    // = Generate =
    // ============

    generate_repair: function (refresh) {
        var self = this;
        var parent_id = this.repair_parent_id;
        if (!parent_id || this.loading) return;
        if (!this.preview_token || !this.preview_ready) {
            this.preview();
            return;
        }
        if (this.preview_expired()) {
            this.invalidate_preview();
            this.show_preview_error(gettext('Preview expired. Preview the repair again.'));
            return;
        }
        var preview_token = this.preview_token;
        var idempotency_key = 'repair:' + parent_id + ':' + preview_token;
        var content = (this.preview_payload && this.preview_payload.content) || {};
        this.run_feed_count = (this.preview_payload && this.preview_payload.feed_count) || 0;
        this.run_story_count = content.readable || (this.preview_payload && this.preview_payload.total) || 0;
        this.run_window_hours = (this.preview_payload && this.preview_payload.window_hours) || this.hours;
        this.run = {
            feed_count: this.run_feed_count,
            story_count: this.run_story_count,
            window_hours: this.run_window_hours,
            depth: this.depth || 'standard',
            mode_label: gettext('Repair missing summaries'),
            language: this.language || '',
            started_at: Date.now()
        };
        this.loading = true;
        this.cancelling = false;
        this.cancel_requested = false;
        this.active_result = null;
        this.active_result_id = null;
        this.repair_child_id = null;
        this.result = null;
        this.$el.addClass('NB-digest-running').removeClass('NB-digest-config-open');
        this.update_run_meta();
        this.$intro.addClass('NB-hidden');
        this.$preview.addClass('NB-hidden');
        this.$active_view.removeClass('NB-hidden');
        this.update_primary();
        this.$status.removeClass('NB-error').text(gettext('Queuing the repair job…'));
        this.$result.empty().append($.make('div', { className: 'NB-loading' }));
        this.invalidate_preview();
        this.update_primary();
        $.ajax({
            url: NEWSBLUR.URLs['ai-digest'],
            type: 'POST',
            contentType: 'application/json',
            dataType: 'json',
            headers: {'X-CSRFToken': NEWSBLUR.csrf_token()},
            data: JSON.stringify({
                repair_parent_id: parent_id,
                preview_token: preview_token,
                idempotency_key: idempotency_key,
                refresh: !!refresh
            }),
            success: function (payload) {
                if (!self.loading || self.repair_parent_id !== parent_id) return;
                if (!payload || payload.code !== 1) {
                    self.finish_generate();
                    self.show_error(payload && payload.message, payload && payload.retry_after, payload);
                    return;
                }
                self.repair_parent_id = payload.parent_id || parent_id;
                self.repair_child_id = payload.digest_id;
                self.digest_id = payload.digest_id;
                if (payload.status === 'done') {
                    self.load_repaired_parent(self.repair_parent_id);
                    return;
                }
                if (payload.status === 'error' || payload.status === 'cancelled') {
                    self.finish_generate();
                    self.show_error(payload.message || gettext('The repair did not finish.'));
                    return;
                }
                self.poll_repair_digest(payload.digest_id, self.repair_parent_id, 0);
            },
            error: function () {
                if (!self.loading || self.repair_parent_id !== parent_id) return;
                self.finish_generate();
                self.show_error(gettext('The repair could not be generated.'));
            }
        });
    },

    poll_repair_digest: function (child_id, parent_id, failures) {
        var self = this;
        if (!this.loading || this.repair_child_id !== child_id) return;
        $.ajax({
            url: NEWSBLUR.URLs['ai-digest-detail'].replace('{digest_id}', child_id),
            type: 'GET',
            dataType: 'json',
            success: function (payload) {
                if (!self.loading || self.repair_child_id !== child_id) return;
                var digest = payload && payload.digest;
                if (!digest) {
                    self.finish_generate();
                    self.show_error(payload && payload.message);
                    return;
                }
                if (digest.status === 'error' || (digest.status === 'cancelled' && digest.status)) {
                    self.finish_generate();
                    self.show_error(digest.error || gettext('The repair did not finish.'));
                    return;
                }
                if (digest.status === 'done') {
                    self.load_repaired_parent(parent_id);
                    return;
                }
                self.show_progress(digest);
                self.repair_poll_timer = setTimeout(function () {
                    self.poll_repair_digest(child_id, parent_id, failures);
                }, 1500);
            },
            error: function () {
                if (!self.loading || self.repair_child_id !== child_id) return;
                if ((failures || 0) < 3) {
                    self.repair_poll_timer = setTimeout(function () {
                        self.poll_repair_digest(child_id, parent_id, (failures || 0) + 1);
                    }, 2500);
                    return;
                }
                self.finish_generate();
                self.show_error(gettext('Could not read the repair status.'));
            }
        });
    },

    load_repaired_parent: function (parent_id) {
        var self = this;
        $.ajax({
            url: NEWSBLUR.URLs['ai-digest-detail'].replace('{digest_id}', parent_id),
            type: 'GET',
            dataType: 'json',
            success: function (payload) {
                if (!self.loading) return;
                var digest = payload && payload.digest;
                self.finish_generate();
                if (!digest) {
                    self.show_error(payload && payload.message || gettext('Could not reload the original digest.'));
                    return;
                }
                self.clear_repair();
                self.update_primary();
                self.deliver_active_result(digest);
            },
            error: function () {
                if (!self.loading) return;
                self.finish_generate();
                self.show_error(gettext('The repair finished; reload the original digest to see it.'));
            }
        });
    },

    generate: function (refresh) {
        if (this.theme_parent_id) {
            this.generate_theme_update();
            return;
        }
        if (this.repair_parent_id) {
            this.generate_repair(refresh);
            return;
        }
        var ids = this.selected_ids();
        if (!ids.length || this.loading) return;
        if (!this.preview_token || !this.preview_ready) {
            this.preview();
            return;
        }
        var explicit_regenerate = !!refresh || this.regenerate_action;
        this.regenerate_action = false;

        if (this.mode === 'history') this.set_mode('new');
        this.run_feed_count = ids.length;
        this.run_window_hours = this.hours;
        this.run_story_count = (this.preview_payload && this.preview_payload.content &&
            this.preview_payload.content.sent) ||
            (this.preview_payload && this.preview_payload.total) || 0;
        this.run = {
            feed_count: this.run_feed_count,
            story_count: this.run_story_count,
            window_hours: this.run_window_hours,
            depth: this.depth || 'standard',
            mode_label: this.depth_label(),
            language: this.language || '',
            started_at: Date.now()
        };
        this.loading = true;
        this.last_generate_at = Date.now();
        this.reconnect_attempts = 0;
        this.cancelling = false;
        this.cancel_requested = false;
        this.active_result = null;
        this.active_result_id = null;
        this.digest_id = null;
        this.result = null;
        this.$el.addClass('NB-digest-running').removeClass('NB-digest-config-open');
        this.update_run_meta();
        this.finished = false;
        this.last_seq = 0;
        this.stream_buffer = '';
        // The same frozen selection and parameters reuse one logical job, so a
        // double click, a reconnect or a reload cannot start a second paid run.
        // An explicit regenerate asks for a fresh independent action id instead.
        this.client_job_id = explicit_regenerate ? this.new_client_job_id() : this.stable_action_id(ids);
        this.save_active_job();
        if (this.$intro) this.$intro.addClass('NB-hidden');
        this.$preview.addClass('NB-hidden');
        this.$active_view.removeClass('NB-hidden');
        this.update_primary();
        this.$status.removeClass('NB-error').text(gettext('Accepted — waiting for the worker…'));
        this.$result.empty();
        this.render_stream_shell();

        var preview_options = (this.preview_payload && this.preview_payload.options) || {};
        var preview_scope = preview_options.scope || this.preview_scope || 'all';
        var preview_selected_hashes = preview_options.selected_story_hashes ||
            (preview_scope === 'selected' ? _.keys(this.preview_scope_selected || {}) : []);
        this.stream_digest({
            feed_ids: ids,
            window_hours: this.hours,
            options: {
                unread_only: false, per_feed: 0, max_stories: 0,
                language: this.language || '',
                depth: this.depth || 'standard',
                source_languages: this.source_languages || [],
                scope: preview_scope,
                selected_story_hashes: preview_selected_hashes
            },
            refresh: explicit_regenerate,
            preview_token: this.preview_token,
            client_job_id: this.client_job_id
        });
        // A preview token is single-use. Clear the visible snapshot as soon as
        // the request is sent so a finished/failed run cannot reuse it.
        this.invalidate_preview();
    },

    new_client_job_id: function () {
        if (window.crypto && window.crypto.randomUUID) return window.crypto.randomUUID();
        return 'digest-' + Date.now() + '-' + Math.random().toString(36).slice(2, 12);
    },

    hash_text: function (text, seed) {
        var hash = seed >>> 0;
        for (var i = 0; i < text.length; i++) {
            hash ^= text.charCodeAt(i);
            hash = Math.imul(hash, 16777619) >>> 0;
        }
        return ('00000000' + hash.toString(16)).slice(-8);
    },

    stable_action_id: function (ids) {
        // Deterministic from the frozen preview: same owner + manifest/fingerprint
        // + language + model/parameter version -> same logical job id.
        var preview = this.preview_payload || {};
        var estimate = preview.estimate || {};
        var preview_options = preview.options || {};
        var scope = preview_options.scope || this.preview_scope || 'all';
        var selected = preview_options.selected_story_hashes ||
            (scope === 'selected' ? _.keys(this.preview_scope_selected || {}) : []);
        var identity = JSON.stringify({
            v: 1,
            user: (NEWSBLUR.Globals && NEWSBLUR.Globals.user_id) || 'anonymous',
            manifest: this.preview_manifest_key || preview.manifest_key || '',
            planned_ids_hash: estimate.planned_ids_hash || '',
            prompt_version: estimate.prompt_version || '',
            language: this.language || '',
            output_language: preview.output_language || '',
            depth: this.depth || 'standard',
            scope: scope,
            selected: (selected || []).slice().sort(),
            source_languages: (this.source_languages || []).slice().sort(),
            output_limit: preview.output_limit || 0,
            calls: estimate.calls || 0,
            input_chars: estimate.input_chars || 0,
            estimated_tokens: estimate.estimated_tokens || 0,
            feeds: (ids || []).slice().sort(),
            window_hours: this.hours
        });
        return 'digest-' + this.hash_text(identity, 2166136261) +
            this.hash_text(identity, 2246822519);
    },

    ACTIVE_JOB_KEY: 'nb-digest-active-job',

    save_active_job: function () {
        try {
            localStorage.setItem(this.storage_key(this.ACTIVE_JOB_KEY), JSON.stringify({
                digest_id: this.digest_id,
                client_job_id: this.client_job_id,
                last_seq: this.last_seq,
                run: this.run
            }));
        } catch (e) { /* private mode */ }
    },

    clear_active_job: function () {
        try { localStorage.removeItem(this.storage_key(this.ACTIVE_JOB_KEY)); } catch (e) { /* private mode */ }
    },

    restore_active_job: function () {
        var raw = null;
        try { raw = localStorage.getItem(this.storage_key(this.ACTIVE_JOB_KEY)); } catch (e) { raw = null; }
        if (!raw) return;
        try {
            var saved = JSON.parse(raw);
            if (!saved || (!saved.digest_id && !saved.client_job_id)) return;
            var self = this;
            this.loading = true;
            this.client_job_id = saved.client_job_id || null;
            this.digest_id = saved.digest_id || null;
            // A reload rebuilds from an empty stream. Replaying from the old
            // cursor would skip every delta before it; after=0 (or the server's
            // snapshot reset) is the only lossless resume.
            this.last_seq = 0;
            this.run = saved.run || null;
            this.run_feed_count = (this.run && this.run.feed_count) || 0;
            this.run_story_count = (this.run && this.run.story_count) || 0;
            this.run_window_hours = (this.run && this.run.window_hours) || 0;
            this.reconnect_attempts = 0;
            this.finished = false;
            this.stream_buffer = '';
            this.update_primary();
            this.$el.addClass('NB-digest-has-result');
            this.$intro.addClass('NB-hidden');
            this.$preview.addClass('NB-hidden');
            this.$active_view.removeClass('NB-hidden');
            this.update_run_meta();
            this.$status.removeClass('NB-error').text(gettext('Resuming the background digest…'));
            this.$result.empty();
            this.render_stream_shell();
            if (this.digest_id) {
                this.connect_events();
            } else {
                this.reconnect_timer = setTimeout(function () { self.resume_by_client_id(); }, 300);
            }
        } catch (e) { /* ignore corrupt state */ }
    },

    resume_by_client_id: function () {
        var self = this;
        if (!this.loading || !this.client_job_id) return;
        this.stream_epoch += 1;
        var epoch = this.stream_epoch;
        fetch(NEWSBLUR.URLs['ai-digest-stream'], {
            method: 'POST',
            credentials: 'same-origin',
            headers: {
                'Content-Type': 'application/json',
                'X-CSRFToken': NEWSBLUR.csrf_token()
            },
            body: JSON.stringify({ client_job_id: this.client_job_id })
        }).then(function (response) {
            if (!response.ok || !response.body) throw new Error('stream unavailable');
            return self.read_stream(response, function (event) {
                if (epoch !== self.stream_epoch) return;
                self.handle_stream_event(event);
            });
        }).then(function () {
            if (epoch === self.stream_epoch) self.on_stream_lost();
        }).catch(function (error) {
            if (error && error.name === 'AbortError') return;
            if (epoch === self.stream_epoch) self.on_stream_lost();
        });
    },

    render_intro: function () {
        return $.make('section', { className: 'NB-digest-intro' }, [
            $.make('p', { className: 'NB-app-kicker' }, gettext('AI digest workspace')),
            $.make('h2', {}, gettext('Build a brief from your subscriptions')),
            $.make('p', { className: 'NB-digest-intro-lede' },
                gettext('Choose sources in the source panel, pick a time window, then preview what the model would read before you spend a request.')),
            $.make('ol', { className: 'NB-digest-steps' }, [
                $.make('li', {}, gettext('Select sources and a time window.')),
                $.make('li', {}, gettext('Preview counts, languages and the complete list of articles the model would read.')),
                $.make('li', {}, gettext('Generate the brief and open any source it cites.'))
            ])
        ]);
    },

    show_intro: function () {
        if (this.$preview) this.$preview.addClass('NB-hidden');
        if (this.$active_view) this.$active_view.addClass('NB-hidden');
        if (this.$intro) this.$intro.removeClass('NB-hidden');
    },

    preview: function () {
        var self = this;
        var repairing = !!this.repair_parent_id;
        var ids = repairing ? [] : (this.preview_ids_override || this.selected_ids());
        this.preview_ids_override = null;
        if ((!repairing && !ids.length) || this.loading || this.previewing) return;
        var regenerate = this.regenerate_action;
        this.regenerate_action = false;
        if (this.mode === 'history') this.set_mode('new');
        if (!repairing) this.clear_theme();
        this.invalidate_preview();
        var epoch = this.preview_epoch;
        var key = this.config_key(ids);
        var until = this.preview_until || '';
        this.preview_until = '';
        if (!repairing && this.preview_scope === 'selected' && !_.keys(this.preview_scope_selected || {}).length) {
            this.show_no_selection(gettext('Select at least one article for this digest, or choose all stories in the window.'));
            return;
        }
        var request_body = repairing ? {
            repair_parent_id: this.repair_parent_id
        } : {
            feed_ids: ids,
            window_hours: this.hours,
            until: until || undefined,
            options: {
                unread_only: false, per_feed: 0, max_stories: 0,
                language: this.language || '', depth: this.depth || 'standard',
                source_languages: this.source_languages || [],
                scope: this.preview_scope || 'all',
                selected_story_hashes: this.preview_scope === 'selected'
                    ? _.keys(this.preview_scope_selected || {}) : []
            }
        };
        this.previewing = true;
        this.$el.removeClass('NB-digest-has-result');
        this.update_primary();
        this.$intro.addClass('NB-hidden');
        this.$active_view.addClass('NB-hidden');
        this.$preview.removeClass('NB-hidden');
        this.$preview_content.empty();
        this.$preview_status.removeClass('NB-error').text(gettext('Checking the selection…'));
        $.ajax({
            url: NEWSBLUR.URLs['ai-digest-preview'],
            type: 'POST',
            contentType: 'application/json',
            dataType: 'json',
            headers: {'X-CSRFToken': NEWSBLUR.csrf_token()},
            data: JSON.stringify(request_body),
            success: function (payload) {
                if (epoch !== self.preview_epoch) return;
                self.previewing = false;
                if (payload && payload.code === 1 && payload.nothing_to_repair) {
                    self.show_preview_error(payload.message || gettext('This digest is already complete.'));
                    self.clear_repair();
                    self.update_primary();
                    return;
                }
                if (!payload || payload.code !== 1) {
                    self.update_primary();
                    if (payload && payload.error_code === 'selected_empty') {
                        self.show_no_selection(payload.message);
                        return;
                    }
                    if (payload && payload.state) {
                        self.$preview_status.removeClass('NB-error').text(gettext('Nothing to summarise.'));
                        self.render_preview({
                            state: payload.state,
                            state_message: payload.message,
                            total: 0,
                            feed_count: 0,
                            content: payload.content || {},
                            by_language: {},
                            sample: []
                        });
                        return;
                    }
                    self.show_preview_error(payload && payload.message);
                    return;
                }
                self.preview_token = payload.preview_token || null;
                self.preview_expires_at = payload.preview_expires_at || null;
                self.preview_manifest_key = payload.preview_manifest_key || null;
                self.preview_ready = payload.state === 'normal_multi' || payload.state === 'one_valid_story' ||
                    !!(payload.preview_token && payload.content && payload.content.matched > 0);
                self.preview_payload = payload;
                self.regenerate_action = regenerate && !repairing;
                self.$preview_status.removeClass('NB-error').text(gettext('Preview only — no AI request was made.'));
                self.render_preview(payload);
                self.update_primary();
            },
            error: function () {
                if (epoch !== self.preview_epoch) return;
                self.previewing = false;
                self.update_primary();
                self.show_preview_error(gettext('Preview failed.'));
            }
        });
    },

    preview_budget_issue: function (payload) {
        payload = payload || {};
        var campaign = payload.campaign || {};
        if (campaign.unavailable) {
            return gettext('Budget status is unavailable. Preview the selection again before generating.');
        }
        var limits = campaign.limits || {};
        var estimate = payload.estimate || {};
        var issues = [];
        if (limits.jobs > 0 && (campaign.jobs || 0) >= limits.jobs) {
            issues.push(gettext('the job limit is reached'));
        }
        if (limits.attempts > 0 && (campaign.attempts || 0) + (estimate.calls || 0) > limits.attempts) {
            issues.push(gettext('the estimate exceeds the remaining attempt budget'));
        }
        if (limits.tokens > 0 && (campaign.tokens || 0) + (estimate.estimated_tokens || 0) > limits.tokens) {
            issues.push(gettext('the estimate exceeds the remaining token budget'));
        }
        if (!issues.length) return null;
        return interpolate(gettext('Budget insufficient for this preview: %(reasons)s. Reduce the selection and preview again.'),
            { reasons: issues.join('; ') }, true);
    },

    preview_plan_valid: function () {
        if (!this.preview_token || !this.preview_ready) return false;
        if (this.preview_expired()) return false;
        var estimate = (this.preview_payload && this.preview_payload.estimate) || {};
        if (typeof estimate.calls !== 'number' || estimate.calls <= 0) return false;
        if (typeof estimate.estimated_tokens !== 'number' || estimate.estimated_tokens < 0) return false;
        return true;
    },

    render_plan_strip: function (payload) {
        var content = payload.content || {};
        var estimate = payload.estimate || {};
        var matched = content.window_matched != null ? content.window_matched :
            (content.matched != null ? content.matched : (payload.total || 0));
        var selected = content.sent != null ? content.sent :
            (content.readable != null ? content.readable : (payload.total || 0));
        var sources = payload.feed_count || (payload.feed_ids || []).length || 0;
        var not_processed = Math.max(0, matched - selected);
        var calls = estimate.calls || 0;
        var tokens = estimate.estimated_tokens != null ? estimate.estimated_tokens : (payload.estimated_tokens || 0);
        var has_estimate = typeof estimate.calls === 'number' && estimate.calls > 0 &&
            typeof estimate.estimated_tokens === 'number';
        var budget_issue = this.preview_budget_issue(payload);
        var state = has_estimate ? 'ready' : 'unestimated';
        if (budget_issue) state = 'budget';
        if (this.preview_expired()) state = 'expired';
        var stories_text = selected === 1 ? gettext('1 article') :
            interpolate(gettext('%(count)s articles'), { count: selected }, true);
        var sources_text = sources === 1 ? gettext('1 source') :
            interpolate(gettext('%(count)s sources'), { count: sources }, true);
        var selected_text = interpolate(gettext('Selected %(stories)s/%(sources)s'),
            { stories: stories_text, sources: sources_text }, true);
        var calls_text = calls === 1 ? gettext('Est. 1 request') :
            interpolate(gettext('Est. %(count)s requests'), { count: calls }, true);
        var $strip = $.make('div', {
            className: 'NB-digest-plan-strip',
            'data-plan-state': state,
            'data-matched': matched,
            'data-selected': selected,
            'data-sources': sources,
            'data-not-processed': not_processed,
            'data-calls': calls,
            'data-tokens': tokens,
            'data-fingerprint': this.stable_action_id(this.selected_ids())
        }, [
            $.make('span', { className: 'NB-digest-plan-matched' },
                interpolate(gettext('Matched %(count)s'), { count: matched }, true)),
            $.make('span', { className: 'NB-digest-plan-selected' }, selected_text),
            $.make('span', { className: 'NB-digest-plan-skipped' },
                interpolate(gettext('Not processed %(count)s'), { count: not_processed }, true)),
            $.make('span', { className: 'NB-digest-plan-calls' }, calls_text),
            $.make('span', { className: 'NB-digest-plan-tokens' },
                interpolate(gettext('~%(tokens)s tokens'), { tokens: tokens }, true))
        ]);
        if (budget_issue) {
            $strip.append($.make('span', { className: 'NB-digest-plan-budget' }, budget_issue));
        }
        return $strip;
    },

    digest_ledger: function (payload) {
        var options = (payload && payload.options) || {};
        var ledger = options.ledger;
        if (!ledger || typeof ledger !== 'object' || Array.isArray(ledger)) return null;
        return ledger;
    },

    receipt_numbers: function (payload) {
        var ledger = this.digest_ledger(payload);
        var result = { ledger: ledger, has_ledger: !!ledger };
        if (!ledger) return result;
        var count = function (value) {
            var number = parseInt(value, 10);
            return isNaN(number) ? 0 : number;
        };
        var actual = ledger.actual || {};
        var attempts = ledger.attempts || [];
        var tokens = ledger.tokens || {};
        var usage = tokens.usage_counts || {};
        var reported = tokens.reported || {};
        var provider_estimated = tokens.provider_estimated || {};
        var reported_count = usage.reported != null ? count(usage.reported) :
            _.filter(attempts, function (attempt) {
                return attempt && attempt.usage_source === 'provider';
            }).length;
        var estimated_count = usage.estimated != null ? count(usage.estimated) :
            _.filter(attempts, function (attempt) {
                return attempt && attempt.usage_source === 'estimated';
            }).length;
        var unknown_count = usage.unknown != null ? count(usage.unknown) :
            Math.max(0, attempts.length - reported_count - estimated_count);
        var attempt_count = actual.attempts != null ? count(actual.attempts) : attempts.length;
        var cache_hit = !!ledger.cache_hit;
        var reported_known = reported_count > 0 || (cache_hit && attempt_count === 0);
        result.actual = actual;
        result.attempts = attempts;
        result.tokens = tokens;
        result.reported = reported;
        result.provider_estimated = provider_estimated;
        result.actual_requests = attempt_count;
        result.reported_count = reported_count;
        result.estimated_count = estimated_count;
        result.unknown_count = unknown_count;
        result.reported_known = reported_known;
        result.reported_total = reported_known ? count(reported.total) : null;
        result.cache_hit = cache_hit;
        result.unknown_cost = !!tokens.unknown_cost;
        result.plan = ledger.plan || {};
        result.plan_calls = result.plan.calls != null ? count(result.plan.calls) : null;
        result.plan_tokens = tokens.plan_estimated != null ? count(tokens.plan_estimated) :
            (result.plan.estimated_tokens != null ? count(result.plan.estimated_tokens) : null);
        result.model = ledger.model || {};
        return result;
    },

    // R57: trace identifiers stay useful for support without pasting a whole
    // provider/run id into a screenshot or an exported digest.
    mask_trace_id: function (value) {
        var text = String(value == null ? '' : value);
        if (!text) return '—';
        if (text.length <= 10) return text;
        return text.slice(0, 6) + '…' + text.slice(-4);
    },

    digest_phase_label: function (phase) {
        var labels = {
            single: pgettext('digest attempt phase', 'single'),
            map: pgettext('digest attempt phase', 'map'),
            merge: pgettext('digest attempt phase', 'merge'),
            theme: pgettext('digest attempt phase', 'theme'),
            other: pgettext('digest attempt phase', 'other'),
            unknown: pgettext('digest attempt phase', 'unknown')
        };
        return labels[phase] || phase || gettext('unknown');
    },

    digest_attempt_status_label: function (status) {
        var labels = {
            ok: pgettext('digest attempt status', 'ok'),
            http_error: pgettext('digest attempt status', 'http_error'),
            transport_error: pgettext('digest attempt status', 'transport_error'),
            parse_error: pgettext('digest attempt status', 'parse_error'),
            unknown: pgettext('digest attempt status', 'unknown')
        };
        return labels[status] || status || gettext('unknown');
    },

    digest_usage_source_label: function (source) {
        var labels = {
            provider: pgettext('digest usage source', 'provider'),
            estimated: pgettext('digest usage source', 'estimated'),
            unknown: pgettext('digest usage source', 'unknown')
        };
        return labels[source] || source || gettext('unknown');
    },

    digest_receipt_status_label: function (status) {
        var labels = {
            done: pgettext('digest receipt status', 'done'),
            error: pgettext('digest receipt status', 'error'),
            cancelled: pgettext('digest receipt status', 'cancelled'),
            unknown: pgettext('digest receipt status', 'unknown')
        };
        return labels[status] || status || gettext('unknown');
    },

    receipt_summary_text: function (payload) {
        var numbers = this.receipt_numbers(payload);
        if (!numbers.has_ledger) return '';
        var info = this.status_info(payload || {});
        var coverage = (payload && payload.coverage) || {};
        var total = coverage.scope_total != null ? coverage.scope_total :
            (coverage.matched != null ? coverage.matched : ((payload && payload.story_count) || 0));
        var done = coverage.valid != null ? coverage.valid : ((payload && payload.story_count) || 0);
        return [
            interpolate(gettext('%(status)s %(done)s/%(total)s articles'),
                { status: info.label, done: done, total: total }, true),
            interpolate(gettext('Actual %(requests)s requests'),
                { requests: numbers.actual_requests }, true),
            numbers.reported_known
                ? interpolate(gettext('%(tokens)s tokens'), { tokens: numbers.reported_total }, true)
                : gettext('tokens unknown')
        ].join(' · ');
    },

    receipt_cost_text: function (payload) {
        var numbers = this.receipt_numbers(payload);
        if (!numbers.has_ledger) return '';
        var text = gettext('Cost unknown — token counts are not a currency price.');
        if (numbers.unknown_cost) {
            text += ' ' + gettext('Some usage was not reported; the provider invoice may include charges not shown here.');
        }
        return text;
    },

    receipt_coverage_text: function (payload) {
        var cov = (payload && payload.coverage) || {};
        if (cov.matched == null && cov.scope_total == null) return gettext('not recorded');
        var total = cov.scope_total != null ? cov.scope_total : (cov.matched || 0);
        var parts = [interpolate(gettext('%(valid)s of %(total)s summarized'),
            { valid: cov.valid || 0, total: total }, true)];
        if (cov.submitted != null) {
            parts.push(interpolate(gettext('%(submitted)s submitted'), { submitted: cov.submitted }, true));
        }
        if (cov.not_requested != null) {
            parts.push(interpolate(gettext('%(count)s not requested'), { count: cov.not_requested }, true));
        }
        if (cov.content_missing) {
            parts.push(interpolate(gettext('%(count)s without article text'), { count: cov.content_missing }, true));
        }
        if (cov.failed) {
            parts.push(interpolate(gettext('%(count)s failed'), { count: cov.failed }, true));
        }
        if (cov.missing) {
            parts.push(interpolate(gettext('%(count)s missing'), { count: cov.missing }, true));
        }
        if (cov.themes != null) {
            parts.push(interpolate(gettext('%(count)s themes'), { count: cov.themes }, true));
        }
        return parts.join(' · ');
    },

    receipt_detail_lines: function (payload) {
        var self = this;
        var numbers = this.receipt_numbers(payload);
        var lines = [];
        if (!numbers.has_ledger) return lines;
        var ledger = numbers.ledger;
        var actual = numbers.actual;
        var tokens = numbers.tokens;
        var plan_text = (numbers.plan_calls != null || numbers.plan_tokens != null)
            ? interpolate(gettext('%(calls)s requests · %(tokens)s tokens'), {
                calls: numbers.plan_calls != null ? numbers.plan_calls : '—',
                tokens: numbers.plan_tokens != null ? numbers.plan_tokens : '—'
            }, true)
            : gettext('not recorded');
        lines.push(interpolate(gettext('Plan estimate: %(plan)s'), { plan: plan_text }, true));
        if (numbers.reported_known) {
            lines.push(interpolate(gettext('Provider-reported tokens: %(total)s (prompt %(prompt)s · completion %(completion)s · reasoning %(reasoning)s)'), {
                total: numbers.reported_total,
                prompt: numbers.reported.prompt || 0,
                completion: numbers.reported.completion || 0,
                reasoning: numbers.reported.reasoning || 0
            }, true));
        } else {
            lines.push(gettext('Provider-reported tokens: unknown — no usage report was recorded.'));
        }
        lines.push(numbers.cache_hit
            ? gettext('Cache hit: yes — no provider request was made.')
            : gettext('Cache hit: no.'));
        lines.push(interpolate(gettext('Attempts by usage source: reported %(reported)s · estimated %(estimated)s · unreported %(unknown)s'), {
            reported: numbers.reported_count,
            estimated: numbers.estimated_count,
            unknown: numbers.unknown_count
        }, true));
        lines.push(interpolate(gettext('Provider-estimated tokens: %(total)s (prompt %(prompt)s · completion %(completion)s · reasoning %(reasoning)s)'), {
            total: numbers.provider_estimated.total || 0,
            prompt: numbers.provider_estimated.prompt || 0,
            completion: numbers.provider_estimated.completion || 0,
            reasoning: numbers.provider_estimated.reasoning || 0
        }, true));
        var phase_parts = [];
        _.each(['single', 'map', 'merge', 'theme', 'other'], function (phase) {
            phase_parts.push(self.digest_phase_label(phase) + ' ' + (actual[phase] || 0));
        });
        lines.push(interpolate(gettext('Distinct provider attempts: %(attempts)s (%(phases)s; summary and chunk are subsets, not extra requests)'), {
            attempts: numbers.actual_requests,
            phases: phase_parts.join(' · ')
        }, true));
        lines.push(interpolate(gettext('Receipt status: %(status)s'),
            { status: this.digest_receipt_status_label(ledger.status) }, true));
        lines.push(interpolate(gettext('Coverage: %(coverage)s'),
            { coverage: this.receipt_coverage_text(payload) }, true));
        var audit = payload && payload.options && payload.options.citation_audit;
        if (audit) {
            lines.push(interpolate(gettext('Citations: %(occurrences)s occurrences · %(unique)s unique articles'), {
                occurrences: audit.occurrence_count || 0,
                unique: audit.unique_story_count || 0
            }, true));
        } else {
            lines.push(gettext('Citations: not recorded.'));
        }
        var budget = ledger.budget || {};
        var budget_parts = [];
        budget_parts.push(interpolate(gettext('%(count)s reserved (%(tokens)s tokens)'), {
            count: budget.reserve_count || 0, tokens: budget.reserve_tokens || 0
        }, true));
        budget_parts.push(interpolate(gettext('%(count)s settled (reserved %(reserved)s → actual %(actual)s tokens)'), {
            count: budget.settle_count || 0,
            reserved: budget.settle_tokens || 0,
            actual: budget.settle_actual_tokens || 0
        }, true));
        budget_parts.push(interpolate(gettext('%(count)s released (%(tokens)s tokens)'), {
            count: budget.release_count || 0, tokens: budget.release_tokens || 0
        }, true));
        budget_parts.push(interpolate(gettext('%(count)s denied'), { count: budget.deny_count || 0 }, true));
        budget_parts.push(interpolate(gettext('%(count)s unavailable'), { count: budget.unavailable_count || 0 }, true));
        budget_parts.push(interpolate(gettext('%(count)s unknown (%(tokens)s tokens)'), {
            count: budget.unknown_count || 0, tokens: budget.unknown_tokens || 0
        }, true));
        lines.push(interpolate(gettext('Budget: %(events)s'), { events: budget_parts.join(' · ') }, true));
        lines.push(interpolate(gettext('Receipt: run %(run)s · job #%(job)s · owner scope %(owner)s'), {
            run: ledger.run_id || 'unknown',
            job: ledger.logical_job_id != null ? ledger.logical_job_id : 'unknown',
            owner: ledger.owner_scope || 'unknown'
        }, true));
        var trace_attempts = _.map(_.first(numbers.attempts, 6), function (attempt) {
            return self.mask_trace_id(attempt && attempt.attempt_id);
        });
        var trace_text = trace_attempts.length ? trace_attempts.join(', ') : '—';
        if (numbers.attempts.length > 6) {
            trace_text += ' ' + interpolate(gettext('+%(count)s more'), {
                count: numbers.attempts.length - 6
            }, true);
        }
        lines.push(interpolate(gettext('Trace IDs: %(run)s (run) · %(attempts)s (attempts)'), {
            run: self.mask_trace_id(ledger.run_id),
            attempts: trace_text
        }, true));
        if (numbers.model && (numbers.model.name || numbers.model.prompt_version)) {
            lines.push(interpolate(gettext('Receipt model: %(model)s (prompt %(prompt)s)'), {
                model: numbers.model.name || 'unknown',
                prompt: numbers.model.prompt_version || 'unknown'
            }, true));
        }
        return lines;
    },

    render_receipt: function (payload) {
        var self = this;
        var numbers = this.receipt_numbers(payload);
        var info = this.status_info(payload || {});
        if (!numbers.has_ledger) {
            var pending = info.status === 'pending' || info.status === 'running' || info.status === 'cancelling';
            var missing_children = [];
            if (payload && (payload.digest_mode === 'legacy' ||
                (!payload.items && (payload.schema_version || 1) < 2))) {
                missing_children.push($.make('strong', {
                    className: 'NB-digest-receipt-legacy-label'
                }, gettext('Legacy — usage not recorded')));
            }
            missing_children.push(
                $.make('strong', { className: 'NB-digest-receipt-headline' }, pending
                    ? gettext('Usage will be recorded when this run finishes.')
                    : gettext('No usage was recorded for this run.')),
                $.make('span', { className: 'NB-digest-receipt-note' }, pending
                    ? gettext('Usage will appear here when the run finishes.')
                    : gettext('The saved result and coverage below are still available.'))
            );
            return $.make('section', {
                className: 'NB-digest-receipt NB-digest-receipt-missing',
                'data-has-ledger': 'false',
                'data-digest-id': (payload && payload.id) || '',
                'data-run-id': ''
            }, missing_children);
        }
        var $details = $.make('div', { className: 'NB-digest-receipt-body' });
        _.each(this.receipt_detail_lines(payload), function (line) {
            $details.append($.make('div', { className: 'NB-digest-receipt-line' }, line));
        });
        var attempts = numbers.attempts || [];
        if (attempts.length) {
            var $attempt_list = $.make('ol', { className: 'NB-digest-receipt-attempts' });
            _.each(attempts, function (attempt) {
                var attempt_tokens = attempt.tokens || {};
                var parts = [
                    self.digest_phase_label(attempt.phase),
                    self.digest_attempt_status_label(attempt.status),
                    attempt.http_status != null ? 'HTTP ' + attempt.http_status : '',
                    self.digest_usage_source_label(attempt.usage_source),
                    attempt_tokens.total != null
                        ? interpolate(gettext('%(tokens)s tokens'), { tokens: attempt_tokens.total }, true)
                        : gettext('tokens unknown')
                ];
                $attempt_list.append($.make('li', {},
                    _.filter(parts, function (part) { return !!part; }).join(' · ')));
            });
            $details.append($.make('div', { className: 'NB-digest-receipt-attempts-wrap' }, [
                $.make('div', { className: 'NB-digest-receipt-subhead' }, gettext('Provider attempts')),
                $attempt_list
            ]));
        }
        return $.make('section', {
            className: 'NB-digest-receipt',
            'data-has-ledger': 'true',
            'data-digest-id': (payload && payload.id) || '',
            'data-run-id': numbers.ledger.run_id || '',
            'data-logical-job-id': numbers.ledger.logical_job_id != null ? numbers.ledger.logical_job_id : '',
            'data-owner-scope': numbers.ledger.owner_scope || '',
            'data-actual-requests': numbers.actual_requests,
            'data-reported-tokens': numbers.reported_known ? numbers.reported_total : '',
            'data-cache-hit': numbers.cache_hit ? 'true' : 'false',
            'data-unknown-cost': numbers.unknown_cost ? 'true' : 'false'
        }, [
            $.make('div', { className: 'NB-digest-receipt-head' }, [
                $.make('strong', { className: 'NB-digest-receipt-headline' }, this.receipt_summary_text(payload)),
                $.make('span', { className: 'NB-digest-receipt-cost' }, this.receipt_cost_text(payload))
            ]),
            $.make('details', { className: 'NB-digest-receipt-details' }, [
                $.make('summary', {}, gettext('Usage details')),
                $details
            ])
        ]);
    },

    receipt_markdown_lines: function (payload) {
        var numbers = this.receipt_numbers(payload);
        if (!numbers.has_ledger) {
            var info = this.status_info(payload || {});
            var pending = info.status === 'pending' || info.status === 'running' || info.status === 'cancelling';
            return ['**' + gettext('Usage') + ':** ' + (pending
                ? gettext('Usage will be recorded when this run finishes.')
                : gettext('No usage was recorded for this run.'))];
        }
        var lines = ['**' + gettext('Usage') + ':** ' + this.receipt_summary_text(payload)];
        _.each(this.receipt_detail_lines(payload), function (line) {
            lines.push('- ' + line);
        });
        lines.push('- ' + this.receipt_cost_text(payload));
        return lines;
    },

    history_receipt_text: function (row, status) {
        var terminal = status === 'done' || status === 'error' || status === 'cancelled';
        if (row && row.has_ledger && row.ledger_summary) {
            var summary = row.ledger_summary;
            if (summary.cache_hit && !summary.actual_requests) {
                return gettext('Cache hit · 0 requests');
            }
            var parts = [interpolate(gettext('Actual %(requests)s requests'),
                { requests: summary.actual_requests || 0 }, true)];
            if (summary.reported_known && summary.reported_tokens != null) {
                parts.push(interpolate(gettext('%(tokens)s tokens'),
                    { tokens: summary.reported_tokens }, true));
            } else {
                parts.push(gettext('tokens unknown'));
            }
            return parts.join(' · ');
        }
        if (terminal) {
            if (row && row.digest_mode === 'legacy') return gettext('Legacy — usage not recorded');
            return gettext('No usage recorded');
        }
        return gettext('Usage pending');
    },

    result_coverage_numbers: function (payload) {
        var cov = (payload && payload.coverage) || {};
        var count = function (value) {
            if (value === null || value === undefined || value === '') return null;
            var number = parseInt(value, 10);
            return isNaN(number) ? null : number;
        };
        var story_count = count(payload && payload.story_count);
        var matched = count(cov.matched);
        if (matched == null) matched = story_count;
        var sent = count(cov.sent);
        if (sent == null) sent = count(cov.submitted);
        var selected = count(cov.selected);
        // Older payloads only have submitted: the sent count is the best
        // available denominator for what was selected for the model.
        if (selected == null) selected = sent;
        var readable = count(cov.readable);
        if (readable == null) readable = count(cov.eligible);
        var valid = count(cov.valid);
        var processed = count(cov.processed);
        if (processed == null) processed = valid;
        var skipped = count(cov.skipped);
        if (skipped == null && matched != null && selected != null) {
            skipped = Math.max(matched - selected, 0);
        }
        var omitted = count(cov.omitted);
        if (omitted == null && selected != null && sent != null) {
            omitted = Math.max(selected - sent, 0);
        }
        var total = count(cov.scope_total);
        if (total == null) total = matched;
        // "Summarized x/y" uses what was actually sent to the model as the
        // denominator; selected-but-unsent stays visible as "Not sent".
        var header_total = sent != null ? sent : (selected != null ? selected : total);
        var gaps = (count(cov.missing) || 0) + (count(cov.failed) || 0);
        return {
            matched: matched,
            selected: selected,
            readable: readable,
            sent: sent,
            processed: processed,
            valid: valid,
            total: total,
            header_total: header_total,
            skipped: skipped,
            omitted: omitted,
            truncated: count(cov.truncated),
            gaps: gaps,
            has_coverage: cov.matched != null || cov.scope_total != null
        };
    },

    // R57-C01: the result header states the real denominators in one line.
    // It never replaces the detailed coverage panel; it only makes sure that
    // "1/1 summarized" cannot hide three matched-but-unselected articles.
    render_result_header: function (payload, is_history) {
        var numbers = this.result_coverage_numbers(payload);
        var info = this.status_info(payload || {});
        var legacy = payload && (payload.digest_mode === 'legacy' ||
            (!payload.items && (payload.schema_version || 1) < 2));
        var parts = [];
        if (payload && payload.window_hours != null) {
            parts.push(interpolate(gettext('Last %(hours)s h'), {
                hours: payload.window_hours
            }, true));
        }
        if (info.label) parts.push(info.label);
        if (legacy) {
            parts.push(gettext('Coverage not recorded for legacy digests'));
        } else if (numbers.has_coverage) {
            if (numbers.matched != null) {
                parts.push(interpolate(gettext('Matched %(count)s'), { count: numbers.matched }, true));
            }
            if (numbers.selected != null) {
                parts.push(interpolate(gettext('Selected %(count)s'), { count: numbers.selected }, true));
            }
            if (numbers.readable != null && numbers.selected != null && numbers.readable < numbers.selected) {
                parts.push(interpolate(gettext('Readable %(count)s'), { count: numbers.readable }, true));
            }
            if (numbers.processed != null && numbers.header_total != null) {
                parts.push(interpolate(gettext('Summarized %(done)s/%(total)s'), {
                    done: numbers.processed, total: numbers.header_total
                }, true));
            }
            if (numbers.skipped) {
                parts.push(interpolate(gettext('Not selected %(count)s'), { count: numbers.skipped }, true));
            }
            if (numbers.omitted) {
                parts.push(interpolate(gettext('Not sent %(count)s'), { count: numbers.omitted }, true));
            }
            if (numbers.truncated) {
                parts.push(interpolate(gettext('Truncated %(count)s'), { count: numbers.truncated }, true));
            }
            if (numbers.gaps) {
                parts.push(interpolate(gettext('Gaps %(gaps)s'), { gaps: numbers.gaps }, true));
            }
        }
        var ledger = this.digest_ledger(payload);
        var attr = function (value) {
            return legacy || !numbers.has_coverage || value == null ? '' : value;
        };
        return $.make('div', {
            className: 'NB-digest-result-header',
            'data-doc-scope': is_history ? 'history' : 'active',
            'data-digest-id': (payload && payload.id) || '',
            'data-run-id': (ledger && ledger.run_id) || '',
            'data-window-hours': payload && payload.window_hours != null ? payload.window_hours : '',
            'data-status': info.status || '',
            'data-coverage': legacy ? 'legacy' : (numbers.has_coverage ? 'recorded' : 'missing'),
            'data-matched': attr(numbers.matched),
            'data-selected': attr(numbers.selected),
            'data-readable': attr(numbers.readable),
            'data-sent': attr(numbers.sent),
            'data-processed': attr(numbers.processed),
            'data-done': attr(numbers.processed),
            'data-total': attr(numbers.header_total),
            'data-skipped': attr(numbers.skipped),
            'data-omitted': attr(numbers.omitted),
            'data-truncated': attr(numbers.truncated),
            'data-gaps': attr(numbers.gaps)
        }, [
            $.make('span', { className: 'NB-digest-result-header-line' }, parts.join(' · '))
        ]);
    },

    show_no_selection: function (message) {
        this.invalidate_preview();
        this.$preview.removeClass('NB-hidden');
        this.$preview_content.empty().append($.make('section', {
            className: 'NB-digest-preview-card NB-digest-preview-empty',
            'aria-live': 'polite'
        }, [
            $.make('p', { className: 'NB-app-kicker' }, gettext('Preview')),
            $.make('h2', {}, gettext('Select articles to include')),
            $.make('p', { className: 'NB-digest-preview-note' }, message ||
                gettext('Select at least one article for this digest, or choose all stories in the window.'))
        ]));
        this.$preview_status.removeClass('NB-error').text(
            gettext('Nothing selected yet — no AI request was made.'));
        this.update_primary();
    },

    render_preview: function (payload) {
        var self = this;
        var is_repair = !!(payload.repair || this.repair_parent_id);
        var state = payload.state || 'normal_multi';
        var $head = $.make('div', { className: 'NB-digest-preview-head' }, [
            $.make('div', {}, [
                $.make('p', { className: 'NB-app-kicker' }, is_repair
                    ? gettext('Repair preview')
                    : gettext('Preview')),
                $.make('h2', {}, is_repair
                    ? gettext('Only missing summaries are sent')
                    : (state === 'normal_multi'
                        ? gettext('This is what the model would read')
                        : gettext('This selection cannot make a brief')))
            ]),
            $.make('span', { className: 'NB-digest-state NB-digest-state-' + state }, is_repair
                ? gettext('Ready to repair')
                : ({
                    normal_multi: gettext('Ready'),
                    one_valid_story: gettext('Thin'),
                    no_new: gettext('No new stories'),
                    no_content: gettext('No readable text'),
                    title_only: gettext('Titles only')
                }[state] || state))
        ]);

        var content = payload.content || {};
        var language_names = {zh: gettext('Chinese'), 'zh-Hans': gettext('Simplified Chinese'), 'zh-Hant': gettext('Traditional Chinese'), en: gettext('English'), ja: gettext('Japanese'), ko: gettext('Korean'), ru: gettext('Russian'), ar: gettext('Arabic'), unknown: gettext('Unknown')};
        var skipped = (content.no_content || 0) + (content.insufficient_text || 0) + (content.title_only || 0);
        var estimate = payload.estimate || {};
        var $plan = this.render_plan_strip(payload);
        var $stats = $.make('div', { className: 'NB-digest-preview-stats' });
        _.each([
            [gettext('Mode'), this.depth_label()],
            [is_repair ? gettext('Repair candidates') : gettext('Picked'), content.picked || payload.total || 0],
            [gettext('Readable'), content.readable || payload.total || 0],
            [gettext('Estimated to send'), content.sent || content.readable || payload.total || 0],
            [gettext('Skipped'), skipped],
            [gettext('Sources'), payload.feed_count || 0],
            [gettext('Est. input tokens'), estimate.input_tokens || 0],
            [gettext('Est. total tokens'), estimate.estimated_tokens || payload.estimated_tokens || 0],
            [gettext('Est. calls'), estimate.calls || 0],
            [gettext('Saved full text'), content.input_saved_fulltext || 0],
            [gettext('RSS body'), content.input_rss || 0],
            [gettext('Truncated inputs'), content.input_truncated || 0],
            [gettext('Output'), language_names[payload.output_language] || payload.output_language || gettext('Follow UI')]
        ], function (item) {
            $stats.append($.make('div', { className: 'NB-digest-preview-stat' }, [
                $.make('span', { className: 'NB-app-meta' }, item[0]),
                $.make('strong', {}, item[1])
            ]));
        });

        var $body = $.make('div', { className: 'NB-digest-preview-body' });
        var scope_total = content.window_matched || content.matched || payload.total || 0;
        this.preview_scope_all_count = scope_total;
        var selected_count = _.keys(this.preview_scope_selected || {}).length;
        this.$preview_scope_buttons = {};
        if (is_repair) {
            var parent_revision = payload.parent_revision != null ? payload.parent_revision : (payload.repair && payload.repair.parent_revision);
            $body.append($.make('p', { className: 'NB-digest-repair-note' },
                interpolate(gettext('Repair of digest #%(parent)s (revision %(revision)s). Only the %(count)s missing articles that still have readable text are sent; existing summaries are never recomputed, and themes are not regenerated.'),
                    { parent: payload.parent_id || '—', revision: parent_revision != null ? parent_revision : '—',
                      count: content.readable || content.sent || payload.total || 0 }, true)));
        }
        var $scope = $.make('div', { className: 'NB-digest-scope' }, [
            $.make('span', { className: 'NB-digest-scope-label' }, gettext('Digest scope'))
        ]);
        _.each(['all', 'selected'], function (scope) {
            var $button = $('<button type="button" class="NB-digest-scope-btn"></button>')
                .attr('data-scope', scope)
                .on('click', function () { self.set_preview_scope(scope); });
            self.$preview_scope_buttons[scope] = $button;
            $scope.append($button);
        });
        var $scope_page = $('<button type="button" class="NB-digest-scope-page"></button>')
            .text(gettext('Select page'))
            .on('click', function () { self.select_preview_page(); });
        var $scope_clear = $('<button type="button" class="NB-digest-scope-clear"></button>')
            .text(gettext('Clear selected'))
            .on('click', function () { self.clear_preview_scope_selection(); });
        $scope.append($.make('span', { className: 'NB-digest-scope-actions' }, [$scope_page, $scope_clear]));
        $scope.append($.make('span', { className: 'NB-digest-scope-note' },
            gettext('All matched uses every article in the window; selected uses only the checked articles. Digest scope is separate from the 10-article full-text limit.')));
        if (!is_repair) $body.append($scope);
        if (payload.preview_token) {
            this.build_preview_items_ui();
            $body.append(this.$preview_items);
        }
        if (estimate.calls) {
            var $estimate = $.make('details', { className: 'NB-digest-estimate' }, [
                $.make('summary', {}, interpolate(
                    gettext('Input plan: %(planned)s stories · %(chars)s characters · %(calls)s model call(s)'),
                    {planned: estimate.readable_stories || 0, chars: estimate.input_chars || 0,
                     calls: estimate.calls || 0}, true)),
                $.make('ul', {}, [
                    $.make('li', {}, interpolate(is_repair ? gettext('Repair candidates: %(matched)s · readable: %(readable)s · planned for the model: %(planned)s') : gettext('Matched: %(matched)s · readable: %(readable)s · planned for the model: %(planned)s'),
                        {matched: content.window_matched || content.matched || 0,
                         readable: estimate.readable_stories || 0,
                         planned: estimate.selected_stories || 0}, true)),
                    $.make('li', {}, interpolate(gettext('Planning limits: %(items)s stories and %(chars)s characters per batch'),
                        {items: estimate.item_limit || 0, chars: estimate.char_limit || 0}, true)),
                    $.make('li', {}, interpolate(gettext('Plan: %(batches)s batch(es), %(calls)s call(s); input about %(input)s tokens, output cap up to %(output)s tokens per call'),
                        {batches: estimate.batches || 0, calls: estimate.calls || 0,
                         input: estimate.input_tokens || 0, output: estimate.max_output_tokens_per_call || 0}, true)),
                    $.make('li', {}, interpolate(gettext('Plan breakdown: %(map)s map call(s), %(merge)s merge call(s), %(single)s single call(s); reasoning reserve %(reasoning)s tokens, about %(peritem)s output tokens/item'),
                        {map: estimate.map_calls || 0, merge: estimate.merge_calls || 0,
                         single: estimate.single_calls || 0, reasoning: estimate.reasoning_reserve_tokens || 0,
                         peritem: estimate.per_item_output_tokens || 0}, true)),
                    $.make('li', {}, interpolate(gettext('Maximum estimate: about %(total)s tokens (input plus output caps)'),
                        {total: estimate.estimated_tokens || 0}, true)),
                    $.make('li', {}, gettext('This is an estimate based on the selected texts, real prompt builders and batch planner — not billed usage or a price. Cache hits, retries and merge-note truncation can change the actual total.'))
                ])
            ]);
            $body.append($estimate);
        }
        if (payload.campaign && payload.campaign.limits) {
            var campaign = payload.campaign;
            var campaign_limits = campaign.limits || {};
            $body.append($.make('p', { className: 'NB-digest-campaign-note' },
                interpolate(gettext('Test campaign: %(jobs)s/%(jobs_limit)s jobs, %(attempts)s/%(attempts_limit)s provider attempts, %(tokens)s/%(tokens_limit)s tokens used. Remaining: %(jobs_left)s jobs, %(attempts_left)s attempts, %(tokens_left)s tokens.'),
                    { jobs: campaign.jobs || 0, jobs_limit: campaign_limits.jobs || 0,
                      attempts: campaign.attempts || 0, attempts_limit: campaign_limits.attempts || 0,
                      tokens: campaign.tokens || 0, tokens_limit: campaign_limits.tokens || 0,
                      jobs_left: Math.max(0, (campaign_limits.jobs || 0) - (campaign.jobs || 0)),
                      attempts_left: Math.max(0, (campaign_limits.attempts || 0) - (campaign.attempts || 0)),
                      tokens_left: Math.max(0, (campaign_limits.tokens || 0) - (campaign.tokens || 0)) }, true)));
        }
        if (payload.state_message) {
            $body.append($.make('p', { className: 'NB-digest-preview-note' }, payload.state_message));
        }
        if (content.picked) {
            $body.append($.make('p', { className: 'NB-digest-preview-note' },
                interpolate(gettext('%(picked)s stories picked · %(readable)s with readable text · %(skipped)s skipped'),
                    {picked: content.picked, readable: content.readable || 0,
                     skipped: (content.no_content || 0) + (content.insufficient_text || 0) + (content.title_only || 0)}, true)));
        }
        var fast_limit = payload.fast_limit || content.fast_limit;
        if (fast_limit) {
            $body.append($.make('p', { className: 'NB-digest-preview-note NB-digest-fast-note' },
                interpolate(gettext('Fast overview reads %(selected)s of %(candidate)s readable stories, newest first across sources. The rest are not sent to the model.'),
                    { selected: fast_limit.selected_stories || 0, candidate: fast_limit.candidate_stories || 0 }, true)));
        }
        if (payload.budget_hint) {
            $body.append($.make('p', { className: 'NB-digest-preview-note NB-digest-budget-hint' }, payload.budget_hint));
        }
        if (payload.preview_created_at) {
            var snapshot_at = this.parse_server_time(payload.preview_created_at);
            $body.append($.make('p', { className: 'NB-digest-preview-note NB-digest-snapshot-note' },
                gettext('Preview snapshot') + ': ' + (!snapshot_at ? payload.preview_created_at : snapshot_at.toLocaleString()) +
                ' — ' + gettext('live picker counts may differ as feeds update.')));
        }
        if (skipped) {
            var $reasons = $.make('details', { className: 'NB-digest-skip-reasons' }, [
                $.make('summary', {}, gettext('Why stories were skipped')),
                $.make('ul', {}, [
                    $.make('li', {}, gettext('No article text') + ': ' + (content.no_content || 0)),
                    $.make('li', {}, gettext('Insufficient text') + ': ' + (content.insufficient_text || 0)),
                    $.make('li', {}, gettext('Title only') + ': ' + (content.title_only || 0))
                ])
            ]);
            $body.append($reasons);
        }
        if (content.window_matched !== undefined) {
            var $coverage = $.make('details', { className: 'NB-digest-skip-reasons NB-digest-coverage' }, [
                $.make('summary', {}, gettext('Coverage details')),
                $.make('ul', {}, [
                    $.make('li', {}, gettext('Selected feeds') + ': ' + (content.selected_feeds || payload.feed_count || 0)),
                    $.make('li', {}, gettext('Stories in window') + ': ' + (content.window_matched || 0)),
                    $.make('li', {}, gettext('Scanned') + ': ' + (content.scanned || 0)),
                    $.make('li', {}, gettext('Excluded by language') + ': ' + (content.language_excluded || 0)),
                    $.make('li', {}, gettext('Excluded as read') + ': ' + (content.unread_excluded || 0)),
                    $.make('li', {}, gettext('Readable / sent to the model') + ': ' + (content.sent || 0)),
                    $.make('li', {}, gettext('Estimated tokens cover story content only; they are not billed usage.'))
                ])
            ]);
            $body.append($coverage);
        }

        var languages = payload.by_language || {};
        var $langs = $.make('div', { className: 'NB-digest-preview-langs' });
        _.each(_.keys(languages).sort(function (a, b) { return languages[b] - languages[a]; }), function (code) {
            $langs.append($.make('span', { className: 'NB-digest-chip' }, (language_names[code] || code) + ' ' + languages[code]));
        });
        if ($langs.children().length) {
            $body.append($.make('div', { className: 'NB-digest-preview-block' }, [
                $.make('h3', {}, gettext('Source languages')), $langs
            ]));
        }

        this.update_scope_ui();

        var $actions = $.make('div', { className: 'NB-digest-preview-actions' }, [
            $.make('span', { className: 'NB-app-meta' }, gettext('Preview does not call the AI provider.'))
        ]);
        this.update_foot();

        this.$preview_content.empty().append($.make('section', {
            className: 'NB-digest-preview-card',
            'aria-live': 'polite'
        }, [$head, $plan, $stats, $body, $actions]));
        if (payload.preview_token) this.load_preview_items(1);
    },

    preview_input_label: function (kind) {
        return {
            original_full: gettext('Saved full text'),
            rss_full: gettext('RSS body'),
            unavailable: gettext('No input text'),
            original_snippet: gettext('Saved full-text excerpt'),
            rss_snippet: gettext('RSS excerpt')
        }[kind] || gettext('No input text');
    },

    preview_reason_label: function (reason, state) {
        return {
            fast_limit: gettext('Not sent: fast overview limit'),
            not_selected: gettext('Not sent in this plan'),
            no_content: gettext('No article text'),
            insufficient_text: gettext('Insufficient text'),
            title_only: gettext('Title only')
        }[reason || state] || gettext('Not sent');
    },

    build_preview_items_ui: function () {
        var self = this;
        this.preview_items_filter = 'all';
        this.preview_items_query = '';
        this.preview_items_feed_id = '';
        this.preview_items_page = 1;
        this.$preview_items_search = $('<input type="search" class="NB-digest-input-search">')
            .attr('placeholder', gettext('Search titles, sources, or excerpts'))
            .attr('aria-label', gettext('Search preview articles'));
        this.$preview_items_filter = $('<select class="NB-digest-input-filter" aria-label="' + gettext('Article status') + '"></select>');
        _.each([
            ['all', gettext('All articles')],
            ['selected', gettext('Planned for the model')],
            ['skipped', gettext('Not planned')],
            ['no_content', gettext('No readable text')]
        ], function (item) {
            self.$preview_items_filter.append($('<option></option>').attr('value', item[0]).text(item[1]));
        });
        this.$preview_items_feed = $('<select class="NB-digest-input-source" aria-label="' + gettext('Source') + '"></select>');
        this.$preview_items_feed.append($('<option></option>').attr('value', '').text(gettext('All sources')));
        this.$preview_items_status = $.make('p', { className: 'NB-digest-input-status', role: 'status' }, gettext('Loading articles…'));
        this.$preview_items_page_label = $.make('span', { className: 'NB-digest-input-page-label' });
        this.$preview_items_prev = $('<button type="button" class="NB-digest-input-prev"></button>').text(gettext('Previous'));
        this.$preview_items_next = $('<button type="button" class="NB-digest-input-next"></button>').text(gettext('Next'));
        this.$preview_items_list = $.make('div', { className: 'NB-digest-input-list' });
        this.$preview_items_search.on('input', function () {
            clearTimeout(self.preview_items_search_timer);
            self.preview_items_search_timer = setTimeout(function () {
                self.preview_items_query = $(self.$preview_items_search).val() || '';
                self.load_preview_items(1);
            }, 250);
        });
        this.$preview_items_filter.on('change', function () {
            self.preview_items_filter = $(this).val() || 'all';
            self.load_preview_items(1);
        });
        this.$preview_items_feed.on('change', function () {
            self.preview_items_feed_id = $(this).val() || '';
            self.load_preview_items(1);
        });
        this.$preview_items_prev.on('click', function () {
            if (self.preview_items_page > 1) self.load_preview_items(self.preview_items_page - 1);
        });
        this.$preview_items_next.on('click', function () {
            if (self.preview_items_page < self.preview_items_page_count) self.load_preview_items(self.preview_items_page + 1);
        });
        var payload = this.preview_payload || {};
        var payload_content = payload.content || {};
        var source_count = payload.feed_count || 0;
        var story_count = payload.total || payload_content.window_matched || payload_content.matched || 0;
        this.$preview_sources_toggle = $('<button type="button" class="NB-digest-sources-toggle"></button>')
            .text(interpolate(gettext('%(feeds)s sources · %(stories)s stories'),
                {feeds: source_count, stories: story_count}, true))
            .attr('aria-expanded', 'false');
        this.$preview_sources_toggle.on('click', function () {
            self.preview_sources_open = !self.preview_sources_open;
            $(self.$preview_controls).toggleClass('NB-digest-sources-open', self.preview_sources_open);
            $(this).attr('aria-expanded', self.preview_sources_open ? 'true' : 'false');
        });
        var $controls = $.make('div', { className: 'NB-digest-input-controls' }, [
            this.$preview_items_search, this.$preview_items_filter, this.$preview_items_feed
        ]);
        this.$preview_controls = $controls;
        this.$preview_prepare = $('<button type="button" class="NB-digest-input-prepare"></button>')
            .text(gettext('Prepare full text')).prop('disabled', true);
        this.$preview_prepare_status = $.make('p', { className: 'NB-digest-input-prepare-status', role: 'status' });
        this.$preview_prepare.on('click', function () { self.start_prepare_fulltext(); });
        this.$preview_items = $.make('section', { className: 'NB-digest-preview-items' }, [
            $.make('div', { className: 'NB-digest-preview-block' }, [
                $.make('h3', {}, gettext('Articles the model would see')),
                $.make('p', { className: 'NB-digest-preview-note' },
                    gettext('Browse the complete list matched by this selection. Titles open in the reader in a new tab; this preview stays in this tab. No AI summary has been generated yet.'))
            ]),
            this.$preview_sources_toggle,
            $controls,
            $.make('div', { className: 'NB-digest-input-prepare-row' }, [
                this.$preview_prepare,
                $.make('span', { className: 'NB-app-meta' },
                    gettext('Optional: fetch and save full text for up to 10 selected articles before generating.'))
            ]),
            this.$preview_prepare_status,
            this.$preview_items_status,
            this.$preview_items_list,
            $.make('div', { className: 'NB-digest-input-pagination' }, [
                this.$preview_items_prev, this.$preview_items_page_label, this.$preview_items_next
            ])
        ]);
    },

    set_preview_items_status: function (message) {
        if (this.$preview_items_status) this.$preview_items_status.text(message || '');
    },

    update_scope_ui: function () {
        if (!this.$preview_scope_buttons) return;
        var selected = _.keys(this.preview_scope_selected || {}).length;
        var all = this.preview_scope_all_count || 0;
        var labels = {
            all: interpolate(gettext('All matched (%(count)s)'), {count: all}, true),
            selected: interpolate(gettext('Only selected (%(count)s)'), {count: selected}, true)
        };
        var current_scope = this.preview_scope;
        _.each(this.$preview_scope_buttons, function ($button, scope) {
            $button.text(labels[scope]).attr('aria-pressed', scope === current_scope);
        });
    },

    mark_preview_stale: function (message) {
        this.preview_ready = false;
        this.preview_token = null;
        this.preview_manifest_key = null;
        this.preview_epoch += 1;
        if (message && this.$preview_status) {
            this.$preview_status.removeClass('NB-error').text(message);
        }
        this.update_primary();
    },

    set_preview_scope: function (scope) {
        if (scope === 'selected' && !_.keys(this.preview_scope_selected || {}).length) {
            if (this.$preview_status) {
                this.$preview_status.addClass('NB-error').text(gettext('Select at least one article for this digest.'));
            }
            return;
        }
        if (scope === this.preview_scope && this.preview_ready) return;
        this.preview_scope = scope;
        this.invalidate_preview();
        this.preview();
    },

    select_preview_page: function () {
        var self = this;
        _.each(this.preview_items || [], function (item) {
            if (item && item.story_hash) self.preview_scope_selected[item.story_hash] = true;
        });
        this.$el.find('.NB-digest-scope-select').prop('checked', true);
        this.update_scope_ui();
        if (this.preview_scope === 'selected' && this.preview_ready) {
            this.mark_preview_stale(gettext('Selection changed. Preview the selected articles again.'));
        }
    },

    clear_preview_scope_selection: function () {
        this.preview_scope_selected = {};
        this.$el.find('.NB-digest-scope-select').prop('checked', false);
        this.update_scope_ui();
        if (this.preview_scope === 'selected' && this.preview_ready) {
            this.mark_preview_stale(gettext('Selection changed. Preview the selected articles again.'));
        }
    },

    update_prepare_button: function () {
        if (!this.$preview_prepare) return;
        var count = _.keys(this.preview_selected || {}).length;
        this.$preview_prepare.text(count
            ? interpolate(gettext('Prepare full text (%(count)s)'), {count: count}, true)
            : gettext('Prepare full text'));
        this.$preview_prepare.prop('disabled', count < 1 || count > 10 || this.preview_prepare_job);
        if (count > 10 && this.$preview_prepare_status) {
            this.$preview_prepare_status.text(gettext('Choose at most 10 articles for one preparation.'));
        } else if (!this.preview_prepare_job && this.$preview_prepare_status) {
            this.$preview_prepare_status.text('');
        }
    },

    start_prepare_fulltext: function () {
        var self = this;
        var hashes = _.keys(this.preview_selected || {});
        if (!hashes.length || hashes.length > 10) {
            this.update_prepare_button();
            return;
        }
        if (this.preview_prepare_job) return;
        this.preview_prepare_job = {state: 'queued'};
        this.preview_prepare_epoch += 1;
        var epoch = this.preview_prepare_epoch;
        this.update_prepare_button();
        this.$preview_prepare_status.text(gettext('Queueing full-text preparation…'));
        if (NEWSBLUR.FulltextJobs && NEWSBLUR.FulltextJobs.start) {
            NEWSBLUR.FulltextJobs.start(hashes, {
                onStarted: function (job) {
                    if (epoch !== self.preview_prepare_epoch) return;
                    self.preview_prepare_job = job;
                    self.update_prepare_button();
                    self.render_prepare_job(job);
                    self.poll_prepare_job(job.job_id, epoch);
                },
                onError: function (message) {
                    if (epoch !== self.preview_prepare_epoch) return;
                    self.preview_prepare_job = null;
                    self.update_prepare_button();
                    self.$preview_prepare_status.text(message || gettext('Could not start full-text preparation.'));
                }
            });
            return;
        }
        $.ajax({
            url: NEWSBLUR.URLs['fulltext-prepare'],
            type: 'POST',
            contentType: 'application/json',
            dataType: 'json',
            headers: {'X-CSRFToken': NEWSBLUR.csrf_token()},
            data: JSON.stringify({story_hashes: hashes}),
            success: function (data) {
                if (epoch !== self.preview_prepare_epoch) return;
                if (!data || data.code !== 1 || !data.job_id) {
                    self.preview_prepare_job = null;
                    self.update_prepare_button();
                    self.$preview_prepare_status.text((data && data.message) || gettext('Could not start full-text preparation.'));
                    return;
                }
                self.preview_prepare_job = data.job || {job_id: data.job_id, state: data.state};
                self.render_prepare_job(self.preview_prepare_job);
                self.poll_prepare_job(data.job_id, epoch);
            },
            error: function () {
                if (epoch !== self.preview_prepare_epoch) return;
                self.preview_prepare_job = null;
                self.update_prepare_button();
                self.$preview_prepare_status.text(gettext('Could not start full-text preparation. Check your connection and try again.'));
            }
        });
    },

    poll_prepare_job: function (job_id, epoch) {
        var self = this;
        if (epoch !== this.preview_prepare_epoch) return;
        this.preview_prepare_timer = setTimeout(function () {
            if (epoch !== self.preview_prepare_epoch) return;
            $.ajax({
                url: NEWSBLUR.URLs['fulltext-prepare'],
                type: 'POST',
                contentType: 'application/json',
                dataType: 'json',
                headers: {'X-CSRFToken': NEWSBLUR.csrf_token()},
                data: JSON.stringify({job_id: job_id}),
                success: function (data) {
                    if (epoch !== self.preview_prepare_epoch) return;
                    if (!data || data.code !== 1 || !data.job) {
                        self.preview_prepare_job = null;
                        self.update_prepare_button();
                        self.$preview_prepare_status.text((data && data.message) || gettext('The full-text job could not be checked.'));
                        return;
                    }
                    self.preview_prepare_job = data.job;
                    self.render_prepare_job(data.job);
                    if (data.job.state === 'queued' || data.job.state === 'running') {
                        self.poll_prepare_job(job_id, epoch);
                    }
                },
                error: function () {
                    if (epoch !== self.preview_prepare_epoch) return;
                    self.preview_prepare_job = null;
                    self.update_prepare_button();
                    self.$preview_prepare_status.text(gettext('The full-text job could not be checked. Try again in a moment.'));
                }
            });
        }, 1200);
    },

    prepare_status_label: function (status) {
        return {
            saved: gettext('saved full text'),
            existing_fulltext: gettext('already had full text'),
            blocked: gettext('blocked'),
            no_fulltext: gettext('no usable full text'),
            not_attempted: gettext('not attempted'),
            timeout: gettext('timed out'),
            queued: gettext('queued'),
            running: gettext('running')
        }[status] || status;
    },

    render_prepare_job: function (job) {
        if (!this.$preview_prepare_status) return;
        var items = job.items || [];
        var counts = {};
        _.each(items, function (item) { counts[item.status] = (counts[item.status] || 0) + 1; });
        var parts = [];
        _.each(counts, function (count, status) { parts.push(this.prepare_status_label(status) + ': ' + count); }, this);
        if (job.state === 'queued' || job.state === 'running') {
            this.$preview_prepare_status.text(interpolate(
                gettext('Preparing full text: %(done)s of %(total)s done (%(statuses)s)'),
                {done: job.completed || 0, total: job.total || items.length, statuses: parts.join(', ') || gettext('queued')}, true));
            return;
        }
        var changed = (counts.saved || 0);
        this.preview_prepare_job = null;
        this.update_prepare_button();
        if (changed > 0) {
            this.preview_ready = false;
            this.update_primary();
            this.$preview_prepare_status.text(interpolate(
                gettext('Full text updated for %(count)s article(s). Preview the selection again to refresh this list and its estimate.'),
                {count: changed}, true));
        } else {
            this.$preview_prepare_status.text(interpolate(
                gettext('Full-text preparation finished (%(statuses)s). Preview the selection again if anything changed.'),
                {statuses: parts.join(', ') || job.state}, true));
        }
    },

    load_preview_items: function (page) {
        var self = this;
        if (!this.preview_token) return;
        var epoch = this.preview_epoch;
        var item_epoch = ++this.preview_items_epoch;
        var token = this.preview_token;
        var key = this.config_key();
        if (this.preview_items_request) {
            try { this.preview_items_request.abort(); } catch (e) { /* already done */ }
        }
        this.preview_items_loading = true;
        this.set_preview_items_status(gettext('Loading articles…'));
        this.preview_items_request = $.ajax({
            url: NEWSBLUR.URLs['ai-digest-preview-items'],
            type: 'POST',
            contentType: 'application/json',
            dataType: 'json',
            headers: {'X-CSRFToken': NEWSBLUR.csrf_token()},
            data: JSON.stringify({
                preview_token: token,
                manifest_key: this.preview_manifest_key,
                page: page || 1,
                per_page: 25,
                query: this.preview_items_query || '',
                filter: this.preview_items_filter || 'all',
                feed_id: this.preview_items_feed_id || null
            }),
            success: function (data) {
                if (epoch !== self.preview_epoch || item_epoch !== self.preview_items_epoch ||
                    key !== self.config_key() || token !== self.preview_token) return;
                self.preview_items_loading = false;
                self.preview_items_request = null;
                if (!data || data.code !== 1) {
                    if (data && data.preview_changed) {
                        self.preview_ready = false;
                        self.preview_token = null;
                        self.update_primary();
                    }
                    self.set_preview_items_status((data && data.message) || gettext('Could not load the article list.'));
                    return;
                }
                self.render_preview_items(data);
            },
            error: function (xhr, status) {
                if (epoch !== self.preview_epoch || item_epoch !== self.preview_items_epoch) return;
                self.preview_items_loading = false;
                self.preview_items_request = null;
                if (status === 'abort') return;
                self.set_preview_items_status(gettext('Could not load the article list. Check your connection and try again.'));
            }
        });
    },

    render_preview_items: function (data) {
        var self = this;
        if (!this.$preview_items) return;
        this.preview_items = data.items || [];
        this.preview_items_page = data.page || 1;
        this.preview_items_page_count = data.page_count || 1;
        this.preview_items_total = data.total || 0;
        this.$preview_items_list.empty();

        // Keep the source filter options in sync with the snapshot.
        if (this.$preview_items_feed) {
            var $select = this.$preview_items_feed;
            $select.empty().append($('<option></option>').attr('value', '').text(gettext('All sources')));
            _.each(data.feeds || [], function (feed) {
                $select.append($('<option></option>').attr('value', feed.feed_id)
                    .text((feed.feed_title || '—') + ' (' + feed.count + ')'));
            });
            $select.val(this.preview_items_feed_id || '');
        }
        this.set_preview_items_status(gettext('Select an article to open it in the reader. This preview costs no AI tokens.'));

        var $group_bodies = {};
        var group_order = [];
        _.each(this.preview_items, function (item) {
            var key = String(item.feed_id != null ? item.feed_id : (item.feed_title || 'unknown'));
            if (!_.has($group_bodies, key)) {
                group_order.push(key);
                var $details = $.make('details', { className: 'NB-digest-input-group', open: 'open' });
                var $summary = $.make('summary', { className: 'NB-digest-input-group-title' }, item.feed_title || '—');
                var $body = $.make('div', { className: 'NB-digest-input-group-body' });
                $details.append($summary, $body);
                self.$preview_items_list.append($details);
                $group_bodies[key] = { $body: $body, $summary: $summary, title: item.feed_title || '—', count: 0 };
            }
            var group = $group_bodies[key];
            group.count += 1;
            var story_hash = item.story_hash || item.hash || '';
            var reader_href = item.feed_id && story_hash ?
                '/site/' + item.feed_id + '/?story=' + encodeURIComponent(story_hash) : '';
            var title = item.title || gettext('Untitled story');
            var $title = reader_href ?
                $('<a class="NB-digest-input-title" target="_blank" rel="noopener noreferrer"></a>')
                    .attr('href', reader_href).text(title) :
                $.make('span', { className: 'NB-digest-input-title' }, title);
            var status_label = item.selected ? gettext('Will be sent to the model') :
                self.preview_reason_label(item.reason, item.content_state);
            var $tag = $.make('span', {
                className: 'NB-digest-input-tag ' + (item.selected ? 'NB-digest-input-tag-selected' : 'NB-digest-input-tag-skipped')
            }, status_label);
            var meta = $.make('div', { className: 'NB-digest-input-meta' });
            if (item.date) {
                var date = self.parse_server_time(item.date);
                meta.append($.make('span', {}, date ? date.toLocaleString() : item.date));
            }
            meta.append($.make('span', {}, gettext('Input') + ': ' + self.preview_input_label(item.input_kind) +
                (item.input_truncated ? ' • ' + gettext('truncated') : '')));
            if (item.saved_fulltext_available) {
                meta.append($.make('span', {}, interpolate(
                    gettext('Saved full text: %(count)s characters'),
                    { count: item.saved_fulltext_chars || 0 }, true)));
            }
            var excerpt_label = item.excerpt_kind === 'fulltext' ? gettext('Saved full-text excerpt') :
                (item.excerpt_kind === 'description' ? gettext('RSS description') :
                    (item.excerpt_kind === 'body' ? gettext('RSS body excerpt') : gettext('No excerpt available')));
            var $excerpt = $.make('details', { className: 'NB-digest-input-excerpt', open: 'open' }, [
                $.make('summary', {}, excerpt_label),
                $.make('p', {}, item.source_excerpt || gettext('No readable text in this story.'))
            ]);
            var $links = $.make('div', { className: 'NB-digest-input-links' });
            if (reader_href) {
                $links.append($('<a target="_blank" rel="noopener noreferrer"></a>')
                    .attr('href', reader_href).text(gettext('Open in reader')));
            }
            var original_href = self.safe_url(item.permalink);
            if (original_href) {
                $links.append($('<a target="_blank" rel="noopener noreferrer"></a>')
                    .attr('href', original_href).text(gettext('Original article')));
            }
            $links.append($.make('span', { className: 'NB-digest-input-ai-pending' }, gettext('AI summary: not generated yet')));
            var $scope_select = $('<input type="checkbox" class="NB-digest-scope-select">')
                .attr('aria-label', gettext('Select for digest scope'))
                .val(story_hash)
                .prop('checked', !!self.preview_scope_selected[story_hash]);
            $scope_select.on('change', function () {
                if (this.checked) self.preview_scope_selected[story_hash] = true;
                else delete self.preview_scope_selected[story_hash];
                self.update_scope_ui();
                if (self.preview_scope === 'selected' && self.preview_ready) {
                    self.mark_preview_stale(gettext('Selection changed. Preview the selected articles again.'));
                }
            });
            var $select = $('<input type="checkbox" class="NB-digest-input-select">')
                .attr('aria-label', gettext('Select for full-text preparation'))
                .val(story_hash)
                .prop('checked', !!self.preview_selected[story_hash]);
            $select.on('change', function () {
                if (this.checked) {
                    if (_.keys(self.preview_selected || {}).length >= 10) {
                        this.checked = false;
                        self.set_preview_items_status(gettext('Choose at most 10 articles for full-text preparation.'));
                        return;
                    }
                    self.preview_selected[story_hash] = true;
                } else {
                    delete self.preview_selected[story_hash];
                }
                self.update_prepare_button();
            });
            var $scope_wrap = $.make('label', { className: 'NB-digest-row-select NB-digest-row-scope', title: gettext('Digest scope') }, [
                $scope_select, $.make('span', {}, gettext('Scope'))
            ]);
            var $prep_wrap = $.make('label', { className: 'NB-digest-row-select NB-digest-row-prep', title: gettext('Full text (max 10)') }, [
                $select, $.make('span', {}, gettext('Full text'))
            ]);
            var $row = $.make('article', { className: 'NB-digest-input-row' }, [
                $.make('div', { className: 'NB-digest-input-row-head' }, [$scope_wrap, $prep_wrap, $title, $tag]),
                meta, $excerpt, $links
            ]);
            group.$body.append($row);
        });
        _.each(group_order, function (key) {
            var group = $group_bodies[key];
            group.$summary.text(group.title + ' (' + group.count + ')');
        });
        if (!this.preview_items.length) {
            this.$preview_items_list.append($.make('p', { className: 'NB-digest-input-empty' },
                gettext('No stories match this view.')));
        }
        if (this.$preview_items_prev) this.$preview_items_prev.prop('disabled', this.preview_items_page <= 1);
        if (this.$preview_items_next) this.$preview_items_next.prop('disabled', this.preview_items_page >= this.preview_items_page_count);
        if (this.$preview_items_page_label) {
            this.$preview_items_page_label.text(interpolate(
                gettext('Page %(page)s of %(pages)s · %(total)s matching stories (of %(all)s in this snapshot)'),
                {page: this.preview_items_page, pages: this.preview_items_page_count,
                 total: this.preview_items_total, all: data.unfiltered_total || 0}, true));
        }
    },


    // The model writes the digest token by token; showing that as it arrives is the
    // difference between a 40 second wait and a 40 second wall.
    render_stream_shell: function () {
        this.$stream_text = $.make('div', { className: 'NB-digest-stream-text', 'aria-live': 'polite' });
        this.$stream_progress = $.make('div', { className: 'NB-digest-stream-progress' });
        this.$stream_note = $.make('div', { className: 'NB-digest-stream-note' },
            gettext('Text appears here as the model writes it. You can leave this page and come back.'));
        this.$latest = $.make('button', {
            type: 'button', className: 'NB-digest-latest NB-hidden'
        }, gettext('Jump to latest'));
        this.$result.empty().append($.make('section', { className: 'NB-digest-streaming' }, [
            this.$stream_note,
            this.$stream_progress,
            $.make('div', { className: 'NB-digest-stream' }, [this.$stream_text]),
            this.$latest
        ]));
    },

    stop_stream: function () {
        if (this.stream_controller) {
            try { this.stream_controller.abort(); } catch (e) { /* already closed */ }
            this.stream_controller = null;
        }
        if (this.reconnect_timer) {
            clearTimeout(this.reconnect_timer);
            this.reconnect_timer = null;
        }
    },

    stream_digest: function (body) {
        var self = this;
        if (!window.fetch || !window.ReadableStream) {
            var message = gettext('This browser cannot show live text. Use a current browser to generate a digest.');
            this.finish_generate();
            this.deliver_active_result(this.local_failure_document(message));
            return;
        }
        this.stop_stream();
        this.stream_epoch += 1;
        var epoch = this.stream_epoch;
        this.stream_controller = window.AbortController ? new AbortController() : null;
        fetch(NEWSBLUR.URLs['ai-digest-stream'], {
            method: 'POST',
            credentials: 'same-origin',
            headers: {
                'Content-Type': 'application/json',
                'X-CSRFToken': NEWSBLUR.csrf_token()
            },
            body: JSON.stringify(body),
            signal: this.stream_controller ? this.stream_controller.signal : undefined
        }).then(function (response) {
            if (!response.ok || !response.body) throw new Error('stream unavailable');
            return self.read_stream(response, function (event) {
                if (epoch !== self.stream_epoch) return;
                self.handle_stream_event(event);
            });
        }).then(function () {
            if (epoch === self.stream_epoch) self.on_stream_lost();
        }).catch(function (error) {
            if (error && error.name === 'AbortError') return;
            if (epoch === self.stream_epoch) self.on_stream_lost();
        });
    },

    connect_events: function () {
        var self = this;
        if (!this.digest_id || this.finished || !this.loading) return;
        this.stop_stream();
        this.stream_epoch += 1;
        var epoch = this.stream_epoch;
        this.stream_controller = window.AbortController ? new AbortController() : null;
        var url = NEWSBLUR.URLs['ai-digest-events'].replace('{digest_id}', this.digest_id);
        fetch(url + '?after=' + encodeURIComponent(this.last_seq || 0), {
            method: 'GET',
            credentials: 'same-origin',
            headers: { 'Accept': 'text/event-stream' },
            signal: this.stream_controller ? this.stream_controller.signal : undefined
        }).then(function (response) {
            if (!response.ok || !response.body) throw new Error('stream unavailable');
            return self.read_stream(response, function (event) {
                if (epoch !== self.stream_epoch) return;
                self.handle_stream_event(event);
            });
        }).then(function () {
            if (epoch === self.stream_epoch) self.on_stream_lost();
        }).catch(function (error) {
            if (error && error.name === 'AbortError') return;
            if (epoch === self.stream_epoch) self.on_stream_lost();
        });
    },

    on_stream_lost: function () {
        var self = this;
        if (!this.loading || this.finished) return;
        this.reconnect_attempts = (this.reconnect_attempts || 0) + 1;
        if (this.reconnect_attempts > 5) {
            var message = gettext('The connection ended before the result was confirmed. The saved text on this page may be incomplete.');
            this.finish_generate();
            this.clear_active_job();
            this.deliver_active_result(this.local_failure_document(message, 'error'));
            return;
        }
        this.$status.removeClass('NB-error').text(gettext('Connection lost — reconnecting…'));
        if (this.reconnect_timer) return;
        if (this.$stream_progress) this.$stream_progress.text(gettext('Reconnecting'));
        this.reconnect_timer = setTimeout(function () {
            self.reconnect_timer = null;
            if (!self.loading || self.finished) return;
            if (self.digest_id) self.connect_events();
            else self.resume_by_client_id();
        }, 1000);
    },

    local_failure_document: function (message, status) {
        return {
            id: this.digest_id || this.active_result_id || null,
            status: status || 'error',
            error: message,
            message: message,
            overview: this.stream_display(this.stream_buffer || ''),
            bullets: [],
            sections: [],
            fallback: true,
            partial: false,
            feed_count: this.run_feed_count,
            story_count: this.run_story_count,
            window_hours: this.run_window_hours,
            model: '',
            options: {},
            local_fallback: true
        };
    },

    read_stream: function (response, on_event) {
        var reader = response.body.getReader();
        var decoder = new TextDecoder('utf-8');
        var buffer = '';
        var pump = function () {
            return reader.read().then(function (chunk) {
                if (chunk.done) {
                    buffer += decoder.decode();
                    if (buffer.trim()) {
                        _.each(buffer.split('\n\n'), function (block) {
                            _.each(block.split('\n'), function (line) {
                                if (line.indexOf('data: ') !== 0) return;
                                try { on_event(JSON.parse(line.slice(6))); } catch (e) { /* ignore */ }
                            });
                        });
                    }
                    return;
                }
                buffer += decoder.decode(chunk.value, { stream: true });
                var index;
                while ((index = buffer.indexOf('\n\n')) >= 0) {
                    var block = buffer.slice(0, index);
                    buffer = buffer.slice(index + 2);
                    _.each(block.split('\n'), function (line) {
                        if (line.indexOf('data: ') !== 0) return;
                        var event;
                        try { event = JSON.parse(line.slice(6)); } catch (e) { return; }
                        on_event(event);
                    });
                }
                return pump();
            });
        };
        return pump();
    },

    stream_display: function (text) {
        var value = String(text || '');
        // Hide citation ids until the final, server-validated result is rendered.
        value = value.replace(/\[\[#([^\]]*)\]\]/g, '');
        // Entity marks become ordinary text; a half-written token waits in the buffer.
        value = value.replace(/\[\[([^\[\]]{1,60})\]\]/g, function (mark, inner) {
            return inner.charAt(0) === '#' ? '' : inner;
        });
        var cut = value.lastIndexOf('[[');
        if (cut !== -1 && value.indexOf(']]', cut) === -1) {
            var tail = value.slice(cut);
            if (tail.length <= 80) value = value.slice(0, cut);
        }
        value = value.replace(/^\s*#{1,6}\s*/gm, '').replace(/\*\*([^*]+)\*\*/g, '$1');
        return value;
    },

    set_stream_text: function (text) {
        var main = this.$main && this.$main[0];
        var near_bottom = true;
        if (main) {
            near_bottom = main.scrollHeight - main.scrollTop - main.clientHeight < 120;
        }
        this.stream_buffer = text || '';
        if (!this.$stream_text) this.render_stream_shell();
        if (this.$stream_text) this.$stream_text.text(this.stream_display(this.stream_buffer));
        if (this.$stream_text && this.$stream_text[0]) {
            this.$stream_text.toggleClass('NB-streaming', this.loading);
        }
        if (main && near_bottom) {
            this.$main.scrollTop(main.scrollHeight);
            if (this.$latest) this.$latest.addClass('NB-hidden');
        } else if (this.$latest) {
            this.$latest.removeClass('NB-hidden');
        }
    },

    set_stream_progress: function (text) {
        if (this.$stream_progress) this.$stream_progress.text(text || '');
    },

    deliver_active_result: function (digest) {
        this.active_result = digest;
        this.active_result_id = digest && digest.id ? digest.id : null;
        if (digest && digest.id) {
            this.digest_id = digest.id;
        }
        // The active result always belongs to the active view. Opening history
        // hides that view, it does not change which document is active.
        if (this.mode !== 'history' && digest && digest.id) {
            this.viewed_digest_id = digest.id;
        }
        this.render_result(digest, this.$result, {});
    },

    handle_stream_event: function (event) {
        if (!event || !this.loading) return;
        if (event.seq) {
            if (event.seq <= (this.last_seq || 0)) return;
            this.last_seq = event.seq;
            this.save_active_job();
        }
        var type = event.type || event.stage;
        var previous_digest_id = this.digest_id;
        if (type === 'accepted' || type === 'preparing' || type === 'progress' ||
            type === 'content_delta' || type === 'delta' || type === 'finalizing' ||
            type === 'snapshot') {
            this.reconnect_attempts = 0;
        }

        if (event.digest_id) this.digest_id = event.digest_id;
        if (this.digest_id !== previous_digest_id) this.save_active_job();
        if (this.cancel_requested && this.digest_id) {
            this.cancel_requested = false;
            this.cancelling = false;
            this.cancel_generate();
        }

        if (type === 'accepted' || type === 'start') {
            this.$status.removeClass('NB-error').text(interpolate(
                gettext('Queued: %(stories)s stories from %(feeds)s sources'),
                { stories: event.story_count || 0, feeds: event.feed_count || 0 }, true));
            return;
        }
        if (type === 'preparing') {
            this.$status.removeClass('NB-error').text(interpolate(
                gettext('Preparing %(stories)s stories from %(feeds)s sources…'),
                { stories: event.story_count || 0, feeds: event.feed_count || 0 }, true));
            return;
        }
        if (type === 'progress') {
            var done = event.done || 0;
            var total = event.total || 0;
            var phase = event.phase || event.stage || '';
            var status_text;
            var progress_text;
            if (total <= 1) {
                status_text = gettext('Generating the digest…');
                progress_text = gettext('Writing the response');
            } else if (phase === 'synthesis' || done >= total) {
                status_text = interpolate(gettext('Synthesising themes from %(total)s batches…'), { total: total }, true);
                progress_text = gettext('Synthesis');
            } else if (done === 0) {
                status_text = interpolate(gettext('Analysing the first of %(total)s batches…'), { total: total }, true);
                progress_text = interpolate(gettext('Batch 0 of %(total)s'), { total: total }, true);
            } else {
                status_text = interpolate(gettext('Analysed %(done)s of %(total)s batches…'), { done: done, total: total }, true);
                progress_text = interpolate(gettext('Batch %(done)s of %(total)s'), { done: done, total: total }, true);
            }
            this.$status.removeClass('NB-error').text(status_text);
            this.set_stream_progress(progress_text);
            return;
        }
        if (type === 'content_delta' || type === 'delta') {
            this.set_stream_text((this.stream_buffer || '') + (event.text || ''));
            this.$status.removeClass('NB-error').text(gettext('Generating — live text is arriving…'));
            this.set_stream_progress(gettext('Receiving text from the model'));
            return;
        }
        if (type === 'finalizing') {
            this.$status.removeClass('NB-error').text(gettext('Checking citations and saving the result…'));
            this.set_stream_progress(gettext('Finalizing'));
            return;
        }
        if (type === 'snapshot') {
            if (event.overview) this.set_stream_text(event.overview);
            if (event.digest) {
                this.finished = true;
                this.finish_generate();
                this.clear_active_job();
                this.deliver_active_result(event.digest);
                return;
            }
            var status_text = {
                pending: gettext('Queued for the background worker…'),
                running: gettext('Generating — the task is still running…'),
                cancelled: gettext('Generation was cancelled.'),
                error: event.error || gettext('The digest failed.')
            }[event.status] || gettext('Reconnected to the digest task.');
            this.$status.toggleClass('NB-error', event.status === 'error').text(status_text);
            return;
        }
        if (type === 'completed' || type === 'done') {
            this.finished = true;
            this.finish_generate();
            this.clear_active_job();
            var digest = event.digest || event;
            this.digest_id = digest.id || this.digest_id;
            this.deliver_active_result(digest);
            return;
        }
        if (type === 'canceled') {
            this.finished = true;
            this.finish_generate();
            this.clear_active_job();
            this.$status.removeClass('NB-error').text(gettext('Generation cancelled.'));
            // A cancelled run still has whatever text arrived before the
            // worker stopped. Render it as a real cancelled document instead
            // of leaving the streaming placeholder on screen.
            var cancelled_digest = event.digest || {
                id: this.digest_id || event.digest_id,
                status: 'cancelled',
                overview: this.stream_buffer || '',
                bullets: [],
                sections: [],
                fallback: true,
                feed_count: this.run_feed_count,
                story_count: this.run_story_count,
                window_hours: this.run_window_hours,
                options: {}
            };
            if (!cancelled_digest.id) cancelled_digest.id = this.digest_id || event.digest_id;
            this.deliver_active_result(cancelled_digest);
            return;
        }
        if (type === 'failed' || type === 'error') {
            if (event.preview_changed || event.preview_required) {
                // The frozen scope no longer matches the preview. Do not keep
                // the old token or silently widen the selection: ask for a new
                // preview instead.
                this.finished = true;
                this.finish_generate();
                this.clear_active_job();
                this.invalidate_preview();
                this.$result.empty();
                this.show_preview_error(event.message || gettext('Preview again before generating.'));
                this.update_primary();
                return;
            }
            var failed_digest = event.digest;
            if (!failed_digest) failed_digest = this.local_failure_document(event.message);
            if (this.digest_id && !failed_digest.id) failed_digest.id = this.digest_id;
            this.finished = true;
            this.finish_generate();
            this.clear_active_job();
            this.deliver_active_result(failed_digest);
            this.$status.addClass('NB-error').text(event.message || gettext('The digest failed.'));
            return;
        }
    },

    cancel_generate: function () {
        var self = this;
        if (this.cancelling) return;
        if (!this.digest_id) {
            this.cancel_requested = true;
            this.cancelling = true;
            this.update_primary();
            this.$status.removeClass('NB-error').text(gettext('Waiting for the task to be confirmed before stopping…'));
            return;
        }
        var job_id = this.client_job_id;
        this.cancelling = true;
        this.update_primary();
        this.$status.removeClass('NB-error').text(gettext('Asking the worker to stop…'));
        $.ajax({
            url: NEWSBLUR.URLs['ai-digest-cancel'].replace('{digest_id}', this.digest_id),
            type: 'POST',
            dataType: 'json',
            headers: {'X-CSRFToken': NEWSBLUR.csrf_token()},
            success: function (payload) {
                // A late answer from an older run must not change the current run.
                if (!self.loading || self.client_job_id !== job_id) return;
                if (!payload || payload.code !== 1) {
                    self.cancelling = false;
                    self.update_primary();
                    NEWSBLUR.utils.show_message((payload && payload.message) || gettext('Could not cancel that digest.'));
                    return;
                }
                if (payload.status === 'cancelled') {
                    var digest = self.local_cancelled_document();
                    self.finish_generate();
                    self.clear_active_job();
                    self.deliver_active_result(digest);
                    self.$status.text(gettext('Generation cancelled.'));
                    return;
                }
                self.$status.text(gettext('Cancelling — waiting for the worker to stop…'));
            },
            error: function () {
                if (!self.loading || self.client_job_id !== job_id) return;
                self.cancelling = false;
                self.update_primary();
                NEWSBLUR.utils.show_message(gettext('Could not cancel that digest.'));
            }
        });
    },

    local_cancelled_document: function () {
        return {
            id: this.digest_id || this.active_result_id || null,
            status: 'cancelled',
            error: '',
            overview: this.stream_display(this.stream_buffer || ''),
            bullets: [],
            sections: [],
            fallback: true,
            feed_count: this.run_feed_count,
            story_count: this.run_story_count,
            window_hours: this.run_window_hours,
            model: '',
            options: {}
        };
    },

    generate_blocking: function (body) {
        var self = this;
        $.ajax({
            url: NEWSBLUR.URLs['ai-digest'],
            type: 'POST',
            dataType: 'json',
            contentType: 'application/json',
            data: JSON.stringify(body),
            success: function (payload) {
                self.finish_generate();
                if (payload && payload.code === 1 && payload.status === 'pending') {
                    self.poll_digest(payload.digest_id);
                } else if (payload && payload.code === 1) {
                    self.digest_id = payload.digest_id;
                    self.deliver_active_result(payload);
                } else {
                    self.show_error(payload && payload.message, payload && payload.retry_after, payload);
                }
            },
            error: function () {
                self.finish_generate();
                self.show_error(gettext('The digest could not be generated.'));
            }
        });
    },

    // A window with thousands of stories is built by a background worker, so the page
    // polls the digest row instead of holding one long request open.
    poll_digest: function (digest_id) {
        var self = this;
        this.stop_polling();
        this.polling = digest_id;
        this.$result.empty().append($.make('div', { className: 'NB-loading' }));
        this.show_progress({ progress_done: 0, progress_total: 0 });

        var tick = function () {
            if (self.polling !== digest_id) return;
            $.ajax({
                url: NEWSBLUR.URLs['ai-digest-detail'].replace('{digest_id}', digest_id),
                type: 'GET',
                dataType: 'json',
                success: function (payload) {
                    if (self.polling !== digest_id) return;
                    var digest = payload && payload.digest;
                    if (!digest) {
                        self.stop_polling();
                        self.finish_generate();
                        self.show_error(payload && payload.message);
                        return;
                    }
                    if (digest.status === 'error') {
                        self.stop_polling();
                        self.finish_generate();
                        self.show_error(digest.error || gettext('The digest could not be generated.'));
                        return;
                    }
                    if (digest.status !== 'done') {
                        self.show_progress(digest);
                        self.poll_timer = setTimeout(tick, 2500);
                        return;
                    }
                    self.stop_polling();
                    self.finish_generate();
                    self.deliver_active_result(digest);
                },
                error: function () {
                    self.stop_polling();
                    self.finish_generate();
                    self.show_error(gettext('The digest could not be generated.'));
                }
            });
        };
        this.poll_timer = setTimeout(tick, 1500);
    },

    show_progress: function (digest) {
        var done = digest.progress_done || 0;
        var total = digest.progress_total || 0;
        var text = total
            ? interpolate(gettext('Analysing %(done)s of %(total)s batches…'), { done: done, total: total }, true)
            : gettext('Collecting every story in this window…');
        this.$status.removeClass('NB-error').text(text);
        this.$result.empty().append(
            $.make('div', { className: 'NB-loading' }),
            $.make('div', { className: 'NB-digest-progress' }, text)
        );
    },

    stop_polling: function () {
        this.polling = null;
        if (this.poll_timer) {
            clearTimeout(this.poll_timer);
            this.poll_timer = null;
        }
    },

    finish_generate: function () {
        this.loading = false;
        if (this.repair_poll_timer) {
            clearTimeout(this.repair_poll_timer);
            this.repair_poll_timer = null;
        }
        this.stream_epoch += 1;
        this.cancelling = false;
        this.cancel_requested = false;
        this.stop_stream();
        this.$el.removeClass('NB-digest-running NB-digest-config-open');
        if (this.$config_toggle) this.$config_toggle.attr('aria-expanded', 'false').text(gettext('View settings'));
        this.update_run_meta();
        this.show_new_workspace();
        this.update_foot();
        this.update_primary();
    },

    show_preview_error: function (message) {
        this.$preview.removeClass('NB-hidden');
        this.$preview_content.empty();
        this.$preview_status.addClass('NB-error').text(message || gettext('Preview failed.'));
    },

    show_error: function (message, retry_after, payload) {
        if (payload && payload.preview_changed) {
            this.invalidate_preview();
            this.$result.empty();
            this.$status.addClass('NB-error').text(message || gettext('Preview again before generating.'));
            return;
        }
        var text = message || gettext('Something went wrong.');
        if (retry_after) {
            text = interpolate(gettext('%(message)s (%(seconds)s s)'),
                { message: text, seconds: retry_after }, true);
        }
        this.$result.empty();
        this.$status.addClass('NB-error').text(text);
    },

    status_info: function (payload) {
        var status = String((payload && payload.status) || '').toLowerCase();
        var partial = !!(payload && (payload.partial || (payload.options && payload.options.partial) ||
            (payload.coverage && payload.coverage.partial)));
        var cancelled = status === 'cancelled' || status === 'canceled';
        var failed = status === 'error' || status === 'failed';
        var known = {
            pending: gettext('Queued'),
            queued: gettext('Queued'),
            running: gettext('Running'),
            finalizing: gettext('Finalizing'),
            cancelling: gettext('Cancelling'),
            done: gettext('Completed'),
            completed: gettext('Completed')
        };
        var label;
        if (cancelled) label = gettext('Cancelled');
        else if (failed) label = gettext('Failed');
        else if (known[status] && !(partial && (status === 'done' || status === 'completed'))) label = known[status];
        else if (partial) label = gettext('Partial');
        else if (known[status]) label = known[status];
        else if (status) label = status.charAt(0).toUpperCase() + status.slice(1);
        else label = gettext('Unknown');
        return {
            status: status,
            partial: partial,
            cancelled: cancelled,
            failed: failed,
            label: label
        };
    },

    clear_theme: function () {
        this.theme_parent_id = null;
        this.theme_preview_token = null;
        this.theme_preview = null;
        this.theme_child_id = null;
        if (this.theme_poll_timer) {
            clearTimeout(this.theme_poll_timer);
            this.theme_poll_timer = null;
        }
        this.theme_polling = null;
        if (this.theme_panel) this.theme_panel.find('.NB-digest-theme-preview-card').remove();
        this.theme_panel = null;
    },

    preview_theme_update: function (parent_id, $panel) {
        var self = this;
        if (!parent_id || this.loading || this.theme_polling) return;
        this.theme_parent_id = parent_id;
        this.theme_preview_token = null;
        this.theme_panel = $panel;
        $panel.find('.NB-digest-theme-preview-card').remove();
        $.ajax({
            url: NEWSBLUR.URLs['ai-digest-themes'],
            type: 'POST',
            contentType: 'application/json',
            dataType: 'json',
            headers: {'X-CSRFToken': NEWSBLUR.csrf_token()},
            data: JSON.stringify({action: 'preview', parent_id: parent_id}),
            success: function (payload) {
                if (!payload || payload.code !== 1) {
                    self.theme_panel.find('.NB-digest-theme-actions').text(payload && payload.message || gettext('Could not preview themes.'));
                    return;
                }
                self.theme_preview = payload;
                self.theme_preview_token = payload.preview_token;
                self.render_theme_preview(payload, $panel);
                self.update_primary();
            },
            error: function () {
                self.theme_panel.find('.NB-digest-theme-actions').text(gettext('Could not preview themes.'));
            }
        });
    },

    render_theme_preview: function (payload, $panel) {
        var self = this;
        var $card = $.make('div', { className: 'NB-digest-theme-preview-card' });
        $card.append($.make('p', { className: 'NB-digest-theme-preview-title' },
            gettext('Preview only — no AI request was made.')));
        $card.append($.make('p', { className: 'NB-digest-theme-preview-meta' },
            interpolate(gettext('%(valid)s saved summaries · %(missing)s without summaries · %(calls)s request · about %(tokens)s tokens · output %(language)s'),
                { valid: payload.valid_count || 0, missing: payload.missing_count || 0,
                  calls: payload.calls || 1, tokens: payload.estimated_tokens || 0,
                  language: payload.language || '—' }, true)));
        $card.append($.make('p', { className: 'NB-digest-theme-preview-note' },
            gettext('Only the saved article summaries are sent. Source articles are not fetched and article summaries are not regenerated.')));
        $card.append($.make('button', {
            type: 'button', className: 'NB-digest-theme-confirm'
        }, gettext('Generate themes from these summaries')));
        $panel.prepend($card);
    },

    generate_theme_update: function () {
        var self = this;
        if (!this.theme_parent_id || !this.theme_preview_token || this.theme_polling) return;
        this.theme_polling = true;
        this.$generate.prop('disabled', true).text(gettext('Generating themes…'));
        if (this.theme_panel) this.theme_panel.find('.NB-digest-theme-confirm').prop('disabled', true);
        $.ajax({
            url: NEWSBLUR.URLs['ai-digest-themes'],
            type: 'POST',
            contentType: 'application/json',
            dataType: 'json',
            headers: {'X-CSRFToken': NEWSBLUR.csrf_token()},
            data: JSON.stringify({
                parent_id: this.theme_parent_id,
                preview_token: this.theme_preview_token,
                idempotency_key: 'theme-ui:' + this.theme_parent_id + ':' + String(this.theme_preview_token).slice(0, 28)
            }),
            success: function (payload) {
                if (!payload || payload.code !== 1) {
                    self.theme_polling = false;
                    self.update_primary();
                    if (self.theme_panel) self.theme_panel.find('.NB-digest-theme-actions').text(payload && payload.message || gettext('Could not generate themes.'));
                    return;
                }
                self.theme_child_id = payload.digest_id;
                self.poll_theme_update(payload.digest_id, self.theme_parent_id);
            },
            error: function () {
                self.theme_polling = false;
                self.update_primary();
                if (self.theme_panel) self.theme_panel.find('.NB-digest-theme-actions').text(gettext('Could not generate themes.'));
            }
        });
    },

    poll_theme_update: function (child_id, parent_id) {
        var self = this;
        $.ajax({
            url: NEWSBLUR.URLs['ai-digest-detail'].replace('{digest_id}', child_id),
            dataType: 'json',
            success: function (payload) {
                var digest = payload && payload.digest;
                if (!digest || digest.status === 'pending' || digest.status === 'running') {
                    self.theme_poll_timer = setTimeout(function () { self.poll_theme_update(child_id, parent_id); }, 1200);
                    return;
                }
                self.theme_polling = false;
                if (digest.status === 'error') {
                    self.update_primary();
                    if (self.theme_panel) self.theme_panel.find('.NB-digest-theme-actions').text(gettext('Theme generation failed; the previous themes are still available.'));
                    return;
                }
                self.clear_theme();
                if (self.mode === 'history' && self.history_detail) {
                    self.open_history_item(parent_id);
                    return;
                }
                $.ajax({
                    url: NEWSBLUR.URLs['ai-digest-detail'].replace('{digest_id}', parent_id),
                    dataType: 'json',
                    success: function (result) {
                        if (result && result.digest) self.deliver_active_result(result.digest);
                        self.update_primary();
                    },
                    error: function () { self.update_primary(); }
                });
            },
            error: function () {
                self.theme_poll_timer = setTimeout(function () { self.poll_theme_update(child_id, parent_id); }, 1800);
            }
        });
    },

    render_result: function (payload, $target, options) {
        var self = this;
        options = options || {};
        var is_history = !!options.history;
        if (!is_history) {
            this.result = payload;
            this.active_result = payload;
            this.active_result_id = payload && payload.id ? payload.id : null;
            if (payload && payload.id && this.mode !== 'history') this.viewed_digest_id = payload.id;
            this.$el.addClass('NB-digest-has-result');
            this.$intro.addClass('NB-hidden');
            this.$preview.addClass('NB-hidden');
            this.$active_view.removeClass('NB-hidden');
            this.update_run_meta();
            $target = this.$result;
        } else {
            this.history_result = payload;
            this.history_digest_id = payload && payload.id ? payload.id : null;
            $target = this.$history_detail;
        }
        var bullets = _.filter(payload.bullets || [], function (bullet) {
            var text = typeof bullet === 'string' ? bullet : (bullet.text || '');
            return text.trim().length > 0;
        });
        var top_cov = payload.coverage || {};
        var top_line = '';
        if (top_cov.matched != null) {
            var top_gaps = (top_cov.missing || 0) + (top_cov.failed || 0);
            var top_parts = [
                interpolate(gettext('Original matched %(matched)s'), {
                    matched: top_cov.matched || 0
                }, true),
                interpolate(gettext('Current scope %(scope)s'), {
                    scope: top_cov.scope_total != null ? top_cov.scope_total : (top_cov.matched || 0)
                }, true),
                interpolate(gettext('Planned send %(sent)s'), { sent: top_cov.submitted || 0 }, true),
                interpolate(gettext('Summarized %(valid)s'), { valid: top_cov.valid || 0 }, true),
                interpolate(gettext('Gaps %(gaps)s'), { gaps: top_gaps }, true)
            ];
            if (payload.digest_mode === 'fast') top_parts.push(gettext('Fast sample'));
            var repairs = payload.repairs || [];
            var last_repair = repairs.length ? repairs[repairs.length - 1] : null;
            if (last_repair && last_repair.added_ids && last_repair.added_ids.length) {
                top_parts.push(interpolate(gettext('Repaired %(count)s'), {
                    count: last_repair.added_ids.length
                }, true));
            }
            var output_language = payload.options && payload.options.output_language;
            if (output_language) {
                var output_names = {'zh-Hans': gettext('Simplified Chinese'), 'zh-Hant': gettext('Traditional Chinese'), en: gettext('English')};
                top_parts.push(interpolate(gettext('Output %(language)s'), {
                    language: output_names[output_language] || output_language
                }, true));
            }
            var language_audit = payload.options && payload.options.language_audit;
            if (language_audit && language_audit.warning) {
                top_parts.push(interpolate(gettext('Language check: %(count)s warning(s)'), {
                    count: language_audit.warning
                }, true));
            }
            var theme_state = payload.options && payload.options.themes_status;
            if (theme_state && theme_state !== 'ok') {
                var theme_state_names = {
                    stale: gettext('themes stale'), missing: gettext('themes missing'),
                    failed: gettext('themes failed'), pending: gettext('themes updating'),
                    partial: gettext('themes partial'),
                    unknown: gettext('theme coverage unknown')
                };
                top_parts.push(theme_state_names[theme_state] || theme_state);
            }
            top_line = top_parts.join(' · ');
        }
        if (!is_history) {
            if (top_line) {
                this.$status.removeClass('NB-error').text(top_line);
            } else {
                this.$status.removeClass('NB-error').text(interpolate(
                    gettext('%(themes)s themes · %(feeds)s sources · %(stories)s stories · %(hours)s h'),
                    {
                        themes: bullets.length,
                        feeds: payload.feed_count != null ? payload.feed_count : this.run_feed_count,
                        stories: payload.story_count != null ? payload.story_count : this.run_story_count,
                        hours: payload.window_hours != null ? payload.window_hours : this.run_window_hours
                    }, true));
            }
        }

        var info = this.status_info(payload);
        var result_mode = (payload.options && (payload.options.depth || payload.options.length)) || '';
        var $tool_children = [];
        var has_overview = !!(payload.overview && String(payload.overview).trim().length);
        var can_export = !!(bullets.length || has_overview || (payload.items || []).length);
        if (is_history) {
            $tool_children.push($.make('button', {
                type: 'button', className: 'NB-digest-history-back'
            }, gettext('Back to history')));
            if (info.status === 'pending' || info.status === 'running' || info.status === 'cancelling') {
                $tool_children.push($.make('button', {
                    type: 'button', className: 'NB-digest-history-refresh'
                }, gettext('Refresh')));
            }
        }
        $tool_children.push($.make('span', {
            className: 'NB-digest-state NB-digest-state-' + (info.status || 'unknown')
        }, info.label));
        if (result_mode) {
            $tool_children.push($.make('span', { className: 'NB-digest-mode-chip' },
                this.mode_label_for(result_mode === 'brief' ? 'standard' : result_mode)));
        }
        $tool_children.push(
            $.make('button', {
                type: 'button', className: 'NB-digest-copy',
                'data-doc-scope': is_history ? 'history' : 'active',
                disabled: can_export ? null : 'disabled'
            }, gettext('Copy')),
            $.make('button', {
                type: 'button', className: 'NB-digest-download',
                'data-doc-scope': is_history ? 'history' : 'active',
                disabled: can_export ? null : 'disabled'
            }, gettext('Download'))
        );
        if (!is_history) {
            $tool_children.push($.make('button', {
                type: 'button', className: 'NB-digest-regenerate'
            }, gettext('Preview again')));
        }
        var $tools = $.make('div', { className: 'NB-digest-tools' }, $tool_children);

        var $bullets = $.make('ul', { className: 'NB-digest-bullets' });
        var citations = this.citation_index(payload);
        _.each(bullets, function (bullet) {
            $bullets.append(self.render_bullet(bullet, payload, citations));
        });

        var $overview;
        if (payload.fallback || (!bullets.length && has_overview)) {
            $overview = $.make('div', {
                className: 'NB-digest-overview' + (payload.fallback ? ' NB-digest-fallback' : '')
            });
            $overview.html(this.document_html(payload.overview, citations));
        } else {
            $overview = $bullets;
        }

        var $sources = $.make('div', { className: 'NB-digest-sources' });
        _.each(payload.sections || [], function (section) {
            $sources.append(self.render_source_row(section, payload.id));
        });

        var $summary = $.make('div', { className: 'NB-digest-summary' }, [$overview]);
        var $doc = $.make('div', {
            className: 'NB-digest-doc',
            'data-doc-scope': is_history ? 'history' : 'active'
        }, [$tools]);
        if (is_history && top_line) {
            $doc.append($.make('div', {
                className: 'NB-digest-run-meta NB-digest-topline'
            }, top_line));
        }
        $doc.append(this.render_result_header(payload, is_history));
        var $after_body = $.make('div', { className: 'NB-digest-result-secondary' });
        var coverage = payload.coverage || (payload.options && payload.options.coverage);
        if (payload.coverage) {
            var cov = payload.coverage;
            var cov_parts = [interpolate(gettext('%(valid)s of %(scope)s in scope summarized'), {
                valid: cov.valid || 0, scope: cov.scope_total != null ? cov.scope_total : (cov.matched || 0)
            }, true)];
            if (cov.submitted != null) {
                cov_parts.push(interpolate(gettext('%(submitted)s submitted'), { submitted: cov.submitted }, true));
            }
            if (cov.selected != null) {
                cov_parts.push(interpolate(gettext('%(selected)s selected for the model'), {
                    selected: cov.selected
                }, true));
            }
            if (cov.not_requested) {
                cov_parts.push(interpolate(gettext('%(count)s not requested'), {
                    count: cov.not_requested
                }, true));
            }
            if (cov.not_selected) {
                cov_parts.push(interpolate(gettext('Not selected %(count)s'), {
                    count: cov.not_selected
                }, true));
            }
            if (cov.omitted) {
                cov_parts.push(interpolate(gettext('Not sent %(count)s'), {
                    count: cov.omitted
                }, true));
            }
            if (cov.truncated) {
                cov_parts.push(interpolate(gettext('Truncated %(count)s'), {
                    count: cov.truncated
                }, true));
            }
            if (cov.content_missing) {
                cov_parts.push(interpolate(gettext('%(count)s without article text'), {
                    count: cov.content_missing
                }, true));
            }
            if (cov.failed) {
                cov_parts.push(interpolate(gettext('%(count)s failed'), { count: cov.failed }, true));
            }
            if (cov.missing) {
                cov_parts.push(interpolate(gettext('%(count)s missing'), { count: cov.missing }, true));
            }
            if (cov.themes != null) {
                cov_parts.push(interpolate(gettext('%(themes)s themes'), { themes: cov.themes }, true));
            }
            var citation_audit = payload.options && payload.options.citation_audit;
            if (citation_audit && citation_audit.occurrence_count != null &&
                citation_audit.unique_story_count != null) {
                cov_parts.push(interpolate(
                    gettext('Citations %(occurrences)s · %(unique)s unique stories'), {
                        occurrences: citation_audit.occurrence_count,
                        unique: citation_audit.unique_story_count
                    }, true));
            }
            if (payload.digest_mode === 'fast') cov_parts.push(gettext('Fast mode'));
            if (payload.model) cov_parts.push(payload.model);
            if (payload.repairs && payload.repairs.length) {
                var repair_tokens = 0, repair_attempts = 0;
                _.each(payload.repairs, function (repair) {
                    repair_tokens += parseInt(repair.tokens || 0, 10) || 0;
                    repair_attempts += parseInt(repair.provider_attempts || 0, 10) || 0;
                });
                cov_parts.push(interpolate(gettext('Repair calls %(attempts)s · %(tokens)s tokens'), {
                    attempts: repair_attempts, tokens: repair_tokens
                }, true));
            }
            var $coverage_details = $.make('details', { className: 'NB-digest-coverage-details' }, [
                $.make('summary', {}, gettext('Coverage details')),
                $.make('div', { className: 'NB-digest-run-meta' }, cov_parts.join(' · '))
            ]);
            if (cov.by_feed && cov.by_feed.length) {
                var $feed_rows = $.make('div', { className: 'NB-digest-coverage-feeds' });
                _.each(cov.by_feed, function (feed) {
                    var feed_parts = [
                        feed.feed_title || String(feed.feed_id || ''),
                        interpolate(gettext('%(valid)s of %(total)s summarized'), {
                            valid: feed.processed || 0, total: feed.matched || 0
                        }, true)
                    ];
                    if (feed.selected != null) {
                        feed_parts.push(interpolate(gettext('Selected %(count)s'), {
                            count: feed.selected
                        }, true));
                    }
                    if (feed.not_selected) {
                        feed_parts.push(interpolate(gettext('Not selected %(count)s'), {
                            count: feed.not_selected
                        }, true));
                    }
                    $feed_rows.append($.make('div', {
                        className: 'NB-digest-receipt-line NB-digest-coverage-feed'
                    }, feed_parts.join(' · ')));
                });
                $coverage_details.append($.make('div', { className: 'NB-digest-coverage-feeds-wrap' }, [
                    $.make('div', { className: 'NB-digest-receipt-subhead' }, gettext('Per-source coverage')),
                    $feed_rows
                ]));
            }
            var plan_info = (payload.options && payload.options.plan) || null;
            var audit_info = (payload.options && payload.options.input_audit) || null;
            if (plan_info || audit_info) {
                var plan_bits = [];
                if (plan_info && plan_info.calls) {
                    plan_bits.push(interpolate(gettext('Planned: %(map)s map + %(merge)s merge + %(single)s single, %(items)s items'),
                        {map: plan_info.map_calls || 0, merge: plan_info.merge_calls || 0,
                         single: plan_info.single_calls || 0, items: plan_info.planned_count || 0}, true));
                }
                if (audit_info && audit_info.sent_ids_hash) {
                    plan_bits.push(interpolate(gettext('Actual sent IDs: %(count)s · hash %(hash)s'),
                        {count: audit_info.sent_count || 0,
                         hash: (audit_info.sent_ids_hash || '').slice(0, 12) || '—'}, true));
                }
                if (plan_bits.length) {
                    $coverage_details.append($.make('div', { className: 'NB-digest-run-meta NB-digest-plan-actual' }, plan_bits.join(' · ')));
                }
            }
            $after_body.append($coverage_details);
        } else if (coverage) {
            var sent = coverage.sent || 0;
            var picked = coverage.picked || 0;
            var skipped = Math.max(0, picked - sent);
            var run_parts = [interpolate(gettext('Sent %(sent)s of %(picked)s picked stories'), {
                sent: sent, picked: picked
            }, true)];
            if (skipped) {
                run_parts.push(interpolate(gettext('%(skipped)s skipped'), { skipped: skipped }, true));
            }
            if (payload.model) {
                run_parts.push(payload.model);
            }
            $after_body.append($.make('div', { className: 'NB-digest-run-meta' }, run_parts.join(' · ')));
        } else if (payload.model) {
            $after_body.append($.make('div', { className: 'NB-digest-run-meta' }, payload.model));
        }
        if (payload.coverage && payload.items && payload.items.length) {
            var gap_items = _.filter(payload.items, function (item) {
                return item.status === 'missing' || item.status === 'failed';
            });
            if (gap_items.length) {
                $after_body.append($.make('div', { className: 'NB-digest-gap-actions' }, [
                    $.make('button', {
                        type: 'button', className: 'NB-digest-view-gaps'
                    }, gettext('View gaps')),
                    $.make('button', {
                        type: 'button', className: 'NB-digest-gap-preview'
                    }, interpolate(gettext('Repair missing (%(count)s)'), { count: gap_items.length }, true))
                ]));
            }
        }
        var is_legacy = payload.digest_mode === 'legacy' || (!payload.items && (payload.schema_version || 1) < 2);
        var items = payload.items || [];
        if (is_legacy) {
            $doc.append($.make('div', { className: 'NB-digest-legacy-banner' },
                gettext('Legacy digest: this saved summary has no per-article coverage and was not regenerated.')));
            $doc.append($summary);
        } else {
            var default_tab = result_mode === 'fast' ? 'themes' : 'articles';
            var themes_active = default_tab === 'themes';
            var selected_scope_view = payload.options && payload.options.scope === 'selected' &&
                payload.coverage && payload.coverage.scope_total < payload.coverage.matched;
            var $result_tabs = $.make('div', {
                className: 'NB-digest-result-tabs', role: 'tablist',
                'aria-label': gettext('Digest view')
            });
            $result_tabs.append($.make('button', {
                type: 'button', className: 'NB-digest-result-tab' + (themes_active ? ' NB-active' : ''),
                role: 'tab', 'aria-selected': themes_active ? 'true' : 'false', 'data-result-tab': 'themes'
            }, gettext('Themes')));
            $result_tabs.append($.make('button', {
                type: 'button', className: 'NB-digest-result-tab' + (!themes_active ? ' NB-active' : ''),
                role: 'tab', 'aria-selected': !themes_active ? 'true' : 'false', 'data-result-tab': 'articles'
            }, selected_scope_view
                ? interpolate(gettext('Articles (%(scope)s of %(matched)s)'), {
                    scope: payload.coverage.scope_total, matched: payload.coverage.matched
                }, true)
                : interpolate(gettext('Articles (%(count)s)'), { count: items.length }, true)));
            var theme_status = (payload.options && payload.options.themes_status) ||
                (bullets.length ? 'unknown' : 'missing');
            var theme_stale = !!(payload.options && payload.options.themes_stale);
            var theme_labels = {
                ok: gettext('Themes ready'),
                missing: gettext('Themes not generated'),
                stale: gettext('Themes need updating'),
                failed: gettext('Theme generation failed'),
                pending: gettext('Theme refresh in progress'),
                partial: gettext('Themes partially generated'),
                unknown: gettext('Theme coverage unknown')
            };
            var $theme_actions = $.make('div', { className: 'NB-digest-theme-actions' }, [
                $.make('span', { className: 'NB-digest-theme-status' },
                    (theme_labels[theme_status] || gettext('Themes not generated')) +
                    (theme_stale && theme_status !== 'stale' ? ' · ' + gettext('stale') : '')),
                $.make('button', {
                    type: 'button', className: 'NB-digest-theme-preview',
                    'data-parent-id': payload.id || ''
                }, theme_status === 'ok' && !theme_stale
                    ? gettext('Update themes')
                    : gettext('Generate themes'))
            ]);
            var $themes_panel = $.make('div', {
                className: 'NB-digest-tab-panel' + (themes_active ? '' : ' NB-hidden'),
                'data-result-panel': 'themes', role: 'tabpanel'
            }, [$summary, $theme_actions]);
            var $articles_panel = $.make('div', {
                className: 'NB-digest-tab-panel NB-digest-articles' + (themes_active ? ' NB-hidden' : ''),
                'data-result-panel': 'articles', role: 'tabpanel'
            }, [
                $.make('div', { className: 'NB-digest-items-toolbar' }, [
                    $.make('input', {
                        type: 'search', className: 'NB-digest-items-search',
                        placeholder: gettext('Search articles'),
                        'aria-label': gettext('Search articles')
                    }),
                    $.make('select', {
                        className: 'NB-digest-items-status',
                        'aria-label': gettext('Article summary status')
                    }, [
                        $.make('option', { value: 'all' }, gettext('All articles')),
                        $.make('option', { value: 'gaps' }, gettext('Gaps only')),
                        $.make('option', { value: 'summarized' }, gettext('Summarized')),
                        $.make('option', { value: 'pending' }, gettext('Waiting for summary')),
                        $.make('option', { value: 'not_requested' }, gettext('Not summarized')),
                        $.make('option', { value: 'content_missing' }, gettext('No article text')),
                        $.make('option', { value: 'missing' }, gettext('Missing summary')),
                        $.make('option', { value: 'failed' }, gettext('Failed')),
                        $.make('option', { value: 'cancelled' }, gettext('Cancelled'))
                    ]),
                    $.make('select', {
                        className: 'NB-digest-items-source',
                        'aria-label': gettext('Filter by source')
                    }, [
                        $.make('option', { value: 'all' }, gettext('All sources'))
                    ]),
                    $.make('span', { className: 'NB-digest-items-count' })
                ]),
                $.make('div', { className: 'NB-digest-items-list' }),
                $.make('div', { className: 'NB-digest-items-pager' })
            ]);
            if (selected_scope_view) {
                $articles_panel.find('.NB-digest-items-status').val('summarized');
                $doc.data('item-status', 'summarized').data('item-page', 1);
            }
            $doc.append($result_tabs, $themes_panel, $articles_panel);
        }
        if (info.cancelled) {
            $doc.prepend($.make('div', { className: 'NB-digest-cancelled-warning' },
                bullets.length || payload.overview
                    ? gettext('Generation cancelled. This is the text saved before cancellation; it is not a complete digest.')
                    : gettext('Generation cancelled. No summary was saved.')));
        } else if (info.failed) {
            $doc.prepend($.make('div', { className: 'NB-digest-cancelled-warning' },
                payload.error ? interpolate(gettext('Generation failed: %(error)s'), { error: payload.error }, true)
                    : gettext('Generation failed. No summary was saved.')));
        } else if (info.partial) {
            var reasons = (payload.coverage && payload.coverage.partial_reasons) || payload.partial_reasons || [];
            var reason_labels = {
                map_batch_failed: gettext('a batch failed'),
                map_items_missing: gettext('a batch omitted article summaries'),
                items_missing: gettext('some article summaries are missing'),
                merge_parse_failed: gettext('the final merge could not be parsed'),
                batch_failed_or_parse_failed: gettext('a batch or the final merge failed'),
                output_limit: gettext('the output limit was reached')
            };
            var reason_text = _.map(reasons, function (reason) { return reason_labels[reason] || reason; }).join('; ');
            $doc.prepend($.make('div', { className: 'NB-digest-partial-warning' },
                reason_text
                    ? interpolate(gettext('Partial result — %(reasons)s. Available summaries are shown; this digest is not complete.'), { reasons: reason_text }, true)
                    : gettext('Partial result — some summaries are missing. Available summaries are shown; this digest is not complete.')));
        }
        var $source_details = $.make('details', { className: 'NB-digest-source-disclosure' }, [
            $.make('summary', {}, interpolate(gettext('Sources (%(count)s)'), {
                count: (payload.sections || []).length
            }, true)),
            $sources
        ]);
        if (is_legacy) {
            $doc.append($source_details);
        } else {
            $doc.find('[data-result-panel="themes"]').append($source_details);
        }
        $after_body.append(this.render_receipt(payload));
        $doc.append($after_body);
        $target.empty().append($doc);
        if (!is_legacy) this.draw_items($doc);
    },

    item_status_label: function (status, item) {
        if (item && item.repaired && status === 'summarized') return gettext('Repaired summary');
        return {
            summarized: gettext('Summarized'),
            not_requested: gettext('Not summarized'),
            pending: gettext('Waiting for summary'),
            content_missing: gettext('No article text'),
            missing: gettext('Missing summary'),
            failed: gettext('Failed'),
            cancelled: gettext('Cancelled')
        }[status] || status || gettext('Missing summary');
    },

    show_result_gaps: function () {
        var $scope = this.mode === 'history' ? this.$history_detail : this.$result;
        var $doc = $scope.find('.NB-digest-doc');
        if (!$doc.length) return;
        var $articles = $doc.find('.NB-digest-result-tab[data-result-tab="articles"]');
        if ($articles.length) this.switch_result_tab($articles);
        $doc.data('item-status', 'gaps').data('item-page', 1);
        this.draw_items($doc);
    },

    preview_gap_retry: function () {
        var payload = this.mode === 'history' ? this.history_result : (this.active_result || this.result);
        if (!payload || !payload.items || !payload.id) return;
        var missing = _.filter(payload.items, function (item) {
            return item.status === 'missing' || item.status === 'failed';
        });
        if (!missing.length) return;
        if (payload.status && payload.status !== 'done') {
            this.show_preview_error(gettext('Wait for this digest to finish before repairing its gaps.'));
            return;
        }
        this.repair_parent_id = payload.id;
        this.repair_parent = payload;
        this.repair_child_id = null;
        this.hours = payload.window_hours || this.hours;
        this.preview_until = payload.until || '';
        if (payload.options) {
            if (payload.options.depth) this.depth = payload.options.depth;
            if (payload.options.language) this.language = payload.options.language;
            if (_.isArray(payload.options.source_languages)) this.source_languages = payload.options.source_languages.slice();
        }
        this.preview();
    },

    switch_result_tab: function ($tab) {
        var $doc = $tab.closest('.NB-digest-doc');
        var name = $tab.attr('data-result-tab');
        $doc.find('.NB-digest-result-tab').each(function () {
            var active = $(this).attr('data-result-tab') === name;
            $(this).toggleClass('NB-active', active).attr('aria-selected', active ? 'true' : 'false');
        });
        $doc.find('.NB-digest-tab-panel').each(function () {
            $(this).toggleClass('NB-hidden', $(this).attr('data-result-panel') !== name);
        });
        if (name === 'articles') this.draw_items($doc);
    },

    draw_items: function ($doc) {
        var self = this;
        var scope = $doc.attr('data-doc-scope') || 'active';
        var payload = scope === 'history' ? this.history_result : this.result;
        if (!payload) return;
        var items = payload.items || [];
        var status = $doc.data('item-status') || 'all';
        var source = String($doc.data('item-source') || 'all');
        var query = String($doc.data('item-query') || '').trim().toLowerCase();
        var source_counts = {};
        _.each(items, function (item) {
            var key = String(item.feed_id != null ? item.feed_id : (item.feed_title || 'unknown'));
            if (!source_counts[key]) source_counts[key] = { label: item.feed_title || key, count: 0 };
            source_counts[key].count += 1;
        });
        if (source !== 'all' && !source_counts[source]) {
            source = 'all';
            $doc.data('item-source', 'all');
        }
        var $source = $doc.find('.NB-digest-items-source').empty();
        $source.append($.make('option', { value: 'all' }, gettext('All sources')));
        _.each(_.keys(source_counts).sort(), function (key) {
            var info = source_counts[key];
            $source.append($.make('option', { value: key }, info.label + ' (' + info.count + ')'));
        });
        $source.val(source);
        var filtered = _.filter(items, function (item) {
            if (status === 'gaps') {
                if (item.status !== 'missing' && item.status !== 'failed' && item.status !== 'content_missing') return false;
            } else if (status !== 'all' && item.status !== status) return false;
            if (source !== 'all' && String(item.feed_id != null ? item.feed_id : (item.feed_title || 'unknown')) !== source) return false;
            if (!query) return true;
            var haystack = [item.title, item.feed_title, item.ai_summary, item.source_excerpt]
                .join(' ').toLowerCase();
            return haystack.indexOf(query) !== -1;
        });
        var page_size = 25;
        var pages = Math.max(1, Math.ceil(filtered.length / page_size));
        var page = Math.max(1, Math.min(pages, parseInt($doc.data('item-page'), 10) || 1));
        $doc.data('item-page', page);
        var start = (page - 1) * page_size;
        var slice = filtered.slice(start, start + page_size);
        var citations = this.citation_index(payload);
        var $list = $doc.find('.NB-digest-items-list').empty();
        var $count = $doc.find('.NB-digest-items-count').empty();
        var $pager = $doc.find('.NB-digest-items-pager').empty();
        if (!items.length) {
            $list.append($.make('p', { className: 'NB-digest-empty' }, gettext('No article summaries were saved for this digest.')));
        } else if (!filtered.length) {
            $list.append($.make('p', { className: 'NB-digest-empty' }, gettext('No articles match this filter.')));
        }
        if (filtered.length) {
            $count.text(interpolate(gettext('Showing %(from)s–%(to)s of %(total)s'), {
                from: start + 1, to: Math.min(filtered.length, start + page_size), total: filtered.length
            }, true));
        } else {
            $count.text(interpolate(gettext('%(total)s articles'), { total: items.length }, true));
        }
        var groups = {}, group_order = [];
        _.each(slice, function (item) {
            var key = String(item.feed_id != null ? item.feed_id : (item.feed_title || 'unknown'));
            if (!groups[key]) { groups[key] = { label: item.feed_title || key, items: [] }; group_order.push(key); }
            groups[key].items.push(item);
        });
        var filtered_by_source = {};
        _.each(filtered, function (item) {
            var key = String(item.feed_id != null ? item.feed_id : (item.feed_title || 'unknown'));
            if (!filtered_by_source[key]) filtered_by_source[key] = { total: 0, valid: 0 };
            filtered_by_source[key].total += 1;
            if (item.status === 'summarized') filtered_by_source[key].valid += 1;
        });
        var collapsed_state = $doc.data('item-collapsed') || {};
        _.each(group_order, function (key) {
            var group = groups[key];
            var counts = filtered_by_source[key] || { total: 0, valid: 0 };
            var collapsed = !!collapsed_state[key];
            var $body = $.make('div', { className: 'NB-digest-item-group-body' + (collapsed ? ' NB-hidden' : '') });
            _.each(group.items, function (item) {
                var href = self.safe_url(item.permalink);
                var story_hash = item.story_hash || item.hash || '';
                var readerHref = item.feed_id && story_hash ?
                    '/site/' + item.feed_id + '/?story=' + encodeURIComponent(story_hash) : '';
                var $title;
                if (readerHref || href) {
                    $title = $.make('a', {
                        className: 'NB-digest-item-title', href: readerHref || href,
                        target: '_blank', rel: 'noopener noreferrer'
                    }, item.title || '—');
                } else {
                    $title = $.make('span', { className: 'NB-digest-item-title' }, item.title || '—');
                }
                var $row = $.make('article', {
                    className: 'NB-digest-item NB-digest-item-' + (item.status || 'missing')
                });
                if (item.language_status === 'warning') {
                    $row.addClass('NB-digest-item-language-warning');
                }
                $row.append($.make('div', { className: 'NB-digest-item-head' }, [
                    $title,
                    $.make('span', { className: 'NB-digest-item-status' }, self.item_status_label(item.status, item)),
                    (item.language_status === 'warning' ? $.make('span', { className: 'NB-digest-item-language-warning-label' }, gettext('Language check: warning')) : '')
                ]));
                var meta = [];
                if (item.feed_title) meta.push(item.feed_title);
                if (item.date) meta.push(self.format_history_time(item.date));
                if (meta.length || (readerHref && href)) {
                    var $meta = $.make('div', { className: 'NB-digest-item-meta' }, meta.join(' · '));
                    if (readerHref && href) {
                        if (meta.length) $meta.append(document.createTextNode(' · '));
                        $meta.append($.make('a', {
                            className: 'NB-digest-item-permalink', href: href,
                            target: '_blank', rel: 'noopener noreferrer'
                        }, gettext('Original')));
                    }
                    $row.append($meta);
                }
                if (item.ai_summary) {
                    var $summary = $.make('div', { className: 'NB-digest-item-summary' });
                    $summary.html(self.document_html(item.ai_summary, citations));
                    $row.append($summary);
                }
                if (item.saved_fulltext_available) {
                    $row.append($.make('p', { className: 'NB-digest-item-fulltext' }, interpolate(
                        gettext('Saved full text available · %(count)s characters'),
                        { count: item.saved_fulltext_chars || 0 }, true)));
                }
                if (item.source_excerpt) {
                    var excerpt = String(item.source_excerpt);
                    $row.append($.make('details', { className: 'NB-digest-item-source NB-digest-item-source-preview' }, [
                        $.make('summary', {}, interpolate(
                            gettext('Feed source excerpt · %(count)s characters'),
                            { count: excerpt.length }, true)),
                        $.make('p', {}, excerpt)
                    ]));
                }
                if (item.input_excerpt) {
                    var input_excerpt = String(item.input_excerpt);
                    var input_label = item.input_excerpt_strategy === 'head_middle_tail'
                        ? gettext('Model input excerpt (head, middle and end) · %(count)s characters')
                        : gettext('Model input excerpt · %(count)s characters');
                    $row.append($.make('details', { className: 'NB-digest-item-input' }, [
                        $.make('summary', {}, interpolate(input_label, { count: input_excerpt.length }, true)),
                        $.make('p', {}, input_excerpt)
                    ]));
                }
                $body.append($row);
            });
            var $head = $.make('button', {
                type: 'button', className: 'NB-digest-item-group-head',
                'data-feed-id': key, 'aria-expanded': collapsed ? 'false' : 'true'
            }, [
                $.make('span', { className: 'NB-digest-item-group-name' }, group.label),
                $.make('span', { className: 'NB-digest-item-group-count' },
                    interpolate(gettext('%(count)s articles · %(valid)s summarized'), {
                        count: counts.total, valid: counts.valid
                    }, true))
            ]);
            $list.append($.make('section', { className: 'NB-digest-item-group' }, [$head, $body]));
        });
        if (filtered.length > page_size) {
            $pager.append($.make('button', {
                type: 'button', className: 'NB-digest-items-page NB-digest-items-prev',
                'data-item-page': page - 1, disabled: page <= 1 ? 'disabled' : null
            }, gettext('Previous')));
            $pager.append($.make('span', { className: 'NB-digest-items-page-label' },
                interpolate(gettext('Page %(page)s of %(pages)s'), { page: page, pages: pages }, true)));
            $pager.append($.make('button', {
                type: 'button', className: 'NB-digest-items-page NB-digest-items-next',
                'data-item-page': page + 1, disabled: page >= pages ? 'disabled' : null
            }, gettext('Next')));
        }
    },

    citation_index: function (payload) {
        var stories = {};
        _.each((payload && payload.sections) || [], function (section) {
            // Sections keep a full citations map (the visible stories list is
            // bounded), so numbering must resolve against the whole read set.
            _.each(section.citations || {}, function (story, hash) {
                if (!hash || !story || stories[hash]) return;
                stories[hash] = {
                    hash: hash, title: story.title || '', permalink: story.permalink || '',
                    feed_id: story.feed_id != null ? story.feed_id : section.feed_id
                };
            });
            _.each(section.stories || [], function (story) {
                if (story.hash && !stories[story.hash]) {
                    stories[story.hash] = $.extend({}, story, {
                        feed_id: story.feed_id != null ? story.feed_id : section.feed_id
                    });
                }
            });
        });
        var numbers = {};
        var ordered = [];
        var next = 1;
        var add = function (hash) {
            hash = this.normalize_citation_hash(hash);
            if (!stories[hash] || numbers[hash]) return;
            numbers[hash] = next++;
            ordered.push(stories[hash]);
        };
        var scan = function (value) {
            _.each(this.citation_hashes(value), add, this);
        };
        var has_bullets = ((payload && payload.bullets) || []).some(function (bullet) {
            return String(typeof bullet === 'string' ? bullet : (bullet.text || '')).trim().length > 0;
        });
        // The overview is hidden when structured bullets are the visible body.
        // Only visible text may consume citation numbers.
        if (payload && payload.overview && (payload.fallback || !has_bullets)) {
            scan.call(this, payload.overview);
        }
        _.each((payload && payload.bullets) || [], function (bullet) {
            if (typeof bullet === 'string') {
                scan.call(this, bullet);
                return;
            }
            scan.call(this, bullet.text);
            _.each(bullet.sources || [], add, this);
        }, this);
        return { numbers: numbers, ordered: ordered, stories: stories };
    },

    normalize_citation_hash: function (hash) {
        hash = $.trim(String(hash == null ? '' : hash));
        while (hash.charAt(0) === '#') hash = $.trim(hash.slice(1));
        return hash;
    },

    citation_items: function (inner) {
        var self = this;
        var items = [];
        _.each(String(inner || '').split(','), function (hash) {
            hash = self.normalize_citation_hash(hash);
            if (hash) items.push(hash);
        });
        return items;
    },

    citation_hashes: function (value) {
        var self = this;
        var hashes = [];
        String(value || '').replace(/\[\[#([^\[\]]*)\]\]/g, function (match, inner) {
            _.each(self.citation_items(inner), function (hash) {
                if (hashes.indexOf(hash) === -1) hashes.push(hash);
            });
            return match;
        });
        return hashes;
    },

    strip_citations: function (value) {
        return String(value || '').replace(/\[\[#[^\[\]]*\]\]/g, '');
    },

    render_markup: function (value) {
        // Markdown has no entity markup; keep the words, drop only the
        // wrapping double brackets.
        return String(value || '').replace(/\[\[([^\[\]]+)\]\]/g, function (match, inner) {
            return inner.charAt(0) === '#' ? match : inner;
        });
    },

    escape_html: function (value) {
        return $('<div>').text(String(value == null ? '' : value)).html();
    },

    safe_url: function (url) {
        var value = $.trim(String(url || ''));
        if (!value) return '';
        if (/^https?:\/\//i.test(value) || value.charAt(0) === '/') return value;
        return '';
    },

    story_href: function (story, hash) {
        if (!story) return '';
        return this.safe_url(story.permalink);
    },

    reader_story_href: function (story, hash) {
        if (!story) return '';
        hash = this.normalize_citation_hash(hash || story.hash || '');
        if (story.feed_id != null && hash) {
            return '/site/' + story.feed_id + '/?story=' + encodeURIComponent(hash);
        }
        return '';
    },

    citation_html: function (hash, citations) {
        hash = this.normalize_citation_hash(hash);
        var story = citations && citations.stories ? citations.stories[hash] : null;
        var number = citations && citations.numbers ? citations.numbers[hash] : 0;
        var label = number ? '[' + number + ']' : gettext('source unavailable');
        var href = story ? this.story_href(story, hash) : '';
        if (number && href) {
            return '<a class="NB-digest-citation" href="' + this.escape_html(href) +
                '" target="_blank" rel="noopener noreferrer" title="' +
                this.escape_html(story.title || hash) + '">' + label + '</a>';
        }
        return '<span class="NB-digest-citation NB-digest-citation-missing" title="' +
            this.escape_html(gettext('This story is no longer available.')) + '">' + label + '</span>';
    },

    text_html: function (value, citations, used) {
        var self = this;
        var escaped = this.escape_html(value);
        var parts = escaped.split(/(\[\[#[^\[\]]*\]\]|\[\[[^\[\]]{1,60}\]\])/g);
        return _.map(parts, function (part) {
            if (!part) return '';
            if (/^\[\[#/.test(part)) {
                return _.map(self.citation_items(part.slice(3, -2)), function (hash) {
                    if (used) used[hash] = true;
                    return self.citation_html(hash, citations);
                }).join(' ');
            }
            // Non-citation double brackets are entities (or unknown tokens).
            // The shared decorator preserves their words and highlights them.
            return NEWSBLUR.ai_summary.decorate(part);
        }).join('');
    },

    document_html: function (value, citations) {
        var self = this;
        var blocks = [];
        _.each(String(value || '').split(/\r?\n/), function (line) {
            if (!$.trim(line)) return;
            blocks.push('<div class="NB-ai-summary-p">' +
                self.text_html(line, citations, {}) + '</div>');
        });
        return blocks.join('');
    },

    render_bullet: function (bullet, payload, citations) {
        var self = this;
        // Older digests stored plain strings; new ones carry a topic label.
        var label = typeof bullet === 'string' ? '' : (bullet.label || '');
        var text = typeof bullet === 'string' ? bullet : (bullet.text || '');
        var $li = $.make('li', { className: 'NB-digest-bullet' });
        if (label) {
            $li.append($.make('span', { className: 'NB-digest-bullet-label' }, label));
        }
        var $text = $.make('span', { className: 'NB-digest-bullet-text' });
        citations = citations || self.citation_index(payload);
        // Parse the sentence once: entities keep their words, explicit # hash
        // markers become clickable citations at the token's semantic position.
        var used = {};
        $text.html(self.text_html(text, citations, used));
        $li.append($text);
        var sources = (typeof bullet === 'object' && bullet.sources) || [];
        var hashes = [];
        _.each(sources, function (hash) {
            if (!used[hash] && hashes.indexOf(hash) === -1) hashes.push(hash);
        });
        if (hashes.length) {
            var $cites = $.make('span', { className: 'NB-digest-citations' });
            _.each(hashes, function (hash) {
                var story = self.find_section_story(hash, payload);
                var number = citations.numbers[hash];
                var cite_label = number ? '[' + number + ']' : gettext('source unavailable');
                var href = story ? self.story_href(story, hash) : '';
                if (href && number) {
                    $cites.append($.make('a', {
                        className: 'NB-digest-citation',
                        href: href,
                        target: '_blank',
                        rel: 'noopener noreferrer',
                        title: story.title || hash
                    }, cite_label));
                } else {
                    $cites.append($.make('span', {
                        className: 'NB-digest-citation NB-digest-citation-missing',
                        title: gettext('This story is no longer available.')
                    }, cite_label));
                }
                var reader_href = story ? self.reader_story_href(story, hash) : '';
                if (number && reader_href && reader_href !== href) {
                    $cites.append($.make('a', {
                        className: 'NB-digest-citation NB-digest-citation-reader',
                        href: reader_href,
                        target: '_blank',
                        rel: 'noopener noreferrer',
                        title: gettext('Open in reader')
                    }, gettext('Open in reader')));
                }
            });
            $li.append($cites);
        }
        return $li;
    },

    marker_hashes: function (value) {
        return this.citation_hashes(value);
    },

    format_citations: function (value, citations) {
        var self = this;
        return String(value || '').replace(/\[\[#([^\[\]]*)\]\]/g, function (match, inner) {
            return _.map(self.citation_items(inner), function (hash) {
                var number = citations && citations.numbers[hash];
                return number ? '[' + number + ']' : gettext('source unavailable');
            }).join(' ');
        });
    },

    find_section_story: function (hash, payload) {
        hash = this.normalize_citation_hash(hash);
        var found = null;
        _.each((payload && payload.sections) || [], function (section) {
            if (found) return;
            found = (section.citations && section.citations[hash]) || null;
            if (found && !found.hash) found = { hash: hash, title: found.title || '', permalink: found.permalink || '' };
            if (found && found.feed_id == null) found = $.extend({}, found, { feed_id: section.feed_id });
            if (found) return;
            _.each(section.stories || [], function (story) {
                if (!found && story.hash === hash) {
                    found = story.feed_id == null ? $.extend({}, story, { feed_id: section.feed_id }) : story;
                }
            });
        });
        return found;
    },

    render_source_row: function (section, digest_id) {
        var detail_id = 'NB-digest-source-detail-' + (digest_id || 'draft') + '-' +
            (section.feed_id != null ? section.feed_id : String(Math.random()).slice(2));
        var $head = $.make('button', {
            type: 'button', className: 'NB-digest-source-head',
            'aria-expanded': 'false', 'aria-controls': detail_id
        }, [
            $.make('span', { className: 'NB-digest-source-caret', 'aria-hidden': 'true' }, '▸'),
            $.make('span', { className: 'NB-digest-source-title' }, section.title),
            $.make('span', { className: 'NB-digest-count' }, section.count)
        ]);
        // A source the model did not write a line for simply has no line: an
        // apologetic placeholder in every row reads like a bug.
        if (section.line) {
            var $line = $.make('span', { className: 'NB-digest-source-line' });
            NEWSBLUR.ai_summary.render_into($line, section.line);
            $head.append($line);
        }

        var $row = $.make('div', {
            className: 'NB-digest-source',
            'data-feed': section.feed_id,
            'data-digest-id': digest_id || ''
        });
        $row.data('section', section);
        $row.append($head).append($.make('div', {
            id: detail_id, className: 'NB-digest-source-detail NB-hidden'
        }));
        return $row;
    },

    expand_source: function ($head) {
        var self = this;
        var $row = $head.closest('.NB-digest-source');
        var $detail = $row.find('.NB-digest-source-detail');
        var feed_id = $row.data('feed');

        if ($row.hasClass('NB-open')) {
            $row.removeClass('NB-open');
            $detail.addClass('NB-hidden');
            $head.attr('aria-expanded', 'false');
            return;
        }
        $row.addClass('NB-open');
        $detail.removeClass('NB-hidden');
        $head.attr('aria-expanded', 'true');

        if ($detail.data('loaded')) return;
        // Expanding a source is a read-only operation: show the saved digest
        // line and citations that were already paid for. A fresh per-source
        // summary is an explicit, separately confirmed action.
        var section = $row.data('section') || {};
        $detail.empty().data('loaded', true);
        this.render_source_detail($detail, section.line || '', section);
        $detail.append($.make('button', {
            type: 'button', className: 'NB-digest-source-analyze'
        }, gettext('Analyze this source')));
    },

    analyze_source: function ($row) {
        if (!$row || !$row.length) return;
        var digest_id = $row.attr('data-digest-id');
        if (!digest_id) {
            NEWSBLUR.utils.show_message(gettext('Open a saved digest before analysing a source.'));
            return;
        }
        if (!window.confirm(gettext('This requests a separate AI summary for this source. It may use another model request and budget. Continue?'))) return;
        var $detail = $row.find('.NB-digest-source-detail');
        var feed_id = $row.data('feed');
        $detail.empty().data('loaded', true).append($.make('div', { className: 'NB-loading' }));
        this.stream_source(feed_id, $detail, $row, digest_id);
    },

    stream_source: function (feed_id, $detail, $row, digest_id) {
        var self = this;
        var body = { digest_id: digest_id, feed_id: feed_id };
        var section = $row.data('section') || {};
        var finished = false;
        if (!window.fetch || !window.ReadableStream) {
            this.render_source_error($detail,
                gettext('This browser cannot show live text. Use a current browser to generate a digest.'), section);
            return;
        }

        var buffer = '';
        var $text = $.make('div', { className: 'NB-digest-source-text' });
        fetch(NEWSBLUR.URLs['ai-digest-source-stream'], {
            method: 'POST',
            credentials: 'same-origin',
            headers: {
                'Content-Type': 'application/json',
                'X-CSRFToken': NEWSBLUR.csrf_token()
            },
            body: JSON.stringify(body)
        }).then(function (response) {
            if (!response.ok || !response.body) throw new Error('stream unavailable');
            return self.read_stream(response, function (event) {
                if (!event || !event.stage) return;
                if (event.stage === 'start') {
                    $detail.empty().append(
                        $.make('div', { className: 'NB-digest-stream' }, [$text]));
                    return;
                }
                if (event.stage === 'delta') {
                    buffer += event.text || '';
                    $text.text(buffer);
                    return;
                }
                if (event.stage === 'result') {
                    finished = true;
                    $detail.empty().data('loaded', true);
                    self.render_source_detail($detail, event.text, section);
                    return;
                }
                if (event.stage === 'error') {
                    finished = true;
                    self.render_source_error($detail, event.message || gettext('That source is not available.'), section);
                }
            });
        }).then(function () {
            if (!finished) {
                finished = true;
                self.render_source_error($detail,
                    gettext('The connection ended before the source result was confirmed. Nothing was retried.'), section);
            }
        }).catch(function () {
            if (finished) return;
            finished = true;
            // A failed stream may have reached the paid provider. Never retry
            // automatically; the reader decides whether to ask again.
            self.render_source_error($detail, gettext('The source analysis failed. Nothing was retried.'), section);
        });
    },

    render_source_error: function ($detail, message, section) {
        // Restore the already-free saved line and article list before adding the
        // error. A failed analysis must not erase readable source material.
        $detail.empty();
        this.render_source_detail($detail, (section && section.line) || '', section || {});
        $detail.append(
            $.make('div', { className: 'NB-digest-empty' }, message),
            $.make('button', {
                type: 'button', className: 'NB-digest-source-analyze'
            }, gettext('Analyze this source'))
        );
    },

    render_source_detail: function ($detail, text, section) {
        // The model writes 3 to 5 paragraphs; keeping them apart is what makes the
        // detail readable instead of one long line.
        var paragraphs = String(text || '').split(/\n\s*\n/);
        var $text = $.make('div', { className: 'NB-digest-source-text' });
        _.each(paragraphs, function (paragraph) {
            paragraph = $.trim(paragraph);
            if (!paragraph) return;
            NEWSBLUR.ai_summary.render_into(
                $.make('p', { className: 'NB-digest-paragraph' }).appendTo($text),
                paragraph.replace(/\n/g, ' ')
            );
        });
        var stories = (section && section.stories) || [];
        if (!stories.length) {
            $detail.append($text);
            return;
        }

        var $list = $.make('div', { className: 'NB-digest-stories' }, [
            $.make('div', { className: 'NB-digest-stories-title' }, interpolate(
                gettext('%(count)s stories read for this source'), { count: stories.length }, true))
        ]);
        var $ul = $.make('ul', { className: 'NB-digest-story-list' });
        _.each(stories, function (story) {
            $ul.append($.make('li', { className: 'NB-digest-story' }, story.title || '—'));
        });
        $list.append($ul);

        // The story list is tall and narrow; the prose is wide. Side by side they use
        // the pane instead of stacking into two half-empty blocks.
        $detail.append($.make('div', { className: 'NB-digest-source-cols' }, [$text, $list]));
    },

    // ====================
    // = Export & history =
    // ====================

    markdown: function (scope) {
        if (!scope) {
            scope = this.mode === 'history' && this.history_detail ? 'history' : 'active';
        }
        var payload = scope === 'history' ? this.history_result : this.result;
        if (!payload) return '';
        if (!(payload.bullets || []).length && !payload.overview && !(payload.items || []).length) return '';
        var lines = ['# ' + gettext('AI digest'), ''];
        var clean = function (value) {
            return $('<div>').html(String(value || '')).text();
        };
        var self = this;
        var info = this.status_info(payload);
        lines.push('**' + gettext('Status') + ':** ' + info.label);
        var run_window = payload.window_hours != null ? payload.window_hours : this.run_window_hours;
        if (run_window != null) {
            lines.push('**' + gettext('Window') + ':** ' + interpolate(
                gettext('%(hours)s hours'), { hours: run_window }, true));
        }
        if (payload.feed_count != null) lines.push('**' + gettext('Sources') + ':** ' + clean(payload.feed_count));
        if (payload.story_count != null) lines.push('**' + gettext('Stories') + ':** ' + clean(payload.story_count));
        var run_options = payload.options || {};
        var depth_labels = {
            fast: pgettext('summary mode', 'Fast overview'),
            standard: pgettext('summary mode', 'Standard'),
            detailed: pgettext('summary mode', 'Detailed')
        };
        var length_labels = {
            brief: pgettext('summary length', 'Brief'),
            detailed: pgettext('summary length', 'Detailed')
        };
        if (run_options.depth) {
            lines.push('**' + gettext('Depth') + ':** ' + (depth_labels[run_options.depth] || clean(run_options.depth)));
        }
        if (run_options.length) {
            lines.push('**' + gettext('Length') + ':** ' + (length_labels[run_options.length] || clean(run_options.length)));
        }
        if (payload.coverage) {
            var cov = payload.coverage;
            var coverage_text = interpolate(gettext('%(valid)s of %(matched)s articles summarized'), {
                valid: cov.valid || 0, matched: cov.matched || 0
            }, true);
            if (cov.submitted != null) {
                coverage_text += ' · ' + interpolate(gettext('%(submitted)s submitted'), { submitted: cov.submitted }, true);
            }
            if (cov.themes != null) {
                coverage_text += ' · ' + interpolate(gettext('%(themes)s themes'), { themes: cov.themes }, true);
            }
            lines.push('**' + gettext('Coverage') + ':** ' + coverage_text);
        } else {
            var coverage = payload.options && payload.options.coverage;
            if (coverage) {
                var sent = coverage.sent || 0;
                var picked = coverage.picked || 0;
                var skipped = Math.max(0, picked - sent);
                var legacy_coverage_text = interpolate(gettext('Sent %(sent)s of %(picked)s picked stories'),
                    { sent: sent, picked: picked }, true);
                if (skipped) legacy_coverage_text += ' · ' + interpolate(gettext('%(skipped)s skipped'), { skipped: skipped }, true);
                lines.push('**' + gettext('Coverage') + ':** ' + legacy_coverage_text);
            }
        }
        if (payload.model) lines.push('**' + gettext('Model') + ':** ' + clean(payload.model));
        lines.push('');
        if (info.cancelled) {
            lines.push('> ' + gettext('Generation cancelled. This is the text saved before cancellation; it is not a complete digest.'));
            lines.push('');
        } else if (info.failed) {
            lines.push('> ' + (payload.error
                ? interpolate(gettext('Generation failed: %(error)s'), { error: clean(payload.error) }, true)
                : gettext('Generation failed. No summary was saved.')));
            lines.push('');
        } else if (info.partial) {
            lines.push('> ' + gettext('Partial result — some batches or article summaries are missing. This digest is not complete.'));
            lines.push('');
        }
        if (payload.digest_mode === 'legacy') {
            lines.push('> ' + gettext('Legacy digest: this saved summary has no per-article coverage and was not regenerated.'));
            lines.push('');
        } else if (payload.digest_mode === 'fast') {
            lines.push('> ' + gettext('Fast mode: only a bounded sample of the window was summarized.'));
            lines.push('');
        }

        var citations = this.citation_index(payload);
        var citation_numbers = citations.numbers;
        var cited_stories = citations.ordered;
        var citation = function (hash) {
            hash = self.normalize_citation_hash(hash);
            var story = citations.stories[hash];
            var number = citation_numbers[hash];
            if (!story || !number) return gettext('source unavailable');
            var href = self.safe_url(story.permalink);
            return href ? '[' + number + '](' + href.replace(/\)/g, '%29').replace(/ /g, '%20') + ')' : '[' + number + ']';
        };
        var resolve = function (value) {
            var text = String(value || '').replace(/\[\[#([^\[\]]*)\]\]/g, function (match, inner) {
                return _.map(self.citation_items(inner), function (hash) {
                    return citation(hash);
                }).join(' ');
            });
            return self.render_markup(text);
        }.bind(this);
        var marker_hashes = this.marker_hashes.bind(this);

        var export_coverage = payload.coverage || {};
        if (export_coverage.matched != null) {
            lines.push(interpolate(gettext('Coverage: %(valid)s of %(matched)s articles summarized; %(selected)s selected; %(not_requested)s not requested; %(content_missing)s without article text; %(failed)s failed; %(missing)s missing.'), {
                valid: export_coverage.valid || 0, matched: export_coverage.matched || 0,
                selected: export_coverage.selected || 0, not_requested: export_coverage.not_requested || 0,
                content_missing: export_coverage.content_missing || 0, failed: export_coverage.failed || 0,
                missing: export_coverage.missing || 0
            }, true));
            lines.push('');
        }
        var receipt_lines = this.receipt_markdown_lines(payload);
        if (receipt_lines.length) {
            _.each(receipt_lines, function (line) { lines.push(line); });
            lines.push('');
        }
        if ((payload.fallback || !(payload.bullets || []).length) && payload.overview) {
            lines.push('## ' + gettext('Overview'));
            lines.push(resolve(clean(payload.overview)));
            lines.push('');
        }
        _.each(payload.bullets || [], function (bullet) {
            if (typeof bullet === 'string') {
                if (!bullet.trim()) return;
                lines.push('• ' + resolve(clean(bullet)));
                return;
            }
            var label = self.render_markup(clean(bullet.label || ''));
            var raw_text = String(bullet.text || '');
            var text = resolve(clean(raw_text));
            if (!text.trim() && !label) return;
            var in_text = marker_hashes(raw_text);
            var extra = [];
            _.each(bullet.sources || [], function (hash) {
                if (in_text.indexOf(hash) === -1) extra.push(citation(hash));
            });
            lines.push('• ' + (label ? label + ': ' : '') + text + (extra.length ? ' ' + extra.join(' ') : ''));
        });
        lines.push('');
        var items = payload.items || [];
        if (items.length) {
            lines.push('## ' + gettext('Articles'));
            _.each(items, function (item, index) {
                var title = clean(item.title || '—').replace(/[\\\[\]]/g, '\\$&');
                var href = self.safe_url(item.permalink);
                var item_line = (index + 1) + '. ' + (href
                    ? '[' + title + '](' + href.replace(/\)/g, '%29').replace(/ /g, '%20') + ')'
                    : title);
                if (item.feed_title) item_line += ' — ' + clean(item.feed_title);
                lines.push(item_line);
                if (item.date) lines.push('   ' + clean(item.date));
                if (item.ai_summary) {
                    lines.push('   ' + gettext('AI summary') + ': ' + resolve(clean(item.ai_summary)));
                } else {
                    lines.push('   ' + self.item_status_label(item.status, item));
                }
                if (item.source_excerpt) {
                    lines.push('   ' + gettext('Source excerpt') + ': ' + resolve(clean(item.source_excerpt)));
                }
                lines.push('');
            });
        }
        if (cited_stories.length) {
            lines.push('## ' + gettext('Sources'));
            _.each(cited_stories, function (story, index) {
                var title = clean(story.title || '—').replace(/[\\\[\]]/g, '\\$&');
                var href = self.safe_url(story.permalink);
                lines.push((index + 1) + '. ' + (href
                    ? '[' + title + '](' + href.replace(/\)/g, '%29').replace(/ /g, '%20') + ')'
                    : title));
            });
            lines.push('');
        }
        return lines.join('\n');
    },

    copy_markdown: function (scope) {
        var text = this.markdown(scope);
        if (!text) return;
        var done = function () {
            NEWSBLUR.utils.show_message(gettext('Digest copied as Markdown'));
        };
        var failed = function () {
            NEWSBLUR.utils.show_message(gettext('Could not copy the digest.'));
        };
        if (navigator.clipboard && navigator.clipboard.writeText) {
            navigator.clipboard.writeText(text).then(done, failed);
        } else {
            var $area = $('<textarea>').val(text).appendTo('body').select();
            var copied = false;
            try { copied = document.execCommand('copy'); } catch (e) { copied = false; }
            $area.remove();
            if (copied) done(); else failed();
        }
    },

    download_markdown: function (scope) {
        var text = this.markdown(scope);
        if (!text) return;
        var payload = (scope === 'history' ? this.history_result : this.result) || {};
        var blob = new Blob([text], { type: 'text/markdown;charset=utf-8' });
        var link = document.createElement('a');
        link.href = URL.createObjectURL(blob);
        link.download = 'digest-' + (payload.id || 'draft') + '.md';
        document.body.appendChild(link);
        link.click();
        document.body.removeChild(link);
        URL.revokeObjectURL(link.href);
    },

    show_new_workspace: function () {
        if (this.previewing || (this.preview_token && this.preview_ready)) {
            this.$el.removeClass('NB-digest-has-result');
            this.$intro.addClass('NB-hidden');
            this.$active_view.addClass('NB-hidden');
            this.$preview.removeClass('NB-hidden');
            return;
        }
        this.$preview.addClass('NB-hidden');
        if (this.loading || this.active_result) {
            this.$el.addClass('NB-digest-has-result');
            this.$intro.addClass('NB-hidden');
            this.$active_view.removeClass('NB-hidden');
            return;
        }
        this.$el.removeClass('NB-digest-has-result');
        this.$active_view.addClass('NB-hidden');
        this.$intro.removeClass('NB-hidden');
    },

    set_mode: function (mode) {
        if (mode !== 'history') mode = 'new';
        if (mode === 'history' && this.mode === 'history' && this.history_detail) {
            this.history_detail = false;
        }
        this.mode = mode;
        this.stop_history_refresh();
        this.$el.toggleClass('NB-digest-history-mode', mode === 'history');
        this.sync_digest_tabs(mode);
        if (mode === 'history') {
            this.$new_view.addClass('NB-hidden');
            this.$history_detail.toggleClass('NB-hidden', !this.history_detail);
            this.$history.toggleClass('NB-hidden', this.history_detail);
            this.$el.toggleClass('NB-digest-history-detail', this.history_detail);
            if (!this.history_detail) this.load_history(this.history_loaded);
            else this.schedule_history_refresh();
            return;
        }
        this.history_detail = false;
        this.$el.removeClass('NB-digest-history-detail');
        this.$history.addClass('NB-hidden');
        this.$history_detail.addClass('NB-hidden');
        this.$new_view.removeClass('NB-hidden');
        this.show_new_workspace();
        this.update_primary();
    },

    toggle_history: function () {
        this.set_mode(this.mode === 'history' ? 'new' : 'history');
    },

    stop_history_refresh: function () {
        if (this.history_refresh_timer) {
            clearTimeout(this.history_refresh_timer);
            this.history_refresh_timer = null;
        }
    },

    schedule_history_refresh: function () {
        var self = this;
        this.stop_history_refresh();
        if (!this.history_has_running || this.mode !== 'history' || this.history_detail) return;
        this.history_refresh_timer = setTimeout(function () {
            self.history_refresh_timer = null;
            if (self.mode === 'history' && !self.history_detail) self.load_history(true);
        }, 5000);
    },

    load_history: function (reload) {
        var self = this;
        if (this.history_loaded && !reload) return;
        this.stop_history_refresh();
        var request_id = ++this.history_request_id;
        this.history_loaded = false;
        this.history_has_running = false;
        this.history_refresh_timer = null;
        this.$history.empty()
            .append($.make('div', { className: 'NB-digest-history-head' }, [
                $.make('h2', {}, gettext('Generation history')),
                $.make('span', { className: 'NB-digest-history-count' },
                    gettext('No digest calls are made by opening history.'))
            ]))
            .append($.make('div', { className: 'NB-loading' }));

        $.ajax({
            url: NEWSBLUR.URLs['ai-digest-history'],
            dataType: 'json',
            success: function (payload) {
                if (request_id !== self.history_request_id || self.mode !== 'history' || self.history_detail) return;
                self.$history.empty().append($.make('div', { className: 'NB-digest-history-head' }, [
                    $.make('h2', {}, gettext('Generation history')),
                    $.make('span', { className: 'NB-digest-history-count' },
                        payload && payload.digests ? interpolate(gettext('%(count)s digests'), { count: payload.digests.length }, true) : '')
                ]));
                if (!payload || payload.code !== 1 || !payload.digests.length) {
                    self.history_loaded = true;
                    self.history_has_running = false;
                    self.$history.append($.make('div', { className: 'NB-digest-empty' },
                        gettext('No digests yet.')));
                    return;
                }
                self.history_loaded = true;
                self.history_has_running = _.filter(payload.digests, function (row) {
                    return row.status === 'pending' || row.status === 'running';
                }).length > 0;
                _.each(payload.digests, function (row) {
                    var status = row.status || 'done';
                    if (status === 'running' && row.cancel_requested) {
                        status = 'cancelling';
                    }
                    var label = {
                        pending: gettext('Queued'),
                        running: gettext('Running'),
                        cancelling: gettext('Cancelling'),
                        done: (row.partial || (row.options && row.options.partial))
                            ? gettext('Partial') : gettext('Completed'),
                        error: gettext('Failed'),
                        cancelled: gettext('Cancelled')
                    }[status] || status;
                    var $actions = $.make('span', { className: 'NB-digest-history-actions' });
                    if (status === 'pending' || status === 'running' || status === 'cancelling') {
                        $actions.append($.make('button', {
                            type: 'button', className: 'NB-digest-history-cancel'
                        }, gettext('Cancel')));
                    }
                    if (status === 'error' || status === 'cancelled') {
                        $actions.append($.make('button', {
                            type: 'button', className: 'NB-digest-history-retry'
                        }, gettext('Retry')));
                    }
                    var mode_meta = '';
                    if (row.digest_mode === 'legacy') {
                        mode_meta = ' · ' + gettext('Legacy');
                    } else if (row.digest_mode === 'fast') {
                        mode_meta = ' · ' + gettext('Fast');
                    } else if (row.digest_mode === 'full' && row.coverage) {
                        mode_meta = ' · ' + interpolate(gettext('Full %(valid)s/%(matched)s'), {
                            valid: row.coverage.valid || 0, matched: row.coverage.matched || 0
                        }, true);
                    }
                    var row_name = row.name || row.question ||
                        ((row.feed_titles && row.feed_titles.length) ? row.feed_titles[0] : '');
                    var feed_titles = (row.feed_titles && row.feed_titles.length)
                        ? row.feed_titles.slice(0, 3).join(', ') +
                          (row.feed_titles.length > 3 ? ' +' + (row.feed_titles.length - 3) : '')
                        : '';
                    var $coverage = null;
                    if (row.coverage && row.coverage.matched != null) {
                        $coverage = $.make('span', {
                            className: 'NB-digest-history-coverage',
                            'data-valid': row.coverage.valid || 0,
                            'data-matched': row.coverage.matched || 0,
                            'data-scope': row.coverage.scope_total != null ? row.coverage.scope_total : (row.coverage.matched || 0)
                        }, interpolate(gettext('Completed %(done)s/%(total)s'), {
                            done: row.coverage.valid || 0,
                            total: row.coverage.scope_total != null ? row.coverage.scope_total : (row.coverage.matched || 0)
                        }, true));
                    } else if (row.digest_mode === 'legacy') {
                        $coverage = $.make('span', {
                            className: 'NB-digest-history-coverage',
                            'data-coverage': 'legacy'
                        }, gettext('No coverage recorded'));
                    }
                    var $open = $.make('button', {
                        type: 'button', className: 'NB-digest-history-open'
                    }, [
                        $.make('span', { className: 'NB-digest-history-date' },
                            self.format_history_time(row.created_at_local || row.created_at)),
                        $.make('span', { className: 'NB-digest-history-status' }, label),
                        row_name ? $.make('span', { className: 'NB-digest-history-name' },
                            row_name.slice(0, 72)) : null,
                        $.make('span', { className: 'NB-digest-history-meta' },
                            (row.feed_count === 1 ? gettext('1 feed') : interpolate(gettext('%(feeds)s feeds'), { feeds: row.feed_count }, true)) +
                            ' · ' +
                            (row.story_count === 1 ? gettext('1 story') : interpolate(gettext('%(stories)s stories'), { stories: row.story_count }, true)) +
                            mode_meta),
                        feed_titles ? $.make('span', { className: 'NB-digest-history-sources' }, feed_titles) : null,
                        $coverage
                    ]);
                    var receipt_text = self.history_receipt_text(row, status);
                    if (receipt_text) {
                        $open.append($.make('span', {
                            className: 'NB-digest-history-receipt',
                            'data-has-ledger': row.has_ledger ? 'true' : 'false',
                            'data-digest-id': row.id
                        }, receipt_text));
                    }
                    self.$history.append($.make('div', {
                        className: 'NB-digest-history-row NB-digest-status-' + status,
                        'data-id': row.id,
                        'data-run-id': row.run_id || (row.ledger_summary && row.ledger_summary.run_id) || '',
                        'data-digest-mode': row.digest_mode || '',
                        'data-has-ledger': row.has_ledger ? 'true' : 'false'
                    }, [
                        $open,
                        $actions,
                        $.make('button', { type: 'button', className: 'NB-digest-history-delete', 'aria-label': gettext('Delete this digest') }, '×')
                    ]));
                    if (row.error && (status === 'error' || status === 'cancelled')) {
                        self.$history.append($.make('div', {
                            className: 'NB-digest-history-error'
                        }, row.error));
                    }
                });
                if (self.history_focus_id) {
                    self.$history.find('.NB-digest-history-row[data-id="' + self.history_focus_id + '"] .NB-digest-history-open').focus();
                    self.history_focus_id = null;
                }
                self.schedule_history_refresh();
            },
            error: function () {
                if (request_id !== self.history_request_id || self.mode !== 'history' || self.history_detail) return;
                self.$history.empty().append($.make('div', { className: 'NB-digest-empty' },
                    gettext('History is not available.')));
            }
        });
    },

    format_history_time: function (value) {
        if (!value) return '';
        if (String(value).indexOf('T') === -1) return String(value);
        var date = new Date(value);
        if (isNaN(date.getTime())) return String(value).slice(0, 16).replace('T', ' ');
        return date.toISOString().slice(0, 16).replace('T', ' ');
    },

    open_history_item: function (id) {
        var self = this;
        this.stop_history_refresh();
        var request_id = ++this.history_request_id;
        $.ajax({
            url: NEWSBLUR.URLs['ai-digest-detail'].replace('{digest_id}', id),
            dataType: 'json',
            success: function (payload) {
                if (request_id !== self.history_request_id || self.mode !== 'history') return;
                if (!payload || payload.code !== 1) {
                    self.show_history_error(gettext('That digest is not available.'));
                    return;
                }
                var digest = payload.digest || {};
                // A late response for a different row must never replace the
                // digest the reader is looking at now.
                if (digest.id != null && String(digest.id) !== String(id)) return;
                digest.fallback = !(digest.bullets || []).length;
                // Viewing history is read-only. It must not overwrite the active
                // job id or clear the new-summary draft/preview.
                self.history_detail = true;
                self.history_digest_id = digest.id || id;
                self.mode = 'history';
                self.$el.addClass('NB-digest-history-mode NB-digest-history-detail');
                self.sync_digest_tabs('history');
                self.$history.addClass('NB-hidden');
                self.$history_detail.removeClass('NB-hidden');
                self.render_result(digest, self.$history_detail, { history: true });
                self.$history_detail.find('.NB-digest-history-back').first().focus();
            },
            error: function () {
                if (request_id !== self.history_request_id || self.mode !== 'history') return;
                self.show_history_error(gettext('That digest is not available.'));
            }
        });
    },

    show_history_error: function (message) {
        this.history_detail = false;
        this.$el.removeClass('NB-digest-history-detail');
        this.$history_detail.addClass('NB-hidden');
        this.$history.removeClass('NB-hidden').empty().append(
            $.make('div', { className: 'NB-digest-empty' }, message)
        );
    },

    cancel_history_item: function ($row) {
        var self = this;
        $.ajax({
            url: NEWSBLUR.URLs['ai-digest-cancel'].replace('{digest_id}', $row.data('id')),
            type: 'POST',
            dataType: 'json',
            success: function (payload) {
                if (!payload || payload.code !== 1) {
                    NEWSBLUR.utils.show_message(gettext('Could not cancel that digest.'));
                    return;
                }
                self.load_history(true);
            },
            error: function () {
                NEWSBLUR.utils.show_message(gettext('Could not cancel that digest.'));
            }
        });
    },

    retry_history_item: function ($row) {
        var self = this;
        var $retry = $row.find('.NB-digest-history-retry');
        if ($row.data('retrying')) return;
        if (!window.confirm(gettext('Retry runs this digest again as a new AI request and may use your AI budget. Continue?'))) return;
        $row.data('retrying', true);
        $retry.prop('disabled', true);
        var reset = function () {
            $row.data('retrying', false);
            $retry.prop('disabled', false);
        };
        $.ajax({
            url: NEWSBLUR.URLs['ai-digest-retry'].replace('{digest_id}', $row.data('id')),
            type: 'POST',
            dataType: 'json',
            success: function (payload) {
                if (!payload || payload.code !== 1) {
                    reset();
                    NEWSBLUR.utils.show_message(gettext('Could not retry that digest.'));
                    return;
                }
                // Re-render the list so the same row shows its new pending/running
                // state instead of offering Retry again for the same request.
                self.load_history(true);
            },
            error: function () {
                reset();
                NEWSBLUR.utils.show_message(gettext('Could not retry that digest.'));
            }
        });
    },

    delete_history_item: function ($row) {
        var self = this;
        var id = $row.data('id');
        if (!window.confirm(gettext('Delete this digest? This cannot be undone.'))) return;
        $.ajax({
            url: NEWSBLUR.URLs['ai-digest-detail'].replace('{digest_id}', id),
            type: 'DELETE',
            dataType: 'json',
            success: function (payload) {
                if (!payload || payload.code !== 1) {
                    NEWSBLUR.utils.show_message(gettext('Could not delete that digest.'));
                    return;
                }
                $row.remove();
                self.load_history(true);
            },
            error: function () {
                NEWSBLUR.utils.show_message(gettext('Could not delete that digest.'));
            }
        });
    }
});
