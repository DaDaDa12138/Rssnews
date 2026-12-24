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
        'click .NB-grid-reader-details-toggle': 'toggle_details'
    },

    template: _.template('\
        <div class="NB-grid-reader-overlay"></div>\
        <div class="NB-grid-reader-panel" role="document">\
            <div class="NB-grid-reader-header">\
                <div class="NB-grid-reader-source">\
                    <span class="NB-grid-reader-favicon"><%= favicon %></span>\
                    <span class="NB-grid-reader-feed-title"><%= feed_title %></span>\
                    <span class="NB-grid-reader-date"><%= date %></span>\
                </div>\
                <div class="NB-grid-reader-actions">\
                    <button type="button" class="NB-grid-reader-action NB-grid-reader-save" title="<%= save_label %>"><span class="NB-grid-reader-icon NB-grid-reader-icon-save"></span></button>\
                    <button type="button" class="NB-grid-reader-action NB-grid-reader-train" title="<%= train_label %>"><span class="NB-grid-reader-icon NB-grid-reader-icon-train"></span></button>\
                    <a class="NB-grid-reader-action NB-grid-reader-original" href="<%= permalink %>" target="_blank" rel="noopener noreferrer" title="<%= open_original_label %>"><span class="NB-grid-reader-icon NB-grid-reader-icon-original"></span></a>\
                    <button type="button" class="NB-grid-reader-action NB-grid-reader-close" title="<%= close_label %>"><span class="NB-grid-reader-icon NB-grid-reader-icon-close"></span></button>\
                </div>\
            </div>\
            <div class="NB-grid-reader-body"></div>\
        </div>\
        <button type="button" class="NB-grid-reader-nav NB-grid-reader-prev" title="<%= prev_label %>"><span class="NB-grid-reader-icon NB-grid-reader-icon-prev"></span></button>\
        <button type="button" class="NB-grid-reader-nav NB-grid-reader-next" title="<%= next_label %>"><span class="NB-grid-reader-icon NB-grid-reader-icon-next"></span></button>\
    '),

    initialize: function () {
        _.bindAll(this, 'on_keydown');
        this.story = null;
        this.origin_view = null;
        this.detail_view = null;
        this.content_mode = 'rss';
        this.content_request_id = 0;
        this._table_resize_handler = _.debounce(_.bind(this.normalize_tables, this), 120);
        this.$el.on('load.NB-grid-reader', 'img', this._table_resize_handler);
        this.$el.attr({ 'aria-hidden': 'true' });
    },

    // ==========
    // = Public =
    // ==========

    is_open: function () {
        return this.$el.hasClass('NB-grid-reader-open');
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

    open: function (story, story_title_view) {
        if (!story) return false;
        this.teardown_detail();
        this.story = story;
        this.origin_view = story_title_view || null;
        this.$el.addClass('NB-grid-reader-open').attr('aria-hidden', 'false');
        $('body').addClass('NB-grid-reader-locked');
        this.render_chrome(story);
        this.render_story(story);
        this.listenTo(story, 'change:starred', this.update_save_state);
        this.update_save_state();
        this.mark_read(story);
        this.update_nav_state();
        $(document).on('keydown.NB-grid-reader', this.on_keydown);
        $(window).off('resize.NB-grid-reader').on('resize.NB-grid-reader', this._table_resize_handler);
        if (document.fonts && document.fonts.ready) {
            var self = this;
            document.fonts.ready.then(function () {
                if (self.is_open() && self.detail_view) self._table_resize_handler();
            });
        }
        return true;
    },

    close: function (e) {
        if (e) e.preventDefault();
        var origin = this.origin_view;
        this.teardown_detail();
        this.$el.removeClass('NB-grid-reader-open').attr('aria-hidden', 'true').empty();
        $('body').removeClass('NB-grid-reader-locked');
        $(window).off('resize.NB-grid-reader');
        this.story = null;
        this.origin_view = null;
        // Return focus to the card that opened the overlay so keyboard users
        // keep their place in the grid.
        if (origin && origin.$el) origin.$el.find('.story_title').trigger('focus');
    },

    // ============
    // = Rendering =
    // ============

    content_mode_template: function () {
        return $('<div class="NB-grid-reader-content-toolbar" role="group" aria-label="' +
            _.escape(gettext('Reading content')) + '">' +
            '<button type="button" class="NB-grid-reader-content-mode" data-content-mode="rss" aria-pressed="true">' +
            _.escape(gettext('RSS summary')) + '</button>' +
            '<button type="button" class="NB-grid-reader-content-mode" data-content-mode="fulltext" aria-pressed="false">' +
            _.escape(gettext('Full text')) + '</button>' +
            '<button type="button" class="NB-grid-reader-saved-fulltext" hidden>' +
            _.escape(gettext('Saved full text · Read')) + '</button>' +
            '<button type="button" class="NB-grid-reader-content-refresh" hidden>' +
            _.escape(gettext('Refresh full text')) + '</button>' +
            '<button type="button" class="NB-grid-reader-focus" aria-pressed="false" title="' +
            _.escape(gettext('Focus reading (f)')) + '">' + _.escape(gettext('Focus reading')) + '</button>' +
            '<button type="button" class="NB-grid-reader-details-toggle" aria-expanded="false">' +
            _.escape(gettext('Details')) + '</button>' +
            '<span class="NB-grid-reader-content-status" role="status" aria-live="polite"></span>' +
            '</div>');
    },

    update_focus_controls: function () {
        var on = !!(NEWSBLUR.reader && NEWSBLUR.reader.flags && NEWSBLUR.reader.flags.focus_mode);
        this.$('.NB-grid-reader-focus').attr('aria-pressed', on ? 'true' : 'false');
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
        var focus_on = !!(NEWSBLUR.reader && NEWSBLUR.reader.flags && NEWSBLUR.reader.flags.focus_mode);
        this.$('.NB-grid-reader-focus').attr('aria-pressed', focus_on ? 'true' : 'false');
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
        if ($table.parent().hasClass('NB-grid-table-scroll-wrap')) return;
        $table.wrap('<div class="NB-grid-table-scroll-wrap" tabindex="0" role="region" aria-label="' +
            _.escape(gettext('Scrollable table')) + '"></div>');
        $table.parent().on('keydown.NB-grid-table-scroll', function (e) {
            var wrap = this;
            var step = Math.max(40, Math.round(wrap.clientWidth * 0.8));
            var target = null;
            if (e.key === 'ArrowRight') target = wrap.scrollLeft + step;
            else if (e.key === 'ArrowLeft') target = wrap.scrollLeft - step;
            else if (e.key === 'Home') target = 0;
            else if (e.key === 'End') target = wrap.scrollWidth;
            if (target === null) return;
            e.preventDefault();
            wrap.scrollLeft = Math.max(0, Math.min(target, wrap.scrollWidth - wrap.clientWidth));
        });
    },

    table_header_labels: function (table, model) {
        var rows = model.rows;
        var header_rows = [];
        var header_map = Object.create(null);
        var read_text = function (cell) {
            return $(cell).text().replace(/\s+/g, ' ').trim();
        };
        if (table.tHead && table.tHead.rows) {
            for (var i = 0; i < table.tHead.rows.length; i++) {
                header_rows.push(table.tHead.rows[i]);
            }
        } else {
            // Only a top block made entirely of header cells is a header. A
            // data row with one stray <th> is not silently turned into a header.
            for (var r = 0; r < rows.length; r++) {
                var cells = rows[r].cells || [];
                if (!cells.length) break;
                var all_header = true;
                for (var c = 0; c < cells.length; c++) {
                    var scope = (cells[c].getAttribute('scope') || '').toLowerCase();
                    if (cells[c].tagName !== 'TH' && scope !== 'col' && scope !== 'colgroup') {
                        all_header = false;
                        break;
                    }
                }
                if (!all_header) break;
                header_rows.push(rows[r]);
            }
        }
        for (var hr = 0; hr < header_rows.length; hr++) {
            var index = rows.indexOf(header_rows[hr]);
            if (index !== -1) header_map[index] = true;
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
            column_labels: column_labels,
            has_headers: _.some(column_labels, function (label) { return !!label; })
        };
    },

    normalize_tables: function () {
        if (!this.detail_view) return;
        var self = this;
        var $content = this.detail_view.$('.NB-feed-story-content');
        var content_width = $content.width() || ($content[0] && $content[0].clientWidth) || 0;
        $content.find('table').each(function () {
            var table = this;
            var $table = $(table);
            // Nested tables belong to their containing cell. Only the top-level
            // table is restructured, so a data cell's own table is not mangled.
            if ($table.parents('table').length) return;
            $table.removeClass('NB-grid-table-stacked NB-grid-table-fallback');
            $table.find('[data-label]').removeAttr('data-label');
            $table.find('.NB-grid-row-header').removeClass('NB-grid-row-header');
            if ($table.parent().hasClass('NB-grid-table-scroll-wrap')) {
                $table.unwrap();
            }
            var model = self.table_grid_model(table);
            if (!model.rows.length) return;
            if (model.overflow) {
                // Bounded fallback: an extreme table keeps its content and gets
                // one local scroll region, never a body/page horizontal scroll.
                $table.addClass('NB-grid-table-fallback');
                self.wrap_table_scroll($table);
                return;
            }
            var parent_width = $table.parent().width() || content_width;
            var needs_stack = model.max_cols >= 2 && (
                model.max_cols * 96 > parent_width ||
                table.scrollWidth > parent_width + 1
            );
            if (!needs_stack) {
                if (table.scrollWidth > parent_width + 1) {
                    self.wrap_table_scroll($table);
                }
                return;
            }
            var header_info = self.table_header_labels(table, model);
            var local_headers = self.table_header_ids(table);
            $table.addClass('NB-grid-table-stacked');
            for (var oi = 0; oi < model.origins.length; oi++) {
                var origin = model.origins[oi];
                var cell = origin.cell;
                if (header_info.header_map[origin.row]) continue;
                if (cell.tagName === 'TH' && (cell.getAttribute('scope') || '').toLowerCase() === 'row') {
                    $(cell).addClass('NB-grid-row-header');
                    continue;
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
            if (table.scrollWidth > parent_width + 1) self.wrap_table_scroll($table);
        });
    },

    apply_content: function (html) {
        if (!this.detail_view) return;
        this.detail_view.$('.NB-feed-story-content').html(html);
        if (this.detail_view.apply_story_image_context) this.detail_view.apply_story_image_context();
        if (NEWSBLUR.FulltextJobs && NEWSBLUR.FulltextJobs.normalize_article) {
            NEWSBLUR.FulltextJobs.normalize_article(this.detail_view.$('.NB-feed-story-content'));
        }
        this.sanitize_content_layout();
        this.normalize_tables();
        this.detail_view.attach_handlers();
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
        this.content_loading = true;
        this.update_content_mode_ui();
        this.set_content_status(force ? gettext('Refreshing full text…') : gettext('Fetching full text…'));
        NEWSBLUR.assets.fetch_original_text(story.get('story_hash'), function (data, outcome) {
            if (!self.is_current_content_request(request_id, story_hash, 'fulltext')) return;
            self.content_loading = false;
            if (!outcome || !outcome.current_story || outcome.current_story !== self.story) {
                self.content_mode = 'rss';
                self.content_refresh_failed = true;
                self.set_content_status(gettext('This story is no longer available.'));
                self.update_content_mode_ui();
                return;
            }
            var current_story = outcome.current_story;
            var meta = current_story.get('original_text_meta') || {};
            if (!outcome.accepted) {
                self.content_mode = 'rss';
                self.content_refresh_failed = true;
                self.set_content_status(gettext('The full text request was superseded. Use Retry full text.'));
                self.update_content_mode_ui();
                return;
            }
            if (!data || data.failed || !current_story.get('original_text')) {
                self.content_refresh_failed = true;
                if (current_story.get('original_text')) {
                    self.show_fulltext();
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
            self.show_fulltext();
        }, function (xhr, status, error, outcome) {
            if (!self.is_current_content_request(request_id, story_hash, 'fulltext')) return;
            self.content_loading = false;
            if (outcome && outcome.model_missing) {
                self.content_mode = 'rss';
                self.content_refresh_failed = true;
                self.set_content_status(gettext('This story is no longer available.'));
                self.update_content_mode_ui();
                return;
            }
            var current_story = (outcome && outcome.current_story) || self.story;
            if (current_story.get('original_text') || had_cached) {
                self.content_refresh_failed = true;
                self.show_fulltext();
                self.content_refresh_failed = true;
                self.set_content_status(gettext('Showing saved full text. Refresh failed.'));
                self.update_content_mode_ui();
                return;
            }
            self.content_refresh_failed = true;
            self.content_mode = 'rss';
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
        if (mode === 'rss') {
            this.content_mode = 'rss';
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
            this.show_fulltext();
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

    show_cached_fulltext: function () {
        var self = this;
        var story = this.story;
        var story_hash = story && story.get('story_hash');
        if (!story) return;
        if (story.get('original_text')) {
            this.content_mode = 'fulltext';
            this.show_fulltext();
            return;
        }
        var request_id = ++this.content_request_id;
        this.content_mode = 'fulltext';
        this.content_loading = true;
        this.update_content_mode_ui();
        this.set_content_status(gettext('Loading saved full text…'));
        NEWSBLUR.assets.fetch_original_text(story.get('story_hash'), function (data, outcome) {
            if (!self.is_current_content_request(request_id, story_hash, 'fulltext')) return;
            self.content_loading = false;
            if (!outcome || !outcome.current_story || outcome.current_story !== self.story) {
                self.content_mode = 'rss';
                self.content_refresh_failed = true;
                self.set_content_status(gettext('This story is no longer available.'));
                self.update_content_mode_ui();
                return;
            }
            var current_story = outcome.current_story;
            if (outcome.accepted && data && data.original_text && current_story.get('original_text')) {
                self.show_fulltext();
                return;
            }
            self.content_mode = 'rss';
            self.content_refresh_failed = false;
            self.apply_content(self.rss_content_html(current_story));
            self.set_content_status(gettext('No saved full text yet. Use Refresh to fetch the article.'));
            self.update_content_mode_ui();
        }, function (xhr, status, error, outcome) {
            if (!self.is_current_content_request(request_id, story_hash, 'fulltext')) return;
            self.content_loading = false;
            if (outcome && outcome.model_missing) {
                self.content_mode = 'rss';
                self.set_content_status(gettext('This story is no longer available.'));
                self.update_content_mode_ui();
                return;
            }
            var current_story = (outcome && outcome.current_story) || self.story;
            self.content_mode = 'rss';
            self.apply_content(self.rss_content_html(current_story));
            self.set_content_status(gettext('Could not read the saved full text. Showing the RSS content.'));
            self.update_content_mode_ui();
        }, { cached_only: true });
    },

    show_fulltext: function () {
        this.content_loading = false;
        this.apply_content(this.story.original_text());
        var meta = this.story.get('original_text_meta') || {};
        if (meta.status === 'refresh_failed') {
            this.content_refresh_failed = true;
            // The saved full text is still the real article; say the refresh failed
            // instead of presenting stale text as freshly fetched.
            this.set_content_status(meta.reason ?
                gettext('Showing saved full text. Refresh failed: %(reason)s.').replace('%(reason)s', this.fulltext_reason_label(meta.reason)) :
                gettext('Showing saved full text. Refresh failed.'));
        } else {
            this.content_refresh_failed = false;
            this.set_content_status(this.saved_fulltext_label());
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
            next_label: _.escape(gettext('Next story'))
        }));
    },

    render_story: function (story) {
        var $body = this.$('.NB-grid-reader-body');
        var has_rss = !!story.get('story_content');
        var has_full = !!story.get('original_text');
        var has_url = /^https?:\/\//i.test(story.get('story_permalink') || '');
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
        this.detail_view.$el.attr({
            'data-story-hash': story.get('story_hash') || '',
            'data-story-feed-id': story.get('story_feed_id') || '',
            'data-story-title': story.get('story_title') || ''
        });
        this.content_mode = 'rss';
        this.content_loading = false;
        this.content_refresh_failed = false;
        this.content_request_id += 1;
        $body.prepend(this.content_mode_template());
        this.update_content_mode_ui();
        if (!has_rss || !this.detail_view.$('.NB-feed-story-content').text().trim()) {
            this.apply_content(this.rss_content_html(story));
        }
        // Cached full text is real content: open it directly instead of showing an
        // empty RSS pane. Only an explicit click starts a network fetch.
        var cached = story.get('cached_fulltext') || {};
        var prefers_cached = NEWSBLUR.Preferences &&
            NEWSBLUR.Preferences.story_fulltext_preference === 'cached';
        if (!has_rss && (has_full || cached.available)) {
            this.content_mode = 'fulltext';
            if (has_full) this.show_fulltext();
            else this.show_cached_fulltext();
        } else if (has_rss && prefers_cached && (has_full || cached.available)) {
            // Respect the explicit cached-fulltext preference, but never override
            // an explicit RSS preference. In RSS mode the toolbar shows a clear
            // one-click saved-fulltext button instead.
            this.show_cached_fulltext();
        }
        if (this.content_mode === 'rss') {
            var rss_status = this.rss_content_status_label();
            if (rss_status) this.set_content_status(rss_status);
        }
        // The overlay opens whatever card was clicked, which is not necessarily the
        // selected story, so translate it here instead of relying on the selection.
        if (NEWSBLUR.app.translation) {
            NEWSBLUR.app.translation.translate_story(this.detail_view.$el);
        }
        $body.scrollTop(0);
    },

    teardown_detail: function () {
        this.content_request_id += 1;
        $(document).off('keydown.NB-grid-reader');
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

    update_nav_state: function () {
        var views = this.visible_story_views();
        var index = _.indexOf(views, this.origin_view);
        this.$('.NB-grid-reader-prev').prop('disabled', index <= 0);
        this.$('.NB-grid-reader-next').prop('disabled', index === -1 || index >= views.length - 1);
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
        var index = _.indexOf(views, this.origin_view);
        if (index === -1) return;
        var target = views[index + offset];
        if (!target) return;
        this.open(target.model, target);
    },

    on_keydown: function (e) {
        if (e.key === 'Escape' || e.key === 'Esc') {
            e.preventDefault();
            this.close();
            return;
        }
        if ($(e.target).is('input, textarea, select, [contenteditable="true"]')) return;
        if (e.key === 'ArrowLeft' || e.key === 'k') {
            e.preventDefault();
            this.step(-1);
        } else if (e.key === 'ArrowRight' || e.key === 'j') {
            e.preventDefault();
            this.step(1);
        }
    }

});
