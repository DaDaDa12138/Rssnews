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
        this.$el.attr({ 'aria-hidden': 'true' });
    },

    // ==========
    // = Public =
    // ==========

    is_open: function () {
        return this.$el.hasClass('NB-grid-reader-open');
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
        return true;
    },

    close: function (e) {
        if (e) e.preventDefault();
        var origin = this.origin_view;
        this.teardown_detail();
        this.$el.removeClass('NB-grid-reader-open').attr('aria-hidden', 'true').empty();
        $('body').removeClass('NB-grid-reader-locked');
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
            '<button type="button" class="NB-grid-reader-details-toggle" aria-expanded="false">' +
            _.escape(gettext('Details')) + '</button>' +
            '<span class="NB-grid-reader-content-status" role="status" aria-live="polite"></span>' +
            '</div>');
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
        };
        return labels[reason] || gettext('the page could not be fetched as readable full text');
    },

    update_content_mode_ui: function () {
        var mode = this.content_mode || 'rss';
        this.$('.NB-grid-reader-content-mode').each(function () {
            $(this).attr('aria-pressed', $(this).data('content-mode') === mode ? 'true' : 'false');
        });
        var $refresh = this.$('.NB-grid-reader-content-refresh');
        $refresh.prop('hidden', mode !== 'fulltext');
        $refresh.prop('disabled', !!this.content_loading);
        var cached = (this.story && this.story.get('cached_fulltext')) || {};
        var $saved = this.$('.NB-grid-reader-saved-fulltext');
        $saved.prop('hidden', !(this.story && (this.story.get('original_text') || cached.available)) || mode === 'fulltext');
        $saved.prop('disabled', !!this.content_loading);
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

    normalize_tables: function () {
        if (!this.detail_view) return;
        var $content = this.detail_view.$('.NB-feed-story-content');
        $content.find('table').each(function () {
            var $table = $(this);
            var rows = $table.find('tr');
            var max_cells = 0;
            rows.each(function () {
                max_cells = Math.max(max_cells, $(this).children('th, td').length);
            });
            if (max_cells < 5) return;
            var headers = [];
            var $header_row = $table.find('thead tr').first();
            if (!$header_row.length) $header_row = rows.first();
            $header_row.children('th, td').each(function () {
                headers.push($(this).text().replace(/\s+/g, ' ').trim());
            });
            $table.addClass('NB-grid-table-stacked');
            rows.each(function () {
                var column = 0;
                $(this).children('th, td').each(function () {
                    var span = parseInt($(this).attr('colspan') || '1', 10);
                    var label = headers.slice(column, column + span).join(' / ');
                    if (label) $(this).attr('data-label', label);
                    column += span;
                });
            });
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
        if (!story) return;
        var had_cached = !!story.get('original_text');
        var request_id = ++this.content_request_id;
        this.content_mode = 'fulltext';
        this.content_loading = true;
        this.update_content_mode_ui();
        this.set_content_status(force ? gettext('Refreshing full text…') : gettext('Fetching full text…'));
        NEWSBLUR.assets.fetch_original_text(story.get('story_hash'), function (data) {
            if (request_id !== self.content_request_id || self.story !== story || self.content_mode !== 'fulltext') return;
            self.content_loading = false;
            var meta = story.get('original_text_meta') || {};
            if (!data || data.failed || !story.get('original_text')) {
                if (story.get('original_text')) {
                    self.show_fulltext();
                    return;
                }
                self.content_mode = 'rss';
                self.set_content_status(meta.reason ?
                    gettext('Full text unavailable: %(reason)s. Showing the RSS content.').replace('%(reason)s', self.fulltext_reason_label(meta.reason)) :
                    gettext('Full text unavailable. Showing the RSS content.'));
                self.update_content_mode_ui();
                return;
            }
            self.show_fulltext();
        }, function () {
            if (request_id !== self.content_request_id || self.story !== story || self.content_mode !== 'fulltext') return;
            self.content_loading = false;
            if (story.get('original_text') || had_cached) {
                self.show_fulltext();
                self.set_content_status(gettext('Showing saved full text. Refresh failed.'));
                return;
            }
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
            if (!isNaN(when.getTime())) parts.push(when.toLocaleDateString());
        }
        return parts.join(' · ');
    },

    show_cached_fulltext: function () {
        var self = this;
        var story = this.story;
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
        NEWSBLUR.assets.fetch_original_text(story.get('story_hash'), function (data) {
            if (request_id !== self.content_request_id || self.story !== story) return;
            self.content_loading = false;
            if (data && data.original_text && story.get('original_text')) {
                self.show_fulltext();
                return;
            }
            self.content_mode = 'rss';
            self.apply_content(self.rss_content_html(story));
            self.set_content_status(gettext('No saved full text yet. Use Refresh to fetch the article.'));
            self.update_content_mode_ui();
        }, function () {
            if (request_id !== self.content_request_id || self.story !== story) return;
            self.content_loading = false;
            self.content_mode = 'rss';
            self.apply_content(self.rss_content_html(story));
            self.set_content_status(gettext('Could not read the saved full text. Showing the RSS content.'));
            self.update_content_mode_ui();
        }, { cached_only: true });
    },

    show_fulltext: function () {
        this.content_loading = false;
        this.apply_content(this.story.original_text());
        var meta = this.story.get('original_text_meta') || {};
        if (meta.status === 'refresh_failed') {
            // The saved full text is still the real article; say the refresh failed
            // instead of presenting stale text as freshly fetched.
            this.set_content_status(meta.reason ?
                gettext('Showing saved full text. Refresh failed: %(reason)s.').replace('%(reason)s', this.fulltext_reason_label(meta.reason)) :
                gettext('Showing saved full text. Refresh failed.'));
        } else {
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
